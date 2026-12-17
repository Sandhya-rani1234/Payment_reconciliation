"""UseCaseLoader: loads and validates a use-case package (plan section 5, steps 1-4).

A package is a folder with usecase.yaml (manifest) + sources/schema/workflow/rules/outputs YAML,
SOP markdown and a labeled test pack. Validation covers schema, agent/source references,
dependency cycles and route targets, so a broken package fails at load, not mid-run.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, Field, ValidationError

from .contracts import SourceSpec
from .states import RunStatus


class PackageError(Exception):
    pass


# ---------------------------------------------------------------- workflow model
class StepSpec(BaseModel):
    id: str
    agent: str
    stage: RunStatus = RunStatus.FETCHING
    depends_on: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    when: Optional[dict[str, Any]] = None


class WaitSpec(BaseModel):
    event_type: str
    poll: Optional[dict[str, Any]] = None   # {source, params?, until: condition}


class HandoffSpec(BaseModel):
    use_case: str                      # another registered package
    input: dict[str, Any]              # rendered against this run's context


class Transition(BaseModel):
    status: RunStatus
    next: Optional[str] = None
    reason_code: Optional[str] = None
    wait: Optional[WaitSpec] = None
    handoff: Optional[HandoffSpec] = None


class GateDecision(Transition):
    requires: Optional[dict[str, Any]] = None
    requires_message: str = "decision not allowed by policy outcome"
    comment_required: bool = False


class RouteSpec(BaseModel):
    decision_from: str
    outcomes: dict[str, Transition]


class NodeSpec(BaseModel):
    type: Literal["phase", "gate"]
    description: str = ""
    steps: list[StepSpec] = Field(default_factory=list)
    route: Optional[RouteSpec] = None
    then: Optional[Transition] = None
    role: Optional[str] = None
    level_from: Optional[str] = None
    level_table: Optional[str] = None
    segregation_from: list[str] = Field(default_factory=list)
    checklist: list[str] = Field(default_factory=list)
    decisions: dict[str, GateDecision] = Field(default_factory=dict)
    sla_hours: Optional[int] = None


class WorkflowSpec(BaseModel):
    start: str
    nodes: dict[str, NodeSpec]


class Manifest(BaseModel):
    id: str
    name: str
    version: str
    owner: str
    description: str = ""
    trigger: dict[str, Any]
    case_key: str
    files: dict[str, str]
    sla_hours: dict[str, int] = Field(default_factory=dict)
    output_states: list[str] = Field(default_factory=list)
    explicit_unknowns: list[str] = Field(default_factory=list)
    batch: Optional[dict[str, Any]] = None   # {source, input: {field: "{row.col}"}, max_concurrency}


class UseCasePackage(BaseModel):
    root: Path
    manifest: Manifest
    sources: dict[str, SourceSpec]
    schema_: dict[str, Any] = Field(alias="schema")
    workflow: WorkflowSpec
    rules: dict[str, Any]
    outputs: dict[str, Any]

    model_config = {"populate_by_name": True, "arbitrary_types_allowed": True}

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def rule_version(self) -> str:
        return self.rules.get("version", "unversioned")


# ---------------------------------------------------------------- DAG helpers
def dag_levels(steps: list[StepSpec]) -> list[list[StepSpec]]:
    """Topological levels: steps in one level are independent and run concurrently."""
    by_id = {s.id: s for s in steps}
    for s in steps:
        for d in s.depends_on:
            if d not in by_id:
                raise PackageError(f"step {s.id} depends on unknown step {d}")
    remaining = dict(by_id)
    done: set[str] = set()
    levels: list[list[StepSpec]] = []
    while remaining:
        ready = [s for s in remaining.values() if set(s.depends_on) <= done]
        if not ready:
            raise PackageError(f"dependency cycle among steps: {sorted(remaining)}")
        levels.append(ready)
        for s in ready:
            done.add(s.id)
            del remaining[s.id]
    return levels


# ---------------------------------------------------------------- loader
def _yaml(path: Path) -> Any:
    if not path.exists():
        raise PackageError(f"missing file {path.name}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_package(root: str | Path, agent_names: set[str]) -> UseCasePackage:
    root = Path(root)
    try:
        manifest = Manifest(**_yaml(root / "usecase.yaml"))
        f = manifest.files
        src_raw = _yaml(root / f["sources"])
        sources = {a: SourceSpec(alias=a, **spec) for a, spec in src_raw["sources"].items()}
        pkg = UseCasePackage(
            root=root, manifest=manifest, sources=sources,
            schema=_yaml(root / f["schema"]),
            workflow=WorkflowSpec(**_yaml(root / f["workflow"])),
            rules=_yaml(root / f["rules"]), outputs=_yaml(root / f["outputs"]),
        )
    except ValidationError as e:
        raise PackageError(f"{root.name}: schema validation failed\n{e}") from e
    validate_package(pkg, agent_names)
    return pkg


def validate_package(pkg: UseCasePackage, agent_names: set[str]) -> None:
    wf = pkg.workflow
    errors = []
    if wf.start not in wf.nodes:
        errors.append(f"start node {wf.start} not defined")
    if pkg.manifest.batch and pkg.manifest.batch.get("source") not in pkg.sources:
        errors.append(f"batch source '{pkg.manifest.batch.get('source')}' not in sources.yaml")
    rulesets = pkg.rules.get("rulesets", {})
    schemas = pkg.schema_.get("schemas", {})
    targets = []
    for nid, node in wf.nodes.items():
        if node.type == "phase":
            if not node.steps:
                errors.append(f"phase {nid} has no steps")
            try:
                dag_levels(node.steps)
            except PackageError as e:
                errors.append(f"{nid}: {e}")
            for s in node.steps:
                if s.agent not in agent_names:
                    errors.append(f"{nid}.{s.id}: agent '{s.agent}' not in registry")
                src = s.params.get("source")
                if src and src not in pkg.sources:
                    errors.append(f"{nid}.{s.id}: source '{src}' not in sources.yaml")
                rs = s.params.get("ruleset")
                if rs and rs not in rulesets:
                    errors.append(f"{nid}.{s.id}: ruleset '{rs}' not in rules.yaml")
                sc = s.params.get("schema")
                if sc and sc not in schemas:
                    errors.append(f"{nid}.{s.id}: schema '{sc}' not in schema.yaml")
            if not node.route and not node.then:
                errors.append(f"phase {nid} needs route or then")
            if node.route:
                targets += [t.next for t in node.route.outcomes.values()]
            if node.then:
                targets.append(node.then.next)
        else:
            if not node.role or not node.decisions:
                errors.append(f"gate {nid} needs role and decisions")
            targets += [d.next for d in node.decisions.values()]
            for g in node.segregation_from:
                if g not in wf.nodes:
                    errors.append(f"gate {nid}: segregation_from unknown gate {g}")
    for t in targets:
        if t and t not in wf.nodes:
            errors.append(f"route target {t} not defined")
    if errors:
        raise PackageError(f"{pkg.id}: invalid package\n  - " + "\n  - ".join(errors))
