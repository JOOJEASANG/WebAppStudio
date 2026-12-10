from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def test_repeat_divider_and_save_summary_match_cut_geometry():
    result = subprocess.run(["node", "backend/tests/repeat_divider_summary.cjs"],
                            cwd=ROOT, capture_output=True, text=True, check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
