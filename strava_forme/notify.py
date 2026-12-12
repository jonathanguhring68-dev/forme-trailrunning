"""Desktop / ntfy notifications for Strava Forme.

Never raises: notification delivery is best-effort and must not break the app.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import urllib.request


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _post_ntfy(url: str, title: str, body: str, click: str | None) -> None:
    try:
        payload = json.dumps(
            {"title": title, "message": body, "click": click}
        ).encode()
        req = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}
        )
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        return


def notify(title: str, body: str, url: str | None = None) -> None:
    """Send a local notification and optionally an ntfy push. Never raises."""
    try:
        notifier = shutil.which("terminal-notifier")
        if notifier:
            cmd = [notifier, "-title", title, "-message", body]
            if url:
                cmd.extend(["-open", url])
            subprocess.run(cmd, check=False, timeout=10)
        else:
            script = (
                f'display notification "{_escape(body)}" '
                f'with title "{_escape(title)}"'
            )
            subprocess.run(["osascript", "-e", script], check=False, timeout=10)
    except Exception:
        pass

    ntfy_url = os.environ.get("STRAVA_FORME_NTFY_URL")
    if ntfy_url:
        try:
            thread = threading.Thread(
                target=_post_ntfy,
                args=(ntfy_url, title, body, url),
                daemon=True,
            )
            thread.start()
        except Exception:
            pass
