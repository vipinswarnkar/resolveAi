"""Background processing for large evidence files.

Small files are extracted inside the upload request. A large PDF (many pages, or many megabytes) can take minutes
when it needs OCR, so it is stored first and extracted by the configured task runner, using the same runners as
investigations (``TASK_RUNNER`` = ``inline`` | ``background`` | ``celery``). The evidence row shows ``processing`` until
the job finishes; a job lost to a crash is marked failed at the next start so the user can press Reprocess.
"""

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pymupdf
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.db.session import session_scope
from app.models import Complaint, Evidence
from app.models.enums import ExtractionStatus
from app.utils.files import sniff_and_validate

logger = logging.getLogger("resolveai.evidence_jobs")
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="extract")


def should_defer(kind: str, data: bytes) -> bool:
    """True if extraction should run in the background rather than in the request."""
    cfg = get_settings()
    if len(data) >= cfg.extraction_async_min_bytes:
        return True
    if kind == "pdf":
        try:
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                return doc.page_count > cfg.extraction_async_min_pages
        except Exception:  # noqa: BLE001 - unreadable PDFs fail quickly in the normal path
            return False
    return False


def mark_processing(ev: Evidence) -> None:
    ev.extraction_status = ExtractionStatus.PROCESSING.value
    ev.meta = {"processing_started_at": datetime.now(timezone.utc).isoformat()}


def process_evidence(evidence_id: str) -> None:
    """Extract one stored evidence file. Safe to call from any runner; opens its own session."""
    from app.services.evidence import EvidenceService

    try:
        with session_scope() as db:
            ev = db.get(Evidence, uuid.UUID(evidence_id))
            if ev is None or ev.extraction_status != ExtractionStatus.PROCESSING.value:
                return  # deleted meanwhile, or already handled
            complaint = db.get(Complaint, ev.complaint_id)
            svc = EvidenceService(db)
            data = svc._abs(ev.storage_path).read_bytes()
            _, _, kind = sniff_and_validate(ev.original_filename, data)
            svc._run_extraction(ev, data, kind, complaint)
    except Exception:  # noqa: BLE001
        logger.exception("process_evidence_failed id=%s", evidence_id)
        fail(evidence_id, "Processing failed. Use Reprocess to try again.")


def fail(evidence_id: str, message: str) -> None:
    with session_scope() as db:
        ev = db.get(Evidence, uuid.UUID(evidence_id))
        if ev is not None and ev.extraction_status == ExtractionStatus.PROCESSING.value:
            ev.extraction_status = ExtractionStatus.FAILED.value
            ev.meta = {"error": message}


def dispatch(evidence_id: str) -> None:
    mode = get_settings().task_runner
    if mode == "inline":
        process_evidence(evidence_id)
    elif mode == "celery":
        from app.workflows.tasks import extract_evidence

        try:
            extract_evidence.delay(evidence_id)
        except Exception as exc:  # noqa: BLE001 - broker down: do not leave the file 'processing' forever
            logger.error("extract_enqueue_failed id=%s type=%s", evidence_id, type(exc).__name__)
            fail(evidence_id, "The background queue is unavailable. Use Reprocess in a moment.")
            raise ProviderError("The background queue is unavailable. Please try again shortly.") from exc
    else:
        _executor.submit(process_evidence, evidence_id)


def recover_stuck(stale_after_seconds: int | None = None) -> int:
    """Fail files left 'processing' by a process that died. ``None`` fails all (in-process runners own every job);
    a number fails only jobs started longer ago than that (Celery: other workers' jobs may be running)."""
    cutoff = None if stale_after_seconds is None else datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
    n = 0
    with session_scope() as db:
        for ev in db.scalars(select(Evidence).where(Evidence.extraction_status == ExtractionStatus.PROCESSING.value)):
            started = (ev.meta or {}).get("processing_started_at")
            try:
                when = datetime.fromisoformat(started) if started else None
            except ValueError:
                when = None
            if cutoff is None or when is None or when < cutoff:
                ev.extraction_status = ExtractionStatus.FAILED.value
                ev.meta = {"error": "Processing was interrupted. Use Reprocess to try again."}
                n += 1
    return n
