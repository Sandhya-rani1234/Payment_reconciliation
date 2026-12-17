from scripts.chat import describe_transaction
from tests.conftest import run


def test_chat_summary_uses_plain_language_status_and_current_stage(env):
    result = run(env["engine"].start("closed_loan_payment", {"txn_id": "TX-9004"}))

    answer = describe_transaction(result)

    assert "Status: Waiting for review (REVIEW_REQUIRED)." in answer
    assert "Stage: Operations review." in answer
    assert "provider has not confirmed settlement" in answer
    assert "refund cannot be recommended yet" in answer
    assert "SETTLEMENT_UNCONFIRMED" not in answer
