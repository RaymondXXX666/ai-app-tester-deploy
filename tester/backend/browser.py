import asyncio
from pathlib import Path

from playwright.async_api import async_playwright, Page


ARTIFACT_DIR = Path("artifacts")
ARTIFACT_DIR.mkdir(exist_ok=True)


async def inspect_page(page: Page) -> dict:
    """
    Collect a compact representation of the current browser state.
    """

    title = await page.title()

    # Playwright's AI-oriented accessibility representation.
    aria_snapshot = await page.locator("body").aria_snapshot(
        mode="ai",
        depth=8,
        boxes=True,
    )

    return {
        "url": page.url,
        "title": title,
        "aria_snapshot": aria_snapshot,
    }


async def main():
    target_url = "http://localhost:5050"

    console_errors = []
    http_errors = []
    request_failures = []
    page_errors = []

    async with async_playwright() as playwright:

        browser = await playwright.chromium.launch(
            headless=False,
            channel="chrome"
        )

        context = await browser.new_context(
            viewport={
                "width": 1440,
                "height": 900,
            }
        )

        page = await context.new_page()

        # -----------------------------
        # Evidence listeners
        # -----------------------------

        def handle_console(message):
            if message.type == "error":
                console_errors.append({
                    "type": message.type,
                    "text": message.text,
                })

        def handle_response(response):
            if response.status >= 400:
                http_errors.append({
                    "url": response.url,
                    "status": response.status,
                    "method": response.request.method,
                })

        def handle_request_failed(request):
            request_failures.append({
                "url": request.url,
                "method": request.method,
                "failure": request.failure,
            })

        def handle_page_error(error):
            page_errors.append(str(error))

        page.on("console", handle_console)
        page.on("response", handle_response)
        page.on("requestfailed", handle_request_failed)
        page.on("pageerror", handle_page_error)

        # -----------------------------
        # Navigate
        # -----------------------------

        print(f"\nOpening: {target_url}")

        response = await page.goto(
            target_url,
            wait_until="domcontentloaded",
        )

        if response:
            print(f"Initial HTTP status: {response.status}")

        # -----------------------------
        # Observe page
        # -----------------------------

        observation = await inspect_page(page)

        print("\n========== PAGE ==========")
        print("URL:", observation["url"])
        print("Title:", observation["title"])

        print("\n========== AI SNAPSHOT ==========")
        print(observation["aria_snapshot"])

        # -----------------------------
        # Screenshot
        # -----------------------------

        screenshot_path = ARTIFACT_DIR / "initial_page.png"

        await page.screenshot(
            path=str(screenshot_path),
            full_page=True,
        )

        print(
            f"\nScreenshot saved to: "
            f"{screenshot_path}"
        )

        # -----------------------------
        # Temporary deterministic action
        #
        # This is ONLY here to verify
        # that runtime evidence capture works.
        # Later the LLM will choose actions.
        # -----------------------------

        print("\nClicking 'View all bookings'...")

        await page.get_by_role(
            "link",
            name="View all bookings",
        ).click()

        await page.wait_for_load_state(
            "domcontentloaded"
        )

        print("Current URL:", page.url)

        # -----------------------------
        # Evidence report
        # -----------------------------

        print("\n========== HTTP ERRORS ==========")

        if http_errors:
            for error in http_errors:
                print(error)
        else:
            print("None")

        print("\n========== CONSOLE ERRORS ==========")

        if console_errors:
            for error in console_errors:
                print(error)
        else:
            print("None")

        print("\n========== REQUEST FAILURES ==========")

        if request_failures:
            for failure in request_failures:
                print(failure)
        else:
            print("None")

        print("\n========== PAGE ERRORS ==========")

        if page_errors:
            for error in page_errors:
                print(error)
        else:
            print("None")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())