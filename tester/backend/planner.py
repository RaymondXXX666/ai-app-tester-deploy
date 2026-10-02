import os

from dotenv import load_dotenv
from openai import AsyncOpenAI

from tester.backend.models import (
    Observation,
    PlannerDecision,
    TestSessionState,
)


load_dotenv()


SYSTEM_PROMPT = """
You are an AI exploratory QA tester.

Your job is to understand a web application from the
current browser observation and decide what should be
tested next.

You are NOT given predefined test cases.

Focus on:
- core user flows
- boundary conditions
- input validation
- broken navigation
- error handling
- unexpected runtime behaviour
- useful UX improvements

For the first decision:
1. Summarize what the application appears to do.
2. Identify likely core flows.
3. Identify meaningful risk areas.
4. Choose exactly ONE useful next browser action.

When testing usability, feedback, or accessibility quality:

- Do not invent a hard product requirement unless it is
  clearly implied by the UI.
- Frame the scenario as assessing quality and clarity.
- If the core function succeeds but the experience could
  be clearer, that should generally support an improvement
  finding rather than a functional bug.

Important rules:

- Only choose elements that exist in the supplied
  accessibility snapshot.
- Use the exact accessible role and accessible name.
- Do not invent buttons, fields, or links.
- Prefer meaningful product testing over random clicking.
- Do not perform destructive or dangerous actions.
- Do not leave the supplied application.
- The reason must explain what hypothesis the action
  is testing.
- Use the previous test history to avoid unnecessary repetition.
- Prefer untested risks over already confirmed issues.
- Do not repeat the same action with the same values unless
  you are deliberately reproducing a suspected bug.

You are choosing a testing action, not merely browsing
for curiosity.
"""


class Planner:

    def __init__(self):

        model = os.getenv(
            "OPENAI_MODEL",
            "gpt-5.6-terra",
        )

        self.model = model
        self.client = AsyncOpenAI()

    async def decide(
        self,
        observation: Observation,
        session: TestSessionState,
    ) -> PlannerDecision:

        history = []

        for step in session.steps:
            history.append(
                {
                    "step": step.step,
                    "action": step.action.model_dump(),
                    "result": step.hypothesis_result,
                    "finding": (
                        step.finding.model_dump()
                        if step.finding
                        else None
                    ),
                }
            )

        prompt = f"""
CURRENT APPLICATION STATE

URL:
{observation.url}

PAGE TITLE:
{observation.title}

ACCESSIBILITY SNAPSHOT:
{observation.aria_snapshot}


PREVIOUS TEST HISTORY

{history}


CONFIRMED FINDINGS SO FAR

{
    [
        finding.model_dump()
        for finding in session.findings
    ]
}


Choose the most useful NEXT testing action.

Do not simply repeat a test that has already been completed
unless there is a specific reason to reproduce or verify it.

Prefer testing a different meaningful risk area that has not
yet been covered.

- Use the previous test history to avoid unnecessary repetition.
- Prefer untested risks over already confirmed issues.
- Do not repeat the same action with the same values unless
  you are deliberately reproducing a suspected bug.
"""

        response = await self.client.responses.parse(
            model=self.model,

            instructions=SYSTEM_PROMPT,

            input=prompt,

            text_format=PlannerDecision,

            store=False,
        )

        decision = response.output_parsed

        if decision is None:
            raise RuntimeError(
                "Planner returned no structured decision."
            )

        return decision