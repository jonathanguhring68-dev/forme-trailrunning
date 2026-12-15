import json
import subprocess

import pytest

from strava_forme import coros_source


def _completed(stdout: str, returncode: int = 0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


def test_call_tool_unwraps_double_encoded_text():
    payload = {
        "content": [{"type": "text", "text": json.dumps("Sleep Overview\n========\n\n2026-12-14\nSleep Score: 80")}],
        "isError": False,
    }
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _completed(json.dumps(payload))

    text = coros_source.call_tool("querySleepOverview", {"days": 1}, runner=runner)

    assert text.startswith("Sleep Overview")
    assert calls[0][:4] == [coros_source.COROS_MCP_BIN, "call-tool", "--tool", "querySleepOverview"]
    assert json.loads(calls[0][calls[0].index("--arguments-json") + 1]) == {"days": 1}


def test_call_tool_puts_binary_dir_on_path_for_env_node():
    payload = {
        "content": [{"type": "text", "text": json.dumps("ok")}],
        "isError": False,
    }
    seen = {}

    def runner(command, **kwargs):
        seen.update(kwargs)
        return _completed(json.dumps(payload))

    coros_source.call_tool(
        "querySleepOverview", {}, binary="/opt/node/bin/coros-mcp", runner=runner
    )

    assert seen["env"]["PATH"].split(":")[0] == "/opt/node/bin"


def test_call_tool_raises_on_api_error_text():
    payload = {"content": [{"type": "text", "text": json.dumps("COROS API error: bad range")}], "isError": False}

    def runner(command, **kwargs):
        return _completed(json.dumps(payload))

    with pytest.raises(coros_source.CorosError, match="bad range"):
        coros_source.call_tool("queryTrainingSchedule", {}, runner=runner)


def test_call_tool_raises_on_process_failure_and_bad_json():
    def failing(command, **kwargs):
        return _completed("", returncode=2)

    with pytest.raises(coros_source.CorosError):
        coros_source.call_tool("queryUserInfo", {}, runner=failing)

    def garbage(command, **kwargs):
        return _completed("not json")

    with pytest.raises(coros_source.CorosError):
        coros_source.call_tool("queryUserInfo", {}, runner=garbage)
