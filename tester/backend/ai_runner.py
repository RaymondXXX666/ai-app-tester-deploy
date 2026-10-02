import asyncio
from tester.backend.evaluator import Evaluator

from tester.backend.browser_session import (
    BrowserSession,
)

from tester.backend.planner import (
    Planner,
)


async def main():

    browser = BrowserSession()

    planner = Planner()

    evaluator = Evaluator()

    await browser.start()

    try:

        # -------------------------
        # Observe the application
        # -------------------------

        observation = await browser.navigate(
            "http://127.0.0.1:3001"
        )

        print(
            "\n========== OBSERVATION =========="
        )

        print(
            observation.aria_snapshot
        )

        # -------------------------
        # Let AI decide what to test
        # -------------------------

        print(
            "\n========== ASKING AI =========="
        )

        decision = await planner.decide(
            observation
        )

        print(
            "\n========== TEST CHARTER =========="
        )

        print(
            decision.charter.model_dump_json(
                indent=2
            )
        )

        print(
            "\n========== AI ACTION =========="
        )

        print(
            decision.next_action.model_dump_json(
                indent=2
            )
        )

        # -------------------------
        # Execute AI's decision
        # -------------------------

        result = await browser.execute(
            decision.next_action
        )

        print(
            "\n========== EXECUTION =========="
        )

        print(
            result.model_dump()
        )

        # -------------------------
        # Observe consequences
        # -------------------------

        new_observation = await browser.observe()

        print(
            "\n========== AFTER ACTION =========="
        )

        print(
            f"URL: {new_observation.url}"
        )

        print(
          "\nUpdated page state:"
   )

        print(
          new_observation.aria_snapshot
       )

        print(
            "\nEvidence:"
        )

        if new_observation.evidence:

            for evidence in new_observation.evidence:

                print(
                    evidence.model_dump()
                )

        else:

            print("None")

        print(
            "\nScreenshot:"
        )

        print(
            new_observation.screenshot_path
        )

        print(
            "\n========== EVALUATING =========="
        )

        evaluation = await evaluator.evaluate(
            before=observation,
            action=decision.next_action,
            after=new_observation,
            action_succeeded=result.success,
        )

        print(
            "\n========== FINDING =========="
        )

        print(
            evaluation.model_dump_json(
                indent=2
            )
        )

    finally:

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())