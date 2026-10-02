import asyncio

from tester.backend.browser_session import (
    BrowserSession,
)

from tester.backend.models import (
    BrowserAction,
    ElementTarget,
)


async def main():

    browser = BrowserSession()

    await browser.start()

    try:

        # --------------------------------
        # STEP 1
        # Observe initial application
        # --------------------------------

        observation = await browser.navigate(
            "http://127.0.0.1:3001"
        )

        print(
            "\n========== INITIAL PAGE =========="
        )

        print(
            observation.aria_snapshot
        )

        print(
            "\nInitial evidence:"
        )

        for item in observation.evidence:
            print(item.model_dump())

        # --------------------------------
        # STEP 2
        # This action is currently
        # written by us.
        #
        # In the next step,
        # the LLM will generate it.
        # --------------------------------

        action = BrowserAction(
            action="click",

            target=ElementTarget(
                role="link",
                name="View all bookings",
            ),

            reason=(
                "Test whether the navigation "
                "link leads to a working page."
            ),
        )

        print(
            "\n========== ACTION =========="
        )

        print(
            action.model_dump_json(
                indent=2
            )
        )

        result = await browser.execute(
            action
        )

        print(
            "\n========== RESULT =========="
        )

        print(
            result.model_dump()
        )

        # --------------------------------
        # STEP 3
        # Observe the consequences
        # --------------------------------

        observation = await browser.observe()

        print(
            "\n========== NEW PAGE =========="
        )

        print(
            f"URL: {observation.url}"
        )

        print(
            f"Title: {observation.title}"
        )

        print(
            "\nEvidence:"
        )

        for evidence in observation.evidence:

            print(
                evidence.model_dump()
            )

        print(
            "\nScreenshot:"
        )

        print(
            observation.screenshot_path
        )

    finally:

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())