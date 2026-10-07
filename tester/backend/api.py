import asyncio
import logging
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from tester.backend.business_rules import parse_rules, rule_coverage, source_data
from tester.backend.models import BusinessRule

from tester.backend import settings
from tester.backend.access import COOKIE_NAME, SESSION_SECONDS, VISITOR_COOKIE, has_access, issue_session, validate_target, visitor_identity, matches_scope
from tester.backend.exploration_service import run_exploration
from tester.backend.reporter import write_report
from tester.backend.risk_areas import resolve_scope
from tester.backend.run_store import RunStore
from target_app.main import app as demo_app

logger = logging.getLogger(__name__)
RUNS = RunStore(settings.DATA_DIR / "runs.sqlite3")
LOGIN_ATTEMPTS = defaultdict(deque)
FRONTEND_DIR = settings.ROOT / "tester" / "frontend"


async def worker(queue):
    while True:
        run_id = await queue.get()
        try:
            run = RUNS[run_id]
            if run["status"] != "queued":
                continue
            await execute_background_run(run_id, run["target_url"], run["risk_areas"], run["total_scenarios"])
        finally:
            queue.task_done()


@asynccontextmanager
async def lifespan(app):
    settings.validate_deployment()
    app.state.queue = asyncio.Queue()
    for run_id, run in RUNS.pending():
        if run["status"] == "running" or run.get("browser_mode") == "local":
            for step in run.get("timeline", []):
                if step["status"] == "running":
                    step.update(status="failed", error="The service restarted before this step finished.")
            RUNS.update_run(run_id, status="failed", finished_at=time.time(), timeline=run.get("timeline", []), error="The service restarted during this test. Review any test records before starting another run.", message="Interrupted by service restart.")
        else:
            app.state.queue.put_nowait(run_id)
    task = asyncio.create_task(worker(app.state.queue))
    yield
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title="AI App Tester", version="0.2.0", lifespan=lifespan,
              docs_url=None if settings.PRODUCTION else "/docs",
              redoc_url=None if settings.PRODUCTION else "/redoc")


@app.middleware("http")
async def protect_access(request: Request, call_next):
    path = request.url.path
    visitor_cookie = None
    if settings.PUBLIC_TRIAL:
        identity, visitor_cookie = visitor_identity(request.cookies.get(VISITOR_COOKIE))
        request.state.visitor_id = identity
        if request.method == "POST" and request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Start a test from the tester website."}, status_code=403)
        match = re.fullmatch(r"/(?:api/tests|artifacts)/([a-f0-9]{32})(?:/.*)?", path)
        if match:
            run = RUNS.get(match[1])
            if not run or run.get("visitor_id") != identity:
                return JSONResponse({"detail": "Test run not found in this browser session."}, status_code=404)
    private = path.startswith(("/api/", "/artifacts/")) and path not in {
        "/api/health", "/api/config", "/api/login",
    }
    if private and not settings.PUBLIC_TRIAL and not has_access(request.cookies.get(COOKIE_NAME)):
        return JSONResponse({"detail": "Sign in with the deployment access code."}, status_code=401)
    response = await call_next(request)
    if visitor_cookie and path.startswith("/api/"):
        response.set_cookie(VISITOR_COOKIE, visitor_cookie, max_age=30*86400,
                            httponly=True, secure=settings.PRODUCTION, samesite="lax", path="/")
    if path.startswith(("/api/", "/artifacts/")):
        response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
app.mount("/demo", demo_app, name="demo")


@app.get("/")
async def frontend():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/config")
async def config(request: Request):
    used, total = RUNS.usage(request.state.visitor_id) if settings.PUBLIC_TRIAL else (0, 0)
    return {"authenticated": settings.PUBLIC_TRIAL or has_access(request.cookies.get(COOKIE_NAME)),
            "auth_required": not settings.PUBLIC_TRIAL and (bool(settings.ACCESS_KEY) or settings.PRODUCTION),
            "public_trial": settings.PUBLIC_TRIAL, "cloud": settings.PRODUCTION,
            "visitor_daily_limit": settings.VISITOR_DAILY_LIMIT,
            "site_daily_limit": settings.SITE_DAILY_LIMIT,
            "visitor_remaining": max(0, settings.VISITOR_DAILY_LIMIT - used),
            "site_remaining": max(0, settings.SITE_DAILY_LIMIT - total),
            "demo_available": True}


class LoginRequest(BaseModel):
    access_code: str = Field(min_length=1, max_length=512)


@app.post("/api/login")
async def login(request: Request, credentials: LoginRequest):
    # Bound unauthenticated attempts even when the frontend reverse proxy shares an IP.
    now = time.monotonic()
    peer = request.client.host if request.client else "unknown"
    attempts = LOGIN_ATTEMPTS[peer]
    while attempts and attempts[0] < now - 60:
        attempts.popleft()
    if len(attempts) >= 5:
        raise HTTPException(429, "Too many attempts. Try again in a minute.")
    attempts.append(now)
    if not settings.ACCESS_KEY or not secrets.compare_digest(credentials.access_code, settings.ACCESS_KEY):
        raise HTTPException(401, "Incorrect access code.")
    attempts.clear()
    response = JSONResponse({"authenticated": True})
    response.set_cookie(COOKIE_NAME, issue_session(), max_age=SESSION_SECONDS,
                        httponly=True, secure=settings.PRODUCTION, samesite="lax", path="/")
    return response


@app.post("/api/logout")
async def logout():
    response = JSONResponse({"authenticated": False})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@app.get("/artifacts/{run_id}/{filename}")
async def artifact(run_id: str, filename: str):
    if not re.fullmatch(r"[a-f0-9]{32}", run_id) or not re.fullmatch(r"(?:report\.(?:json|md)|step_[0-9]+\.png)", filename):
        raise HTTPException(404, "Artifact not found.")
    path = settings.ARTIFACT_ROOT / run_id / filename
    if not path.is_file():
        raise HTTPException(404, "Artifact not found.")
    return FileResponse(path)


def artifact_url(path):
    try:
        name = Path(path).resolve().relative_to(settings.ARTIFACT_ROOT.resolve()).as_posix()
    except ValueError:
        name = Path(path).name
    return f"/artifacts/{name}"


class TestRunRequest(BaseModel):
    url: str = Field(max_length=2048)
    risk_areas: list[str] | None = Field(default=None, max_length=7)
    max_scenarios: int | None = None
    business_rules: str = Field(default="", max_length=6000)

    @field_validator("business_rules")
    @classmethod
    def validate_business_rules(cls, value):
        parse_rules(value)
        return value


def prepare_run(request: TestRunRequest):
    target_url = request.url.strip()
    if target_url == "demo":
        target_url = settings.DEMO_URL
    try:
        target_url = validate_target(target_url)
        risks = resolve_scope(request.risk_areas, request.max_scenarios)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return target_url, risks, len(risks), len(risks)


def build_api_result(
    session,
    markdown_report: str,
    json_report: str,
):

    bugs = [
        finding
        for finding
        in session.findings
        if finding.type == "bug"
    ]

    improvements = [
        finding
        for finding
        in session.findings
        if (
            finding.type
            == "improvement"
        )
    ]

    findings = []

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

        elif (
            finding.type
            == "improvement"
        ):

            improvement_number += 1

            finding_id = (
                f"IMP-"
                f"{improvement_number:03d}"
            )

        else:

            finding_id = "INFO"

        screenshot_url = None

        if (
            record
            .final_screenshot_path
        ):

            screenshot_url = artifact_url(record.final_screenshot_path)

        findings.append(
            {
                "id":
                    finding_id,

                "title":
                    finding.title,

                "type":
                    finding.type,

                "severity":
                    finding.severity,

                "confidence":
                    finding.confidence,

                "risk_area":
                    record
                    .scenario
                    .risk_area,

                "issue_category":
                    finding
                    .issue_category,

                "primary_function_worked":
                    finding
                    .primary_function_worked,

                "expected_behavior":
                    finding
                    .expected_behavior,

                "observed_behavior":
                    finding
                    .observed_behavior,

                "reasoning":
                    finding.reasoning,

                "expectation_source": source_data(finding.expectation_source, session.business_rules),

                "suggested_fix":
                    finding
                    .suggested_fix,

                "reproduction_steps": [
                    action.model_dump()
                    for action
                    in (record.discovery_actions + record.scenario.actions)
                ],

                "runtime_evidence": [
                    evidence.model_dump()
                    for evidence
                    in record
                    .runtime_evidence
                ],

                "final_url":
                    record.final_url,

                "screenshot_url":
                    screenshot_url,
            }
        )

    return {
        "target_url":
            session.application_url,

        "summary": session.summary(),
        "business_rules": [rule.model_dump() for rule in session.business_rules],
        "rule_coverage": rule_coverage(session),
        "outcomes": [
            {
                "risk_area": record.scenario.risk_area,
                "status": record.status,
                "hypothesis_result": record.hypothesis_result,
                "reason": record.outcome_reason,
                "expectation_source": source_data(record.assessment_source or record.scenario.expectation_source, session.business_rules),
                "navigation_checks": [trace.navigation.model_dump() for trace in record.discovery_traces + record.action_traces if trace.navigation],
            }
            for record in session.scenarios
        ],

        "coverage":
            session.covered_risks,

        "findings":
            findings,

        "report": {
            "markdown": artifact_url(markdown_report),
            "json": artifact_url(json_report),
        },
    }

async def execute_background_run(run_id, target_url, risk_areas, max_scenarios):
    browser_options = {}
    async def progress_callback(event):
        run = RUNS[run_id]
        if event["event"] == "timeline_step":
            step = dict(event["step"])
            screenshot = step.pop("screenshot_path", None)
            if screenshot:
                # Only publish evidence from this run, never an arbitrary path/URL.
                path = Path(screenshot).resolve()
                if path.parent == (settings.ARTIFACT_ROOT / run_id).resolve() and re.fullmatch(r"step_[0-9]+\.png", path.name):
                    step["screenshot_url"] = artifact_url(path)
            timeline = run.setdefault("timeline", [])
            existing = next((index for index, item in enumerate(timeline) if item["id"] == step["id"]), None)
            if existing is not None:
                timeline[existing] = step
            elif len(timeline) < 256:
                timeline.append(step)
        elif event["event"] == "scenario_started":
            run.update(current_scenario=event["scenario_number"], current_risk_area=event["risk_area"],
                       message=f"Testing {event['risk_area'].replace('_', ' ')}...")
        elif event["event"] == "scenario_completed":
            run["completed_scenarios"] = event["scenario_number"]
            risk = event["risk_area"]
            if risk not in run["completed_risks"]:
                run["completed_risks"].append(risk)
            run["outcomes"][risk] = {"status": event.get("status", "completed"), "reason": event.get("reason")}
            run["message"] = f"Assessed {risk.replace('_', ' ')}"
        elif event["event"] == "run_completed":
            run["message"] = "Preparing final report..."
        RUNS[run_id] = run

    try:
        if RUNS[run_id].get("browser_mode") == "local":
            from tester.backend.local_bridge import browser_for_run
            browser_options["browser_session"] = browser_for_run(run_id, settings.ARTIFACT_ROOT / run_id)
        RUNS.update_run(run_id, status="running", started_at=time.time(), message="Starting browser...")
        session = await asyncio.wait_for(run_exploration(
            target_url=target_url, risk_areas=risk_areas, max_scenarios=max_scenarios,
            progress_callback=progress_callback, artifact_dir=settings.ARTIFACT_ROOT / run_id,
            business_rules=[BusinessRule.model_validate(rule) for rule in RUNS[run_id].get("business_rules", [])],
            **browser_options,
        ), timeout=settings.RUN_TIMEOUT_SECONDS)
        markdown_report, json_report = write_report(session)
        result = build_api_result(session, markdown_report, json_report)
        RUNS.update_run(run_id, status="completed", completed_scenarios=len(session.scenarios),
                        current_risk_area=None, message="Testing complete.", result=result)
    except asyncio.CancelledError:
        RUNS.update_run(run_id, status="failed", error="The service stopped during this test. Review created test records before retrying.", message="Test interrupted.")
        raise
    except TimeoutError:
        RUNS.update_run(run_id, status="failed", error="The test exceeded its time limit.", message="Test timed out.")
    except Exception as exc:
        logger.exception("Test run %s failed", run_id)
        error = f"Test failed ({type(exc).__name__}). Check backend logs." if settings.PRODUCTION else str(exc)
        RUNS.update_run(run_id, status="failed", message="Testing failed.", error=error)
    finally:
        run = RUNS[run_id]
        run["finished_at"] = time.time()
        for step in run.get("timeline", []):
            if step["status"] == "running":
                step.update(status="failed", error="The run stopped before this step finished.",
                            duration_seconds=round(time.time() - step["started_at"], 2))
        RUNS[run_id] = run
        if browser_options.get("browser_session"):
            await browser_options["browser_session"].close()


def enqueue_run(request, visitor_id=None, *, local=False):
    if local:
        from tester.backend.local_bridge import local_origin
        local_origin(request.url)
        target_url = request.url
        risks = resolve_scope(request.risk_areas, request.max_scenarios)
        total = len(risks)
    else:
        target_url, risks, limit, total = prepare_run(request)
    if len(RUNS.pending()) >= settings.MAX_PENDING_RUNS:
        raise HTTPException(429, "The tester is busy. Wait for an existing test to finish.")
    if settings.PUBLIC_TRIAL:
        if not visitor_id:
            raise HTTPException(400, "Open the tester website before starting a test.")
        if any(run.get("visitor_id") == visitor_id for _, run in RUNS.pending()):
            raise HTTPException(429, "Your current test is still running. Wait for it to finish.")
        try:
            RUNS.reserve_usage(visitor_id, settings.VISITOR_DAILY_LIMIT, settings.SITE_DAILY_LIMIT)
        except ValueError as exc:
            raise HTTPException(429, str(exc)) from exc
    run_id = uuid4().hex
    RUNS[run_id] = {
        "run_id": run_id, "target_url": target_url, "status": "queued",
        "visitor_id": visitor_id,
        "browser_mode": "local" if local else "cloud",
        "business_rules": [rule.model_dump() for rule in parse_rules(request.business_rules)],
        "total_scenarios": total, "completed_scenarios": 0, "risk_areas": risks,
        "completed_risks": [], "outcomes": {}, "current_scenario": None,
        "current_risk_area": None, "message": "Queued for testing...", "result": None, "error": None,
        "timeline": [], "created_at": time.time(), "started_at": None, "finished_at": None,
    }
    app.state.queue.put_nowait(run_id)
    return {"run_id": run_id, "status": "queued", "total_scenarios": total}


@app.post("/api/tests/start", status_code=202)
async def start_test(request: TestRunRequest, http_request: Request = None):
    return await enqueue_http_run(request, http_request)


async def enqueue_http_run(request, http_request):
    if settings.PRODUCTION and settings.PUBLIC_TRIAL:
        target, _, _, _ = prepare_run(request)
        if not matches_scope(target, settings.DEMO_URL):
            from tester.backend.public_network import validate_public_dns
            try:
                await validate_public_dns(target)
            except (ValueError, OSError, TimeoutError) as exc:
                raise HTTPException(400, "Use a reachable public website. Localhost, private networks and unsupported addresses cannot be tested from the cloud.") from exc
    visitor = getattr(http_request.state, "visitor_id", None) if http_request else None
    return enqueue_run(request, visitor)


@app.get("/api/tests/{run_id}")
async def get_test_status(run_id: str):
    try:
        return {key: value for key, value in RUNS[run_id].items() if key != "visitor_id"}
    except KeyError:
        raise HTTPException(404, "Test run not found.") from None


@app.post("/api/tests")
async def run_test(request: TestRunRequest, http_request: Request = None):
    run_id = (await enqueue_http_run(request, http_request))["run_id"]
    while True:
        run = RUNS[run_id]
        if run["status"] == "completed":
            return run["result"]
        if run["status"] == "failed":
            raise HTTPException(500, run["error"])
        await asyncio.sleep(0.5)


from tester.backend.local_bridge import install_routes
install_routes(app)
