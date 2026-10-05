from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import uuid4
from tester.backend.settings import ARTIFACT_ROOT

from tester.backend.browser_session import BrowserSession
from tester.backend.models import (
    ActionTrace,
    ScenarioRecord,
    ScenarioSessionState,
    TestScenario,
)
from tester.backend.risk_areas import DEFAULT_RISK_AREAS, resolve_scope
from tester.backend.scenario_evaluator import ScenarioEvaluator
from tester.backend.scenario_planner import ScenarioPlanner


ProgressCallback = Callable[[dict], Awaitable[None]]
MAX_DISCOVERY_STEPS = 3


def untested_scenario(risk, reason):
    return TestScenario(
        name=f"Could not test {risk.replace('_', ' ')}",
        risk_area=risk,
        hypothesis="The requested behavior can be exercised from the observed pages.",
        expected_behavior="Enough observable controls and constraints to test this risk.",
        evaluation_focus=reason,
        actions=[],
        not_applicable_reason=reason,
    )


async def run_exploration(
    target_url: str,
    risk_areas: list[str] | None = None,
    max_scenarios: int | None = None,
    progress_callback: ProgressCallback | None = None,
    artifact_dir: Path | None = None,
    browser_session=None,
) -> ScenarioSessionState:
    risks = resolve_scope(risk_areas, max_scenarios)

    async def emit_progress(event):
        if progress_callback:
            await progress_callback(event)

    await emit_progress({"event": "run_started", "total_scenarios": len(risks)})
    artifact_dir = artifact_dir or ARTIFACT_ROOT / uuid4().hex
    browser = browser_session or BrowserSession(artifact_dir=artifact_dir, target_url=target_url)
    planner = ScenarioPlanner()
    evaluator = ScenarioEvaluator()
    session = ScenarioSessionState(application_url=target_url, artifact_dir=str(artifact_dir))

    try:
        await browser.start()
        for number, risk in enumerate(risks, 1):
            await emit_progress({
                "event": "scenario_started", "scenario_number": number,
                "requested_risk_area": risk, "risk_area": risk,
            })
            before = await browser.navigate(target_url)
            current = before
            discovery_actions = []
            discovery_history = []
            discovery_evidence = list(before.evidence)

            # Discover the actual form/page before planning its controls.
            for attempt in range(MAX_DISCOVERY_STEPS + 1):
                decision = await planner.plan(
                    current, session, risk,
                    discovery_history=discovery_history,
                    discovery_remaining=MAX_DISCOVERY_STEPS - attempt,
                )
                if session.charter is None:
                    session.charter = decision.charter
                if decision.scenario is not None:
                    scenario = decision.scenario
                    break
                if attempt == MAX_DISCOVERY_STEPS:
                    scenario = untested_scenario(risk, "Page discovery limit reached before a testable flow was found.")
                    break
                action = decision.entry_action
                execution = await browser.execute(action)
                discovery_history.append({
                    "url": current.url, "title": current.title,
                    "action": action.model_dump(), "success": execution.success,
                })
                discovery_actions.append(action)
                current = await browser.observe()
                discovery_evidence.extend(current.evidence)
                if not execution.success:
                    scenario = untested_scenario(risk, f"Could not reach a testable page: {execution.error}")
                    break

            if scenario.not_applicable_reason:
                record = ScenarioRecord(
                    scenario_number=number, scenario=scenario,
                    hypothesis_result="inconclusive", status="not_tested",
                    outcome_reason=scenario.not_applicable_reason,
                    discovery_actions=discovery_actions,
                    final_url=current.url, final_screenshot_path=current.screenshot_path,
                    runtime_evidence=discovery_evidence,
                )
            else:
                before = current
                traces = []
                for action in scenario.actions:
                    execution = await browser.execute(action)
                    current = await browser.observe()
                    traces.append(ActionTrace(
                        action=action, success=execution.success, error=execution.error,
                        url_after=current.url, evidence=current.evidence,
                    ))
                    if not execution.success:
                        break

                evaluation = await evaluator.evaluate(
                    before=before, scenario=scenario, traces=traces, after=current,
                )
                all_succeeded = all(trace.success for trace in traces)
                result = evaluation.hypothesis_result if all_succeeded else "inconclusive"
                finding = (
                    evaluation.finding
                    if all_succeeded and result == "confirmed_issue" and evaluation.finding.found
                    else None
                )
                record = ScenarioRecord(
                    scenario_number=number,
                    # Do not present unexecuted actions as reproduction steps.
                    scenario=scenario.model_copy(update={"actions": [trace.action for trace in traces]}),
                    hypothesis_result=result,
                    status="inconclusive" if result == "inconclusive" else "completed",
                    outcome_reason=(
                        next((trace.error for trace in traces if not trace.success), None)
                        or evaluation.finding.reasoning
                    ),
                    finding=finding, discovery_actions=discovery_actions,
                    final_url=current.url, final_screenshot_path=current.screenshot_path,
                    runtime_evidence=discovery_evidence + [item for trace in traces for item in trace.evidence],
                )
                if record.status == "completed":
                    session.covered_risks.append(risk)
                if finding:
                    session.findings.append(finding)

            session.scenarios.append(record)
            await emit_progress({
                "event": "scenario_completed", "scenario_number": number,
                "risk_area": risk, "hypothesis_result": record.hypothesis_result,
                "status": record.status, "reason": record.outcome_reason,
                "finding_type": record.finding.type if record.finding else None,
                "finding_title": record.finding.title if record.finding else None,
            })

        await emit_progress({"event": "run_completed", "total_scenarios": len(session.scenarios)})
        return session
    finally:
        await browser.close()
