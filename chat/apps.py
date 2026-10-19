import os
import sys
import threading

from django.apps import AppConfig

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
    name = 'chat'

    def ready(self):
        if any(cmd in sys.argv for cmd in _SKIP_COMMANDS):
            return
        # Under runserver's autoreloader, ready() runs in both the watcher and the worker
        # process; only warm up in the worker (RUN_MAIN is set there).
        if "runserver" in sys.argv and os.environ.get("RUN_MAIN") != "true":
            return
        threading.Thread(target=_warm_up, daemon=True).start()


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
