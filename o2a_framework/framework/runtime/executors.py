"""Phase execution runtimes.

ADKRuntime (default) compiles a phase's dependency DAG into Google ADK workflow agents:
SequentialAgent( ParallelAgent(level 0 steps), ParallelAgent(level 1 steps), ... ). Each step is a
custom ADK BaseAgent that calls the framework's agent registry and writes its AgentResult into
the ADK session state. Deterministic gates and routing stay in Python (engine.py).

AsyncioRuntime is a labeled fallback with the same contract, used if ADK is unavailable.
"""
from __future__ import annotations

import asyncio
import uuid
import warnings
from typing import AsyncGenerator, Awaitable, Callable

from ..package import StepSpec, dag_levels

StepExecutor = Callable[[StepSpec, int], Awaitable[dict]]
_EXECUTORS: dict[str, tuple[StepExecutor, dict[str, StepSpec], dict[str, int]]] = {}


class AsyncioRuntime:
    name = "asyncio-fallback"

    async def run_phase(self, phase_id: str, steps: list[StepSpec], execute: StepExecutor) -> dict[str, dict]:
        results: dict[str, dict] = {}
        for level_no, level in enumerate(dag_levels(steps)):
            outs = await asyncio.gather(*(execute(s, level_no) for s in level))
            for s, o in zip(level, outs):
                results[s.id] = o
        return results


try:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from google.adk.agents import BaseAgent, ParallelAgent, SequentialAgent
        from google.adk.agents.invocation_context import InvocationContext
        from google.adk.events import Event, EventActions
        from google.adk.runners import Runner
        from google.adk.sessions import InMemorySessionService
        from google.genai import types
    ADK_AVAILABLE = True
except Exception:  # pragma: no cover
    ADK_AVAILABLE = False


if ADK_AVAILABLE:
    class StepAgent(BaseAgent):
        """ADK agent wrapping one workflow step."""
        token: str
        step_id: str

        async def _run_async_impl(self, ctx: "InvocationContext") -> AsyncGenerator["Event", None]:
            execute, steps, levels = _EXECUTORS[self.token]
            result = await execute(steps[self.step_id], levels[self.step_id])
            yield Event(author=self.name, invocation_id=ctx.invocation_id,
                        actions=EventActions(state_delta={f"step:{self.step_id}": result}))

    class ADKRuntime:
        name = "google-adk"

        def __init__(self):
            self._sessions = InMemorySessionService()

        def compile(self, phase_id: str, steps: list[StepSpec], token: str):
            seq = []
            for i, level in enumerate(dag_levels(steps)):
                agents = [StepAgent(name=f"{phase_id}__{s.id}", token=token, step_id=s.id) for s in level]
                seq.append(agents[0] if len(agents) == 1 else
                           ParallelAgent(name=f"{phase_id}__level{i}", sub_agents=agents))
            return SequentialAgent(name=f"{phase_id}__workflow", sub_agents=seq)

        async def run_phase(self, phase_id: str, steps: list[StepSpec], execute: StepExecutor) -> dict[str, dict]:
            token = uuid.uuid4().hex
            levels = {s.id: i for i, lvl in enumerate(dag_levels(steps)) for s in lvl}
            _EXECUTORS[token] = (execute, {s.id: s for s in steps}, levels)
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", DeprecationWarning)
                    root = self.compile(phase_id, steps, token)
                    runner = Runner(app_name="o2a", agent=root, session_service=self._sessions)
                sess = await self._sessions.create_session(app_name="o2a", user_id="engine")
                msg = types.Content(role="user", parts=[types.Part(text=f"run {phase_id}")])
                async for _ in runner.run_async(user_id="engine", session_id=sess.id, new_message=msg):
                    pass
                final = await self._sessions.get_session(app_name="o2a", user_id="engine", session_id=sess.id)
                return {k.split(":", 1)[1]: v for k, v in final.state.items() if k.startswith("step:")}
            finally:
                _EXECUTORS.pop(token, None)


def make_runtime(name: str = "adk"):
    if name == "adk" and ADK_AVAILABLE:
        return ADKRuntime()
    return AsyncioRuntime()
