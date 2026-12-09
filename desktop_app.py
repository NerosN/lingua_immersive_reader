"""Lingua Desktop App — Native Windows WebView2 launcher.

Supports two modes automatically:
1. Standalone portable bundle (no local `.venv`): runs the embedded FastAPI backend in-process.
2. Dev workspace mode (next to `.venv/Scripts/python.exe`): runs live workspace code via `.venv`.
"""
from __future__ import annotations

import ctypes
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("LINGUA_PORT", "8765"))


def resolve_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def is_dev_workspace(app_dir: Path) -> bool:
    return (app_dir / "backend.py").exists() and (app_dir / ".venv" / "Scripts" / "python.exe").exists()


def show_error_box(title: str, message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
    except Exception:
        print(f"{title}: {message}", file=sys.stderr)


def is_server_healthy(port: int, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def pick_port(preferred: int = DEFAULT_PORT) -> int:
    if is_server_healthy(preferred, 0.5):
        return preferred
    for port in (preferred, preferred + 1, preferred + 2, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return int(s.getsockname()[1])
            except OSError:
                continue
    return preferred


def start_dev_subprocess(app_dir: Path, port: int) -> subprocess.Popen | None:
    if is_server_healthy(port, 0.8):
        return None
    venv_python = app_dir / ".venv" / "Scripts" / "python.exe"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    log_dir = Path(os.environ.get("LOCALAPPDATA", str(app_dir))) / "Lingua"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = (log_dir / "backend.log").open("ab")
    return subprocess.Popen(
        [str(venv_python), "-m", "uvicorn", "backend:app", "--host", HOST, "--port", str(port)],
        cwd=str(app_dir),
        stdout=log_file,
        stderr=log_file,
        creationflags=creationflags,
    )


def start_embedded_server(app_dir: Path, port: int):
    """Run FastAPI + Uvicorn in-process inside a daemon thread (used by standalone portable builds)."""
    log_dir = Path(os.environ.get("LOCALAPPDATA", str(app_dir))) / "Lingua"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(log_dir / "backend.log"),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    import uvicorn
    import backend as lingua_backend

    config = uvicorn.Config(
        lingua_backend.app,
        host=HOST,
        port=port,
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="lingua-uvicorn", daemon=True)
    thread.start()
    return server, thread


def wait_for_backend(port: int, proc: subprocess.Popen | None = None, timeout_seconds: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if is_server_healthy(port, 1.0):
            return True
        if proc is not None and proc.poll() is not None:
            return False
        time.sleep(0.25)
    return False


def stop_backend(proc: subprocess.Popen | None, embedded_server=None) -> None:
    if embedded_server is not None:
        try:
            embedded_server.should_exit = True
        except Exception:
            pass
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
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Lingua.PolyglotReader.Desktop.1")
    except Exception:
        pass

    server_only = "--server-only" in sys.argv
    app_dir = resolve_app_dir()
    remote_url = os.environ.get("LINGUA_REMOTE_URL", "").strip()
    port = pick_port(DEFAULT_PORT)

    backend_proc: subprocess.Popen | None = None
    embedded_server = None
    embedded_thread = None

    if remote_url:
        target_url = remote_url
    else:
        if is_server_healthy(port, 0.5):
            target_url = f"http://{HOST}:{port}/"
        elif is_dev_workspace(app_dir):
            backend_proc = start_dev_subprocess(app_dir, port)
            if not wait_for_backend(port, backend_proc):
                stop_backend(backend_proc)
                show_error_box(
                    "Lingua could not start",
                    f"The local Lingua server failed to start on port {port}.\n"
                    "Check %LOCALAPPDATA%\\Lingua\\backend.log for details.",
                )
                sys.exit(1)
            target_url = f"http://{HOST}:{port}/"
        else:
            embedded_server, embedded_thread = start_embedded_server(app_dir, port)
            if not wait_for_backend(port, timeout_seconds=35.0):
                stop_backend(None, embedded_server)
                show_error_box(
                    "Lingua could not start",
                    f"The embedded Lingua server failed to start on port {port}.\n"
                    "Check %LOCALAPPDATA%\\Lingua\\backend.log for details.",
                )
                sys.exit(1)
            target_url = f"http://{HOST}:{port}/"

    if server_only:
        print(f"LINGUA_READY {target_url}", flush=True)
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            stop_backend(backend_proc, embedded_server)
            return

    storage_dir = Path(os.environ.get("LOCALAPPDATA", str(app_dir))) / "Lingua" / "webview_data"
    storage_dir.mkdir(parents=True, exist_ok=True)
    icon_path = app_dir / "assets" / "lingua.ico"

    try:
        import webview

        webview.create_window(
            title="Lingua — Polyglot Book Reader",
            url=target_url,
            width=1360,
            height=880,
            min_size=(900, 620),
            background_color="#f6f4ef",
            text_select=True,
        )
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(storage_dir),
            icon=str(icon_path) if icon_path.exists() else None,
        )
    except Exception:
        # Fallback to the default browser if WebView2 isn't installed
        webbrowser.open(target_url)
        if embedded_thread is not None:
            try:
                embedded_thread.join()
            except KeyboardInterrupt:
                pass
    finally:
        stop_backend(backend_proc, embedded_server)


if __name__ == "__main__":
    main()
