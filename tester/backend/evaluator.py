import os

from dotenv import load_dotenv
from openai import AsyncOpenAI

from tester.backend.models import (
    BrowserAction,
    EvaluationResult,
    Observation,
)


load_dotenv()


SYSTEM_PROMPT = """
You are an AI QA evaluator.

Your job is to determine whether the result of a browser
testing action reveals:

- a real bug,
- a useful product improvement,
- no issue,
- or an inconclusive result.

You receive:

1. The browser state BEFORE the action.
2. The testing action and its reason.
3. The browser state AFTER the action.
4. Deterministic runtime evidence such as HTTP errors,
   console errors, failed requests, or JavaScript errors.

Important principles:

- Do not call something a bug merely because it looks unusual.
- Distinguish technical failure from product/business failure.
- A request returning HTTP 200 does NOT prove the behaviour is correct.
- Compare the observed behaviour against reasonable expectations implied
  by the UI and the testing hypothesis.
- Prefer concrete evidence from state changes and runtime evidence.
- If evidence is insufficient, return inconclusive.
- Do not invent requirements that cannot reasonably be inferred.
- Use "improvement" for usability or clarity issues that are not clearly broken.
- A bug should represent behaviour that is clearly incorrect or unsafe.
"""


class Evaluator:

    def __init__(self):

        self.model = os.getenv(
            "OPENAI_MODEL",
            "gpt-5.6-terra",
        )

        self.client = AsyncOpenAI()

    async def evaluate(
        self,
        before: Observation,
        action: BrowserAction,
        after: Observation,
        action_succeeded: bool,
    ) -> EvaluationResult:

        runtime_evidence = [
            item.model_dump()
            for item in after.evidence
        ]

        prompt = f"""
TESTING ACTION

{action.model_dump_json(indent=2)}


ACTION EXECUTION SUCCESS

{action_succeeded}


BEFORE STATE

URL:
{before.url}

ACCESSIBILITY SNAPSHOT:
{before.aria_snapshot}


AFTER STATE

URL:
{after.url}

ACCESSIBILITY SNAPSHOT:
{after.aria_snapshot}


RUNTIME EVIDENCE

{runtime_evidence}


Evaluate whether the testing hypothesis exposed a genuine
bug, a potential improvement, no issue, or an inconclusive result.
"""

        response = await self.client.responses.parse(
            model=self.model,
            instructions=SYSTEM_PROMPT,
            input=prompt,
            text_format=EvaluationResult,
            store=False,
        )

        evaluation = response.output_parsed

        if evaluation is None:
            raise RuntimeError(
                "Evaluator returned no structured result."
            )

        return evaluation