
def explain_last_reconciliation(context: dict) -> dict:
    """
    Explain the most recent reconciliation using saved local chat context.
    This function does not trigger the reconciliation workflow.
    """

    transaction_id = context.get("last_transaction_id")
    decision = context.get("last_decision") or {}
    comparison = context.get("last_comparison") or {}
    sop = context.get("last_sop_guidance") or {}

    if not transaction_id or not decision:
        return {
            "found": False,
            "message": (
                "I could not find a previous reconciliation result "
                "in this chat. Please reconcile a transaction first."
            ),
        }

    outcome = decision.get("outcome", "UNKNOWN")
    reason_codes = decision.get("reason_codes", [])
    rule_results = decision.get("rule_results", [])

    failed_rules = [
        rule for rule in rule_results
        if rule.get("result") == "FAIL"
    ]

    unknown_rules = [
        rule for rule in rule_results
        if rule.get("result") == "UNKNOWN"
    ]

    explanation_parts = [
        f"The last reconciliation for {transaction_id} "
        f"has outcome: {outcome}."
    ]

    if reason_codes:
        explanation_parts.append(
            "Exception reason(s): " + ", ".join(reason_codes) + "."
        )

    external_count = comparison.get("external_payment_count")
    lms_count = comparison.get("lms_posting_count")

    if external_count is not None and lms_count is not None:
        explanation_parts.append(
            f"The system found {external_count} external payment record(s) "
            f"and {lms_count} LMS posting record(s)."
        )

    for rule in failed_rules:
        explanation_parts.append(
            f"Rule {rule.get('rule_id', 'Unknown')} failed: "
            f"{rule.get('rationale_code', 'No rationale provided')}."
        )

    for rule in unknown_rules:
        explanation_parts.append(
            f"Rule {rule.get('rule_id', 'Unknown')} is UNKNOWN: "
            f"{rule.get('rationale_code', 'Insufficient evidence')}."
        )

    posting_comparisons = comparison.get("posting_comparisons", [])

    if posting_comparisons:
        posting_details = []

        for posting in posting_comparisons:
            posting_details.append(
                f"{posting.get('lms_posting_id', 'Unknown posting ID')}: "
                f"amount {posting.get('posting_amount', 'Unknown')}, "
                f"status {posting.get('posting_status', 'Unknown')}"
            )

        explanation_parts.append(
            "Posting details: " + "; ".join(posting_details) + "."
        )

    sop_procedures = sop.get("procedures", [])
    sop_status = sop.get("sop_status", "UNKNOWN")

    sop_details = []

    for procedure in sop_procedures:
        sop_details.append({
            "reason_code": procedure.get("reason_code"),
            "title": procedure.get("title"),
            "priority": procedure.get("priority"),
            "description": procedure.get("description"),
            "investigation_steps": procedure.get(
                "investigation_steps", []
            ),
            "required_evidence": procedure.get(
                "required_evidence", []
            ),
            "recommended_action": procedure.get(
                "recommended_action"
            ),
            "escalation": procedure.get("escalation"),
        })

    return {
        "found": True,
        "transaction_id": transaction_id,
        "loan_id": context.get("last_loan_id"),
        "customer_id": context.get("last_customer_id"),
        "run_id": context.get("last_run_id"),
        "workflow_status": context.get("last_workflow_status"),
        "outcome": outcome,
        "decision": decision,
        "reason_codes": reason_codes,
        "failed_rules": failed_rules,
        "unknown_rules": unknown_rules,
        "comparison": comparison,
        "sop_guidance": sop,
        "posting_comparisons": posting_comparisons,
        "sop_status": sop_status,
        "sop_procedures": sop_details,
        "explanation": " ".join(explanation_parts),
        "workflow_triggered": False,
        "financial_action_performed": False,
    }


def explain_saved_transaction_result(item: dict) -> dict:
    transaction_id = item.get("transaction_id")
    item_status = str(item.get("status") or "").upper()
    result = item.get("result") or {}

    if item_status == "FAILED" and not result:
        return {
            "found": True,
            "transaction_id": transaction_id,
            "batch_id": item.get("batch_id"),
            "batch_item_status": item_status,
            "technical_error": True,
            "error": item.get("error"),
        }

    context = {
        "last_transaction_id": transaction_id,
        "last_loan_id": item.get("loan_id") or result.get("loan_id"),
        "last_customer_id": (
            item.get("customer_id") or result.get("customer_id")
        ),
        "last_run_id": result.get("run_id") or item.get("batch_id"),
        "last_workflow_status": result.get("status"),
        "last_decision": result.get("decision"),
        "last_comparison": result.get("comparison"),
        "last_sop_guidance": result.get("sop_guidance"),
    }
    explanation = explain_last_reconciliation(context)
    if not explanation.get("found"):
        return explanation

    explanation.update({
        "batch_id": item.get("batch_id"),
        "batch_item_status": item_status,
        "batch_status": item.get("batch_status"),
        "decision": result.get("decision") or {},
        "sop_guidance": result.get("sop_guidance") or {},
        "investigation_result": result.get("investigation_result") or {},
        "human_intervention_required": bool(
            result.get("human_review_required")
        ),
        "financial_action_performed": bool(
            result.get("financial_action_performed")
        ),
        "technical_error": (
            result.get("status") == "TECHNICAL_ERROR"
            or bool(result.get("errors"))
        ),
    })
    return explanation
