import os
import sys
import threading

from django.apps import AppConfig
from django.contrib.auth.apps import AuthConfig

# Commands that shouldn't trigger the model warm-up.
_SKIP_COMMANDS = {
    "migrate",
    "makemigrations",
    "collectstatic",
    "createsuperuser",
    "shell",
    "test",
    "check",
    "process_knowledge_jobs",
    "export_feedback_eval",
}


class ChatConfig(AppConfig):
    default = True  # apps.py also defines PeopleAuthConfig; this is the config for 'chat'
    name = 'chat'
    verbose_name = 'Employee Assistant'

    def ready(self):
        if any(cmd in sys.argv for cmd in _SKIP_COMMANDS):
            return
        # Under runserver's autoreloader, ready() runs in both the watcher and the worker
        # process; only warm up in the worker (RUN_MAIN is set there).
        if "runserver" in sys.argv and os.environ.get("RUN_MAIN") != "true":
            return
        threading.Thread(target=_warm_up, daemon=True).start()
        if "runserver" in sys.argv and _in_process_worker_enabled():
            threading.Thread(target=_run_knowledge_worker, name="knowledge-worker", daemon=True).start()


def _in_process_worker_enabled() -> bool:
    """Dev convenience: `runserver` processes the ingestion queue itself, so uploads don't sit
    queued forever. Production (Gunicorn) runs `process_knowledge_jobs` as its own process.
    Set KNOWLEDGE_WORKER_IN_PROCESS=0 if you prefer to run the worker command separately."""
    return os.environ.get("KNOWLEDGE_WORKER_IN_PROCESS", "1").strip().lower() not in {"0", "false", "no", "off"}


def _run_knowledge_worker(poll_seconds: float = 2.0):
    import time

    from django.db import close_old_connections

    from chat.knowledge_jobs import process_next_job

    print("[knowledge-worker] processing ingestion jobs inside runserver", flush=True)
    while True:
        try:
            close_old_connections()
            if process_next_job() is None:
                time.sleep(poll_seconds)
        except Exception as exc:  # keep polling; a single bad job is already marked failed
            print(f"[knowledge-worker] error: {exc}", flush=True)
            time.sleep(poll_seconds)


def _warm_up():
    """Preload embeddings, the reranker, BM25 indexes, and all agents in the background
    so the first grounded question doesn't pay the 10-20s model-loading cost."""
    try:
        from config import GROQ_API_KEY, get_reranker

        if not GROQ_API_KEY:
            return
        import agents.orchestrator  # noqa: F401 — builds agents, loads embeddings + BM25
        get_reranker()  # loads (or first-time downloads) the cross-encoder
        print("[warmup] models and retrieval indexes ready", flush=True)
    except Exception as exc:  # never take the server down over a warm-up failure
        print(f"[warmup] skipped: {exc}", flush=True)


class PeopleAuthConfig(AuthConfig):
    """Django's auth app under a plain name, so the admin says "People and access"."""

    verbose_name = "People and access"
