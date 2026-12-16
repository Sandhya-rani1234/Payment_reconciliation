from app.schemas.case import CaseStatus


ACTIVE_CASE_STATUSES = {
    CaseStatus.OPEN.value,
    CaseStatus.UNDER_REVIEW.value,
    CaseStatus.WAITING_FOR_INFORMATION.value,
    CaseStatus.PENDING_FINANCE_APPROVAL.value,
    CaseStatus.CORRECTION_IN_PROGRESS.value,
    CaseStatus.PENDING_VERIFICATION.value,
    CaseStatus.ESCALATED.value,
}

REASON_DESCRIPTIONS = {
    "AMOUNT_MISMATCH": (
        "the payment amount does not match the amount posted in the loan system"
    ),
    "CURRENCY_MISMATCH": (
        "the payment and loan-system records use different currencies"
    ),
    "CUSTOMER_ID_MISMATCH": "the customer IDs do not match across records",
    "DUPLICATE_EXTERNAL_PAYMENT": "more than one external payment record was found",
    "DUPLICATE_LMS_POSTING": "more than one loan-system posting was found",
    "DUPLICATE_LMS_POSTINGS_FOUND": "more than one loan-system posting was found",
    "FAILED_PAYMENT_WITH_LMS_POSTING": (
        "a failed payment has a corresponding loan-system posting"
    ),
    "IDENTIFIER_MISMATCH": "one or more identifiers do not match across records",
    "LMS_NOT_POSTED": "the loan-system posting is not marked as posted",
    "LOAN_ID_MISMATCH": "the loan IDs do not match across records",
    "LOAN_NOT_FOUND": "the loan record could not be found",
    "LMS_POSTING_NOT_FOUND": "no matching loan-system posting was found",
    "LMS_POSTING_STATUS_UNAVAILABLE": (
        "the loan-system posting status could not be checked"
    ),
    "MISSING_EXTERNAL_PAYMENT": "no external payment record was found",
    "MISSING_LMS_POSTING": "no matching loan-system posting was found",
    "MISSING_LOAN_DETAILS": "the loan details needed for verification are missing",
    "PARTIAL_PAYMENT_MISMATCH": (
        "the payment does not match the expected installment"
    ),
    "PAYMENT_AFTER_LOAN_CLOSURE": (
        "the payment was made after the loan was closed"
    ),
    "PAYMENT_NOT_SUCCESSFUL": "the external payment is not marked as successful",
    "PENDING_PAYMENT_STATUS": "the external payment is still pending",
    "TRANSACTION_ID_MISMATCH": "the transaction IDs do not match across records",
}

OUTCOME_DESCRIPTIONS = {
    "EXCEPTION": "I found an issue that needs investigation",
    "MANUAL_REVIEW": (
        "I couldn't verify this automatically, so it needs a person to review it"
    ),
    "MATCHED": "The payment and loan-system records match",
}


def describe_reason(reason: str) -> str:
    return REASON_DESCRIPTIONS.get(
        reason,
        reason.replace("_", " ").lower(),
    )


def _status_label(status: str | None) -> str:
    if not status:
        return "status not recorded"
    return status.replace("_", " ").lower()


def format_reconciliation_result(
    transaction_id: str | None,
    result: dict,
) -> str:
    decision = result.get("decision") or {}
    outcome = decision.get("outcome")
    identifier = transaction_id or result.get("transaction_id")
    subject = f" for transaction {identifier}" if identifier else ""

    if result.get("status") == "TECHNICAL_ERROR" or result.get("errors"):
        return (
            f"I couldn't complete the reconciliation{subject} because "
            "a technical problem occurred. Please try again later or "
            "contact support if it continues."
        )

    if outcome == "MATCHED":
        return (
            f"Good news{subject}: the payment and loan-system records match. "
            "No exception or manual review is needed."
        )

    outcome_text = OUTCOME_DESCRIPTIONS.get(
        outcome,
        f"The reconciliation finished with status "
        f"{_status_label(outcome or result.get('status'))}",
    )
    message = f"{outcome_text}{subject}."

    reason_codes = decision.get("reason_codes") or []
    if reason_codes:
        reasons = "; ".join(describe_reason(code) for code in reason_codes)
        message += f" The reason: {reasons}."

    next_action = decision.get("next_action")
    if next_action:
        message += f" Next step: {next_action}"

    if decision.get("review_queue") or result.get("human_review_required"):
        message += " A team member will need to review the case."

    return message


def format_exception_explanation(explanation: dict) -> str:
    if not explanation.get("found"):
        return explanation.get(
            "message",
            "I couldn't find a previous reconciliation in this chat.",
        )

    transaction_id = explanation.get("transaction_id")
    if explanation.get("technical_error"):
        subject = f"transaction {transaction_id}" if transaction_id else "the transaction"
        return (
            f"I couldn't reconcile {subject} because the "
            "batch recorded a technical processing failure. Check the "
            "batch failure details before retrying."
        )

    outcome = explanation.get("outcome")
    subject = (
        f" for transaction {transaction_id}"
        if transaction_id
        else ""
    )
    if (
        explanation.get("batch_item_status") == "COMPLETED"
        and outcome == "EXCEPTION"
    ):
        message = (
            f"Transaction {transaction_id} was processed, but "
            "reconciliation flagged an exception (not a technical "
            "processing failure)."
        )
    else:
        outcome_text = OUTCOME_DESCRIPTIONS.get(
            outcome,
            f"The recorded result is {_status_label(outcome)}",
        )
        message = f"{outcome_text}{subject}."

    reasons = explanation.get("reason_codes") or []
    failed_rules = explanation.get("failed_rules") or []
    failed_rules_by_code = {}
    for rule in failed_rules:
        rationale = rule.get("rationale_code")
        if rationale:
            failed_rules_by_code.setdefault(rationale, []).append(
                rule.get("rule_id") or "unknown rule"
            )

    if reasons:
        reason_text = []
        for code in reasons:
            description = describe_reason(code)
            rule_ids = failed_rules_by_code.get(code) or []
            if rule_ids:
                description += (
                    " (rule " + ", ".join(rule_ids) + " failed)"
                )
            reason_text.append(description)
        message += " The reason: " + "; ".join(reason_text) + "."

    comparison = explanation.get("comparison") or {}
    external_count = comparison.get("external_payment_count")
    posting_count = comparison.get("lms_posting_count")
    if external_count is not None and posting_count is not None:
        message += (
            f" The system found {external_count} external payment "
            f"record(s) and {posting_count} loan-system posting record(s)."
        )

    investigation = explanation.get("investigation_result") or {}
    findings = investigation.get("findings") or []
    payment_statuses = list(dict.fromkeys(
        str(status).strip().upper()
        for finding in findings
        for status in finding.get("payment_statuses") or []
        if str(status).strip()
    ))
    if payment_statuses:
        status_text = ", ".join(status.lower() for status in payment_statuses)
        message += f" The payment record shows status {status_text}."
        if "PENDING" in payment_statuses:
            message += (
                " It was not confirmed as successful, so the payment "
                "check could not pass."
            )

    inconclusive = any(
        str(finding.get("finding_status") or "").upper() == "INCONCLUSIVE"
        for finding in findings
    )
    if posting_count == 0:
        message += (
            " No matching loan-system posting was found, so posting "
            "status and amount comparison could not be confirmed."
        )

    if explanation.get("human_intervention_required") or inconclusive:
        message += " The investigation is inconclusive and requires human review."
        if explanation.get("financial_action_performed") is False:
            message += " No financial action was performed."

    for posting in explanation.get("posting_comparisons") or []:
        payment_amount = posting.get("payment_amount")
        posting_amount = posting.get("posting_amount")
        if payment_amount is not None and posting_amount is not None:
            message += (
                f" The external payment was {payment_amount}, while the "
                f"loan-system posting was {posting_amount}."
            )

    if "PENDING" in payment_statuses:
        message += (
            " Next step: Have an operations reviewer verify the final "
            "payment status before deciding whether to close the case."
        )
    elif outcome == "MANUAL_REVIEW":
        message += " Please have an operations reviewer check the records."
    else:
        procedures = explanation.get("sop_procedures") or []
        recommendations = list(dict.fromkeys(
            procedure["recommended_action"].strip()
            for procedure in procedures
            if procedure.get("recommended_action")
        ))
        if recommendations:
            message += " Recommended next step: " + " ".join(recommendations)

    return message


def case_status_filter(message: str) -> tuple[set[str] | None, str]:
    text = " ".join(message.casefold().replace("_", " ").split())

    requested_statuses = (
        (
            "pending finance approval",
            {CaseStatus.PENDING_FINANCE_APPROVAL.value},
            "awaiting finance approval",
        ),
        (
            "waiting for information",
            {CaseStatus.WAITING_FOR_INFORMATION.value},
            "waiting for information",
        ),
        (
            "under review",
            {CaseStatus.UNDER_REVIEW.value},
            "under review",
        ),
        ("escalated", {CaseStatus.ESCALATED.value}, "escalated"),
        ("resolved", {CaseStatus.RESOLVED.value}, "resolved"),
        ("rejected", {CaseStatus.REJECTED.value}, "rejected"),
        ("open", ACTIVE_CASE_STATUSES, "active"),
    )

    for phrase, statuses, label in requested_statuses:
        if phrase in text:
            return statuses, label

    if "all cases" in text or "including closed" in text:
        return None, "all"

    return ACTIVE_CASE_STATUSES, "active"


def format_case_list(cases: list[dict], status_label: str) -> str:
    if not cases:
        if status_label == "all":
            return "There are no exception cases recorded right now."
        return f"There are no {status_label} exception cases right now."

    heading = (
        "exception"
        if status_label == "all"
        else f"{status_label} exception"
    )
    count_label = "case" if len(cases) == 1 else "cases"
    lines = [f"I found {len(cases)} {heading} {count_label}:"]

    for case in cases[:10]:
        identifier = case.get("transaction_id") or case.get("case_id")
        issue = (
            case.get("description")
            or describe_reason(case.get("exception_type", "exception"))
        ).rstrip(". ")
        status = _status_label(case.get("case_status"))
        priority = (case.get("priority") or "normal").lower()
        case_id = case.get("case_id")
        lines.append(
            f"- {identifier}: {issue}. Status: {status}; "
            f"{priority} priority. Case ID: {case_id}."
        )

    remaining = len(cases) - len(lines) + 1
    if remaining > 0:
        lines.append(f"There are {remaining} more cases not shown here.")

    return "\n".join(lines)


def find_cases(
    cases: list[dict],
    identifiers: dict[str, str | None],
) -> list[dict]:
    normalized_identifiers = {
        key: value.strip().casefold()
        for key, value in identifiers.items()
        if value and value.strip()
    }

    return [
        case
        for case in cases
        if all(
            str(case.get(key) or "").strip().casefold() == value
            for key, value in normalized_identifiers.items()
        )
    ]


def format_case_status(cases: list[dict]) -> str:
    if not cases:
        return "I couldn't find a matching case in the case register."

    lines = []
    for case in cases:
        identifier = case.get("transaction_id") or case.get("case_id")
        status = _status_label(case.get("case_status"))
        issue = (
            case.get("description")
            or describe_reason(case.get("exception_type", "exception"))
        )
        lines.append(
            f"Case {case.get('case_id')} for {identifier} is currently "
            f"{status}. {issue.rstrip('. ')}."
        )

    return "\n".join(lines)
