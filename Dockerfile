# Hugging Face Spaces (Docker SDK) image — serves the Django app on port 7860.
FROM python:3.12-slim

# HF Spaces runs the container as uid 1000 with no root access.
RUN useradd -m -u 1000 user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    HF_HOME=/home/user/.cache/huggingface \
    PYTHONUNBUFFERED=1

USER user
WORKDIR /app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

COPY --chown=user . .

# Build the Chroma vector stores at image-build time (local embeddings — no API key needed;
# this also bakes the sentence-transformers model download into the image).
RUN python -m ingestion.build_vectorstores

# Pre-download the cross-encoder reranker so first query isn't slow.
RUN python -c "from config import get_reranker; get_reranker()"

# Collect static files for whitenoise.
RUN DJANGO_DEBUG=0 python manage.py collectstatic --noinput

EXPOSE 7860

# Migrate the (ephemeral) sqlite db at startup, then serve.
CMD python manage.py migrate --noinput && \
    gunicorn webapp.wsgi:application --bind 0.0.0.0:7860 --workers 2 --timeout 120
