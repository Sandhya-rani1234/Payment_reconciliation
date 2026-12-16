"""RuleEngine: deterministic, versioned YAML rules with a full trace.

Ruleset semantics: rules are evaluated in order; the first rule that is not PASS decides the
outcome (via on_fail / on_unknown). UNKNOWN never auto-passes: if a rule has no on_unknown,
the ruleset's `unknown_outcome` applies. If every rule passes, `default` applies.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from .contracts import RuleOutcome, RuleTraceEntry
from .expr import evaluate_condition, get_path


class RuleEngine:
    def __init__(self, rules_doc: dict):
        self.doc = rules_doc
        self.version = rules_doc.get("version", "unversioned")
        self.tables = rules_doc.get("tables", {})

    def evaluate(self, ruleset_id: str, ctx: dict) -> dict:
        rs = self.doc["rulesets"][ruleset_id]
        trace: list[RuleTraceEntry] = []
        decided = None
        for rule in rs["rules"]:
            res = evaluate_condition(rule["check"], ctx)
            outcome = RuleOutcome.PASS if res is True else RuleOutcome.FAIL if res is False else RuleOutcome.UNKNOWN
            inputs = self._inputs(rule["check"], ctx)
            detail = rule.get("pass_detail" if outcome == RuleOutcome.PASS else "fail_detail", "")
            detail = detail.format(**{k.replace(".", "_"): v for k, v in inputs.items()}) if detail else \
                ", ".join(f"{k}={v}" for k, v in inputs.items())
            trace.append(RuleTraceEntry(rule_id=rule["id"], sop_ref=rule.get("sop_ref", ""),
                                        description=rule["description"], outcome=outcome,
                                        detail=detail, inputs=inputs))
            if outcome == RuleOutcome.FAIL:
                decided = rule["on_fail"]
            elif outcome == RuleOutcome.UNKNOWN:
                decided = rule.get("on_unknown") or rs["unknown_outcome"]
            if decided:
                break
        decided = decided or rs["default"]
        derived = {k: self._derive(spec, ctx) for k, spec in rs.get("derive", {}).items()} \
            if decided["outcome"] == rs["default"]["outcome"] else {}
        return {"ruleset": ruleset_id, "rule_version": self.version, "outcome": decided["outcome"],
                "reason_code": decided.get("reason_code"), "trace": [t.model_dump(mode="json") for t in trace],
                "derived": derived}

    def _inputs(self, cond: dict, ctx: dict) -> dict[str, Any]:
        if "all" in cond or "any" in cond:
            out = {}
            for c in cond.get("all", []) + cond.get("any", []):
                out.update(self._inputs(c, ctx))
            return out
        out = {cond["path"]: get_path(ctx, cond["path"])}
        if "value_path" in cond:
            out[cond["value_path"]] = get_path(ctx, cond["value_path"])
        return out

    def _derive(self, spec: dict, ctx: dict) -> Any:
        """Table lookup, e.g. approval level by amount: first row where key <= row[max]."""
        table = self.tables[spec["table"]]
        key = Decimal(str(get_path(ctx, spec["key_path"])))
        for row in table:
            if row.get("max") is None or key <= Decimal(str(row["max"])):
                return row[spec["field"]]
        raise ValueError(f"no row in {spec['table']} for {key}")

    def level_rank(self, table: str, level: str) -> int:
        levels = [r["level"] for r in self.tables[table]]
        return levels.index(level) if level in levels else -1
