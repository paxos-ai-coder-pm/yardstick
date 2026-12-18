"""Runs model-written Python and its unit tests in a throwaway Docker container.

The container has no network, limited CPU, memory and processes, a read-only
root filesystem and a hard time limit. The code goes in as a base64 argument,
so nothing on the host is mounted.
"""

from __future__ import annotations

import asyncio
import base64
import json

from ..config import get_settings
from .graders import GradeResult, code_blocks

HARNESS = r'''
import json, sys, signal
MARK = {mark!r}
src = {src!r}
tests = {tests!r}
results = []
ns = {{}}
try:
    exec(compile(src, "solution.py", "exec"), ns)
except Exception as e:
    print(MARK + json.dumps({{"load_error": f"{{type(e).__name__}}: {{e}}"}}))
    sys.exit(0)
for t in tests:
    def _alarm(*a):
        raise TimeoutError("test timed out")
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(3)
    try:
        exec(t, dict(ns))
        results.append({{"test": t, "passed": True}})
    except Exception as e:
        results.append({{"test": t, "passed": False, "error": f"{{type(e).__name__}}: {{e}}"[:300]}})
    finally:
        signal.alarm(0)
print(MARK + json.dumps({{"results": results}}))
'''


# The harness prefixes its result line with this, so ordinary output from the solution can't be read as results.
RESULT_MARK = "@@YARDSTICK-RESULT@@"


def _parse_result(raw: str) -> dict:
    """The harness's last marked line, or the container wrapper's own timeout/load-error line."""
    lines = (raw or "").strip().splitlines()
    marked = [ln[len(RESULT_MARK):] for ln in lines if ln.startswith(RESULT_MARK)]
    if marked:
        return json.loads(marked[-1])
    data = json.loads(lines[-1])  # IndexError / JSONDecodeError when there is nothing usable
    if not isinstance(data, dict) or not ({"timeout", "load_error"} & set(data)):
        raise json.JSONDecodeError("no marked result line", raw or "", 0)
    return data


class SandboxUnavailable(Exception):
    pass


def _run_container(script: str, timeout_s: int) -> str:
    try:
        import docker  # type: ignore
        from docker.errors import DockerException  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise SandboxUnavailable("docker package not installed") from e
    try:
        client = docker.from_env()
        client.ping()
        os_type = client.info().get("OSType")
    except DockerException as e:
        raise SandboxUnavailable(f"Docker is not reachable: {e}") from e
    if os_type != "linux":
        raise SandboxUnavailable(f"Docker is running {os_type} containers; the sandbox needs Linux containers")

    image = get_settings().sandbox_image
    try:
        client.images.get(image)
    except DockerException:
        try:
            client.images.pull(image)
        except DockerException as e:
            raise SandboxUnavailable(f"Couldn't get the sandbox image {image}: {e}") from e
    encoded = base64.b64encode(script.encode()).decode()
    container = client.containers.run(
        image,
        ["python", "-c", f"import base64;exec(base64.b64decode('{encoded}'))"],
        detach=True,
        network_disabled=True,
        mem_limit="256m",
        nano_cpus=1_000_000_000,
        pids_limit=64,
        read_only=True,
        security_opt=["no-new-privileges"],
        cap_drop=["ALL"],
        user="65534:65534",
    )
    try:
        status = container.wait(timeout=timeout_s)
        logs = container.logs(stdout=True, stderr=False).decode(errors="replace")
        if status.get("StatusCode") not in (0, None):
            err = container.logs(stdout=False, stderr=True).decode(errors="replace")
            return json.dumps({"load_error": f"exit {status.get('StatusCode')}: {err[-500:]}"})
        return logs
    except Exception as e:  # timeout from requests
        return json.dumps({"timeout": str(e)[:200]})
    finally:
        try:
            container.remove(force=True)
        except Exception:  # noqa: BLE001
            pass


async def unit_tests(output: str, cfg: dict, timeout_s: int = 30) -> GradeResult:
    blocks = code_blocks(output, "python")
    if not blocks:
        return GradeResult("unit_tests", 0.0, False, {"error": "No python code block found"}, "invalid_output_format")
    src = max(blocks, key=len)
    script = HARNESS.format(mark=RESULT_MARK, src=src, tests=cfg["tests"])
    try:
        raw = await asyncio.to_thread(_run_container, script, timeout_s)
    except SandboxUnavailable as e:
        return GradeResult("unit_tests", 0.0, False, {"error": str(e)}, "tool_execution_failure")
    try:
        data = _parse_result(raw)
    except (json.JSONDecodeError, IndexError):
        return GradeResult("unit_tests", 0.0, False, {"error": f"Unreadable sandbox output: {raw[-300:]}"},
                           "tool_execution_failure")
    if "timeout" in data:
        return GradeResult("unit_tests", 0.0, False, {"error": "Sandbox time limit reached"}, "timeout")
    if "load_error" in data:
        return GradeResult("unit_tests", 0.0, False, {"error": data["load_error"]}, "failed_acceptance_criteria")
    results = data.get("results")
    tests = list(cfg.get("tests") or [])
    # One result per test, in order, for exactly the tests asked: an empty or partial list (or one the
    # solution printed itself) is not a pass.
    if (not tests or not isinstance(results, list) or len(results) != len(tests)
            or any(not isinstance(r, dict) or r.get("test") != t or not isinstance(r.get("passed"), bool)
                   for r, t in zip(results, tests))):
        return GradeResult("unit_tests", 0.0, False, {"error": "The sandbox didn't report one result per test",
                                                      "expected_tests": len(tests)}, "tool_execution_failure")
    passed = sum(r["passed"] for r in results)
    score = passed / len(results)
    ok = passed == len(results)
    return GradeResult("unit_tests", score, ok, {"passed": passed, "total": len(results), "results": results},
                       None if ok else "failed_acceptance_criteria")
