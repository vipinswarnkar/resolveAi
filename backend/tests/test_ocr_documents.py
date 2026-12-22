"""Stage 6: OCR adapters (Vision SDK with protobuf responses, Tesseract), per-page extraction, document intelligence, background processing.

No test calls a real OCR service. **Live Google Vision verification is pending credentials.**
"""

import pymupdf
import pytest

from app.core import config
from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError, ProviderRateLimitError,
    ProviderTimeoutError,
)
from app.integrations.base import OCRProvider, OCRResult
from app.integrations.real.ocr import RealOCRProvider, mean_word_confidence
from app.services import document_intel, evidence_jobs, extraction
from tests.conftest import API

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def cfg(**kw):
    return Settings(_env_file=None, **{"ocr_api_key": "ocr-SECRET", "ocr_max_retries": 1, **kw})


def words(*confs):
    return {"pages": [{"blocks": [{"paragraphs": [{"words": [{"confidence": c} for c in confs]}]}]}]}


class FakeVision:
    """Stands in for ``ImageAnnotatorClient``: returns real ``AnnotateImageResponse`` protobuf messages (or raises the
    SDK's own exceptions), so the adapter's parsing runs against the real message types."""

    def __init__(self, behaviour):
        self.behaviour, self.calls, self.kwargs = behaviour, 0, []

    def document_text_detection(self, image=None, **kw):
        self.calls += 1
        self.kwargs.append((image, kw))
        out = self.behaviour(self.calls)
        if isinstance(out, Exception):
            raise out
        return out


def response(text="", confs=(), error_code=0):
    from google.cloud import vision

    words_ = [vision.Word(confidence=c) for c in confs]
    annotation = vision.TextAnnotation(text=text, pages=[vision.Page(blocks=[vision.Block(
        paragraphs=[vision.Paragraph(words=words_)])])]) if (text or confs) else vision.TextAnnotation()
    err = {"code": error_code, "message": "ocr-SECRET bad image"} if error_code else {}
    return vision.AnnotateImageResponse(full_text_annotation=annotation, error=err)


def vision(behaviour, **kw):
    fake = FakeVision(behaviour)
    return RealOCRProvider(cfg(**kw), fake, sleep=lambda s: None), fake


# -------------------------------------------------------------------------------- adapter
def test_vision_request_response_and_mean_confidence():
    p, fake = vision(lambda n: response("TAX INVOICE Total Rs 100", (0.9, 0.7, 0.8)))
    r = p.extract_text(PNG, "image/png", "inv.png", hints={"company_name": "Acme Secret Corp"})
    assert r.text.startswith("TAX INVOICE") and r.confidence == pytest.approx(0.8) and r.engine == "google-vision"
    image, kw = fake.kwargs[0]
    assert image.content == PNG and kw["retry"] is None and kw["timeout"] == 60.0  # our retry loop is the only one
    assert "Acme Secret Corp" not in repr(fake.kwargs)  # complaint hints are never sent to the OCR service


def test_vision_sdk_builds_a_rest_client_with_the_key_in_client_options(monkeypatch):
    from google.cloud import vision

    seen = {}

    class Spy:
        def __init__(self, **kw):
            seen.update(kw)

    monkeypatch.setattr(vision, "ImageAnnotatorClient", Spy)
    RealOCRProvider(cfg())
    assert seen == {"client_options": {"api_key": "ocr-SECRET"}, "transport": "rest"}


def test_confidence_is_none_when_the_engine_reports_none():
    p, _ = vision(lambda n: response("hello", (0.0, 0.0)))  # protobuf cannot tell absent from 0.0
    assert p.extract_text(PNG, "image/png", "x.png").confidence is None
    assert mean_word_confidence({}) is None and mean_word_confidence(words("bad", None)) is None
    assert mean_word_confidence(words(0.5, 1.0)) == 0.75  # the dict form is still understood


def test_empty_text_has_no_confidence():
    p, _ = vision(lambda n: response())
    r = p.extract_text(PNG, "image/png", "x.png")
    assert r.text == "" and r.confidence is None


def test_error_inside_a_successful_call_is_an_error_without_leaking_detail():
    p, _ = vision(lambda n: response(error_code=3))
    with pytest.raises(ProviderError) as e:
        p.extract_text(PNG, "image/png", "x.png")
    assert "code 3" in e.value.message and "SECRET" not in e.value.message


def test_sdk_errors_are_typed_and_retried_appropriately():
    from google.api_core import exceptions as ge

    p, fake = vision(lambda n: ge.PermissionDenied("ocr-SECRET denied https://vision.googleapis.com/?key=ocr-SECRET"))
    with pytest.raises(ProviderAuthError) as e:
        p.extract_text(PNG, "image/png", "x.png")
    assert fake.calls == 1 and "SECRET" not in e.value.message
    p, fake = vision(lambda n: ge.ResourceExhausted("quota"))
    with pytest.raises(ProviderRateLimitError):
        p.extract_text(PNG, "image/png", "x.png")
    assert fake.calls == 2
    p, fake = vision(lambda n: ge.ServiceUnavailable("down") if n == 1 else response("ok", (0.9,)))
    assert p.extract_text(PNG, "image/png", "x.png").text == "ok" and fake.calls == 2
    p, _ = vision(lambda n: ge.DeadlineExceeded("slow"), ocr_max_retries=0)
    with pytest.raises(ProviderTimeoutError):
        p.extract_text(PNG, "image/png", "x.png")
    p, _ = vision(lambda n: ge.InvalidArgument("bad"), ocr_max_retries=0)
    with pytest.raises(ProviderBadRequestError):
        p.extract_text(PNG, "image/png", "x.png")


def test_unsupported_type_oversize_and_bad_shape_rejected_before_or_after_the_call():
    p, fake = vision(lambda n: object(), ocr_max_image_bytes=100)
    with pytest.raises(ProviderBadRequestError, match="support"):
        p.extract_text(b"x", "application/pdf", "x.pdf")
    with pytest.raises(ProviderBadRequestError, match="limit"):
        p.extract_text(b"x" * 101, "image/png", "x.png")
    assert fake.calls == 0
    with pytest.raises(ProviderError, match="unexpected"):
        p.extract_text(b"x", "image/png", "x.png")


def test_ocr_requires_key():
    with pytest.raises(ProviderConfigurationError):
        RealOCRProvider(cfg(ocr_api_key=""))


# ----------------------------------------------------------------------------- tesseract
def _png(text="INVOICE 1234", size=(420, 90)):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", size, "white")
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((10, 20), text, fill="black", font=font)
    buf = __import__("io").BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class FakeTess:
    """The slice of pytesseract the adapter uses, returning Tesseract's real TSV-dict shape."""

    Output = type("Output", (), {"DICT": "dict"})

    class TesseractError(RuntimeError):
        pass

    def __init__(self, data=None, exc=None):
        self.data, self.exc, self.calls = data, exc, []

    def image_to_data(self, img, lang, output_type, timeout):
        self.calls.append((img.size, lang, timeout))
        if self.exc:
            raise self.exc
        return self.data


TSV = {"text": ["", "TAX", "INVOICE", "", "Total", "Rs", "100", "junk"], "conf": [-1, 96, 92.5, -1, 88, 80, 90, -1],
       "block_num": [1, 1, 1, 1, 1, 1, 1, 2], "par_num": [1] * 8, "line_num": [0, 1, 1, 0, 2, 2, 2, 3]}


def test_tesseract_rebuilds_lines_and_scales_confidence():
    from app.integrations.real.ocr import TesseractOCRProvider

    fake = FakeTess(TSV)
    p = TesseractOCRProvider(cfg(tesseract_lang="eng+hin"), fake)
    r = p.extract_text(_png(), "image/png", "inv.png", hints={"company_name": "Acme Secret"})
    assert r.text == "TAX INVOICE\nTotal Rs 100" and r.engine == "tesseract"
    assert r.confidence == pytest.approx((0.96 + 0.925 + 0.88 + 0.80 + 0.90) / 5, abs=1e-3)
    assert fake.calls[0][1] == "eng+hin"


def test_tesseract_no_words_means_no_confidence_and_bad_inputs_are_rejected():
    from app.integrations.real.ocr import TesseractOCRProvider

    p = TesseractOCRProvider(cfg(), FakeTess({"text": [""], "conf": [-1], "block_num": [0], "par_num": [0], "line_num": [0]}))
    r = p.extract_text(_png(), "image/png", "x.png")
    assert r.text == "" and r.confidence is None
    with pytest.raises(ProviderBadRequestError, match="readable image"):
        p.extract_text(b"not an image", "image/png", "x.png")
    with pytest.raises(ProviderBadRequestError, match="support"):
        p.extract_text(b"x", "application/pdf", "x.pdf")


def test_tesseract_errors_are_typed():
    from app.integrations.real.ocr import TesseractOCRProvider

    t = FakeTess(exc=RuntimeError("Tesseract process timeout"))
    with pytest.raises(ProviderError, match="timed out"):
        TesseractOCRProvider(cfg(), t).extract_text(_png(), "image/png", "x.png")
    t = FakeTess(exc=FakeTess.TesseractError("Failed loading language 'hin'"))
    with pytest.raises(ProviderConfigurationError, match="language data"):
        TesseractOCRProvider(cfg(), t).extract_text(_png(), "image/png", "x.png")


def test_tesseract_missing_binary_is_a_configuration_error(monkeypatch):
    import pytesseract

    from app.integrations.real.ocr import TesseractOCRProvider

    monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "/nonexistent/tesseract")
    with pytest.raises(ProviderConfigurationError, match="tesseract binary"):
        TesseractOCRProvider(cfg(tesseract_cmd="/nonexistent/tesseract"))


@pytest.mark.skipif(__import__("shutil").which("tesseract") is None, reason="tesseract binary not installed")
def test_tesseract_reads_a_real_rendered_image_with_the_real_binary():
    from app.integrations.real.ocr import TesseractOCRProvider

    r = TesseractOCRProvider(cfg()).extract_text(_png("INVOICE 1234"), "image/png", "inv.png")
    assert "INVOICE" in r.text.upper() and "1234" in r.text and r.confidence and r.confidence > 0.5


def test_factory_selects_tesseract_and_rejects_unknown_ocr_providers():
    from app.integrations import factory

    factory.clear_overrides()
    s = Settings(_env_file=None, mock_mode=False, ocr_provider="bogus")
    with pytest.raises(ProviderConfigurationError, match="tesseract"):
        factory.get_ocr(s)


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
