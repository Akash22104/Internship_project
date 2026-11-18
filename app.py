"""WSGI alias so platform defaults like Render's `gunicorn app:app` serve the Django app."""

from webapp.wsgi import application as app  # noqa: F401
