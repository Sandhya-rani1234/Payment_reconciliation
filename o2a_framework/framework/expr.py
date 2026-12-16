"""Path lookup, templating and comparison operators shared by agents, rules and routing.

A missing value is always UNKNOWN (None result), never a pass.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

_MISSING = object()
_TPL = re.compile(r"\{([a-zA-Z0-9_.\-]+)\}")


def get_path(ctx: Any, path: str, default: Any = None) -> Any:
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part, _MISSING)
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if idx < len(cur) else _MISSING
        else:
            cur = getattr(cur, part, _MISSING)
        if cur is _MISSING or cur is None:
            return default
    return cur


def render(template: Any, ctx: dict) -> Any:
    """Render "{a.b}" templates. A template that is exactly one placeholder keeps its type."""
    if isinstance(template, dict):
        return {k: render(v, ctx) for k, v in template.items()}
    if isinstance(template, list):
        return [render(v, ctx) for v in template]
    if not isinstance(template, str):
        return template
    whole = _TPL.fullmatch(template)
    if whole:
        return get_path(ctx, whole.group(1))
    return _TPL.sub(lambda m: str(get_path(ctx, m.group(1), "")), template)


def coerce(value: Any) -> Any:
    """Make comparable: numeric strings -> Decimal, ISO strings -> datetime/date."""
    if isinstance(value, (Decimal, datetime, date, bool)) or value is None:
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        s = value.strip()
        if re.fullmatch(r"-?\d+(\.\d+)?", s):
            try:
                return Decimal(s)
            except InvalidOperation:
                return s
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}T.*", s):
            try:
                return datetime.fromisoformat(s)
            except ValueError:
                return s
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return date.fromisoformat(s)
        return s
    return value


def compare(op: str, left: Any, right: Any = None, tolerance: Any = None) -> Optional[bool]:
    """Returns True/False, or None when the answer is unknown (missing input)."""
    if op == "match":   # matcher result: MATCH -> True, MISMATCH -> False, UNKNOWN/missing -> unknown
        return True if left == "MATCH" else False if left == "MISMATCH" else None
    if op == "present":
        return left is not None and left != ""
    if op == "absent":
        return left is None or left == ""
    if left is None or (right is None and op not in ("in", "not_in")):
        return None
    l, r = coerce(left), coerce(right)
    if isinstance(l, datetime) and isinstance(r, date) and not isinstance(r, datetime):
        l = l.date()
    if isinstance(r, datetime) and isinstance(l, date) and not isinstance(l, datetime):
        r = r.date()
    try:
        if op == "eq":
            return l == r
        if op == "ne":
            return l != r
        if op == "eq_ci":
            return str(l).strip().lower() == str(r).strip().lower()
        if op == "abs_tol":
            return abs(Decimal(str(l)) - Decimal(str(r))) <= Decimal(str(tolerance or 0))
        if op in ("gt", "after"):
            return l > r
        if op in ("gte", "on_or_after"):
            return l >= r
        if op in ("lt", "before"):
            return l < r
        if op in ("lte", "on_or_before"):
            return l <= r
        if op == "in":
            return l in (right or [])
        if op == "not_in":
            return l not in (right or [])
    except TypeError:
        return None
    raise ValueError(f"unknown operator {op}")


def evaluate_condition(cond: dict, ctx: dict) -> Optional[bool]:
    """cond: {path, op, value | value_path, tolerance} or {all: [...]} / {any: [...]}."""
    if "all" in cond:
        vals = [evaluate_condition(c, ctx) for c in cond["all"]]
        if any(v is False for v in vals):
            return False
        return None if any(v is None for v in vals) else True
    if "any" in cond:
        vals = [evaluate_condition(c, ctx) for c in cond["any"]]
        if any(v is True for v in vals):
            return True
        return None if any(v is None for v in vals) else False
    left = get_path(ctx, cond["path"])
    right = get_path(ctx, cond["value_path"]) if "value_path" in cond else cond.get("value")
    return compare(cond.get("op", "eq"), left, right, cond.get("tolerance"))
