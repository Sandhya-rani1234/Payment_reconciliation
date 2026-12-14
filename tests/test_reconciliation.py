import unittest

import pandas as pd

from app.services.reconciliation_service import reconcile_payments


class LoanClosingDateTests(unittest.TestCase):
    def reconcile_payment(self, payment_date, closing_date):
        external = pd.DataFrame([{
            "transaction_id": "TXN1",
            "loan_id": "LN1",
            "customer_id": "CUS1",
            "amount": "100",
            "currency": "USD",
            "payment_status": "SUCCESS",
            "payment_date": payment_date,
        }])
        lms = pd.DataFrame([{
            "transaction_id": "TXN1",
            "loan_id": "LN1",
            "customer_id": "CUS1",
            "amount": "100",
            "currency": "USD",
            "posting_status": "POSTED",
        }])
        loans = pd.DataFrame([{
            "Loan Id": "LN1",
            "Customer Id": "CUS1",
            "Loan_Closing_Date": closing_date,
        }])

        return reconcile_payments(external, lms, loans)[0]

    def test_payment_after_closing_date_is_flagged(self):
        result = self.reconcile_payment("2026-12-02", "2026-12-01")

        self.assertEqual(result["status"], "PAYMENT_AFTER_LOAN_CLOSING_DATE")

    def test_payment_on_closing_date_is_matched(self):
        result = self.reconcile_payment("2026-12-01", "2026-12-01")

        self.assertEqual(result["status"], "MATCHED")


if __name__ == "__main__":
    unittest.main()
