import logging
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.agents.tools import extractors
from app.core import audit
from app.core.config import get_settings
from app.core.errors import FileTooLargeError, NotFoundError, ValidationAppError
from app.integrations.factory import get_ocr
from app.models import Complaint, Evidence, User
from app.models.enums import EvidenceCategory, ExtractionStatus
from app.repositories.evidence import EvidenceRepository
from app.security import pdf_risk
from app.security.malware import scan_upload
from app.schemas.evidence import EvidenceDetail, EvidenceOut, ExtractedInfo, VaultItem
from app.services import document_intel, evidence_jobs, extraction
from app.services.complaints import ComplaintService
from app.services.events import record_event
from app.utils.files import safe_filename, sniff_and_validate

logger = logging.getLogger("resolveai.evidence")

_CATEGORY_HINTS = [
    (("invoice", "tax_invoice", "bill"), EvidenceCategory.INVOICE),
    (("receipt",), EvidenceCategory.RECEIPT),
    (("warranty", "guarantee"), EvidenceCategory.WARRANTY),
    (("order", "confirmation", "booking"), EvidenceCategory.ORDER_CONFIRMATION),
    (("payment", "upi", "transaction", "statement"), EvidenceCategory.PAYMENT_RECORD),
    (("screenshot", "screen", "chat"), EvidenceCategory.SCREENSHOT),
    (("email", "mail", "eml"), EvidenceCategory.EMAIL),
]


def suggest_category(filename: str) -> str:
    n = filename.lower()
    for keys, cat in _CATEGORY_HINTS:
        if any(k in n for k in keys):
            return cat.value
    return EvidenceCategory.OTHER.value


class EvidenceService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = EvidenceRepository(db)

    # -------------------------------------------------------------- paths
    @staticmethod
    def _root() -> Path:
        return get_settings().storage_path.resolve()

    def _abs(self, storage_path: str) -> Path:
        p = (self._root() / storage_path).resolve()
        if not p.is_relative_to(self._root()):  # defence in depth against path traversal
            raise NotFoundError("File not found")
        return p

    # --------------------------------------------------------------- views
    @staticmethod
    def to_out(e: Evidence, detail: bool = False):
        text = e.extracted_text or ""
        info = None
        if text:
            info = ExtractedInfo(
                dates=extractors.extract_dates(text)[:10],
                amounts=extractors.extract_amounts(text)[:10],
                order_ids=extractors.extract_order_ids(text)[:10],
                companies=extractors.extract_companies(text),
            )
        base = dict(
            id=e.id, complaint_id=e.complaint_id, original_filename=e.original_filename,
            mime_type=e.mime_type, file_size=e.file_size, category=e.category,
            extraction_status=e.extraction_status, extracted_preview=text[:300] or None,
            extracted_info=info, meta=e.meta, created_at=e.created_at,
        )
        return EvidenceDetail(**base, extracted_text=text or None) if detail else EvidenceOut(**base)

    # ------------------------------------------------------------- queries
    def get(self, user: User, evidence_id: uuid.UUID) -> Evidence:
        e = self.repo.get_owned(user.id, evidence_id)
        if e is None:
            raise NotFoundError("Evidence not found")
        return e

    def list_for_complaint(self, user: User, complaint_id: uuid.UUID) -> list[Evidence]:
        c = ComplaintService(self.db).get(user, complaint_id)
        return self.repo.list_for_complaint(c.id)

    def vault(self, user: User) -> list[VaultItem]:
        return [
            VaultItem(**self.to_out(e).model_dump(), complaint_title=title)
            for e, title in self.repo.list_for_user(user.id)
        ]

    # -------------------------------------------------------------- upload
    def _hints(self, c: Complaint) -> dict:
        return {
            "company_name": c.company_name,
            "transaction_amount": float(c.transaction_amount) if c.transaction_amount else None,
            "transaction_date": c.transaction_date.isoformat() if c.transaction_date else None,
            "order_reference": c.order_reference,
            "product_or_service": c.product_or_service,
        }

    def upload(
        self, user: User, complaint_id: uuid.UUID, file: UploadFile, category: str | None
    ) -> Evidence:
        complaint = ComplaintService(self.db).get(user, complaint_id)
        s = get_settings()

        data = file.file.read(s.max_upload_bytes + 1)
        if len(data) > s.max_upload_bytes:
            raise FileTooLargeError(f"File exceeds the {s.max_upload_mb} MB limit")

        original = safe_filename(file.filename or "upload")
        ext, mime, kind = sniff_and_validate(original, data)
        try:
            scan = scan_upload(data, original)
        except ValidationAppError:
            audit.record("evidence_rejected", user_id=user.id, outcome="denied", detail={"reason": "malware"})
            raise
        if category is not None and category not in {c.value for c in EvidenceCategory}:
            raise ValidationAppError("Unknown evidence category")

        stored_name = f"{uuid.uuid4().hex}{ext}"
        rel = Path(str(user.id)) / str(complaint.id) / stored_name
        abs_path = self._root() / rel
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(data)

        ev = Evidence(
            complaint_id=complaint.id, original_filename=original, storage_path=str(rel),
            mime_type=mime, file_size=len(data),
            category=category or suggest_category(original),
            extraction_status=ExtractionStatus.PROCESSING.value,
            meta={"security": {"scan": scan.meta, "pdf_active_content": pdf_risk.active_content(data)}},
        )
        self.db.add(ev)
        self.db.flush()
        deferred = evidence_jobs.should_defer(kind, data)
        if deferred:
            evidence_jobs.mark_processing(ev)
        else:
            self._run_extraction(ev, data, kind, complaint)
        record_event(self.db, complaint.id, "evidence_uploaded",
                     f"Evidence uploaded: {original}", {"evidence_id": str(ev.id)})
        self.db.commit()
        if deferred:  # only after the row is committed, so the job can see it
            evidence_jobs.dispatch(str(ev.id))
        self.db.refresh(ev)
        logger.info("evidence_uploaded id=%s status=%s", ev.id, ev.extraction_status)
        audit.record("evidence_uploaded", user_id=user.id, detail={"evidence_id": str(ev.id), "scan": scan.status})
        return ev

    def _run_extraction(self, ev: Evidence, data: bytes, kind: str, complaint: Complaint) -> None:
        try:
            text, meta = extraction.extract(
                data, kind, ev.mime_type, ev.original_filename, get_ocr(), self._hints(complaint)
            )
            ev.extracted_text = text
            try:
                meta["intel"] = document_intel.analyze(text, meta, ev.category)
            except Exception:  # noqa: BLE001 - classification is a bonus; never lose the extracted text
                logger.warning("document_intel_failed id=%s", ev.id)
            ev.meta = meta
            ev.extraction_status = (
                ExtractionStatus.COMPLETED.value if text.strip() else ExtractionStatus.FAILED.value
            )
            if not text.strip():
                ev.meta = {**meta, "error": "No readable text found"}
        except Exception as exc:  # noqa: BLE001 - never lose the upload because extraction failed
            logger.warning("extraction_failed id=%s type=%s", ev.id, type(exc).__name__)
            ev.extraction_status = ExtractionStatus.FAILED.value
            ev.meta = {"error": f"Extraction failed ({type(exc).__name__})"}

    def reprocess(self, user: User, evidence_id: uuid.UUID) -> Evidence:
        ev = self.get(user, evidence_id)
        if ev.extraction_status == ExtractionStatus.PROCESSING.value:
            raise ValidationAppError("This file is still being processed.")
        complaint = ComplaintService(self.db).get(user, ev.complaint_id)
        path = self._abs(ev.storage_path)
        if not path.exists():
            raise NotFoundError("Stored file is missing")
        _, _, kind = sniff_and_validate(ev.original_filename, path.read_bytes())
        data = path.read_bytes()
        if evidence_jobs.should_defer(kind, data):
            evidence_jobs.mark_processing(ev)
            self.db.commit()
            evidence_jobs.dispatch(str(ev.id))
        else:
            ev.extraction_status = ExtractionStatus.PROCESSING.value
            self._run_extraction(ev, data, kind, complaint)
            self.db.commit()
        self.db.refresh(ev)
        return ev

    def set_category(self, user: User, evidence_id: uuid.UUID, category: str) -> Evidence:
        ev = self.get(user, evidence_id)
        ev.category = category
        self.db.commit()
        self.db.refresh(ev)
        return ev

    def file_path(self, user: User, evidence_id: uuid.UUID) -> tuple[Path, Evidence]:
        ev = self.get(user, evidence_id)
        p = self._abs(ev.storage_path)
        if not p.exists():
            raise NotFoundError("Stored file is missing")
        return p, ev

    # -------------------------------------------------------------- delete
    def _unlink(self, storage_path: str) -> None:
        try:
            self._abs(storage_path).unlink(missing_ok=True)
        except (OSError, NotFoundError):
            logger.warning("evidence_file_unlink_failed")

    def delete(self, user: User, evidence_id: uuid.UUID) -> None:
        ev = self.get(user, evidence_id)
        cid, name = ev.complaint_id, ev.original_filename
        self._unlink(ev.storage_path)
        self.db.delete(ev)
        record_event(self.db, cid, "evidence_deleted", f"Evidence deleted: {name}")
        self.db.commit()
        audit.record("evidence_deleted", user_id=user.id, detail={"evidence_id": str(evidence_id)})

    def delete_files_for_complaint(self, complaint: Complaint) -> None:
        for ev in complaint.evidence:
            self._unlink(ev.storage_path)

    def purge_user_files(self, user_id: uuid.UUID) -> None:
        for sp in self.repo.storage_paths_for_user(user_id):
            self._unlink(sp)
