"""KB parsers (HTML, DOCX, text) and the shared HTML-to-text converter. No network."""
import zipfile

import pytest

from app.core.errors import ValidationAppError
from app.rag.chunking import chunk_document
from app.rag.parsers import read_pages
from app.utils.htmltext import html_to_text

HTML = """<html><head><title>T</title><style>.x{color:red}</style><script>alert('x')</script></head>
<body><h1>Section 2 Definitions</h1><p>In this Act, <b>consumer</b> means a person &amp; buyer.</p>
<table><tr><th>Item</th><th>Amount</th></tr><tr><td>Phone</td><td>Rs 100</td></tr></table>
<template><p>hidden</p></template><noscript>nojs</noscript></body></html>"""


def test_html_to_text_drops_scripts_and_keeps_table_structure():
    t = html_to_text(HTML)
    assert "alert" not in t and "color:red" not in t and "hidden" not in t and "nojs" not in t
    assert "Section 2 Definitions" in t and "consumer means a person & buyer." in t
    assert "Phone | Rs 100" in t.replace("\n", "") or "Phone | Rs 100" in t


def test_html_file_feeds_the_chunker_with_section_refs(tmp_path):
    f = tmp_path / "act.html"
    f.write_text(HTML, encoding="utf-8")
    chunks = chunk_document("act", read_pages(f))
    assert chunks and chunks[0].section_ref == "Section 2"


def _docx(path, paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}</w:body></w:document>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def test_docx_text_is_read_without_extra_dependencies(tmp_path):
    f = tmp_path / "rules.docx"
    _docx(f, ["Rule 4 Obligations", "The seller shall refund within the stated period."])
    pages = read_pages(f)
    assert pages[0][1].splitlines()[0] == "Rule 4 Obligations"
    assert chunk_document("rules", pages)[0].section_ref == "Rule 4"


def test_corrupt_and_empty_documents_are_rejected(tmp_path):
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ValidationAppError, match="not a readable"):
        read_pages(bad)
    empty = tmp_path / "e.html"
    empty.write_text("<html><script>x</script></html>")
    with pytest.raises(ValidationAppError, match="no readable text"):
        read_pages(empty)
    nodoc = tmp_path / "n.docx"
    with zipfile.ZipFile(nodoc, "w") as z:
        z.writestr("other.xml", "<a/>")
    with pytest.raises(ValidationAppError, match="not a readable"):
        read_pages(nodoc)


def test_cp1252_text_is_decoded(tmp_path):
    f = tmp_path / "a.txt"
    f.write_bytes("Section 3 Price ₹100".encode("cp1252", errors="replace"))
    assert "Section 3" in read_pages(f)[0][1]
