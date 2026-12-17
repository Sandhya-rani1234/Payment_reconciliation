
from datetime import datetime, timezone, date
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from typing import AsyncGenerator

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions


SUPPORTED_REASON_CODES = {
    "DUPLICATE_LMS_POSTINGS_FOUND",
    "AMOUNT_MISMATCH",
    "MISSING_LMS_POSTING",
    "PENDING_PAYMENT_STATUS",
    "FAILED_PAYMENT_WITH_LMS_POSTING",
    "LMS_POSTING_NOT_POSTED",
    "CURRENCY_MISMATCH",
    "MISSING_LOAN_DETAILS",
    "IDENTIFIER_MISMATCH",
    "PAYMENT_AFTER_LOAN_CLOSURE",
    "PARTIAL_PAYMENT_MISMATCH",
    "DUPLICATE_EXTERNAL_PAYMENT",
}


def normalize_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip().upper()


def parse_decimal(value):
    if value is None or str(value).strip() == "":
        return None

    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def parse_datetime(value):
    if value is None or str(value).strip() == "":
        return None

    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    else:
        try:
            result = datetime.fromisoformat(
                str(value).strip().replace("Z", "+00:00")
            )
        except (ValueError, TypeError):
            return None

    # Compare dates consistently, even if one value is timezone-aware.
    if result.tzinfo is not None:
        return result.astimezone(timezone.utc).replace(tzinfo=None)

    return result


def get_identifier(record):
    return (
        normalize_text(record.get("transaction_id")),
        normalize_text(record.get("loan_id")),
        normalize_text(record.get("customer_id")),
    )


def identifiers_complete(record):
    return all(get_identifier(record))


def same_identifiers(payment, posting):
    payment_key = get_identifier(payment)
    posting_key = get_identifier(posting)

    return (
        all(payment_key)
        and all(posting_key)
        and payment_key == posting_key
    )


def get_matching_pairs(payments, postings):
    """Return records matched by all three business identifiers."""
    pairs = []

    for payment in payments:
        for posting in postings:
            if same_identifiers(payment, posting):
                pairs.append((payment, posting))

    return pairs


def make_finding(reason_code, status, conclusion, **details):
    return {
        "reason_code": reason_code,
        "finding_status": status,
        "issue_detected": status == "CONFIRMED",
        "conclusion": conclusion,
        **details,
    }


def investigate_duplicate_lms(postings):
    groups = defaultdict(list)

    for posting in postings:
        key = get_identifier(posting)

        if all(key):
            groups[key].append(posting)

    duplicate_groups = []

    for key, records in groups.items():
        if len(records) < 2:
            continue

        signatures = [
            (
                parse_decimal(record.get("amount")),
                normalize_text(record.get("currency")),
                normalize_text(record.get("posting_status")),
            )
            for record in records
        ]

        # Identical business details are a duplicate candidate.
        # Different amounts/currencies need separate investigation.
        identical_business_details = (
            len(set(signatures)) == 1
            and signatures[0][0] is not None
            and bool(signatures[0][1])
        )

        duplicate_groups.append({
            "transaction_id": key[0],
            "loan_id": key[1],
            "customer_id": key[2],
            "posting_count": len(records),
            "posting_ids": [
                normalize_text(r.get("lms_posting_id"))
                for r in records
            ],
            "amounts": [r.get("amount") for r in records],
            "currencies": [
                normalize_text(r.get("currency"))
                for r in records
            ],
            "identical_business_details": identical_business_details,
            "records": records,
        })

    confirmed = any(
        group["identical_business_details"]
        for group in duplicate_groups
    )

    inconclusive = any(
        not group["identical_business_details"]
        for group in duplicate_groups
    )

    if confirmed:
        status = "CONFIRMED"
        conclusion = (
            "Multiple LMS postings have identical business identifiers, "
            "amount and currency. They are duplicate candidates requiring "
            "posting-level verification and approval before correction."
        )
    elif inconclusive:
        status = "INCONCLUSIVE"
        conclusion = (
            "Multiple LMS postings exist, but their business details "
            "differ. They cannot safely be classified as duplicates."
        )
    else:
        status = "NOT_FOUND"
        conclusion = "No duplicate LMS posting group was identified."

    return make_finding(
        "DUPLICATE_LMS_POSTINGS_FOUND",
        status,
        conclusion,
        duplicate_groups=duplicate_groups,
    )


def investigate_duplicate_external(payments):
    groups = defaultdict(list)

    for payment in payments:
        key = get_identifier(payment)

        if all(key):
            groups[key].append(payment)

    duplicate_groups = []

    for key, records in groups.items():
        if len(records) < 2:
            continue

        signatures = [
            (
                parse_decimal(record.get("amount")),
                normalize_text(record.get("currency")),
                normalize_text(record.get("payment_status")),
                normalize_text(record.get("payment_date")),
            )
            for record in records
        ]

        duplicate_groups.append({
            "transaction_id": key[0],
            "loan_id": key[1],
            "customer_id": key[2],
            "record_count": len(records),
            "identical_payment_details": (
                len(set(signatures)) == 1
                and signatures[0][0] is not None
                and bool(signatures[0][1])
            ),
            "records": records,
        })

    confirmed = any(
        group["identical_payment_details"]
        for group in duplicate_groups
    )

    inconclusive = bool(duplicate_groups) and not confirmed

    if confirmed:
        status = "CONFIRMED"
        conclusion = (
            "Repeated external payment records with identical details "
            "were identified. Verify payment references before correction."
        )
    elif inconclusive:
        status = "INCONCLUSIVE"
        conclusion = (
            "Repeated identifiers were found, but payment details differ. "
            "Further investigation is required."
        )
    else:
        status = "NOT_FOUND"
        conclusion = "No duplicate external payment group was identified."

    return make_finding(
        "DUPLICATE_EXTERNAL_PAYMENT",
        status,
        conclusion,
        duplicate_groups=duplicate_groups,
    )


class InvestigationAgent(BaseAgent):
    """Performs read-only investigation for all supported SOP scenarios."""

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state
        sop_decision = state.get("sop_decision") or {}
        sop_guidance = state.get("sop_guidance") or {}
        canonical = state.get("canonical") or {}
        decision = state.get("decision") or {}

        proposed_action = normalize_text(
            sop_decision.get("proposed_action")
        )

        execution_allowed = sop_decision.get(
            "execution_allowed", False
        )

        if (
            proposed_action != "AUTO_INVESTIGATE"
            or not execution_allowed
        ):
            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "investigation_status": "SKIPPED",
                        "investigation_result": None,
                        "current_stage": "INVESTIGATION_SKIPPED",
                    }
                ),
            )
            return

        try:
            payments = canonical.get("external_payments") or []
            postings = canonical.get("lms_postings") or []
            loan = canonical.get("loan") or {}

            reason_codes = (
                decision.get("reason_codes")
                or [sop_decision.get("exception_type")]
            )

            investigation_codes = {
                normalize_text(procedure.get("reason_code")):
                    normalize_text(
                        procedure.get("investigation_reason_code")
                        or procedure.get("reason_code")
                    )
                for procedure in sop_guidance.get("procedures") or []
                if isinstance(procedure, dict)
            }
            reason_codes = {
                investigation_codes.get(
                    normalize_text(code),
                    normalize_text(code),
                )
                for code in reason_codes
                if code
            }

            findings = []
            checks = {}
            evidence_assessments = {}

            matching_pairs = get_matching_pairs(
                payments, postings
            )

            checks["external_payment_available"] = bool(payments)
            checks["lms_posting_available"] = bool(postings)
            checks["loan_evidence_available"] = bool(loan)
            checks["matching_payment_posting_pairs"] = len(
                matching_pairs
            )

            def add_finding(finding, evidence_sufficient):
                findings.append(finding)
                evidence_assessments[
                    finding["reason_code"]
                ] = evidence_sufficient

            # --------------------------------------------------
            # 1. DUPLICATE LMS POSTINGS
            # --------------------------------------------------

            if "DUPLICATE_LMS_POSTINGS_FOUND" in reason_codes:
                finding = investigate_duplicate_lms(postings)

                sufficient = (
                    finding["finding_status"] != "INCONCLUSIVE"
                    and all(
                        identifiers_complete(record)
                        for record in postings
                    )
                )

                if not postings:
                    sufficient = False

                add_finding(finding, sufficient)

            # --------------------------------------------------
            # 2. MISSING LMS POSTING
            # --------------------------------------------------

            if "MISSING_LMS_POSTING" in reason_codes:
                if not payments:
                    status = "INSUFFICIENT_EVIDENCE"
                    conclusion = (
                        "No external payment evidence is available "
                        "to determine whether an LMS posting is missing."
                    )
                    sufficient = False

                elif not postings:
                    payment_statuses = [
                        normalize_text(payment.get("payment_status"))
                        for payment in payments
                    ]
                    identifiers_verified = all(
                        identifiers_complete(payment)
                        for payment in payments
                    )
                    if payment_statuses and all(
                        status == "FAILED"
                        for status in payment_statuses
                    ):
                        status = "NOT_FOUND"
                        conclusion = (
                            "All external payments failed and no LMS posting "
                            "exists, so no posting correction is required."
                        )
                        sufficient = identifiers_verified
                    elif any(
                        status == "PENDING"
                        for status in payment_statuses
                    ):
                        status = "INCONCLUSIVE"
                        conclusion = (
                            "An external payment is still pending; the "
                            "absence of an LMS posting is not conclusive."
                        )
                        sufficient = False
                    elif any(not status for status in payment_statuses):
                        status = "INSUFFICIENT_EVIDENCE"
                        conclusion = (
                            "Payment status is unavailable, so the missing "
                            "posting cannot be safely assessed."
                        )
                        sufficient = False
                    else:
                        status = "CONFIRMED"
                        conclusion = (
                            "A non-failed external payment has no LMS "
                            "posting."
                        )
                        sufficient = identifiers_verified

                else:
                    unmatched = [
                        p for p in payments
                        if not any(
                            same_identifiers(p, posting)
                            for posting in postings
                        )
                    ]

                    status = (
                        "CONFIRMED" if unmatched else "NOT_FOUND"
                    )
                    conclusion = (
                        "One or more external payments have no matching "
                        "LMS posting."
                        if unmatched
                        else "Matching LMS postings were found."
                    )
                    sufficient = all(
                        identifiers_complete(p) for p in payments
                    )

                add_finding(
                    make_finding(
                        "MISSING_LMS_POSTING",
                        status,
                        conclusion,
                        unmatched_payments=(
                            unmatched if payments and postings else []
                        ),
                    ),
                    sufficient,
                )

            # --------------------------------------------------
            # 3. AMOUNT MISMATCH
            # --------------------------------------------------

            if "AMOUNT_MISMATCH" in reason_codes:
                comparisons = []

                for payment, posting in matching_pairs:
                    payment_amount = parse_decimal(
                        payment.get("amount")
                    )
                    posting_amount = parse_decimal(
                        posting.get("amount")
                    )

                    comparisons.append({
                        "transaction_id": normalize_text(
                            payment.get("transaction_id")
                        ),
                        "payment_amount": payment.get("amount"),
                        "posting_amount": posting.get("amount"),
                        "difference": (
                            str(payment_amount - posting_amount)
                            if payment_amount is not None
                            and posting_amount is not None
                            else None
                        ),
                        "amount_match": (
                            payment_amount == posting_amount
                            if payment_amount is not None
                            and posting_amount is not None
                            else None
                        ),
                    })

                mismatches = [
                    item for item in comparisons
                    if item["amount_match"] is False
                ]

                unknown = [
                    item for item in comparisons
                    if item["amount_match"] is None
                ]

                if mismatches:
                    status = "CONFIRMED"
                elif unknown or not comparisons:
                    status = "INSUFFICIENT_EVIDENCE"
                else:
                    status = "NOT_FOUND"

                add_finding(
                    make_finding(
                        "AMOUNT_MISMATCH",
                        status,
                        "Amount comparison completed for matching "
                        "payment and posting records.",
                        comparisons=comparisons,
                    ),
                    bool(comparisons) and not unknown,
                )

            # --------------------------------------------------
            # 4. CURRENCY MISMATCH
            # --------------------------------------------------

            if "CURRENCY_MISMATCH" in reason_codes:
                comparisons = []

                for payment, posting in matching_pairs:
                    payment_currency = normalize_text(
                        payment.get("currency")
                    )
                    posting_currency = normalize_text(
                        posting.get("currency")
                    )

                    comparisons.append({
                        "payment_currency": payment_currency,
                        "posting_currency": posting_currency,
                        "currency_match": (
                            payment_currency == posting_currency
                            if payment_currency and posting_currency
                            else None
                        ),
                    })

                mismatches = [
                    item for item in comparisons
                    if item["currency_match"] is False
                ]

                unknown = [
                    item for item in comparisons
                    if item["currency_match"] is None
                ]

                status = (
                    "CONFIRMED" if mismatches
                    else "INSUFFICIENT_EVIDENCE"
                    if unknown or not comparisons
                    else "NOT_FOUND"
                )

                add_finding(
                    make_finding(
                        "CURRENCY_MISMATCH",
                        status,
                        "Currency comparison completed for matching records.",
                        comparisons=comparisons,
                    ),
                    bool(comparisons) and not unknown,
                )

            # --------------------------------------------------
            # 5. PENDING PAYMENT
            # --------------------------------------------------

            if "PENDING_PAYMENT_STATUS" in reason_codes:
                statuses = [
                    normalize_text(p.get("payment_status"))
                    for p in payments
                ]

                pending = any(
                    status == "PENDING" for status in statuses
                )

                unknown = (
                    not payments
                    or any(not status for status in statuses)
                )

                status = (
                    "CONFIRMED" if pending
                    else "INSUFFICIENT_EVIDENCE"
                    if unknown
                    else "NOT_FOUND"
                )

                add_finding(
                    make_finding(
                        "PENDING_PAYMENT_STATUS",
                        status,
                        "External payment statuses were inspected.",
                        payment_statuses=statuses,
                    ),
                    not unknown,
                )

            # --------------------------------------------------
            # 6. FAILED PAYMENT WITH LMS POSTING
            # --------------------------------------------------

            if "FAILED_PAYMENT_WITH_LMS_POSTING" in reason_codes:
                failed = [
                    p for p in payments
                    if normalize_text(p.get("payment_status")) == "FAILED"
                ]
                payment_statuses = [
                    normalize_text(p.get("payment_status"))
                    for p in payments
                ]

                inconsistent_pairs = [
                    (p, l)
                    for p in failed
                    for l in postings
                    if same_identifiers(p, l)
                ]

                unknown = (
                    not payments
                    or any(not status for status in payment_statuses)
                )
                pending = any(
                    status == "PENDING"
                    for status in payment_statuses
                )

                status = (
                    "CONFIRMED" if inconsistent_pairs
                    else "INSUFFICIENT_EVIDENCE"
                    if unknown
                    else "INCONCLUSIVE"
                    if pending
                    else "NOT_FOUND"
                )

                add_finding(
                    make_finding(
                        "FAILED_PAYMENT_WITH_LMS_POSTING",
                        status,
                        "Checked whether failed external payments "
                        "have corresponding LMS postings.",
                        failed_payment_count=len(failed),
                        payment_statuses=payment_statuses,
                        inconsistent_pair_count=len(
                            inconsistent_pairs
                        ),
                    ),
                    not unknown and not pending,
                )

            # --------------------------------------------------
            # 6a. LMS POSTING STATUS
            # --------------------------------------------------

            if "LMS_POSTING_NOT_POSTED" in reason_codes:
                posting_statuses = [
                    normalize_text(posting.get("posting_status"))
                    for posting in postings
                ]
                unknown = (
                    not postings
                    or any(not status for status in posting_statuses)
                )
                unposted = any(
                    status != "POSTED"
                    for status in posting_statuses
                    if status
                )
                status = (
                    "INSUFFICIENT_EVIDENCE"
                    if unknown
                    else "CONFIRMED"
                    if unposted
                    else "NOT_FOUND"
                )
                add_finding(
                    make_finding(
                        "LMS_POSTING_NOT_POSTED",
                        status,
                        "Inspected the status of the available LMS postings.",
                        posting_statuses=posting_statuses,
                    ),
                    not unknown,
                )

            # --------------------------------------------------
            # 7. MISSING LOAN DETAILS
            # --------------------------------------------------

            if "MISSING_LOAN_DETAILS" in reason_codes:
                missing = not bool(loan)

                add_finding(
                    make_finding(
                        "MISSING_LOAN_DETAILS",
                        "CONFIRMED" if missing else "NOT_FOUND",
                        (
                            "Loan details were not retrieved."
                            if missing
                            else "Loan details are available."
                        ),
                    ),
                    True,
                )

            # --------------------------------------------------
            # 8. IDENTIFIER MISMATCH
            # --------------------------------------------------

            if "IDENTIFIER_MISMATCH" in reason_codes:
                comparisons = []

                for payment in payments:
                    for posting in postings:
                        payment_key = get_identifier(payment)
                        posting_key = get_identifier(posting)

                        comparisons.append({
                            "payment_identifiers": payment_key,
                            "posting_identifiers": posting_key,
                            "transaction_match": (
                                payment_key[0] == posting_key[0]
                                if payment_key[0] and posting_key[0]
                                else None
                            ),
                            "loan_match": (
                                payment_key[1] == posting_key[1]
                                if payment_key[1] and posting_key[1]
                                else None
                            ),
                            "customer_match": (
                                payment_key[2] == posting_key[2]
                                if payment_key[2] and posting_key[2]
                                else None
                            ),
                        })

                mismatches = [
                    item for item in comparisons
                    if any(
                        item[field] is False
                        for field in (
                            "transaction_match",
                            "loan_match",
                            "customer_match",
                        )
                    )
                ]

                unknown = [
                    item for item in comparisons
                    if any(
                        item[field] is None
                        for field in (
                            "transaction_match",
                            "loan_match",
                            "customer_match",
                        )
                    )
                ]

                status = (
                    "CONFIRMED" if mismatches
                    else "INSUFFICIENT_EVIDENCE"
                    if unknown or not comparisons
                    else "NOT_FOUND"
                )

                add_finding(
                    make_finding(
                        "IDENTIFIER_MISMATCH",
                        status,
                        "Compared transaction, loan and customer identifiers.",
                        comparisons=comparisons,
                    ),
                    bool(comparisons) and not unknown,
                )

            # --------------------------------------------------
            # 9. PAYMENT AFTER LOAN CLOSURE
            # --------------------------------------------------

            if "PAYMENT_AFTER_LOAN_CLOSURE" in reason_codes:
                closing_date = parse_datetime(
                    loan.get("loan_closing_date")
                )

                comparisons = []

                for payment in payments:
                    payment_date = parse_datetime(
                        payment.get("payment_date")
                    )

                    comparisons.append({
                        "payment_date": (
                            payment_date.isoformat()
                            if payment_date else None
                        ),
                        "loan_closing_date": (
                            closing_date.isoformat()
                            if closing_date else None
                        ),
                        "payment_after_closure": (
                            payment_date > closing_date
                            if payment_date and closing_date
                            else None
                        ),
                    })

                detected = any(
                    item["payment_after_closure"] is True
                    for item in comparisons
                )

                unknown = (
                    not comparisons
                    or any(
                        item["payment_after_closure"] is None
                        for item in comparisons
                    )
                )

                status = (
                    "CONFIRMED" if detected
                    else "INSUFFICIENT_EVIDENCE"
                    if unknown
                    else "NOT_FOUND"
                )

                add_finding(
                    make_finding(
                        "PAYMENT_AFTER_LOAN_CLOSURE",
                        status,
                        "Compared external payment dates with the loan "
                        "closure date.",
                        comparisons=comparisons,
                    ),
                    not unknown,
                )

            # --------------------------------------------------
            # 10. PARTIAL PAYMENT MISMATCH
            # --------------------------------------------------

            if "PARTIAL_PAYMENT_MISMATCH" in reason_codes:
                emi_amount = parse_decimal(
                    loan.get("emi_amount")
                )

                comparisons = []

                for payment in payments:
                    payment_amount = parse_decimal(
                        payment.get("amount")
                    )

                    comparisons.append({
                        "payment_amount": payment.get("amount"),
                        "emi_amount": loan.get("emi_amount"),
                        "partial_payment_candidate": (
                            payment_amount < emi_amount
                            if payment_amount is not None
                            and emi_amount is not None
                            else None
                        ),
                    })

                candidates = [
                    item for item in comparisons
                    if item["partial_payment_candidate"] is True
                ]

                unknown = (
                    emi_amount is None
                    or not comparisons
                    or any(
                        item["partial_payment_candidate"] is None
                        for item in comparisons
                    )
                )

                # A payment below EMI is a candidate, not proof
                # of an invalid payment. SOP/business rules must
                # determine whether partial payment is permitted.
                status = (
                    "INCONCLUSIVE" if candidates
                    else "INSUFFICIENT_EVIDENCE"
                    if unknown
                    else "NOT_FOUND"
                )

                add_finding(
                    make_finding(
                        "PARTIAL_PAYMENT_MISMATCH",
                        status,
                        "Compared payment amounts with the EMI amount. "
                        "A lower amount requires business-rule verification.",
                        comparisons=comparisons,
                    ),
                    not unknown,
                )

            # --------------------------------------------------
            # 11. UNSUPPORTED REASON CODES
            # --------------------------------------------------

            unsupported = (
                reason_codes - SUPPORTED_REASON_CODES
            )

            for code in sorted(unsupported):
                findings.append(
                    make_finding(
                        code,
                        "INSUFFICIENT_EVIDENCE",
                        "No investigation handler is implemented "
                        "for this reason code.",
                    )
                )

                evidence_assessments[code] = False

            # --------------------------------------------------
            # 12. OVERALL INVESTIGATION RESULT
            # --------------------------------------------------

            investigated_codes = {
                item["reason_code"] for item in findings
            }

            missing_handlers = reason_codes - investigated_codes

            investigation_complete = (
                not missing_handlers
                and bool(reason_codes)
                and all(
                    code in evidence_assessments
                    for code in reason_codes
                )
            )

            evidence_sufficient = (
                investigation_complete
                and all(
                    evidence_assessments.get(code, False)
                    for code in reason_codes
                )
            )
            unresolved_findings = any(
                finding.get("finding_status")
                != "NOT_FOUND"
                for finding in findings
            )
            human_intervention_required = (
                not investigation_complete
                or not evidence_sufficient
                or unresolved_findings
                or any(
                    bool(procedure.get("human_approval_required"))
                    for procedure in sop_guidance.get("procedures") or []
                )
            )

            result = {
                "investigation_status": (
                    "COMPLETED"
                    if investigation_complete
                    else "INCOMPLETE"
                ),
                "exception_type": sop_decision.get(
                    "exception_type"
                ),
                "reason_codes": sorted(reason_codes),
                "transaction_id": state.get("transaction_id"),
                "loan_id": state.get("loan_id"),
                "customer_id": state.get("customer_id"),
                "external_payment_count": len(payments),
                "lms_posting_count": len(postings),
                "loan_evidence_available": bool(loan),
                "checks": checks,
                "findings": findings,
                "evidence_assessments": evidence_assessments,
                "unsupported_reason_codes": sorted(
                    unsupported | missing_handlers
                ),
                "investigation_complete": investigation_complete,
                "evidence_sufficient": evidence_sufficient,
                "human_intervention_required": (
                    human_intervention_required
                ),
                "financial_action_performed": False,
                "investigated_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "investigation_result": result,
                        "investigation_status": result[
                            "investigation_status"
                        ],
                        "human_review_required": (
                            human_intervention_required
                        ),
                        "current_stage": "INVESTIGATION_COMPLETED",
                        "checkpoint": "INVESTIGATION_COMPLETED",
                    }
                ),
            )

            print(
                f"[{self.name}] Investigation completed. "
                f"Findings: {len(findings)}. "
                f"Complete: {investigation_complete}. "
                f"Evidence sufficient: {evidence_sufficient}. "
                f"Human review required: "
                f"{human_intervention_required}."
            )

        except Exception as exc:
            error = {
                "code": "INVESTIGATION_FAILED",
                "category": "TECHNICAL",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            }

            existing_errors = state.get("errors") or []

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "investigation_status": "TECHNICAL_ERROR",
                        "investigation_result": None,
                        "human_review_required": True,
                        "errors": existing_errors + [error],
                        "current_stage": "INVESTIGATION_FAILED",
                        "checkpoint": "INVESTIGATION_FAILED",
                    }
                ),
            )

            print(
                f"[{self.name}] Investigation failed: {exc}"
            )


investigation_agent = InvestigationAgent(
    name="investigation_agent",
    description=(
        "Performs read-only, scenario-based investigation of "
        "reconciliation exceptions using canonical local evidence."
    ),
)
