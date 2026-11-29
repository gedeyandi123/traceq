"""Tests for scripts/verify.ps1 path-argument splitting (#474)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

VERIFY_PS1 = Path(__file__).resolve().parents[1] / "scripts" / "verify.ps1"


def test_verify_script_normalizes_test_and_db_paths() -> None:
    text = VERIFY_PS1.read_text(encoding="utf-8")
    assert "$TestPath = Split-PathArgs $TestPath" in text
    assert "$DbPath = Split-PathArgs $DbPath" in text


@pytest.mark.skipif(
    shutil.which("powershell") is None, reason="PowerShell is only required on Windows"
)
def test_split_path_args_splits_comma_separated_paths() -> None:
    cmd = f". '{VERIFY_PS1}'; (Split-PathArgs @('a.py,b.py', ' c.py , , d.py ')) -join '|'"
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == "a.py|b.py|c.py|d.py"
