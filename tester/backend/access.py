"""Access sessions and an explicit target allow-list for a private demo service."""
import hashlib
import hmac
import secrets
import time
from urllib.parse import unquote, urlsplit

from tester.backend import settings

COOKIE_NAME = "tester_session"
SESSION_SECONDS = 8 * 60 * 60


def issue_session():
    value = f"{int(time.time())}.{secrets.token_hex(16)}"
    signature = hmac.new(settings.ACCESS_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()
    return f"{value}.{signature}"


def has_access(cookie):
    if not settings.ACCESS_KEY:
        return not settings.PRODUCTION
    if not cookie:
        return False
    try:
        timestamp, nonce, signature = cookie.split(".")
        age = time.time() - int(timestamp)
        if not 0 <= age <= SESSION_SECONDS:
            return False
        expected = hmac.new(settings.ACCESS_KEY.encode(), f"{timestamp}.{nonce}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)
    except (ValueError, TypeError):
        return False


def matches_scope(url, base):
    try:
        target, scope = urlsplit(url), urlsplit(base)
        if target.username or target.password or target.scheme not in {"http", "https"}:
            return False
        origin = lambda value: (value.scheme, value.hostname, value.port or (443 if value.scheme == "https" else 80))
        if origin(target) != origin(scope):
            return False
        path = unquote(target.path)
        if "\\" in path or any(part in {".", ".."} for part in path.split("/")):
            return False
        prefix = scope.path.rstrip("/")
        return not prefix or path == prefix or path.startswith(prefix + "/")
    except ValueError:
        return False


def allowed_url(url):
    if not settings.PRODUCTION:
        return True
    return any(matches_scope(url, base) for base in (settings.DEMO_URL, *settings.ALLOWED_TARGET_URLS))


def validate_target(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Use an HTTP or HTTPS URL without embedded credentials.")
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Use a valid HTTP or HTTPS URL without embedded credentials.") from exc
    if not allowed_url(url):
        raise ValueError("This URL is not enabled for this deployment. Use the built-in demo or ask the owner to enable the target.")
    return url
