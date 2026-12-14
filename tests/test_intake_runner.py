
import asyncio
import json
from pprint import pprint

from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from google.genai import types

from app.workflow.uc_recon_workflow import uc_recon_workflow


async def main():

    app = App(
        name="payment_reconciliation",
        root_agent=uc_recon_workflow
    )

    runner = InMemoryRunner(app=app)

    user_id = "recon_user_001"
    session_id = "recon_session_002"

    request = {
        "transaction_id": "TXN1005",
        "loan_id": "LN1005",
        "customer_id": "CUS105",
        "source_mode": "MOCK"
    }

    try:
        session = await runner.session_service.create_session(
            app_name=app.name,
            user_id=user_id,
            session_id=session_id,
            state={"intake_request": request}
        )

        async for event in runner.run_async(
            user_id=user_id,
            session_id=session.id,
            new_message=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text="Start reconciliation for TXN1005"
                    )
                ]
            )
        ):
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        print(f"\n[{event.author}] {part.text}")

        updated_session = await runner.session_service.get_session(
            app_name=app.name,
            user_id=user_id,
            session_id=session.id
        )

        state = updated_session.state

        print("\n========== WORKFLOW STATE ==========")

        for key in [
            "run_id",
            "correlation_id",
            "transaction_id",
            "loan_id",
            "customer_id",
            "current_stage",
            "status",
            "checkpoint"
        ]:
            print(f"{key}: {state.get(key)}")

        print("\n========== RETRIEVED EVIDENCE ==========")

        print("\nExternal payment:")
        pprint(state.get("ext_raw"))

        print("\nLMS postings:")
        pprint(state.get("lms_raw"))

        print("\nLoan details:")
        pprint(state.get("loan_raw"))

        print("\n========== CANONICAL EVIDENCE ==========")

        print(
            json.dumps(
                state.get("canonical"),
                indent=2
            )
        )
        print("\n========== MATCHING RESULT ==========")

        print(
            json.dumps(
            state.get("comparison"),
            indent=2
            )
        )

        print("\n========== RULE ENGINE RESULTS ==========")

        print(
            json.dumps(
            state.get("rule_results", []),
            indent=2
            )
        )

        print("\n========== RULE SUMMARY ==========")

        rule_results = state.get("rule_results", [])

        for result in rule_results:
            print(
                f"{result['rule_id']} | "
                f"{result['result']} | "
                f"{result['rationale_code']}"
        )
        print("\n========== FINAL DECISION ==========")

        decision = state.get("decision")

        if decision:
            print(json.dumps(decision, indent=2))
        else:
            print("No final decision was generated.")

        print("\n========== FINAL WORKFLOW STATUS ==========")
        print("Stage:", state.get("current_stage"))
        print("Status:", state.get("status"))
        print("Human review required:", state.get("human_review_required"))

        print("\n========== TEST COMPLETED ==========")

    finally:
        await runner.close()


if __name__ == "__main__":
    asyncio.run(main())
