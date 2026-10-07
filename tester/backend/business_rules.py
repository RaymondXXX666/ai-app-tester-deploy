"""Preserve user rules and resolve model citations against the submitted text."""
import re

from tester.backend.models import BusinessRule


RULE_MARKER = re.compile(r"^(?:(?:[•●▪*\-]|[0-9]+[.)])\s+|[0-9]+、\s*)")


def parse_rules(text: str) -> list[BusinessRule]:
    if len(text) > 6000:
        raise ValueError("Business rules must be 6,000 characters or fewer.")
    lines = text.splitlines()
    # In a pasted list, line breaks inside an item are part of that rule.
    # Preserve the original text (including markers) and its starting line.
    listed = any(RULE_MARKER.match(value.strip()) for value in lines)
    groups = []
    for line, value in enumerate(lines, 1):
        if not value.strip():
            if listed and groups:
                groups[-1][1].append(value)
            continue
        if not listed or not groups or RULE_MARKER.match(value.strip()):
            groups.append((line, [value]))
        else:
            groups[-1][1].append(value)
    rules = [BusinessRule(id=f"R{index}", text="\n".join(values).strip(), line=line)
             for index, (line, values) in enumerate(groups, 1)]
    if len(rules) > 20:
        raise ValueError("Enter at most 20 rules. Use one list item per rule, or one rule per line without a list.")
    return rules


def validate_source(source, rules):
    known = {rule.id for rule in rules}
    if any(identifier not in known for identifier in source.rule_ids):
        raise ValueError("The AI cited a business rule that was not supplied.")


def source_data(source, rules):
    validate_source(source, rules)
    selected = set(source.rule_ids)
    return {**source.model_dump(), "rules": [rule.model_dump() for rule in rules if rule.id in selected]}


def source_description(source, rules):
    data = source_data(source, rules)
    labels = {"user_rule": "User-provided business rule", "observed_ui": "Observed page constraint",
              "runtime_evidence": "Runtime evidence", "general_expectation": "General expectation (inferred)",
              "unspecified": "Not recorded (legacy result)"}
    lines = [labels[source.kind]]
    lines.extend(f'{rule["id"]} — input line {rule["line"]}: {rule["text"]}' for rule in data["rules"])
    if source.explanation:
        lines.append(source.explanation)
    return "\n".join(lines)


def rule_coverage(session):
    """An assessment is a sampled scenario, never proof that a whole rule passes."""
    results = []
    for rule in session.business_rules:
        records = [record for record in session.scenarios if rule.id in (record.assessment_source or record.scenario.expectation_source).rule_ids]
        completed = [record for record in records if record.status == "completed"]
        status = "assessed" if completed else "inconclusive" if any(record.status == "inconclusive" for record in records) else "not_tested"
        results.append({**rule.model_dump(), "status": status, "assessments": [
            {"scenario_number": r.scenario_number, "name": r.scenario.name,
             "expected_behavior": r.scenario.expected_behavior, "status": r.status,
             "hypothesis_result": r.hypothesis_result, "reason": r.outcome_reason}
            for r in records
        ]})
    return results
