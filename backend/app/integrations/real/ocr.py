"""Real OCR adapters: Google Cloud Vision (official ``google-cloud-vision`` SDK) and Tesseract (local, ``pytesseract``).

* Confidence is the mean of the per-word confidences the engine returns, scaled to 0..1. If the engine returned none it
  is ``None``; it is never filled in with a default. (Vision's protobuf cannot distinguish "absent" from ``0.0`` for a
  word, so a page whose words *all* report 0.0 is treated as "not reported".)
* Complaint ``hints`` are deliberately never sent to an engine: OCR must read the image, not be primed.
* Vision: the API key is passed through ``client_options`` over the REST transport; error messages never include the
  request URL or the response body. **Not run against the live service**; tests use a client that returns real
  ``AnnotateImageResponse`` protobuf messages.
* Tesseract: needs the ``tesseract`` binary (``apt install tesseract-ocr``; add ``tesseract-ocr-hin`` etc. for other
  scripts). It makes no network call, so it is the engine to use when documents must not leave the machine.

PDF text is read locally with PyMuPDF before OCR is ever called (see ``app.services.extraction``).
"""
from __future__ import annotations

import io
import time
from typing import Any

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderConfigurationError,
    ProviderError,
    ProviderOutputError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from app.integrations.base import OCRProvider, OCRResult
from app.integrations.real._sdk import SdkCalls

SUPPORTED_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp", "image/tiff"}


def _check_input(data: bytes, mime_type: str, max_bytes: int) -> None:
    if mime_type not in SUPPORTED_MIME:
        raise ProviderBadRequestError(f"OCR does not support '{mime_type}'.")
    if len(data) > max_bytes:
        raise ProviderBadRequestError(
            f"The image is {len(data) // 1_000_000} MB, over the {max_bytes // 1_000_000} MB OCR limit.")


def mean_word_confidence(annotation: Any) -> float | None:
    """Mean of the word confidences in a Vision ``TextAnnotation`` (protobuf) or its dict form; ``None`` if the engine
    reported none (absent, non-numeric, or all exactly 0.0, which protobuf cannot tell from absent)."""
    vals: list[float] = []
    if isinstance(annotation, dict):
        for pg in annotation.get("pages") or []:
            for b in pg.get("blocks") or []:
                for para in b.get("paragraphs") or []:
                    for w in para.get("words") or []:
                        if isinstance(w.get("confidence"), (int, float)):
                            vals.append(float(w["confidence"]))
    else:
        for pg in getattr(annotation, "pages", None) or []:
            for b in pg.blocks:
                for para in b.paragraphs:
                    vals.extend(float(w.confidence) for w in para.words)
    if not vals or not any(vals):
        return None
    return round(sum(vals) / len(vals), 4)


class RealOCRProvider(SdkCalls, OCRProvider):
    name = "google-vision"
    kind = "ocr"

    def __init__(self, s: Settings, client: Any = None, sleep=time.sleep) -> None:
        if not s.ocr_api_key:
            raise ProviderConfigurationError("RealOCRProvider requires OCR_API_KEY.")
        self._init_sdk(retries=s.ocr_max_retries, sleep=sleep)
        self._max_bytes, self._timeout = s.ocr_max_image_bytes, s.ocr_timeout_seconds
        if client is None:
            from google.cloud import vision

            # REST keeps the dependency set small (no gRPC channel) and honours the proxy settings of the host.
            client = vision.ImageAnnotatorClient(client_options={"api_key": s.ocr_api_key}, transport="rest")
        self._client = client

    def _classify(self, exc: Exception) -> tuple[ProviderError, float | None]:
        from google.api_core import exceptions as ge

        if isinstance(exc, (ge.Unauthenticated, ge.PermissionDenied)):
            return ProviderAuthError(f"{self.name} rejected the credentials. Check OCR_API_KEY."), None
        if isinstance(exc, ge.ResourceExhausted | ge.TooManyRequests):
            return ProviderRateLimitError(f"{self.name} rate limit or quota exceeded."), None
        if isinstance(exc, ge.InvalidArgument | ge.NotFound | ge.FailedPrecondition):
            return ProviderBadRequestError(f"{self.name} rejected the request."), None
        if isinstance(exc, ge.DeadlineExceeded) or isinstance(exc, TimeoutError):
            return ProviderTimeoutError(f"{self.name} request timed out."), None
        if isinstance(exc, ge.GoogleAPICallError):
            return ProviderError(f"{self.name} returned an error (HTTP {getattr(exc, 'code', '?')})."), None
        return ProviderError(f"{self.name} request could not complete ({type(exc).__name__})."), None

    def extract_text(self, data, mime_type, filename, hints=None) -> OCRResult:
        _check_input(data, mime_type, self._max_bytes)
        from google.cloud import vision

        image = vision.Image(content=data)
        resp = self._sdk_call(
            "ocr", lambda: self._client.document_text_detection(image=image, retry=None, timeout=self._timeout),
            self._classify)
        if not hasattr(resp, "full_text_annotation") or not hasattr(resp, "error"):
            raise ProviderOutputError("The OCR service returned an unexpected response.")
        if resp.error and resp.error.code:  # Vision reports per-image failures inside a successful call
            raise ProviderError(f"The OCR service could not read the image (code {resp.error.code}).")
        annotation = resp.full_text_annotation
        text = annotation.text or ""
        return OCRResult(text=text, confidence=mean_word_confidence(annotation) if text else None, engine=self.name)


class TesseractOCRProvider(SdkCalls, OCRProvider):
    """Local OCR with Tesseract through ``pytesseract``. No network, no key, no per-page cost."""

    name = "tesseract"
    kind = "ocr"

    def __init__(self, s: Settings, tesseract: Any = None) -> None:
        self._init_sdk(retries=0)
        self._lang, self._max_bytes, self._timeout = s.tesseract_lang, s.ocr_max_image_bytes, int(s.ocr_timeout_seconds)
        if tesseract is None:
            import pytesseract

            if s.tesseract_cmd:
                pytesseract.pytesseract.tesseract_cmd = s.tesseract_cmd
            try:
                pytesseract.get_tesseract_version()
            except pytesseract.TesseractNotFoundError as exc:
                raise ProviderConfigurationError(
                    "OCR_PROVIDER=tesseract needs the tesseract binary (apt install tesseract-ocr) "
                    "or TESSERACT_CMD pointing at it.") from exc
            tesseract = pytesseract
        self._t = tesseract

    def extract_text(self, data, mime_type, filename, hints=None) -> OCRResult:
        _check_input(data, mime_type, self._max_bytes)
        try:
            from PIL import Image, UnidentifiedImageError

            img = Image.open(io.BytesIO(data))
            img.load()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ProviderBadRequestError("The file is not a readable image.") from exc
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        try:
            d = self._t.image_to_data(img, lang=self._lang, output_type=self._t.Output.DICT, timeout=self._timeout)
        except self._t.TesseractError as exc:  # a RuntimeError subclass: must be matched before the timeout case
            msg = str(exc).lower()
            if "failed loading language" in msg or "error opening data file" in msg:
                raise ProviderConfigurationError(
                    f"Tesseract language data for '{self._lang}' is not installed (TESSERACT_LANG).") from exc
            raise ProviderError("Tesseract could not read the image.") from exc
        except RuntimeError as exc:  # pytesseract signals a timeout with a plain RuntimeError
            raise ProviderTimeoutError("Tesseract timed out reading the image.") from exc
        return _from_tesseract(d, self.name)


def _from_tesseract(d: dict[str, list], engine: str) -> OCRResult:
    """Rebuild reading-order text and a 0..1 mean word confidence from Tesseract's TSV (conf -1 = not a word)."""
    lines: dict[tuple, list[str]] = {}
    confs: list[float] = []
    for i, word in enumerate(d.get("text", [])):
        word = (word or "").strip()
        try:
            conf = float(d["conf"][i])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if not word or conf < 0:
            continue
        key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        lines.setdefault(key, []).append(word)
        confs.append(conf / 100.0)
    text = "\n".join(" ".join(ws) for ws in lines.values())
    return OCRResult(text=text, confidence=round(sum(confs) / len(confs), 4) if confs else None, engine=engine)
