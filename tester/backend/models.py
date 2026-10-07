from typing import Literal

from pydantic import BaseModel, Field, model_validator

from tester.backend.risk_areas import RiskArea


class ElementTarget(BaseModel):
    role: str
    name: str


class BrowserAction(BaseModel):
    action: Literal[
        "click",
    "fill",
    "select",
    "press",
    "navigate",
    "stop",
    ]

    target: ElementTarget | None = None

    value: str | None = None

    key: str | None = None

    url: str | None = None

    reason: str = Field(
        description="Why this action is useful for testing"
    )


class RuntimeEvidence(BaseModel):
    kind: Literal[
        "http_error",
        "console_error",
        "request_failed",
        "page_error",
    ]

    message: str

    url: str | None = None

    status: int | None = None

    method: str | None = None


class Observation(BaseModel):
    step: int

    url: str

    title: str

    aria_snapshot: str

    screenshot_path: str

    evidence: list[RuntimeEvidence]

    form_controls: list[dict] = Field(default_factory=list)


class NavigationAttempt(BaseModel):
    number: int
    url_before: str
    url_after: str
    expected_url: str
    outcome: Literal["reached", "changed", "timeout", "http_error", "execution_error"]
    elapsed_ms: int
    main_document_status: int | None = None
    detail: str = ""


class NavigationVerification(BaseModel):
    status: Literal["verified", "flaky", "reproduced_failure", "inconclusive"]
    attempts: list[NavigationAttempt] = Field(default_factory=list)
    reason: str


class ActionResult(BaseModel):
    success: bool

    action: BrowserAction

    error: str | None = None

    navigation: NavigationVerification | None = None

class TestCharter(BaseModel):
    application_summary: str

    core_flows: list[str]

    risk_areas: list[str]


class PlannerDecision(BaseModel):
    charter: TestCharter

    next_action: BrowserAction

class BusinessRule(BaseModel):
    id: str
    text: str
    line: int
    source: Literal["user_text"] = "user_text"


class ExpectationSource(BaseModel):
    kind: Literal["user_rule", "observed_ui", "runtime_evidence", "general_expectation", "unspecified"] = "unspecified"
    rule_ids: list[str] = Field(default_factory=list)
    explanation: str = ""

    @model_validator(mode="after")
    def validate_references(self):
        if (self.kind == "user_rule") != bool(self.rule_ids):
            raise ValueError("Only user_rule expectations must reference one or more supplied rule IDs.")
        if len(self.rule_ids) != len(set(self.rule_ids)):
            raise ValueError("Rule references must be unique.")
        return self


class Finding(BaseModel):
    found: bool

    expectation_source: ExpectationSource = Field(default_factory=ExpectationSource)

    type: Literal[
        "bug",
        "improvement",
        "none",
    ]

    title: str | None = None

    severity: Literal[
        "critical",
        "high",
        "medium",
        "low",
        "none",
    ]

    confidence: Literal[
        "high",
        "medium",
        "low",
    ]

    issue_category: Literal[
    "validation",
    "navigation",
    "functional",
    "feedback",
    "usability",
    "accessibility",
    "other",
    "none",

    ]


    primary_function_worked: bool | None

    expected_behavior: str | None = None

    observed_behavior: str | None = None

    reasoning: str

    suggested_fix: str | None = None


class EvaluationResult(BaseModel):
    action_succeeded: bool

    hypothesis_result: Literal[
        "confirmed_issue",
        "no_issue",
        "inconclusive",
    ]

    finding: Finding

class TestStepRecord(BaseModel):
    step: int

    action: BrowserAction

    action_success: bool

    url_before: str

    url_after: str

    hypothesis_result: Literal[
        "confirmed_issue",
        "no_issue",
        "inconclusive",
    ]

    finding: Finding | None = None


class TestSessionState(BaseModel):
    application_url: str

    charter: TestCharter | None = None

    steps: list[TestStepRecord] = Field(
        default_factory=list
    )

    findings: list[Finding] = Field(
        default_factory=list
    )

class TestScenario(BaseModel):
    name: str

    expectation_source: ExpectationSource = Field(default_factory=ExpectationSource)

    risk_area: RiskArea

    hypothesis: str

    expected_behavior: str

    evaluation_focus: str

    actions: list[BrowserAction] = Field(
        min_length=0,
        max_length=8,
    )

    not_applicable_reason: str | None = None

    @model_validator(mode="after")
    def validate_applicability(self):
        if self.not_applicable_reason is not None:
            if not self.not_applicable_reason.strip() or self.actions:
                raise ValueError("An untested scenario needs a reason and no test actions.")
        elif not self.actions:
            raise ValueError("An applicable scenario needs at least one action.")
        return self


class ScenarioPlannerDecision(BaseModel):
    charter: TestCharter

    scenario: TestScenario | None = None

    entry_action: BrowserAction | None = None

    @model_validator(mode="after")
    def validate_decision(self):
        if (self.scenario is None) == (self.entry_action is None):
            raise ValueError("Return either a scenario or one discovery action.")
        if self.entry_action is not None:
            action = self.entry_action
            if action.action != "click" or not action.target or action.target.role != "link":
                raise ValueError("Discovery may only click an observed in-app link.")
        return self


class ActionTrace(BaseModel):
    action: BrowserAction

    success: bool

    error: str | None = None

    navigation: NavigationVerification | None = None

    url_after: str

    evidence: list[RuntimeEvidence] = Field(
        default_factory=list
    )

class ScenarioRecord(BaseModel):
    scenario_number: int

    assessment_source: ExpectationSource | None = None

    scenario: TestScenario

    hypothesis_result: Literal[
        "confirmed_issue",
        "no_issue",
        "inconclusive",
    ]

    finding: Finding | None = None

    status: Literal["completed", "inconclusive", "not_tested"] = "completed"

    outcome_reason: str | None = None

    discovery_actions: list[BrowserAction] = Field(default_factory=list)

    action_traces: list[ActionTrace] = Field(default_factory=list)

    discovery_traces: list[ActionTrace] = Field(default_factory=list)

    final_url: str | None = None

    final_screenshot_path: str | None = None

    runtime_evidence: list[
        RuntimeEvidence
    ] = Field(
        default_factory=list
    )


class ScenarioSessionState(BaseModel):
    application_url: str

    business_rules: list[BusinessRule] = Field(default_factory=list)

    artifact_dir: str | None = None

    charter: TestCharter | None = None

    scenarios: list[ScenarioRecord] = Field(
        default_factory=list
    )

    findings: list[Finding] = Field(
        default_factory=list
    )

    covered_risks: list[str] = Field(
        default_factory=list
    )

    def summary(self) -> dict[str, int]:
        return {
            "risks_assessed": len(self.scenarios),
            "scenarios_executed": sum(record.status != "not_tested" for record in self.scenarios),
            "risk_areas_covered": len(self.covered_risks),
            "not_tested": sum(record.status == "not_tested" for record in self.scenarios),
            "inconclusive": sum(record.status == "inconclusive" for record in self.scenarios),
            "bugs": sum(finding.type == "bug" for finding in self.findings),
            "improvements": sum(finding.type == "improvement" for finding in self.findings),
        }
