"""Gunicorn settings, auto-loaded from the working directory by any `gunicorn` command.

Lets a bare `gunicorn app:app` (Render's default start command) run the app correctly:
bind to $PORT, run one-time setup, and supervise the knowledge-ingestion worker.
docker_entrypoint.py does its own setup and sets RAG_SUPERVISED=1 to skip the hooks here.
"""

import os
import subprocess
import sys
from pathlib import Path

bind = f"0.0.0.0:{os.environ.get('PORT', '7860')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
timeout = 120

_SUPERVISED = os.environ.get("RAG_SUPERVISED") == "1"
_worker_proc = None


def _manage(*args):
    subprocess.run([sys.executable, "manage.py", *args], check=True)


def when_ready(server):
    """Runs in the master after the port is bound (so Render's port scan passes), before workers boot."""
    global _worker_proc
    if _SUPERVISED:
        return
    _manage("migrate", "--noinput")
    _manage("createcachetable")
    _manage("collectstatic", "--noinput")

    from config import CHROMA_DIR

    if not Path(CHROMA_DIR).is_dir() or not any(Path(CHROMA_DIR).iterdir()):
        server.log.info("Vector stores missing; building them (first boot can take a few minutes)")
        subprocess.run([sys.executable, "-m", "ingestion.build_vectorstores"], check=True)

    _worker_proc = subprocess.Popen([sys.executable, "manage.py", "process_knowledge_jobs"])


def on_exit(server):
    if _worker_proc and _worker_proc.poll() is None:
        _worker_proc.terminate()
        try:
            _worker_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _worker_proc.kill()
