"""Exchange and refresh Threads user tokens without printing their values."""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def read_secret(path: Path) -> str:
    """Read a nonempty token or app secret from a local private file."""
    value = path.expanduser().read_text(encoding="utf-8").strip()
    if not value:
        raise ValueError("A credential file is empty")
    return value


def exchange_short_token(token: str, app_secret: str) -> dict[str, object]:
    """Exchange a valid short-lived Threads token for a long-lived token."""
    query = urllib.parse.urlencode({"grant_type": "th_exchange_token", "client_secret": app_secret, "access_token": token})
    request = urllib.request.Request(f"https://graph.threads.net/access_token?{query}")
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)


def refresh_long_token(token: str) -> dict[str, object]:
    """Refresh a long-lived Threads token while it remains valid."""
    query = urllib.parse.urlencode({"grant_type": "th_refresh_token", "access_token": token})
    request = urllib.request.Request(f"https://graph.threads.net/refresh_access_token?{query}")
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)


def replace_token(path: Path, token: str) -> None:
    """Atomically write the new token with owner-only file permissions."""
    destination = path.expanduser()
    temporary = destination.with_name(destination.name + ".new")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(token + "\n")
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def main() -> int:
    """Run exchange or refresh using credential files outside the repository."""
    parser = argparse.ArgumentParser(description="Exchange or refresh a Threads user token")
    parser.add_argument("action", choices=("exchange", "refresh"))
    parser.add_argument("--token-file", type=Path, default=Path(os.getenv("THREADS_TOKEN_FILE", str(Path.home() / ".config" / "social-trend-detector" / "threads_access_token"))))
    parser.add_argument("--app-secret-file", type=Path, help="Required for exchange; Threads App Secret, not the Facebook App Secret")
    arguments = parser.parse_args()
    if arguments.action == "exchange" and arguments.app_secret_file is None:
        parser.error("exchange requires --app-secret-file")
    try:
        token = read_secret(arguments.token_file)
        if arguments.action == "exchange":
            payload = exchange_short_token(token, read_secret(arguments.app_secret_file))
        else:
            payload = refresh_long_token(token)
        new_token = payload.get("access_token")
        if not isinstance(new_token, str) or not new_token:
            raise ValueError("Meta response did not include an access token")
        replace_token(arguments.token_file, new_token)
        print(f"Saved {arguments.action} token; expires_in={payload.get('expires_in', 'unknown')} seconds")
        return 0
    except (OSError, ValueError, urllib.error.URLError) as error:
        message = f"{type(error).__name__}"
        if isinstance(error, urllib.error.HTTPError):
            try:
                payload = json.load(error)
                message = payload.get("error", {}).get("message", message)
            except (ValueError, AttributeError):
                pass
        print(f"Token operation failed: {message}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
