
from typing import Any


def route_decision(
    comparison: dict[str, Any],
    rule_results: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Determine the final UC-RECON reconciliation outcome.

    Decision precedence:
    1. Matcher indicates MANUAL_REVIEW.
    2. Any business rule FAIL -> EXCEPTION.
    3. Any business rule UNKNOWN -> MANUAL_REVIEW.
    4. All rules PASS and matcher MATCHED -> MATCHED.
    5. Missing or inconsistent inputs -> MANUAL_REVIEW.

    Technical errors are handled separately by decision_router_agent.
    """

    # --------------------------------------------------
    # STEP 1: Validate input
    # --------------------------------------------------

    if not isinstance(comparison, dict):
        return {
            "outcome": "MANUAL_REVIEW",
            "reason_codes": ["INVALID_MATCHER_RESULT"],
            "next_action": (
                "Review the matcher output because it is missing "
                "or has an invalid structure."
            ),
            "review_queue": "OPERATIONS_REVIEW",
        }

    if not isinstance(rule_results, list) or not rule_results:
        return {
            "outcome": "MANUAL_REVIEW",
            "reason_codes": ["RULE_RESULTS_MISSING"],
            "next_action": (
                "Rule evaluation results are missing. "
                "Re-run or investigate rule evaluation."
            ),
            "review_queue": "OPERATIONS_REVIEW",
        }

    match_status = comparison.get("match_status")
    matcher_reasons = comparison.get("reason_codes", [])

    # --------------------------------------------------
    # STEP 2: Respect matcher manual-review outcome
    # --------------------------------------------------

    if match_status == "MANUAL_REVIEW":
        return {
            "outcome": "MANUAL_REVIEW",
            "reason_codes": matcher_reasons or [
                "MATCHER_REQUIRES_MANUAL_REVIEW"
            ],
            "next_action": (
                "Review missing, duplicate or ambiguous source evidence."
            ),
            "review_queue": "OPERATIONS_REVIEW",
        }

    # --------------------------------------------------
    # STEP 3: Validate rule result structures
    # --------------------------------------------------

    valid_results = {"PASS", "FAIL", "UNKNOWN"}

    for rule in rule_results:
        if not isinstance(rule, dict):
            return {
                "outcome": "MANUAL_REVIEW",
                "reason_codes": ["INVALID_RULE_RESULT"],
                "next_action": (
                    "Review the rule evaluation output."
                ),
                "review_queue": "OPERATIONS_REVIEW",
            }

        if rule.get("result") not in valid_results:
            return {
                "outcome": "MANUAL_REVIEW",
                "reason_codes": ["INVALID_RULE_STATUS"],
                "next_action": (
                    "A rule returned an unsupported result. "
                    "Review the rule engine output."
                ),
                "review_queue": "OPERATIONS_REVIEW",
            }

    # --------------------------------------------------
    # STEP 4: Identify failed business rules
    # --------------------------------------------------

    failed_rules = [
        rule
        for rule in rule_results
        if rule["result"] == "FAIL"
    ]

    if failed_rules:
        reason_codes = [
            rule.get("rationale_code", "BUSINESS_RULE_FAILED")
            for rule in failed_rules
        ]

        return {
            "outcome": "EXCEPTION",
            "reason_codes": reason_codes,
            "next_action": (
                "Investigate the failed business rules and "
                "follow the applicable SOP."
            ),
            "review_queue": None,
        }

    # --------------------------------------------------
    # STEP 5: Identify unknown business rules
    # --------------------------------------------------

    unknown_rules = [
        rule
        for rule in rule_results
        if rule["result"] == "UNKNOWN"
    ]

    if unknown_rules:
        reason_codes = [
            rule.get("rationale_code", "RULE_RESULT_UNKNOWN")
            for rule in unknown_rules
        ]

        return {
            "outcome": "MANUAL_REVIEW",
            "reason_codes": reason_codes,
            "next_action": (
                "Obtain or verify the missing evidence before "
                "making a reconciliation decision."
            ),
            "review_queue": "OPERATIONS_REVIEW",
        }

    # --------------------------------------------------
    # STEP 6: Confirm all rules passed
    # --------------------------------------------------

    all_rules_passed = all(
        rule["result"] == "PASS"
        for rule in rule_results
    )

    if (
        match_status == "MATCHED"
        and all_rules_passed
    ):
        return {
            "outcome": "MATCHED",
            "reason_codes": [],
            "next_action": (
                "Reconciliation completed successfully."
            ),
            "review_queue": None,
        }

    # --------------------------------------------------
    # STEP 7: Fail safely for inconsistent results
    # --------------------------------------------------

    return {
        "outcome": "MANUAL_REVIEW",
        "reason_codes": [
            "INSUFFICIENT_DECISION_EVIDENCE"
        ],
        "next_action": (
            "Review the matcher output and rule evaluations "
            "because they do not support a final decision."
        ),
        "review_queue": "OPERATIONS_REVIEW",
    }
