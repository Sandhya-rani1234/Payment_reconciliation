
from pprint import pprint

from app.services.chat_intake_service import extract_chat_intent


def main():
    message = "Please reconcile transaction TXN1005"

    print("User message:", message)

    result = extract_chat_intent(message)

    print("\n========== GEMINI INTAKE RESULT ==========")
    pprint(result.model_dump())

    print("\n========== VALIDATION ==========")

    if result.intent == "RECONCILE_TRANSACTION":
        print("Intent detected successfully.")

    if result.transaction_id == "TXN1005":
        print("Transaction ID extracted successfully.")

    if result.clarification_required:
        print("Clarification required:", result.missing_information)


if __name__ == "__main__":
    main()
