
import json
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

from app.schemas.chat_intake import ChatIntakeRequest


load_dotenv()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def get_gemini_client():
    api_key = (
        os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
    )

    if not api_key:
        raise RuntimeError(
            "Gemini API key not found. Check your .env configuration."
        )

    return genai.Client(api_key=api_key)


def extract_chat_intent(
    message: str,
    previous_context: dict | None = None,
) -> ChatIntakeRequest:

    if not message or not message.strip():
        raise ValueError("Chat message cannot be empty.")

    context = previous_context or {}

    prompt = f"""
You are the conversational intake assistant for a payment
reconciliation application.

Extract the user's intent and identifiers from the message.
For CHECK_STATUS, extract a case ID if one is mentioned.

Supported intents:
- RECONCILE_TRANSACTION
- RECONCILE_LOAN
- RECONCILE_CUSTOMER
- RECONCILE_BATCH
- CHECK_STATUS
- EXPLAIN_EXCEPTION
- LIST_EXCEPTIONS
- UNKNOWN

Rules:
1. Extract only identifiers explicitly mentioned by the user
   or clearly available in the supplied conversation context.
2. Never invent transaction, loan, customer or case identifiers.
3. If the user refers to "this transaction" or "that loan",
   use the previous context when unambiguous.
4. If the intent is unclear, return UNKNOWN.
5. Set clarification_required when essential information
   is missing or ambiguous.
6. Put missing details in missing_information.
7. Do not decide whether a payment is matched or approved.
8. Do not perform reconciliation.
9. Use LIST_EXCEPTIONS when the user asks to see or list exception cases.
10. Use CHECK_STATUS for the status of a case, transaction, loan or customer.


Follow-up conversation rules:

1. If the user asks "why did it fail?", "explain the exception",
   or why a named transaction failed, classify the intent as
   EXPLAIN_EXCEPTION and extract any explicit transaction ID.

2. If the user asks "what should I do next?", classify it as
   EXPLAIN_EXCEPTION when the question refers to the previous
   reconciliation's next steps or SOP guidance.

3. If the user refers to "this transaction", "that transaction",
   "it", or "the previous result", use the identifiers from
   Previous conversation context.

4. Do not invent transaction, loan, or customer identifiers.

5. Do not classify a follow-up explanation request as
   RECONCILE_TRANSACTION. An explanation request must not
   trigger reconciliation again.

6. If there is no previous transaction context and the user
   asks about a previous result without naming a transaction,
   set clarification_required to true. If they name a transaction,
   keep its ID and classify the request as EXPLAIN_EXCEPTION.


Previous conversation context:
{json.dumps(context)}

User message:
{message}
"""

    client = get_gemini_client()

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ChatIntakeRequest,
            temperature=0,
        ),
    )

    if not response.parsed:
        raise ValueError(
            "Gemini did not return a valid structured intake response."
        )

    return ChatIntakeRequest.model_validate(response.parsed)
