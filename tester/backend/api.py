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
from pydantic import BaseModel, Field

from tester.backend import settings
from tester.backend.access import COOKIE_NAME, SESSION_SECONDS, has_access, issue_session, validate_target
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
            await execute_background_run(run_id, run["target_url"], run["risk_areas"], run["total_scenarios"])
        finally:
            queue.task_done()


@asynccontextmanager
async def lifespan(app):
    settings.validate_deployment()
    app.state.queue = asyncio.Queue()
    for run_id, run in RUNS.pending():
        if run["status"] == "running":
            RUNS.update_run(run_id, status="failed", error="The service restarted during this test. Review any test records before starting another run.", message="Interrupted by service restart.")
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
    private = path.startswith(("/api/", "/artifacts/")) and path not in {
        "/api/health", "/api/config", "/api/login",
    }
    if private and not has_access(request.cookies.get(COOKIE_NAME)):
        return JSONResponse({"detail": "Sign in with the deployment access code."}, status_code=401)
    response = await call_next(request)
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
    return {"authenticated": has_access(request.cookies.get(COOKIE_NAME)),
            "auth_required": bool(settings.ACCESS_KEY) or settings.PRODUCTION,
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
        name = Path(path).resolve().relative_to(settings.ARTIFACT_ROOT).as_posix()
    except ValueError:
        name = Path(path).name
    return f"/artifacts/{name}"


class TestRunRequest(BaseModel):
    url: str = Field(max_length=2048)
    risk_areas: list[str] | None = Field(default=None, max_length=7)
    max_scenarios: int | None = None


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
        "outcomes": [
            {
                "risk_area": record.scenario.risk_area,
                "status": record.status,
                "hypothesis_result": record.hypothesis_result,
                "reason": record.outcome_reason,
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
    async def progress_callback(event):
        run = RUNS[run_id]
        if event["event"] == "scenario_started":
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
        RUNS.update_run(run_id, status="running", message="Starting browser...")
        session = await asyncio.wait_for(run_exploration(
            target_url=target_url, risk_areas=risk_areas, max_scenarios=max_scenarios,
            progress_callback=progress_callback, artifact_dir=settings.ARTIFACT_ROOT / run_id,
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


def enqueue_run(request):
    target_url, risks, limit, total = prepare_run(request)
    if len(RUNS.pending()) >= settings.MAX_PENDING_RUNS:
        raise HTTPException(429, "The tester is busy. Wait for an existing test to finish.")
    run_id = uuid4().hex
    RUNS[run_id] = {
        "run_id": run_id, "target_url": target_url, "status": "queued",
        "total_scenarios": total, "completed_scenarios": 0, "risk_areas": risks,
        "completed_risks": [], "outcomes": {}, "current_scenario": None,
        "current_risk_area": None, "message": "Queued for testing...", "result": None, "error": None,
    }
    app.state.queue.put_nowait(run_id)
    return {"run_id": run_id, "status": "queued", "total_scenarios": total}


@app.post("/api/tests/start", status_code=202)
async def start_test(request: TestRunRequest):
    return enqueue_run(request)


@app.get("/api/tests/{run_id}")
async def get_test_status(run_id: str):
    try:
        return RUNS[run_id]
    except KeyError:
        raise HTTPException(404, "Test run not found.") from None


@app.post("/api/tests")
async def run_test(request: TestRunRequest):
    run_id = enqueue_run(request)["run_id"]
    while True:
        run = RUNS[run_id]
        if run["status"] == "completed":
            return run["result"]
        if run["status"] == "failed":
            raise HTTPException(500, run["error"])
        await asyncio.sleep(0.5)
