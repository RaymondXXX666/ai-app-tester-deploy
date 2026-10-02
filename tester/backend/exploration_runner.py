import asyncio
import argparse

from tester.backend.exploration_service import (
    run_exploration,
)

from tester.backend.reporter import (
    write_report,
)


def parse_args():
    parser = argparse.ArgumentParser(description="Explore a basic web application using AI.")
    parser.add_argument("url", help="URL of the test application")
    parser.add_argument("--max-scenarios", type=int, default=None)
    return parser.parse_args()


async def main():

    args = parse_args()
    session = await run_exploration(args.url, max_scenarios=args.max_scenarios)

    print(
        "\n========== TEST SUMMARY =========="
    )

    print(
        f"Scenarios executed: "
        f"{session.summary()['scenarios_executed']}"
    )

    print(
        f"Risk areas covered: "
        f"{len(session.covered_risks)}"
    )

    bugs = [
        finding
        for finding in session.findings
        if finding.type == "bug"
    ]

    improvements = [
        finding
        for finding in session.findings
        if finding.type == "improvement"
    ]

    print(
        f"Bugs: {len(bugs)}"
    )

    print(
        f"Improvements: "
        f"{len(improvements)}"
    )

    markdown_report, json_report = (
        write_report(session)
    )

    print(
        "\nReport generated:"
    )

    print(
        f"- Markdown: "
        f"{markdown_report}"
    )

    print(
        f"- JSON: "
        f"{json_report}"
    )


if __name__ == "__main__":
    asyncio.run(main())