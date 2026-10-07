from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import uuid4
import time
from tester.backend.settings import ARTIFACT_ROOT

from tester.backend.browser_session import BrowserSession
from tester.backend.models import (
    ActionTrace,
    ScenarioRecord,
    ScenarioSessionState,
    TestScenario,
    BusinessRule,
)
from tester.backend.risk_areas import DEFAULT_RISK_AREAS, resolve_scope
from tester.backend.scenario_evaluator import ScenarioEvaluator
from tester.backend.scenario_planner import ScenarioPlanner
from tester.backend.navigation_gate import gate_navigation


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
    business_rules: list[BusinessRule] | None = None,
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
    session = ScenarioSessionState(application_url=target_url, artifact_dir=str(artifact_dir), business_rules=business_rules or [])
    step_number = 0
    active_step = None
    run_started = time.monotonic()

    async def start_step(phase, title, purpose="", action=None):
        nonlocal step_number, active_step
        step_number += 1
        active_step = {
            "id": step_number, "phase": phase, "title": title,
            "purpose": purpose, "scenario_number": number, "risk_area": risk,
            "status": "running", "started_at": time.time(),
            "elapsed_seconds": round(time.monotonic() - run_started, 2),
            "action": action.model_dump() if action else None,
        }
        await emit_progress({"event": "timeline_step", "step": dict(active_step)})

    async def finish_step(observation=None, error=None, detail=None, outcome=None):
        nonlocal active_step
        if active_step is None:
            return
        step = dict(active_step)
        step.update(status="failed" if error else "completed",
                    duration_seconds=round(time.time() - step["started_at"], 2),
                    detail=detail, error=error, outcome=outcome)
        if observation is not None:
            step.update(url=observation.url, screenshot_path=observation.screenshot_path,
                        page_title=observation.title)
        await emit_progress({"event": "timeline_step", "step": step})
        active_step = None

    try:
        await browser.start()
        for number, risk in enumerate(risks, 1):
            await emit_progress({
                "event": "scenario_started", "scenario_number": number,
                "requested_risk_area": risk, "risk_area": risk,
            })
            await start_step("navigation", "Open application", "Open the starting page for this assessment.")
            before = await browser.navigate(target_url)
            await finish_step(before)
            current = before
            discovery_actions = []
            discovery_traces = []
            discovery_history = []
            discovery_evidence = list(before.evidence)

            # Discover the actual form/page before planning its controls.
            for attempt in range(MAX_DISCOVERY_STEPS + 1):
                await start_step("planning", "Plan the next test", "Read the current page and choose a focused test or a relevant page to explore.")
                decision = await planner.plan(
                    current, session, risk,
                    discovery_history=discovery_history,
                    discovery_remaining=MAX_DISCOVERY_STEPS - attempt,
                )
                await finish_step(current, detail=(
                    decision.scenario.hypothesis if decision.scenario
                    else decision.entry_action.reason
                ))
                if session.charter is None:
                    session.charter = decision.charter
                if decision.scenario is not None:
                    scenario = decision.scenario
                    break
                if attempt == MAX_DISCOVERY_STEPS:
                    scenario = untested_scenario(risk, "Page discovery limit reached before a testable flow was found.")
                    break
                action = decision.entry_action
                await start_step("discovery", "Explore a relevant page", action.reason, action)
                execution = await browser.execute(action)
                discovery_history.append({
                    "url": current.url, "title": current.title,
                    "action": action.model_dump(), "success": execution.success,
                })
                discovery_actions.append(action)
                current = await browser.observe()
                await finish_step(current, error=execution.error if not execution.success else None,
                                  detail=execution.navigation.reason if execution.navigation else None)
                discovery_traces.append(ActionTrace(action=action, success=execution.success, error=execution.error,
                    navigation=execution.navigation, url_after=current.url, evidence=current.evidence))
                discovery_evidence.extend(current.evidence)
                if not execution.success:
                    scenario = untested_scenario(risk, f"Could not reach a testable page: {execution.error}")
                    break
                if execution.navigation and execution.navigation.status != "verified":
                    scenario = untested_scenario(risk, "Page discovery was not reliable: " + execution.navigation.reason)
                    break

            if scenario.not_applicable_reason:
                await start_step("evaluation", "Record coverage limit")
                await finish_step(current, detail=scenario.not_applicable_reason, outcome="not_tested")
                record = ScenarioRecord(
                    scenario_number=number, scenario=scenario,
                    hypothesis_result="inconclusive", status="not_tested",
                    outcome_reason=scenario.not_applicable_reason,
                    discovery_actions=discovery_actions,
                    discovery_traces=discovery_traces,
                    final_url=current.url, final_screenshot_path=current.screenshot_path,
                    runtime_evidence=discovery_evidence,
                )
            else:
                before = current
                traces = []
                for action in scenario.actions:
                    await start_step("action", "Perform test action", action.reason, action)
                    execution = await browser.execute(action)
                    current = await browser.observe()
                    await finish_step(current, error=(execution.error or "The action could not be completed.") if not execution.success else None,
                                      detail=execution.navigation.reason if execution.navigation else None)
                    traces.append(ActionTrace(
                        action=action, success=execution.success, error=execution.error,
                        navigation=execution.navigation,
                        url_after=current.url, evidence=current.evidence,
                    ))
                    if not execution.success or (execution.navigation and execution.navigation.status != "verified"):
                        break

                await start_step("evaluation", "Assess the observed result", scenario.expected_behavior)
                evaluation = await evaluator.evaluate(
                    before=before, scenario=scenario, traces=traces, after=current,
                    business_rules=session.business_rules,
                )
                evaluation = gate_navigation(evaluation, scenario, traces)
                all_succeeded = all(trace.success for trace in traces)
                result = evaluation.hypothesis_result if all_succeeded else "inconclusive"
                finding = (
                    evaluation.finding
                    if all_succeeded and result == "confirmed_issue" and evaluation.finding.found
                    else None
                )
                record = ScenarioRecord(
                    scenario_number=number,
                    assessment_source=evaluation.finding.expectation_source,
                    # Do not present unexecuted actions as reproduction steps.
                    scenario=scenario.model_copy(update={"actions": [trace.action for trace in traces]}),
                    hypothesis_result=result,
                    status="inconclusive" if result == "inconclusive" else "completed",
                    outcome_reason=(
                        next((trace.error for trace in traces if not trace.success), None)
                        or evaluation.finding.reasoning
                    ),
                    finding=finding, discovery_actions=discovery_actions,
                    action_traces=traces, discovery_traces=discovery_traces,
                    final_url=current.url, final_screenshot_path=current.screenshot_path,
                    runtime_evidence=discovery_evidence + [item for trace in traces for item in trace.evidence],
                )
                await finish_step(current, detail=record.outcome_reason, outcome=(
                    finding.type if finding else record.hypothesis_result
                ))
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
    except Exception:
        await finish_step(error="This step could not finish. See the run status for details.")
        raise
    finally:
        await browser.close()
