"""Deployment settings; secrets are read only on the server."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
ROOT = Path(__file__).resolve().parents[2]
PRODUCTION = os.getenv("APP_ENV", "development") == "production"
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT / "artifacts" / "server-data"))).resolve()
ARTIFACT_ROOT = DATA_DIR / "artifacts"
ACCESS_KEY = os.getenv("APP_ACCESS_KEY", "")
PUBLIC_TRIAL = os.getenv("PUBLIC_TRIAL", "false").lower() == "true"
VISITOR_DAILY_LIMIT = int(os.getenv("VISITOR_DAILY_LIMIT", "3"))
SITE_DAILY_LIMIT = int(os.getenv("SITE_DAILY_LIMIT", "20"))
RUN_TIMEOUT_SECONDS = int(os.getenv("RUN_TIMEOUT_SECONDS", "900"))
MAX_PENDING_RUNS = int(os.getenv("MAX_PENDING_RUNS", "3"))
DEMO_URL = f"http://127.0.0.1:{os.getenv('PORT', '8000')}/demo/"
ALLOWED_TARGET_URLS = tuple(filter(None, (url.strip() for url in os.getenv("ALLOWED_TARGET_URLS", "").split(","))))


def validate_deployment():
    if PRODUCTION and len(ACCESS_KEY) < 32:
        raise RuntimeError("Production requires APP_ACCESS_KEY with at least 32 characters.")
    if PRODUCTION and not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("Production requires OPENAI_API_KEY.")
    if min(MAX_PENDING_RUNS, RUN_TIMEOUT_SECONDS, VISITOR_DAILY_LIMIT, SITE_DAILY_LIMIT) < 1:
        raise RuntimeError("Run limits must be positive.")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
