
from google.adk.agents import SequentialAgent

from app.agents.registry import WORKFLOW_AGENTS


uc_recon_workflow = SequentialAgent(
    name="uc_recon_workflow",
    description=(
        "UC-RECON workflow: validates requests, retrieves local "
        "evidence, performs reconciliation, evaluates SOP rules, "
        "investigates exceptions, and executes permitted actions."
    ),
    sub_agents=WORKFLOW_AGENTS,
)
