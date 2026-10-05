"""The local connector only grants access to one explicit loopback origin."""
from urllib.parse import urlsplit


def local_origin(url):
    parsed = urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or
            parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or
            parsed.username or parsed.password or "\\" in url or
            any(ord(char) < 32 for char in url)):
        raise ValueError("Enter an HTTP(S) localhost, 127.0.0.1 or [::1] URL.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.scheme, parsed.hostname, port
