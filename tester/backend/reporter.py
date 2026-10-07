import json
from tester.backend.business_rules import rule_coverage, source_description

from datetime import datetime
from pathlib import Path

from tester.backend.models import (
    BrowserAction,
    ScenarioSessionState,
)


from tester.backend.settings import ARTIFACT_ROOT

ARTIFACT_DIR = ARTIFACT_ROOT


def describe_action(
    action: BrowserAction,
) -> str:

    if action.action == "fill":

        target = (
            action.target.name
            if action.target
            else "field"
        )

        return (
            f'Fill "{target}" '
            f'with "{action.value}"'
        )

    if action.action == "click":

        target = (
            action.target.name
            if action.target
            else "element"
        )

        return f'Click "{target}"'

    if action.action == "select":

        target = (
            action.target.name
            if action.target
            else "dropdown"
        )

        return (
            f'Select "{action.value}" '
            f'in "{target}"'
        )

    if action.action == "press":

        target = (
            action.target.name
            if action.target
            else "element"
        )

        return (
            f'Press "{action.key}" '
            f'on "{target}"'
        )

    if action.action == "navigate":

        return (
            f"Navigate to {action.url}"
        )

    if action.action == "stop":

        return "Observe final state"

    return action.action


def write_report(
    session: ScenarioSessionState,
    output_dir: Path | None = None,
) -> tuple[str, str]:

    output_dir = Path(output_dir or session.artifact_dir or ARTIFACT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    generated_at = (
        datetime.now()
        .astimezone()
        .isoformat(
            timespec="seconds"
        )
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

    report_data = {
        "target_url":
            session.application_url,

        "generated_at":
            generated_at,

        "summary": session.summary(),
        "business_rules": [rule.model_dump() for rule in session.business_rules],
        "rule_coverage": rule_coverage(session),

        "covered_risks":
            session.covered_risks,

        "scenarios": [
            record.model_dump()
            for record in session.scenarios
        ],
    }

    json_path = (
        output_dir
        / "report.json"
    )

    json_path.write_text(
        json.dumps(
            report_data,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    lines = []

    lines.append(
        "# AI App Tester Report"
    )

    lines.append("")

    lines.append(
        f"**Target:** "
        f"{session.application_url}"
    )

    lines.append(
        f"**Generated:** "
        f"{generated_at}"
    )

    lines.append("")

    lines.append(
        "## Executive Summary"
    )

    lines.append("")

    lines.append(
        f"- Scenarios executed: "
        f"{session.summary()['scenarios_executed']}"
    )

    lines.append(
        f"- Risk areas covered: "
        f"{len(session.covered_risks)}"
    )

    lines.append(
        f"- Bugs found: "
        f"{len(bugs)}"
    )

    lines.append(
        f"- Improvements found: "
        f"{len(improvements)}"
    )

    lines.append("")

    lines.append(
        "## Coverage"
    )

    lines.append("")

    for risk in (
        session.covered_risks
    ):
        lines.append(
            f"- {risk}"
        )

    lines.append("")

    lines.extend([
        "## Business rules and sampled coverage", "",
        "Rules below are supplied by the user. Assessed means at least one scenario was completed, not that every boundary or the entire rule passed.", "",
    ])
    for rule in rule_coverage(session):
        lines.append(f'### {rule["id"]} — {rule["status"]}')
        lines.append(f'Source: user text, line {rule["line"]}')
        lines.extend(["", *("> " + line for line in rule["text"].splitlines()), ""])
        for assessment in rule["assessments"]:
            lines.append(f'- Scenario {assessment["scenario_number"]}: {assessment["name"]} — {assessment["status"]} / {assessment["hypothesis_result"]}')
        if not rule["assessments"]:
            lines.append("- Not tested within the selected scope and exploration budget.")
        lines.append("")
    if not session.business_rules:
        lines.extend(["No business rules supplied. Expectations come from page observations, runtime evidence or explicitly labelled inference.", ""])

    lines.extend([
        "## Assessment outcomes", "",
        "Coverage counts only completed assessments. Untested or inconclusive risks are not passes.", "",
    ])
    for record in session.scenarios:
        lines.append(f"- **{record.scenario.risk_area}**: {record.status} ({record.hypothesis_result})")
        if record.outcome_reason:
            lines.append(f"  {record.outcome_reason}")
        lines.append("  Expectation source: " + source_description(record.assessment_source or record.scenario.expectation_source, session.business_rules))
        for trace in record.discovery_traces + record.action_traces:
            if not trace.navigation:
                continue
            lines.append(f"  Navigation verification: {trace.navigation.status} — {trace.navigation.reason}")
            for attempt in trace.navigation.attempts:
                lines.append(f"  - Attempt {attempt.number}: {attempt.outcome}, {attempt.elapsed_ms} ms; {attempt.url_before} → {attempt.url_after}; expected {attempt.expected_url}. {attempt.detail}")
    lines.append("")

    lines.append(
        "## Findings"
    )

    lines.append("")

    bug_number = 0
    improvement_number = 0

    for record in session.scenarios:

        finding = record.finding

        if not finding:
            continue

        if finding.type == "bug":
            bug_number += 1
            finding_id = (
                f"BUG-{bug_number:03d}"
            )

        elif finding.type == "improvement":
          improvement_number += 1
          finding_id = (
             f"IMP-{improvement_number:03d}"
         )

        else:
         finding_id = "INFO"

        lines.append(
            f"### {finding_id}. "
            f"{finding.title}"
        )

        lines.append("")

        lines.append(
            f"**Type:** "
            f"{finding.type}"
        )

        lines.append(
            f"**Severity:** "
            f"{finding.severity}"
        )

        lines.append(
            f"**Confidence:** "
            f"{finding.confidence}"
        )

        lines.append(
            f"**Risk area:** "
            f"{record.scenario.risk_area}"
        )

        lines.append("")

        lines.extend(["**Expectation source**", "",
                      source_description(finding.expectation_source, session.business_rules),
                      "", "**Expected behavior**"])

        lines.append("")

        lines.append(
            finding.expected_behavior
            or "Not specified."
        )

        lines.append("")

        lines.append(
            "**Observed behavior**"
        )

        lines.append("")

        lines.append(
            finding.observed_behavior
            or "Not specified."
        )

        lines.append("")

        lines.append(
            "**Reproduction steps**"
        )

        lines.append("")

        for index, action in enumerate(
            record.discovery_actions + record.scenario.actions,
            start=1,
        ):

            lines.append(
                f"{index}. "
                f"{describe_action(action)}"
            )

        lines.append("")

        if record.runtime_evidence:

            lines.append(
                "**Runtime evidence**"
            )

            lines.append("")

            seen = set()

            for evidence in (
                record.runtime_evidence
            ):

                key = (
                    evidence.kind,
                    evidence.message,
                    evidence.url,
                )

                if key in seen:
                    continue

                seen.add(key)

                lines.append(
                    f"- "
                    f"{evidence.kind}: "
                    f"{evidence.message}"
                )

            lines.append("")

        if record.final_url:

            lines.append(
                f"**Final URL:** "
                f"{record.final_url}"
            )

            lines.append("")

        if (
            record.final_screenshot_path
        ):

            screenshot_name = Path(
                record.final_screenshot_path
            ).name

            lines.append(
                f"**Screenshot:** "
                f"[{screenshot_name}]"
                f"({screenshot_name})"
            )

            lines.append("")

        lines.append(
            "**Suggested fix**"
        )

        lines.append("")

        lines.append(
            finding.suggested_fix
            or "No suggestion provided."
        )

        lines.append("")

        lines.append("---")

        lines.append("")

    markdown_path = (
        output_dir
        / "report.md"
    )

    markdown_path.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )

    return (
        str(markdown_path),
        str(json_path),
    )
