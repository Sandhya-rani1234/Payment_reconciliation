"""Agent registry and execution context. Agents are focused components that perform one
workflow activity and exchange AgentRequest/AgentResult with evidence references."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from ..contracts import AgentRequest, AgentResult

AgentFn = Callable[[AgentRequest, "AgentContext"], Awaitable[AgentResult]]
REGISTRY: dict[str, AgentFn] = {}


def agent(name: str):
    def deco(fn: AgentFn):
        async def wrapped(req: AgentRequest, ctx: "AgentContext") -> AgentResult:
            t0 = time.perf_counter()
            res = await fn(req, ctx)
            res.duration_ms = int((time.perf_counter() - t0) * 1000)
            return res
        wrapped.__name__ = fn.__name__
        wrapped.__doc__ = fn.__doc__
        REGISTRY[name] = wrapped
        return wrapped
    return deco


@dataclass
class AgentContext:
    run_ctx: dict                 # input, steps, canonical, approvals, events
    package: Any                  # UseCasePackage
    adapters: dict                # kind -> Adapter
    repo: Any                     # StateRepository
    rules: Any                    # RuleEngine
    settings: dict
    correlation_id: str
    case_key: str
    extras: dict = field(default_factory=dict)
