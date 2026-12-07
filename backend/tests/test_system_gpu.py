from __future__ import annotations

from types import SimpleNamespace

import pytest

from kai_backend.tools import system_tools


def _completed(stdout: str, returncode: int = 0, stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_parses_nvidia_smi_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        system_tools.subprocess,
        "run",
        lambda *a, **k: _completed("NVIDIA GeForce RTX 4050, 37, 2048, 6144, 55\n"),
    )
    info = system_tools._collect_gpu_info()
    assert info["available"] is True
    gpu = info["gpus"][0]
    assert gpu == {
        "name": "NVIDIA GeForce RTX 4050",
        "utilization_percent": 37,
        "memory_used_mb": 2048,
        "memory_total_mb": 6144,
        "temperature_c": 55,
    }


def test_parses_multiple_gpus(monkeypatch: pytest.MonkeyPatch) -> None:
    stdout = "GPU A, 10, 100, 2000, 40\nGPU B, 90, 1900, 2000, 70\n"
    monkeypatch.setattr(system_tools.subprocess, "run", lambda *a, **k: _completed(stdout))
    info = system_tools._collect_gpu_info()
    assert [g["name"] for g in info["gpus"]] == ["GPU A", "GPU B"]


def test_missing_nvidia_smi_is_reported_not_faked(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a, **_k):
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(system_tools.subprocess, "run", boom)
    info = system_tools._collect_gpu_info()
    assert info["available"] is False
    assert "not installed" in info["reason"]


def test_failed_nvidia_smi_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        system_tools.subprocess,
        "run",
        lambda *a, **k: _completed("", returncode=9, stderr="driver mismatch"),
    )
    info = system_tools._collect_gpu_info()
    assert info["available"] is False
    assert "driver mismatch" in info["reason"]


def test_malformed_rows_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    stdout = "bad,row\nGPU A, 10, 100, 2000, 40\n"
    monkeypatch.setattr(system_tools.subprocess, "run", lambda *a, **k: _completed(stdout))
    info = system_tools._collect_gpu_info()
    assert info["available"] is True
    assert len(info["gpus"]) == 1


def test_system_info_includes_gpu_section(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system_tools, "_collect_gpu_info", lambda: {"available": False, "reason": "test"})
    info = system_tools.get_system_info()
    assert info["ok"] is True
    assert info["gpu"] == {"available": False, "reason": "test"}
