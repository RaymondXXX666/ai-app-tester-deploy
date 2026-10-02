import asyncio

from tester.backend.browser_session import BrowserSession
from tester.backend.evaluator import Evaluator
from tester.backend.models import (
    TestSessionState,
    TestStepRecord,
)
from tester.backend.planner import Planner


TARGET_URL = "http://127.0.0.1:3001"

MAX_STEPS = 2


async def main():

    browser = BrowserSession()
    planner = Planner()
    evaluator = Evaluator()

    session = TestSessionState(
        application_url=TARGET_URL
    )

    await browser.start()

    try:

        observation = await browser.navigate(
            TARGET_URL
        )

        for step_number in range(
            1,
            MAX_STEPS + 1,
        ):

            print(
                f"\n\n========== STEP "
                f"{step_number} =========="
            )

            # -------------------------
            # PLAN
            # -------------------------

            decision = await planner.decide(
                observation,
                session,
            )

            if session.charter is None:
                session.charter = (
                    decision.charter
                )

                print(
                    "\n========== TEST CHARTER =========="
                )

                print(
                    session.charter.model_dump_json(
                        indent=2
                    )
                )

            action = decision.next_action

            print(
                "\n========== ACTION =========="
            )

            print(
                action.model_dump_json(
                    indent=2
                )
            )

            before = observation

            # -------------------------
            # ACT
            # -------------------------

            result = await browser.execute(
                action
            )

            # -------------------------
            # OBSERVE
            # -------------------------

            after = await browser.observe()

            print(
                "\n========== AFTER =========="
            )

            print(after.aria_snapshot)

            # -------------------------
            # EVALUATE
            # -------------------------

            evaluation = await evaluator.evaluate(
                before=before,
                action=action,
                after=after,
                action_succeeded=result.success,
            )

            print(
                "\n========== EVALUATION =========="
            )

            print(
                evaluation.model_dump_json(
                    indent=2
                )
            )

            # -------------------------
            # MEMORY
            # -------------------------

            record = TestStepRecord(
                step=step_number,
                action=action,
                action_success=result.success,
                url_before=before.url,
                url_after=after.url,
                hypothesis_result=(
                    evaluation.hypothesis_result
                ),
                finding=(
                    evaluation.finding
                    if evaluation.finding.found
                    else None
                ),
            )

            session.steps.append(record)

            if evaluation.finding.found:
                session.findings.append(
                    evaluation.finding
                )

            # Current state becomes
            # next step's starting state.
            observation = after

        # -------------------------
        # FINAL SESSION SUMMARY
        # -------------------------

        print(
            "\n\n========== SESSION SUMMARY =========="
        )

        print(
            f"Steps completed: "
            f"{len(session.steps)}"
        )

        print(
            f"Findings: "
            f"{len(session.findings)}"
        )

        for index, finding in enumerate(
            session.findings,
            start=1,
        ):

            print(
                f"\nFinding {index}: "
                f"{finding.title}"
            )

            print(
                f"Type: {finding.type}"
            )

            print(
                f"Severity: {finding.severity}"
            )

            print(
                f"Confidence: "
                f"{finding.confidence}"
            )

    finally:

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())