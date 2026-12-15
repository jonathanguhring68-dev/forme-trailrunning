"""COROS MCP source: call the ``coros-mcp`` CLI and decode its responses.

The CLI answers with a double-encoded JSON envelope: the stdout is a JSON
object whose ``content[0].text`` is itself a JSON-encoded string. This module
only knows how to run the binary and unwrap that envelope; parsing the
decoded text belongs to the import layer.
"""

from __future__ import annotations

import json
import os
import subprocess

COROS_MCP_BIN = os.path.expanduser(
    os.environ.get("COROS_MCP_BIN") or "~/.local/node/bin/coros-mcp"
)


class CorosError(RuntimeError):
    """Raised when a COROS call fails or returns an undecodable response."""


def _truncate(text: str | None, limit: int = 500) -> str:
    return (text or "").strip()[:limit]


def call_tool(
    tool: str,
    arguments: dict | None = None,
    *,
    binary: str | None = None,
    timeout: float = 90.0,
    runner=subprocess.run,
) -> str:
    """Call ``tool`` through the coros-mcp CLI and return the decoded text.

    Raises :class:`CorosError` on process failure, on an MCP/API error
    response, and on any malformed envelope or JSON payload.
    """
    binary_path = os.path.expanduser(binary or COROS_MCP_BIN)
    command = [
        binary_path,
        "call-tool",
        "--tool",
        tool,
        "--arguments-json",
        json.dumps(arguments or {}),
    ]
    # coros-mcp starts with ``#!/usr/bin/env node``: its directory (which
    # also holds node) must be on PATH, notably under launchd where the
    # default PATH does not include it.
    env = dict(os.environ)
    bin_dir = os.path.dirname(binary_path)
    if bin_dir:
        existing_path = env.get("PATH", "")
        env["PATH"] = bin_dir + (os.pathsep + existing_path if existing_path else "")
    try:
        result = runner(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CorosError(f"COROS tool {tool} could not be run: {exc}") from exc

    if result.returncode != 0 or not (result.stdout or "").strip():
        detail = _truncate(result.stderr)
        message = f"COROS tool {tool} failed (exit {result.returncode})"
        if detail:
            message = f"{message}: {detail}"
        raise CorosError(message)

    try:
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict):
            raise CorosError(f"COROS tool {tool} returned a malformed response")

        if payload.get("isError") is True:
            detail = ""
            try:
                detail = payload["content"][0]["text"]
                if isinstance(detail, str) and detail.startswith('"'):
                    detail = json.loads(detail)
            except (KeyError, IndexError, TypeError, json.JSONDecodeError):
                detail = ""
            message = f"COROS tool {tool} returned an error"
            if detail:
                message = f"{message}: {detail}"
            raise CorosError(message)

        text = payload["content"][0]["text"]
        if not isinstance(text, str):
            raise CorosError(f"COROS tool {tool} returned a malformed response")
        if text.startswith('"'):
            text = json.loads(text)
        if not isinstance(text, str):
            raise CorosError(f"COROS tool {tool} returned a malformed response")
    except CorosError:
        raise
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        json.JSONDecodeError,
    ) as exc:
        raise CorosError(
            f"COROS tool {tool} returned a malformed response: {exc}"
        ) from exc

    if text.startswith("COROS API error:"):
        raise CorosError(text)
    return text
