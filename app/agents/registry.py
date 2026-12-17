from app.agents.action_executor_agent import action_executor_agent
from app.agents.decision_router_agent import decision_router_agent
from app.agents.evidence_retrieval_agent import evidence_retrieval_agent
from app.agents.intake_agent import intake_agent
from app.agents.investigation_agent import investigation_agent
from app.agents.matcher_agent import matcher_agent
from app.agents.normalizer_agent import normalizer_agent
from app.agents.resolution_verification_agent import (
    resolution_verification_agent,
)
from app.agents.rule_engine_agent import rule_engine_agent
from app.agents.sop_agent import sop_agent
from app.agents.sop_decision_agent import sop_decision_agent


WORKFLOW_AGENTS = [
    intake_agent,
    evidence_retrieval_agent,
    normalizer_agent,
    matcher_agent,
    rule_engine_agent,
    decision_router_agent,
    sop_agent,
    sop_decision_agent,
    investigation_agent,
    action_executor_agent,
    resolution_verification_agent,
]
