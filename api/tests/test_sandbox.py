"""Docker sandbox tests. Skipped when Docker isn't running."""

import pytest

from app.evaluation.sandbox import unit_tests


def docker_up() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not docker_up(), reason="Docker is not running")


async def test_passing_code():
    r = await unit_tests("```python\ndef f(x):\n    return x * 2\n```", {"tests": ["assert f(2) == 4"]})
    assert r.passed


async def test_network_is_blocked():
    code = "```python\nimport urllib.request\ndef f():\n    return urllib.request.urlopen('http://example.com', timeout=3).status\n```"
    r = await unit_tests(code, {"tests": ["assert f() == 200"]})
    assert not r.passed


async def test_infinite_loop_is_stopped():
    r = await unit_tests("```python\ndef f():\n    while True:\n        pass\n```", {"tests": ["f()"]}, timeout_s=20)
    assert not r.passed


async def test_missing_code_block():
    r = await unit_tests("no code here", {"tests": ["assert True"]})
    assert r.failure_type == "invalid_output_format"
