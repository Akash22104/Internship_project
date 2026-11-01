"""Worker helpers for durable knowledge-base ingestion jobs."""

import hashlib
import logging
import os
import tempfile
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from config import DATA_DIR
from chat.models import KnowledgeDocument, KnowledgeIngestionJob

logger = logging.getLogger(__name__)


def _record_document(job: KnowledgeIngestionJob, content: bytes) -> KnowledgeDocument:
    digest = hashlib.sha256(content).hexdigest()
    document, created = KnowledgeDocument.objects.get_or_create(
        domain=job.domain,
        source=job.source_name,
        defaults={
            "uploaded_by": job.created_by,
            "content_sha256": digest,
            "source_type": job.source_type,
        },
    )
    if not created and document.content_sha256 != digest:
        document.uploaded_by = job.created_by
        document.content_sha256 = digest
        document.source_type = job.source_type
        document.version += 1
        document.save(update_fields=["uploaded_by", "content_sha256", "source_type", "version", "reviewed_at"])
    return document


def process_next_job() -> int | None:
    """Process one queued job. Returns its id, or None when the queue is empty."""
    # Claim with a conditional UPDATE so two workers can never take the same job. Row locks
    # alone are not enough: SQLite ignores select_for_update().
    while True:
        with transaction.atomic():
            job = (
                KnowledgeIngestionJob.objects.select_for_update(skip_locked=True)
                .filter(status="queued")
                .order_by("created_at")
                .first()
            )
            if job is None:
                return None
            started_at = timezone.now()
            claimed = KnowledgeIngestionJob.objects.filter(pk=job.pk, status="queued").update(
                status="processing", started_at=started_at, error=""
            )
        if claimed:
            job.status, job.started_at, job.error = "processing", started_at, ""
            break

    try:
        from agents import semantic_cache
        from agents.orchestrator import AGENT_REGISTRY
        from ingestion.upload import index_file

        staged_path = Path(job.file.path)
        content = staged_path.read_bytes()
        destination_dir = DATA_DIR / job.domain / "uploads"
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / job.source_name
        with tempfile.NamedTemporaryFile(dir=destination_dir, prefix=".ingest-", suffix=destination.suffix, delete=False) as handle:
            temporary_path = Path(handle.name)
            handle.write(content)

        try:
            chunks_added = index_file(job.domain, temporary_path, source_name=job.source_name)
            os.replace(temporary_path, destination)
        finally:
            temporary_path.unlink(missing_ok=True)

        refresh = getattr(AGENT_REGISTRY[job.domain][0], "refresh", None)
        if refresh:
            refresh()
        semantic_cache.clear()
        document = _record_document(job, content)
        job.status = "completed"
        job.chunks_added = chunks_added
        job.document_version = document.version
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "chunks_added", "document_version", "finished_at"])
        from chat.views import _audit

        _audit(
            job.created_by,
            "knowledge_document_indexed",
            domain=job.domain,
            source=job.source_name,
            source_type=job.source_type,
            version=document.version,
            chunks_added=chunks_added,
        )
    except Exception as exc:
        logger.exception("Knowledge ingestion job %s failed", job.pk)
        job.status = "failed"
        job.error = (str(exc) or "Indexing failed.")[:500]
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "error", "finished_at"])
    return job.pk
