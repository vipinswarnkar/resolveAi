"""Stage 6: OCR adapter (mocked transport), per-page extraction, document intelligence, background processing.

No test calls a real OCR service. **Live Google Vision verification is pending credentials.**
"""

import base64
import json

import httpx
import pymupdf
import pytest

from app.core import config
from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError, ProviderRateLimitError,
)
from app.integrations.base import OCRProvider, OCRResult
from app.integrations.real.ocr import RealOCRProvider, mean_word_confidence
from app.services import document_intel, evidence_jobs, extraction
from tests.conftest import API

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def cfg(**kw):
    return Settings(_env_file=None, **{"ocr_api_key": "ocr-SECRET", "ocr_max_retries": 1, **kw})


def vision(handler, **kw):
    seen: list[httpx.Request] = []

    def h(req):
        seen.append(req)
        return handler(req, len(seen))

    return RealOCRProvider(cfg(**kw), httpx.Client(transport=httpx.MockTransport(h)), sleep=lambda s: None), seen


def words(*confs):
    return {"pages": [{"blocks": [{"paragraphs": [{"words": [{"confidence": c} for c in confs]}]}]}]}


# -------------------------------------------------------------------------------- adapter
def test_vision_request_response_and_mean_confidence():
    body = {"responses": [{"fullTextAnnotation": {"text": "TAX INVOICE Total Rs 100", **words(0.9, 0.7, 0.8)}}]}
    p, seen = vision(lambda req, n: httpx.Response(200, json=body))
    r = p.extract_text(PNG, "image/png", "inv.png", hints={"company_name": "Acme Secret Corp"})
    assert r.text.startswith("TAX INVOICE") and r.confidence == pytest.approx(0.8) and r.engine == "google-vision"
    req = seen[0]
    assert req.headers["x-goog-api-key"] == "ocr-SECRET" and "ocr-SECRET" not in str(req.url) and "key=" not in str(req.url)
    sent = json.loads(req.content)
    assert base64.b64decode(sent["requests"][0]["image"]["content"]) == PNG
    assert "Acme Secret Corp" not in req.content.decode()  # complaint hints are never sent to the OCR service


def test_confidence_is_none_when_the_engine_reports_none():
    body = {"responses": [{"fullTextAnnotation": {"text": "hello", "pages": [{"blocks": []}]}}]}
    p, _ = vision(lambda req, n: httpx.Response(200, json=body))
    assert p.extract_text(PNG, "image/png", "x.png").confidence is None
    assert mean_word_confidence({}) is None and mean_word_confidence(words("bad", None)) is None


def test_empty_text_has_no_confidence():
    p, _ = vision(lambda req, n: httpx.Response(200, json={"responses": [{}]}))
    r = p.extract_text(PNG, "image/png", "x.png")
    assert r.text == "" and r.confidence is None


def test_error_inside_http_200_is_an_error_without_leaking_detail():
    p, _ = vision(lambda req, n: httpx.Response(200, json={"responses": [{"error": {"code": 3, "message": "ocr-SECRET bad image"}}]}))
    with pytest.raises(ProviderError) as e:
        p.extract_text(PNG, "image/png", "x.png")
    assert "code 3" in e.value.message and "SECRET" not in e.value.message


def test_http_errors_are_typed_and_retried_appropriately():
    p, seen = vision(lambda req, n: httpx.Response(403, text="ocr-SECRET"))
    with pytest.raises(ProviderAuthError):
        p.extract_text(PNG, "image/png", "x.png")
    assert len(seen) == 1
    p, seen = vision(lambda req, n: httpx.Response(429))
    with pytest.raises(ProviderRateLimitError):
        p.extract_text(PNG, "image/png", "x.png")
    assert len(seen) == 2


def test_unsupported_type_oversize_and_bad_shape_rejected_before_or_after_the_call():
    p, seen = vision(lambda req, n: httpx.Response(200, json={"responses": []}), ocr_max_image_bytes=100)
    with pytest.raises(ProviderBadRequestError, match="support"):
        p.extract_text(b"x", "application/pdf", "x.pdf")
    with pytest.raises(ProviderBadRequestError, match="limit"):
        p.extract_text(b"x" * 101, "image/png", "x.png")
    assert not seen
    with pytest.raises(ProviderError, match="unexpected"):
        p.extract_text(b"x", "image/png", "x.png")


def test_ocr_requires_key():
    with pytest.raises(ProviderConfigurationError):
        RealOCRProvider(cfg(ocr_api_key=""))


# ------------------------------------------------------------------------------ extraction
class Stub(OCRProvider):
    name = "stub-ocr"

    def __init__(self, pages=None, default=("Scanned text for this page.", 0.95), fail_on=None, fatal=False):
        self.pages, self.default, self.fail_on, self.fatal, self.calls = pages or {}, default, set(fail_on or ()), fatal, 0

    def extract_text(self, data, mime_type, filename, hints=None):
        self.calls += 1
        if self.fatal:
            raise ProviderAuthError("bad key")
        if self.calls in self.fail_on:
            raise ProviderError("temporary")
        text, conf = self.pages.get(self.calls, self.default)
        return OCRResult(text=text, confidence=conf, engine=self.name)


def pdf(*pages: str) -> bytes:
    doc = pymupdf.open()
    for t in pages:
        pg = doc.new_page()
        if t:
            pg.insert_text((72, 72), t)
    data = doc.tobytes()
    doc.close()
    return data


TEXT_PAGE = "This page carries a real text layer with enough characters."


@pytest.fixture
def settings_env(monkeypatch):
    def apply(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, str(v))
        config.get_settings.cache_clear()

    yield apply
    config.get_settings.cache_clear()


def test_text_pdf_records_pages_and_spans():
    text, meta = extraction.extract(pdf(TEXT_PAGE, TEXT_PAGE.replace("real", "second")), "pdf", "application/pdf", "a.pdf", Stub())
    assert meta["method"] == "pdf_text" and meta["pages_total"] == 2 and meta["pages_read"] == 2 and not meta["warnings"]
    (s1, e1, p1), (s2, e2, p2) = meta["page_spans"]
    assert (p1, p2) == (1, 2) and "second" in text[s2:e2] and "second" not in text[s1:e1]


def test_scanned_pdf_uses_ocr_per_page_and_reports_confidence():
    stub = Stub(pages={1: ("Page one text of the scan.", 0.95), 2: ("Page two text of the scan.", 0.85)})
    text, meta = extraction.extract(pdf("", ""), "pdf", "application/pdf", "s.pdf", stub)
    assert meta["method"] == "pdf_ocr" and stub.calls == 2 and meta["confidence"] == pytest.approx(0.9)
    assert [p["confidence"] for p in meta["page_info"]] == [0.95, 0.85] and not meta["warnings"]
    assert "Page two" in text


def test_mixed_pdf_ocrs_only_the_pages_without_text():
    stub = Stub()
    text, meta = extraction.extract(pdf(TEXT_PAGE, "", TEXT_PAGE), "pdf", "application/pdf", "m.pdf", stub)
    assert meta["method"] == "pdf_mixed" and stub.calls == 1
    assert [p["method"] for p in meta["page_info"]] == ["pdf_text", "ocr", "pdf_text"]


def test_low_and_unknown_confidence_are_flagged_never_defaulted():
    _, low = extraction.extract(pdf(""), "pdf", "application/pdf", "s.pdf", Stub(default=("Blurry text here.", 0.4)))
    assert low["low_confidence"] is True and any("Low OCR confidence (40%)" in w for w in low["warnings"])
    _, unk = extraction.extract(pdf(""), "pdf", "application/pdf", "s.pdf", Stub(default=("Some text here.", None)))
    assert unk["confidence"] is None and any("reported no confidence" in w for w in unk["warnings"])
    _, img = extraction.extract(PNG, "image", "image/png", "x.png", Stub(default=("Img text.", 0.3)))
    assert img["low_confidence"] is True and img["page_spans"] == [[0, 9, 1]]


def test_simulated_ocr_does_not_raise_confidence_warnings():
    from app.integrations.mock.ocr import MockOCRProvider

    _, meta = extraction.extract(PNG, "image", "image/png", "invoice.png", MockOCRProvider())
    assert meta["simulated"] is True and not meta["warnings"]


def test_pages_beyond_the_ocr_limit_are_reported_not_silently_dropped(settings_env):
    settings_env(OCR_MAX_PAGES=2)
    stub = Stub()
    text, meta = extraction.extract(pdf("", "", "", "", ""), "pdf", "application/pdf", "big.pdf", stub)
    assert stub.calls == 2 and meta["incomplete"] is True and meta["pages_read"] == 2 and meta["pages_total"] == 5
    assert any("3 page(s)" in w and "pages 3-5" in w for w in meta["warnings"])


def test_failed_page_is_reported_and_fatal_errors_propagate():
    _, meta = extraction.extract(pdf("", "", ""), "pdf", "application/pdf", "s.pdf", Stub(fail_on={2}))
    assert meta["incomplete"] is True and any("page(s) 2" in w for w in meta["warnings"]) and meta["pages_read"] == 2
    with pytest.raises(ProviderAuthError):
        extraction.extract(pdf("", ""), "pdf", "application/pdf", "s.pdf", Stub(fatal=True))


def test_overlong_text_is_truncated_with_a_warning(monkeypatch):
    monkeypatch.setattr(extraction, "MAX_TEXT_CHARS", 50)
    text, meta = extraction.extract(b"word " * 40, "text", "text/plain", "n.txt", Stub())
    assert len(text) == 50 and meta["incomplete"] and any("cut at" in w for w in meta["warnings"])


# ------------------------------------------------------------------------ document intelligence
INVOICE = """TAX INVOICE
Sold by: Acme Electronics Pvt Ltd
GSTIN: 27ABCDE1234F1Z5
Invoice No: INV-2025-0042
Order ID: OD123456789
Invoice date: 15/01/2025
Item: Headphones  Rs 4,499.00
Shipping Rs 500.00
Grand Total: Rs 4,999.00
12 month warranty"""


def spans_for(text, page=1):
    return {"page_spans": [[0, len(text), page]], "method": "pdf_text", "page_info": [{"page": 1, "method": "pdf_text"}]}


def test_invoice_fields_have_pages_and_source_text():
    r = document_intel.analyze(INVOICE, spans_for(INVOICE), "invoice")
    f = r["fields"]
    assert r["document_type"] == "invoice" and r["classification_strength"] == "high" and not r["warnings"]
    assert f["seller"]["value"] == "Acme Electronics Pvt Ltd" and f["seller"]["page"] == 1
    assert f["total_amount"]["value"] == 4999.0 and f["total_amount"]["label"] == "grand total"
    assert f["invoice_number"]["value"] == "INV-2025-0042" and f["seller_gstin"]["value"] == "27ABCDE1234F1Z5"
    assert f["document_date"]["value"] == "2025-01-15" and f["warranty_period"]["value"] == "12 months"
    assert "Grand Total" in f["total_amount"]["source_text"] and r["missing"] == []
    assert {a["value"] for a in r["other_amounts"]} == {4499.0, 500.0}  # kept separate, never promoted to "total"


def test_page_numbers_follow_the_page_spans():
    text = "Page one has nothing.\nSold by: Zed Traders Pvt Ltd\nTotal: 250.00"
    meta = {"page_spans": [[0, 21, 1], [22, len(text), 2]], "method": "pdf_text", "page_info": []}
    f = document_intel.analyze(text, meta)["fields"]
    assert f["seller"]["page"] == 2 and f["total_amount"]["value"] == 250.0


def test_missing_information_is_listed_not_invented():
    r = document_intel.analyze("TAX INVOICE\nThank you for shopping with us.", spans_for("x"), "invoice")
    assert r["document_type"] == "invoice" and r["fields"] == {} and r["other_amounts"] == []
    assert set(r["missing"]) == {"seller", "total_amount", "document_date", "invoice_number"}


def test_unlabelled_amount_is_not_guessed_as_the_total():
    r = document_intel.analyze("Receipt\nSold by: Zed Traders Pvt Ltd\nRs 250.00", spans_for("x"), "receipt")
    assert "total_amount" not in r["fields"] and "total_amount" in r["missing"]
    assert [a["value"] for a in r["other_amounts"]] == [250.0]


def test_email_headers_and_classification():
    mail = "From: support@acme.example\nTo: asha@example.com\nDate: 2 February 2025\nSubject: Re: refund\n\nWe cannot refund."
    r = document_intel.analyze(mail, spans_for(mail), "email")
    assert r["document_type"] == "email" and r["fields"]["from"]["value"] == "support@acme.example"
    assert r["fields"]["subject"]["value"] == "Re: refund" and r["missing"] == []


def test_unclassifiable_text_is_other_with_no_expectations():
    r = document_intel.analyze("Just some random notes about a thing.", spans_for("x"))
    assert r["document_type"] == "other" and r["classification_strength"] == "none" and r["missing"] == []


def test_category_mismatch_warns_without_changing_the_category():
    r = document_intel.analyze(INVOICE, spans_for(INVOICE), "warranty")
    assert any("looks like invoice" in w for w in r["warnings"])


def test_ocr_values_are_marked_for_review_when_confidence_is_low_or_unknown():
    meta = {"page_spans": [[0, len(INVOICE), 1]], "method": "ocr", "low_confidence": True,
            "page_info": [{"page": 1, "method": "ocr", "confidence": 0.4}], "confidence": 0.4}
    r = document_intel.analyze(INVOICE, meta, "invoice")
    assert all(f["needs_review"] for f in r["fields"].values()) and any("OCR" in w for w in r["warnings"])
    ok = document_intel.analyze(INVOICE, {**meta, "low_confidence": False, "confidence": 0.95}, "invoice")
    assert not any(f["needs_review"] for f in ok["fields"].values())
    unknown = document_intel.analyze(INVOICE, {**meta, "low_confidence": False, "confidence": None}, "invoice")
    assert all(f["needs_review"] for f in unknown["fields"].values())


# ---------------------------------------------------------------- API + background processing
def _upload(client, auth, cid, name, data, mime="application/octet-stream"):
    return client.post(f"{API}/complaints/{cid}/evidence", headers=auth, files={"file": (name, data, mime)})


def test_upload_attaches_document_intelligence(client, auth, complaint):
    r = _upload(client, auth, complaint["id"], "invoice.pdf", pdf(INVOICE))
    body = r.json()
    intel = body["meta"]["intel"]
    assert body["extraction_status"] == "completed" and intel["document_type"] == "invoice"
    assert intel["fields"]["total_amount"]["value"] == 4999.0 and body["meta"]["pages_read"] == 1


def test_large_pdf_is_processed_in_the_background_and_poll_shows_processing(client, auth, complaint, settings_env, monkeypatch):
    settings_env(EXTRACTION_ASYNC_MIN_PAGES=1)
    queued: list[str] = []
    monkeypatch.setattr(evidence_jobs, "dispatch", queued.append)  # capture instead of running
    r = _upload(client, auth, complaint["id"], "big.pdf", pdf(TEXT_PAGE, TEXT_PAGE))
    assert r.status_code == 201 and r.json()["extraction_status"] == "processing" and len(queued) == 1
    assert r.json()["meta"]["processing_started_at"]
    assert client.post(f"{API}/evidence/{queued[0]}/reprocess", headers=auth).status_code == 422  # already running
    evidence_jobs.process_evidence(queued[0])
    done = client.get(f"{API}/evidence/{queued[0]}", headers=auth).json()
    assert done["extraction_status"] == "completed" and done["meta"]["pages_total"] == 2
    assert "processing_started_at" not in done["meta"]


def test_inline_runner_finishes_large_files_before_the_response(client, auth, complaint, settings_env):
    settings_env(EXTRACTION_ASYNC_MIN_PAGES=1)
    r = _upload(client, auth, complaint["id"], "big.pdf", pdf(TEXT_PAGE, TEXT_PAGE))
    assert r.json()["extraction_status"] == "completed"


def test_background_failure_marks_the_file_failed_with_a_retry_hint(client, auth, complaint, settings_env, monkeypatch):
    settings_env(EXTRACTION_ASYNC_MIN_PAGES=1)
    monkeypatch.setattr(extraction, "extract", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = _upload(client, auth, complaint["id"], "big.pdf", pdf(TEXT_PAGE, TEXT_PAGE))
    assert r.json()["extraction_status"] == "failed" and "Extraction failed" in r.json()["meta"]["error"]


def test_celery_enqueue_failure_fails_the_file_and_returns_502(client, auth, complaint, settings_env, monkeypatch):
    settings_env(EXTRACTION_ASYNC_MIN_PAGES=1, TASK_RUNNER="celery")
    from app.workflows import tasks

    monkeypatch.setattr(tasks.extract_evidence, "delay", lambda *a: (_ for _ in ()).throw(OSError("no broker")))
    r = _upload(client, auth, complaint["id"], "big.pdf", pdf(TEXT_PAGE, TEXT_PAGE))
    assert r.status_code == 502
    items = client.get(f"{API}/complaints/{complaint['id']}/evidence", headers=auth).json()
    assert items[0]["extraction_status"] == "failed" and "queue is unavailable" in items[0]["meta"]["error"]


def test_recover_stuck_fails_orphaned_jobs_only_when_stale(client, auth, complaint, settings_env, monkeypatch):
    settings_env(EXTRACTION_ASYNC_MIN_PAGES=1)
    monkeypatch.setattr(evidence_jobs, "dispatch", lambda _id: None)
    eid = _upload(client, auth, complaint["id"], "big.pdf", pdf(TEXT_PAGE, TEXT_PAGE)).json()["id"]
    assert evidence_jobs.recover_stuck(stale_after_seconds=3600) == 0       # fresh: a live worker may own it
    assert client.get(f"{API}/evidence/{eid}", headers=auth).json()["extraction_status"] == "processing"
    assert evidence_jobs.recover_stuck() == 1                               # in-process runners: all are dead
    got = client.get(f"{API}/evidence/{eid}", headers=auth).json()
    assert got["extraction_status"] == "failed" and "Reprocess" in got["meta"]["error"]


def test_small_files_stay_synchronous(client, auth, complaint):
    r = _upload(client, auth, complaint["id"], "notes.txt", b"Company refused refund on 2025-02-01.")
    assert r.json()["extraction_status"] == "completed" and "processing_started_at" not in r.json()["meta"]
