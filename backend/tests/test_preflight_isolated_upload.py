from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def test_concurrent_preflight_requests_use_independent_sources():
    result = subprocess.run(["node", "backend/tests/preflight_isolated_upload.cjs"],
                            cwd=ROOT, capture_output=True, text=True, check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
