"""Lingua Desktop App — Lightweight native Windows WebView2 shell for the live Lingua workspace.

How live updates work:
- Lingua.exe lives right inside your project folder and launches `.venv\\Scripts\\python.exe -m uvicorn backend:app`
  directly from your live code (`backend.py`, `index.html`, `styles.css`, `js/`, `lingua_engine/`).
- Every code edit you make here — or every `git pull` update — takes effect immediately on next launch
  (or `F5` for frontend changes) without ever needing to rebuild `Lingua.exe`!
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("LINGUA_PORT", "8765"))
LOCAL_URL = f"http://{HOST}:{PORT}/"
HEALTH_URL = f"http://{HOST}:{PORT}/api/health"


def resolve_project_dir() -> Path:
    """Locate the live Lingua workspace next to Lingua.exe (or desktop_app.py)."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir, exe_dir.parent])
    else:
        candidates.append(Path(__file__).resolve().parent)
    candidates.append(Path.cwd())

    for cand in candidates:
        if (cand / "backend.py").exists() and (cand / ".venv" / "Scripts" / "python.exe").exists():
            return cand
    return candidates[0]


def show_error_box(title: str, message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
    except Exception:
        print(f"{title}: {message}", file=sys.stderr)


def is_server_healthy(timeout: float = 1.2) -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def start_backend(project_dir: Path) -> subprocess.Popen | None:
    if is_server_healthy(0.8):
        return None  # Already running (e.g. from dev session or another window)

    venv_python = project_dir / ".venv" / "Scripts" / "python.exe"
    if not venv_python.exists():
        show_error_box(
            "Lingua setup needed",
            f"Could not find Python virtual environment at:\n{venv_python}\n\n"
            "Make sure Lingua.exe stays inside your Lingua project folder.",
        )
        sys.exit(1)

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    log_dir = Path(os.environ.get("LOCALAPPDATA", str(project_dir))) / "Lingua"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = (log_dir / "backend.log").open("ab")

    proc = subprocess.Popen(
        [str(venv_python), "-m", "uvicorn", "backend:app", "--host", HOST, "--port", str(PORT)],
        cwd=str(project_dir),
        stdout=log_file,
        stderr=log_file,
        creationflags=creationflags,
    )
    return proc


def wait_for_backend(proc: subprocess.Popen | None, timeout_seconds: float = 25.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if is_server_healthy(1.0):
            return True
        if proc is not None and proc.poll() is not None:
            return False
        time.sleep(0.25)
    return False


def stop_backend(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=4)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def main() -> None:
    # Set crisp Windows AppUserModelID so Taskbar pinning uses Lingua.exe's icon properly
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Lingua.PolyglotReader.Desktop.1")
    except Exception:
        pass

    remote_url = os.environ.get("LINGUA_REMOTE_URL", "").strip()
    project_dir = resolve_project_dir()
    backend_proc: subprocess.Popen | None = None

    if remote_url:
        target_url = remote_url
    else:
        backend_proc = start_backend(project_dir)
        if not wait_for_backend(backend_proc):
            stop_backend(backend_proc)
            show_error_box(
                "Lingua could not start",
                "The local Lingua server failed to start on port 8765.\n"
                "Check %LOCALAPPDATA%\\Lingua\\backend.log for details.",
            )
            sys.exit(1)
        target_url = LOCAL_URL

    import webview

    storage_dir = Path(os.environ.get("LOCALAPPDATA", str(project_dir))) / "Lingua" / "webview_data"
    storage_dir.mkdir(parents=True, exist_ok=True)

    icon_path = project_dir / "assets" / "lingua.ico"
    window = webview.create_window(
        title="Lingua — Polyglot Book Reader",
        url=target_url,
        width=1360,
        height=880,
        min_size=(900, 620),
        background_color="#f6f4ef",
        text_select=True,
    )

    try:
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(storage_dir),
            icon=str(icon_path) if icon_path.exists() else None,
        )
    finally:
        stop_backend(backend_proc)


if __name__ == "__main__":
    main()
