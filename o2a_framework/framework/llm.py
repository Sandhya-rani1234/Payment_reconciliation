"""Explanation model. Policy: the model may explain, never decide.

Default is a labeled mock model (deterministic template). If O2A_LLM=adk and GOOGLE_API_KEY
is set, an approved Gemini model is called through a Google ADK LlmAgent. Any failure falls
back to the mock so a missing model never blocks the workflow.
"""
from __future__ import annotations

import json
import os
import uuid


def _mock(decision: dict, canonical: dict, comparisons: list) -> str:
    failed = [t for t in decision["trace"] if t["outcome"] != "PASS"]
    passed = [t["rule_id"] for t in decision["trace"] if t["outcome"] == "PASS"]
    parts = [f"Outcome {decision['outcome']} ({decision.get('reason_code')}) under rules {decision['rule_version']}."]
    if passed:
        parts.append(f"Checks passed: {', '.join(passed)}.")
    if failed:
        f = failed[0]
        parts.append(f"Deciding check {f['rule_id']} ({f['sop_ref']}) was {f['outcome']}: {f['description']} - {f['detail']}.")
    mism = [c["id"] for c in comparisons if c["result"] != "MATCH"]
    if mism:
        parts.append(f"Field comparisons not matching: {', '.join(mism)}.")
    parts.append("A human reviewer must confirm against the attached evidence.")
    return " ".join(parts)


async def explain(decision: dict, canonical: dict, comparisons: list, settings: dict) -> tuple[str, str]:
    mode = settings.get("llm_mode") or os.environ.get("O2A_LLM", "mock")
    if mode == "adk" and os.environ.get("GOOGLE_API_KEY"):
        try:
            from google.adk.agents import LlmAgent
            from google.adk.runners import InMemoryRunner
            from google.genai import types
            model = os.environ.get("O2A_MODEL", "gemini-2.5-flash")
            explainer = LlmAgent(name="explainer", model=model, instruction=(
                "Explain the decision in 3 sentences for an operations reviewer using only the JSON given. "
                "Do not change, question or recommend the outcome."))
            runner = InMemoryRunner(agent=explainer, app_name="o2a_explain")
            sess = await runner.session_service.create_session(app_name="o2a_explain", user_id="o2a")
            msg = types.Content(role="user", parts=[types.Part(text=json.dumps(
                {"decision": decision, "canonical": canonical, "comparisons": comparisons}, default=str))])
            text = ""
            async for ev in runner.run_async(user_id="o2a", session_id=sess.id, new_message=msg):
                if ev.content and ev.content.parts:
                    text += "".join(p.text or "" for p in ev.content.parts)
            if text.strip():
                return text.strip(), model
        except Exception:
            pass
    return _mock(decision, canonical, comparisons), "mock-explainer (labeled)"
