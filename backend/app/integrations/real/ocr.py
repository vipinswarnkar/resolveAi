"""Real OCR adapter: Google Cloud Vision (REST) for images.

* Confidence is the mean of the per-word confidences the API returns. If none are returned, ``confidence`` is ``None``.
  It is never filled in with a default.
* The API key is sent in a header, not the URL, and error messages never include the URL or response body.
* **Not run against the live service**: the tests use a mocked transport. The response shape
  (``responses[0].fullTextAnnotation.pages[].blocks[].paragraphs[].words[].confidence``) follows Google's public
  REST reference and is unverified live.

PDF text is read locally with PyMuPDF before OCR is ever called (see ``app.services.extraction``). To use another
engine (Textract, Azure, Tesseract) implement ``OCRProvider``.
"""

import base64
import time
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import ProviderBadRequestError, ProviderConfigurationError, ProviderError, ProviderOutputError
from app.integrations.base import OCRProvider, OCRResult
from app.integrations.real._http import RetryingHttp

SUPPORTED_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp", "image/tiff"}


def mean_word_confidence(annotation: dict[str, Any]) -> float | None:
    vals = [w["confidence"] for pg in annotation.get("pages") or [] for b in pg.get("blocks") or []
            for para in b.get("paragraphs") or [] for w in para.get("words") or []
            if isinstance(w.get("confidence"), (int, float))]
    return round(sum(vals) / len(vals), 4) if vals else None


class RealOCRProvider(RetryingHttp, OCRProvider):
    name = "google-vision"
    kind = "ocr"
    _URL = "https://vision.googleapis.com/v1/images:annotate"

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        if not s.ocr_api_key:
            raise ProviderConfigurationError("RealOCRProvider requires OCR_API_KEY.")
        self._init_http(timeout=s.ocr_timeout_seconds, retries=s.ocr_max_retries, client=client, sleep=sleep)
        self._key, self._max_bytes = s.ocr_api_key, s.ocr_max_image_bytes

    def extract_text(self, data, mime_type, filename, hints=None) -> OCRResult:
        # `hints` (derived from the complaint) are deliberately NOT sent: the OCR must read the image, not be primed.
        if mime_type not in SUPPORTED_MIME:
            raise ProviderBadRequestError(f"OCR does not support '{mime_type}'.")
        if len(data) > self._max_bytes:
            raise ProviderBadRequestError(
                f"The image is {len(data) // 1_000_000} MB, over the {self._max_bytes // 1_000_000} MB OCR limit.")
        body = {"requests": [{"image": {"content": base64.b64encode(data).decode()},
                              "features": [{"type": "DOCUMENT_TEXT_DETECTION"}]}]}
        res = self._call("POST", self._URL, task="ocr", headers={"X-Goog-Api-Key": self._key}, json=body)
        responses = res.get("responses") if isinstance(res, dict) else None
        if not isinstance(responses, list) or not responses or not isinstance(responses[0], dict):
            raise ProviderOutputError("The OCR service returned an unexpected response.")
        item = responses[0]
        if item.get("error"):  # Vision reports per-image failures inside an HTTP 200
            code = (item["error"] or {}).get("code")
            raise ProviderError(f"The OCR service could not read the image (code {code}).")
        annotation = item.get("fullTextAnnotation") or {}
        text = annotation.get("text") or ""
        return OCRResult(text=text, confidence=mean_word_confidence(annotation) if text else None,
                         engine=self.name)
