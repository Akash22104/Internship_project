"""Run Django migrations and supervise the web and knowledge-ingestion processes."""

import os
import signal
import subprocess
import sys
import time


def main() -> int:
    subprocess.run([sys.executable, "manage.py", "migrate", "--noinput"], check=True)
    # Creates the shared rate-limit cache table when REDIS_URL is not configured (no-op otherwise).
    subprocess.run([sys.executable, "manage.py", "createcachetable"], check=True)
    worker = subprocess.Popen([sys.executable, "manage.py", "process_knowledge_jobs"])
    web = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "webapp.wsgi:application",
            "--bind",
            f"0.0.0.0:{os.environ.get('PORT', '7860')}",  # Render sets PORT; HF Spaces uses 7860
            "--workers",
            os.environ.get("WEB_CONCURRENCY", "2"),
            "--timeout",
            "120",
        ],
        env={**os.environ, "RAG_SUPERVISED": "1"},  # this script already did setup; skip gunicorn.conf.py hooks
    )
    stopping = False

    def stop_children(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop_children)
    signal.signal(signal.SIGINT, stop_children)

    try:
        while not stopping:
            if web.poll() is not None:
                return web.returncode
            if worker.poll() is not None:
                print("Knowledge ingestion worker exited unexpectedly.", file=sys.stderr, flush=True)
                return worker.returncode or 1
            time.sleep(0.5)
        return 0
    finally:
        for child in (web, worker):
            if child.poll() is None:
                child.terminate()
        for child in (web, worker):
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
