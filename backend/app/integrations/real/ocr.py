import base64

import httpx

from app.core.config import Settings
from app.core.errors import ProviderConfigurationError, ProviderError
from app.integrations.base import OCRProvider, OCRResult


class RealOCRProvider(OCRProvider):
    """OCR for images via Google Cloud Vision (REST, API-key auth).

    Swap this class for Textract / Azure / Tesseract by implementing ``OCRProvider``.
    PDF text is extracted locally with PyMuPDF before OCR is ever called.
    """

    name = "google-vision"

    def __init__(self, s: Settings) -> None:
        if not s.ocr_api_key:
            raise ProviderConfigurationError("RealOCRProvider requires OCR_API_KEY.")
        self._key = s.ocr_api_key

    def extract_text(self, data, mime_type, filename, hints=None) -> OCRResult:
        body = {"requests": [{"image": {"content": base64.b64encode(data).decode()},
                              "features": [{"type": "DOCUMENT_TEXT_DETECTION"}]}]}
        try:
            r = httpx.post(
                "https://vision.googleapis.com/v1/images:annotate",
                params={"key": self._key}, json=body, timeout=60,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"OCR request failed: {type(exc).__name__}") from exc
        resp = (r.json().get("responses") or [{}])[0]
        text = (resp.get("fullTextAnnotation") or {}).get("text", "")
        return OCRResult(text=text, confidence=0.8 if text else 0.0, engine=self.name)
