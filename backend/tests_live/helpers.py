"""Pure helpers for the live tests. No network, so they are unit-tested in the ordinary suite (tests/test_live_suite_gating.py)."""

import math


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        raise ValueError("zero vector")
    return dot / (na * nb)


def render_text_png(text: str, *, width: int = 900, height: int = 220, fontsize: int = 34, dpi: int = 150) -> bytes:
    """A PNG of ``text`` in a plain font on white: a known-answer fixture for OCR (the words are test data, not a document)."""
    import pymupdf  # PyMuPDF, already a dependency of the app

    doc = pymupdf.open()
    try:
        page = doc.new_page(width=width, height=height)
        if text:
            page.insert_text((40, height / 2), text, fontsize=fontsize, fontname="helv")
        return page.get_pixmap(dpi=dpi).tobytes("png")
    finally:
        doc.close()


def squash(text: str) -> str:
    """Lower-case and drop whitespace, so 'Order  4821' and 'order4821' compare equal."""
    return "".join(text.split()).lower()
