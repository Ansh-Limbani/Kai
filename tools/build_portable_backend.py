from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def run(cmd: list[str], cwd: Path | None = None) -> str:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({' '.join(cmd)}):\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout.strip()


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    backend_src = project_root / "backend"
    out_dir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else (project_root / "src-tauri" / "resources" / "backend")

    run(["uv", "python", "install", "3.11"])
    py_exe = Path(run(["uv", "python", "find", "3.11"]).splitlines()[0].strip())
    py_root = py_exe.parent.parent if py_exe.parent.name == "bin" else py_exe.parent

    runtime_dir = out_dir / "runtime"
    if runtime_dir.exists():
        shutil.rmtree(runtime_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    skip_names = {"include", "libs", "__pycache__", "test", "idlelib", "ensurepip", "venv", "share"}
    shutil.copytree(
        py_root,
        runtime_dir,
        symlinks=True,
        ignore=lambda _d, names: [n for n in names if n in skip_names],
    )

    runtime_py = runtime_dir / ("python.exe" if os.name == "nt" else "bin/python3")
    if not runtime_py.exists():
        runtime_py = runtime_dir / "bin" / "python"
    if not runtime_py.exists():
        raise FileNotFoundError(f"Portable python binary missing in {runtime_dir}")

    for marker in runtime_dir.rglob("EXTERNALLY-MANAGED"):
        marker.unlink(missing_ok=True)

    run(["uv", "pip", "install", "--link-mode=copy", "--python", str(runtime_py), "--break-system-packages", str(backend_src)])

    if os.name == "nt":
        pywin32_sys = runtime_dir / "Lib" / "site-packages" / "pywin32_system32"
        if pywin32_sys.is_dir():
            for dll in pywin32_sys.glob("*.dll"):
                shutil.copy2(dll, runtime_dir / dll.name)

    pkg_dest = out_dir / "kai_backend"
    if pkg_dest.exists():
        shutil.rmtree(pkg_dest)
    shutil.copytree(
        backend_src / "kai_backend",
        pkg_dest,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    smoke_modules = [
        "fastapi",
        "uvicorn",
        "edge_tts",
        "pyttsx3",
        "speech_recognition",
        "PIL",
        "mss",
    ]
    # Vosk has no macOS wheels, so the macOS bundle intentionally omits it.
    if sys.platform != "darwin":
        smoke_modules.append("vosk")
    # Importing sounddevice starts PortAudio, which fails on headless Linux
    # runners without an audio server; check that the wheel is installed instead.
    smoke_code = (
        "import importlib.util\n"
        f"import {', '.join(smoke_modules)}\n"
        "assert importlib.util.find_spec('sounddevice'), 'sounddevice is not installed'\n"
        "import kai_backend.main\n"
        "print('PORTABLE_OK')\n"
    )

    env = {**os.environ, "PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1", "PYTHONPATH": str(out_dir)}
    out = subprocess.run(
        [
            str(runtime_py),
            "-c",
            smoke_code,
        ],
        cwd=str(out_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        raise RuntimeError(f"Portable backend smoke test failed:\n{out.stdout}\n{out.stderr}")
    print(f"Portable backend ready at {out_dir}: {out.stdout.strip()}")


if __name__ == "__main__":
    main()
