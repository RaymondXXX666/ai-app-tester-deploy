"""Shared, application-independent testing scope."""

from typing import Literal, get_args


RiskArea = Literal[
    "navigation",
    "form_submission",
    "required_fields",
    "input_validation",
    "selection_controls",
    "feedback",
    "static_assets",
]

ALLOWED_RISK_AREAS = frozenset(get_args(RiskArea))
DEFAULT_RISK_AREAS = tuple(
    risk for risk in get_args(RiskArea) if risk != "static_assets"
)

RISK_GUIDANCE = {
    "navigation": "Follow a visible in-app link and check that its destination works.",
    "form_submission": "Identify a visible form's purpose and exercise its normal happy path with valid test data.",
    "required_fields": "Leave ONE visibly required or essential field blank, keep other inputs valid, and submit. Explain the evidence for treating that field as required.",
    "input_validation": "Probe ONE format, numeric, date, or length boundary supported by the UI. Use visible constraints and context; do not invent business thresholds or assume that all dates must be in the future.",
    "selection_controls": "Exercise a visible dropdown, radio button, or checkbox using an actual displayed choice and check the resulting state. Plain text, date, and number inputs are not choice controls; report this risk as untested when none is observed.",
    "feedback": "Complete a valid user interaction and assess whether success or failure is understandable. If the function works, weak feedback is an improvement, not a functional bug.",
    "static_assets": "Inspect visible assets and related runtime failures. Do not infer visual defects from text alone or invent missing assets.",
}


def resolve_scope(risk_areas=None, max_scenarios=None):
    """Validate once for HTTP and command-line entry points."""
    risks = list(dict.fromkeys(DEFAULT_RISK_AREAS if risk_areas is None else risk_areas))
    if not risks:
        raise ValueError("Select at least one risk area.")
    invalid = [risk for risk in risks if risk not in ALLOWED_RISK_AREAS]
    if invalid:
        raise ValueError("Unsupported risk areas: " + ", ".join(invalid))
    limit = len(risks) if max_scenarios is None else max_scenarios
    if limit < 1:
        raise ValueError("max_scenarios must be at least 1.")
    return risks[:limit]
