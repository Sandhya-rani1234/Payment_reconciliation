"""Reusable agents (plan section 3, layer 3): Fetcher, Extractor, Normalizer, Completeness,
Matcher, Classifier, ApiAction and the optional Explanation agent.

They are configured entirely by step params and the use-case package; none of them knows a
business field name.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from pydantic import ValidationError, create_model

from ..contracts import AgentRequest, AgentResult, ErrorEnvelope, FailureCode
from ..expr import compare, evaluate_condition, get_path, render
from .. import llm
from .base import AgentContext, agent


def _missing_params(params: dict) -> list[str]:
    return [k for k, v in params.items() if v is None or v == ""]


# ------------------------------------------------------------------ Fetcher
@agent("fetcher")
async def fetcher(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Fetch one source alias through its adapter (DB/API/document/event)."""
    spec = ctx.package.sources[req.params["source"]]
    params = render(spec.params, ctx.run_ctx)
    missing = _missing_params(params)
    if missing:
        return AgentResult(step_id=req.step_id, agent=req.agent, status="NOT_FOUND",
                           error=ErrorEnvelope(code=FailureCode.REQUIRED_FIELD_MISSING,
                                               message=f"cannot query {spec.alias}: missing {missing}",
                                               source=spec.alias))
    resp = await ctx.adapters[spec.adapter].fetch(spec, params, req.correlation_id)
    return AgentResult(step_id=req.step_id, agent=req.agent, status=resp.status, data=resp.data,
                       evidence_refs=[resp.evidence] if resp.evidence else [], error=resp.error,
                       source_mode=resp.source_mode)


# ------------------------------------------------------------------ Extractor
@agent("extractor")
async def extractor(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Extract fields from a fetched document: value, page, confidence, document version."""
    src = ctx.run_ctx["steps"].get(req.params["from"], {})
    if src.get("status") != "OK":
        return AgentResult(step_id=req.step_id, agent=req.agent, status="NOT_FOUND",
                           data={"document_available": False},
                           error=ErrorEnvelope(code=FailureCode.SOURCE_NOT_FOUND,
                                               message=f"document from {req.params['from']} not available"))
    doc = src["data"]
    fields, failed = {}, []
    for f in req.params["fields"]:
        hit = None
        for page in doc["pages"]:
            m = re.search(f["pattern"], page["text"], re.IGNORECASE | re.MULTILINE)
            if m:
                hit = {"value": m.group(f.get("group", 1)).strip(), "page": page["page"],
                       "confidence": 1.0 if f.get("exact", True) else 0.8}
                break
        if hit is None:
            hit = {"value": None, "page": None, "confidence": 0.0}
            if f.get("required", True):
                failed.append(f["name"])
        fields[f["name"]] = hit
    data = {"document_available": True, "document_type": doc.get("document_type"),
            "document_version": doc.get("version"), "fields": fields,
            "values": {k: v["value"] for k, v in fields.items()}}
    if failed:
        return AgentResult(step_id=req.step_id, agent=req.agent, status="ERROR", data=data,
                           evidence_refs=src.get("evidence_refs", []),
                           error=ErrorEnvelope(code=FailureCode.EXTRACTION_FAILED,
                                               message=f"could not extract {failed}"))
    return AgentResult(step_id=req.step_id, agent=req.agent, status="OK", data=data,
                       evidence_refs=src.get("evidence_refs", []))


# ------------------------------------------------------------------ Normalizer
_TYPES = {"str": str, "decimal": Decimal, "date": date, "datetime": datetime, "int": int, "bool": bool}


def _convert(value: Any, ftype: str, fmt: dict) -> Any:
    if value is None or value == "":
        return None
    if ftype == "str":
        s = str(value).strip()
        return s.upper() if fmt.get("upper") else s
    if ftype == "decimal":
        try:
            return Decimal(str(value)).quantize(Decimal(fmt.get("quantize", "0.01")))
        except InvalidOperation:
            raise ValueError(f"not a decimal: {value!r}")
    if ftype == "datetime":
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        return dt
    if ftype == "date":
        return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    if ftype == "int":
        return int(value)
    if ftype == "bool":
        return bool(value)
    raise ValueError(f"unknown type {ftype}")


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


@agent("normalizer")
async def normalizer(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Map source fields to the canonical schema and validate with a generated Pydantic model."""
    schema = ctx.package.schema_["schemas"][req.params["schema"]]
    values, lineage = {}, {}
    for name, spec in schema["fields"].items():
        raw, origin = None, None
        if "aggregate" in spec:
            agg = spec["aggregate"]
            rows = get_path(ctx.run_ctx, agg["from"]) or []
            if get_path(ctx.run_ctx, agg["from"].rsplit(".", 1)[0] + ".status") in ("OK",) or rows:
                raw = sum(1 for r in rows if evaluate_condition(agg["count_where"], r) is True) \
                    if "count_where" in agg else len(rows)
                origin = agg["from"]
        else:
            for path in spec["from"] if isinstance(spec["from"], list) else [spec["from"]]:
                raw = get_path(ctx.run_ctx, path)
                if raw is not None:
                    origin = path
                    break
        try:
            values[name] = _convert(raw, spec["type"], spec)
        except (ValueError, TypeError) as e:
            return AgentResult(step_id=req.step_id, agent=req.agent, status="ERROR",
                               error=ErrorEnvelope(code=FailureCode.SCHEMA_VALIDATION_FAILED,
                                                   message=f"{name}: {e}"))
        lineage[name] = origin
    model = create_model(f"Canonical_{req.params['schema']}",
                         **{n: (Optional[_TYPES[s["type"]]], None) for n, s in schema["fields"].items()})
    try:
        model(**values)
    except ValidationError as e:
        return AgentResult(step_id=req.step_id, agent=req.agent, status="ERROR",
                           error=ErrorEnvelope(code=FailureCode.SCHEMA_VALIDATION_FAILED, message=str(e)))
    canonical = {k: _jsonable(v) for k, v in values.items()}
    ctx.run_ctx.setdefault("canonical", {}).update(canonical)
    return AgentResult(step_id=req.step_id, agent=req.agent, status="OK",
                       data={"canonical": canonical, "lineage": lineage})


# ------------------------------------------------------------------ Completeness
@agent("completeness")
async def completeness(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Check required canonical fields and required sources; report what is missing."""
    canonical = ctx.run_ctx.get("canonical", {})
    missing_fields = [f for f in req.params.get("required_fields", []) if canonical.get(f) in (None, "")]
    missing_sources = [s for s in req.params.get("required_steps", [])
                       if ctx.run_ctx["steps"].get(s, {}).get("status") != "OK"]
    return AgentResult(step_id=req.step_id, agent=req.agent, status="OK", data={
        "complete": not missing_fields and not missing_sources,
        "missing_fields": missing_fields, "missing_sources": missing_sources})


# ------------------------------------------------------------------ Matcher
@agent("matcher")
async def matcher(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Per-field comparison using comparison specs from rules.yaml (tolerance must be approved)."""
    specs = ctx.rules.doc["comparisons"][req.params["comparison_set"]]
    out = []
    for c in specs:
        left, right = get_path(ctx.run_ctx, c["left"]), get_path(ctx.run_ctx, c["right"])
        tol = c.get("tolerance") if c.get("tolerance_approved") else 0
        operation = c.get("op", "equivalent_values" if "equivalent_values" in c else "eq")
        if "equivalent_values" in c:
            expected = c["equivalent_values"].get(str(left)) if left is not None else None
            res = compare("in", right, expected) if expected is not None else None
        else:
            res = compare(operation, left, right, tol)
        out.append({"id": c["id"], "description": c.get("description", ""), "left_path": c["left"],
                    "right_path": c["right"], "left": left, "right": right, "op": operation,
                    "tolerance": tol, "result": "MATCH" if res is True else "MISMATCH" if res is False else "UNKNOWN"})
    ctx.run_ctx["comparisons"] = {c["id"]: c["result"] for c in out}
    ctx.run_ctx["comparison_detail"] = out
    return AgentResult(step_id=req.step_id, agent=req.agent, status="OK", data={"comparisons": out})


# ------------------------------------------------------------------ Classifier (rules)
@agent("classifier")
async def classifier(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Evaluate a deterministic ruleset; the outcome drives the DecisionRouter."""
    result = ctx.rules.evaluate(req.params["ruleset"], ctx.run_ctx)
    ctx.repo.log_decision(ctx.correlation_id, req.step_id, result)
    return AgentResult(step_id=req.step_id, agent=req.agent, status="OK", data=result)


# ------------------------------------------------------------------ ApiAction (side effect)
@agent("api_action")
async def api_action(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Execute an external side effect exactly once, guarded by the idempotency ledger."""
    spec = ctx.package.sources[req.params["source"]]
    key = render(req.params["idempotency_key"], ctx.run_ctx)
    prior = ctx.repo.idem_get(key)
    if prior:
        res = AgentResult(**prior)
        res.step_id = req.step_id
        return res
    params = render(spec.params, ctx.run_ctx)
    params["idempotency_key"] = key
    body = render(req.params.get("body", {}), ctx.run_ctx)
    resp = await ctx.adapters[spec.adapter].fetch(spec, params, req.correlation_id, payload=body)
    res = AgentResult(step_id=req.step_id, agent=req.agent, status=resp.status, data=resp.data,
                      evidence_refs=[resp.evidence] if resp.evidence else [], error=resp.error,
                      source_mode=resp.source_mode)
    if res.status == "OK":
        ctx.repo.idem_put(key, ctx.correlation_id, res.model_dump(mode="json"))
    return res


# ------------------------------------------------------------------ Explanation (optional)
@agent("explanation")
async def explanation(req: AgentRequest, ctx: AgentContext) -> AgentResult:
    """Plain-language explanation of a decision. The model may explain, never decide."""
    decision = ctx.run_ctx["steps"][req.params["decision_step"]]["data"]
    text, model = await llm.explain(decision, ctx.run_ctx.get("canonical", {}),
                                    ctx.run_ctx.get("comparison_detail", []), ctx.settings)
    return AgentResult(step_id=req.step_id, agent=req.agent, status="OK",
                       data={"text": text, "model": model, "decides": False})
