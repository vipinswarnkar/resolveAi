"""Google Vision OCR: a generated image with known words, and a blank image that must come back empty."""

from .conftest import require
from .helpers import render_text_png, squash


def _ocr(settings):
    from app.integrations.real.ocr import RealOCRProvider

    require(OCR_API_KEY=settings.ocr_api_key)
    return RealOCRProvider(settings)


def test_known_text_is_read_with_a_confidence_in_range(settings):
    ocr = _ocr(settings)
    res = ocr.extract_text(render_text_png("Invoice 4821 Total Rs 1999 Order 77"), "image/png", "fixture.png")
    flat = squash(res.text)
    for token in ("4821", "1999", "invoice"):
        assert token in flat, f"expected {token!r} in OCR output {res.text!r}"
    assert res.confidence is None or 0.0 <= res.confidence <= 1.0
    assert not res.is_simulated


def test_blank_image_yields_no_invented_text(settings):
    res = _ocr(settings).extract_text(render_text_png(""), "image/png", "blank.png")
    assert res.text.strip() == ""
    assert res.confidence is None, "no text means no confidence; a made-up value would be fabricated data"
