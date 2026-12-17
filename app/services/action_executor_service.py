
import json
import re
from pathlib import Path

from app.services.case_management_service import (
    create_or_reuse_case_from_workflow,
    prepare_information_request_draft,
    record_agent_action_audit,
)


AUTOMATABLE_ACTIONS = {
    "GENERATE_INVESTIGATION_REPORT",
    "GENERATE_CURRENCY_COMPARISON_REPORT",
    "GENERATE_IDENTIFIER_COMPARISON_REPORT",
    "GENERATE_AMOUNT_COMPARISON_REPORT",
    "CREATE_OR_REUSE_EXCEPTION_CASE",
    "PREPARE_INFORMATION_REQUEST",
    "RECORD_AUDIT_EVENT",
}


AUTOMATED_REPORTS_DIR = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "json"
    / "automated_reports"
)


def is_action_automatable(action: str) -> bool:
    """Check whether an action is in the permitted automation list."""
    return action in AUTOMATABLE_ACTIONS


def get_permitted_actions(
    sop_procedure: dict,
    evidence_sufficient: bool,
    approval_required: bool = False,
) -> list[str]:
    """
    Return actions permitted by both the SOP and
    the application-level authorization whitelist.
    """

    if not evidence_sufficient or approval_required:
        return []

    sop_actions = sop_procedure.get("automated_actions", [])

    return [
        action
        for action in sop_actions
        if is_action_automatable(action)
    ]


def safe_filename(value: str) -> str:
    return re.sub(r"[^A-Z0-9_-]+", "-", value.upper()).strip("-") or "UNKNOWN"


def generate_sop_report(result: dict, action: str, reason_code: str, run_id: str) -> str:
    transaction_id = str(result.get("transaction_id") or "UNKNOWN")
    filename = (
        f"{safe_filename(run_id)}_{safe_filename(transaction_id)}_"
        f"{safe_filename(reason_code)}_{safe_filename(action)}.json"
    )
    report_path = AUTOMATED_REPORTS_DIR / filename
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "run_id": run_id,
        "transaction_id": transaction_id,
        "reason_code": reason_code,
        "action": action,
        "decision": result.get("decision"),
        "sop_decision": result.get("sop_decision"),
        "investigation_result": result.get("investigation_result"),
        "financial_action_performed": False,
        "source_data_modified": False,
    }
    temporary_path = report_path.with_suffix(".tmp")
    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=2, ensure_ascii=False, default=str)
    temporary_path.replace(report_path)
    return filename


def execute_sop_actions(
    result: dict,
    procedures: list[dict],
    run_id: str,
) -> tuple[list[dict], list[dict], list[dict]]:
    executed_actions = []
    blocked_actions = []
    failed_actions = []
    case_id = None

    def get_case_id() -> str:
        nonlocal case_id
        if case_id is None:
            case = create_or_reuse_case_from_workflow(result)
            case_id = case["case_id"]
        return case_id

    for procedure in procedures:
        reason_code = str(procedure.get("reason_code") or "UNKNOWN")
        for action_value in procedure.get("automated_actions") or []:
            action = str(action_value or "").strip().upper()
            if not is_action_automatable(action):
                blocked_actions.append({
                    "action": action,
                    "reason_code": reason_code,
                    "status": "BLOCKED",
                    "reason": "Action is not in the automation whitelist.",
                })
                continue

            try:
                if action.startswith("GENERATE_"):
                    reference = generate_sop_report(
                        result,
                        action,
                        reason_code,
                        run_id,
                    )
                elif action == "CREATE_OR_REUSE_EXCEPTION_CASE":
                    reference = get_case_id()
                elif action == "RECORD_AUDIT_EVENT":
                    reference = get_case_id()
                    record_agent_action_audit(
                        reference,
                        run_id,
                        action,
                        reason_code,
                    )
                elif action == "PREPARE_INFORMATION_REQUEST":
                    reference = get_case_id()
                    prepare_information_request_draft(
                        reference,
                        run_id,
                        procedure.get("required_evidence") or [],
                        procedure.get("recommended_action")
                        or "Please provide the evidence listed in this draft.",
                    )
                else:
                    blocked_actions.append({
                        "action": action,
                        "reason_code": reason_code,
                        "status": "BLOCKED",
                        "reason": "No safe executor is implemented for this action.",
                    })
                    continue
            except (OSError, TypeError, ValueError) as exc:
                failed_actions.append({
                    "action": action,
                    "reason_code": reason_code,
                    "status": "FAILED",
                    "reason": str(exc),
                })
                continue

            executed_actions.append({
                "action": action,
                "reason_code": reason_code,
                "status": "COMPLETED",
                "reference": reference,
                "financial_action_performed": False,
            })

    return executed_actions, blocked_actions, failed_actions
