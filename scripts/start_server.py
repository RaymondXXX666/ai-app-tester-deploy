"""Initialize the mounted volume, then run the service as an unprivileged user."""
import os
import pwd
from pathlib import Path

if os.getuid() == 0:
    account = pwd.getpwnam("tester")
    data = Path(os.environ.get("DATA_DIR", "/data"))
    data.mkdir(parents=True, exist_ok=True)
    os.chown(data, account.pw_uid, account.pw_gid)
    os.setgroups([])
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)
    os.environ["HOME"] = account.pw_dir

os.execvp("python", ["python", "-m", "uvicorn", "tester.backend.api:app", "--host", "0.0.0.0",
                     "--port", os.environ.get("PORT", "8000"), "--workers", "1",
                     "--timeout-graceful-shutdown", "30"])
