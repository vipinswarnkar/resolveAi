"""Document intelligence: confidence scores, evidence linking to the complaint, HTML and e-mail inputs."""
import pytest

from app.services import document_intel, extraction
from app.utils.files import sniff_and_validate
from tests.conftest import API
from tests.test_ocr_documents import INVOICE, _upload, pdf, spans_for


def test_every_field_carries_a_confidence_and_stronger_labels_score_higher():
    r = document_intel.analyze(INVOICE, spans_for(INVOICE), "invoice")
    f = r["fields"]
    assert all(0 < v["confidence"] <= 1 for v in f.values()) and r["classification_confidence"] >= 0.8
    weak = document_intel.analyze("Receipt\nSold by: Zed Traders Pvt Ltd\nTotal 250.00\nDate: 01/02/2025", spans_for("x"), "receipt")
    assert weak["fields"]["total_amount"]["confidence"] < f["total_amount"]["confidence"]
    assert weak["fields"]["document_date"]["confidence"] < f["document_date"]["confidence"]  # bare "Date:" is weaker


def test_ocr_confidence_scales_field_confidence_and_unknown_is_capped():
    base = {**spans_for(INVOICE), "method": "ocr", "page_info": [{"page": 1, "method": "ocr"}]}
    high = document_intel.analyze(INVOICE, {**base, "confidence": 0.95, "low_confidence": False}, "invoice")
    low = document_intel.analyze(INVOICE, {**base, "confidence": 0.6, "low_confidence": True}, "invoice")
    unknown = document_intel.analyze(INVOICE, {**base, "confidence": None}, "invoice")
    t = lambda r: r["fields"]["total_amount"]["confidence"]  # noqa: E731
    assert t(high) > t(low) and unknown["fields"]["total_amount"]["confidence"] <= 0.5
    assert unknown["fields"]["total_amount"]["needs_review"] is True


def test_unclassifiable_text_has_zero_classification_confidence():
    assert document_intel.analyze("random notes", spans_for("x"))["classification_confidence"] == 0.0


FACTS = {"company_name": "Acme Electronics Private Limited", "transaction_amount": 4999.0,
         "transaction_date": "2025-01-15", "order_reference": "OD-123456789"}


def test_links_match_and_report_page_and_source_text():
    r = document_intel.link(document_intel.analyze(INVOICE, spans_for(INVOICE), "invoice"), FACTS)
    by = {x["field"]: x for x in r["links"]}
    assert {x["status"] for x in r["links"]} == {"match"} and r["link_summary"] == {"match": 4, "mismatch": 0, "not_found": 0}
    assert by["total_amount"]["page"] == 1 and "Grand Total" in by["total_amount"]["source_text"]
    assert not r["warnings"]


def test_mismatch_warns_without_changing_anything_and_missing_fields_are_not_found():
    intel = document_intel.analyze(INVOICE, spans_for(INVOICE), "invoice")
    r = document_intel.link(intel, {**FACTS, "transaction_amount": 5999.0, "company_name": "Zed Traders",
                                    "order_reference": "XX999999"})
    st = {x["field"]: x["status"] for x in r["links"]}
    assert st["total_amount"] == "mismatch" and st["seller"] == "mismatch" and st["order_id"] == "mismatch"
    assert st["document_date"] == "match"
    assert any("amount on this document (4999.0) differs" in w for w in r["warnings"])
    assert intel["fields"]["total_amount"]["value"] == 4999.0  # the document's value is never overwritten
    bare = document_intel.link(document_intel.analyze("TAX INVOICE\nThank you.", spans_for("x"), "invoice"), FACTS)
    assert {x["status"] for x in bare["links"]} == {"not_found"}
    assert document_intel.link(document_intel.analyze(INVOICE, spans_for(INVOICE)), {})["links"] == []


def test_uploaded_invoice_is_linked_to_its_complaint(client, auth, complaint):
    body = _upload(client, auth, complaint["id"], "invoice.pdf", pdf(INVOICE)).json()
    intel = body["meta"]["intel"]
    assert intel["link_summary"]["match"] >= 3 and intel["link_summary"]["mismatch"] == 0


# ------------------------------------------------------------------------------ HTML and e-mail inputs
ORDER_HTML = b"""<html><head><style>.a{}</style><script>evil()</script></head><body>
<h2>Order confirmation</h2><p>Order ID: OD123456789</p><table><tr><td>Order date</td><td>15/01/2025</td></tr>
<tr><td>Grand Total</td><td>Rs 4,999.00</td></tr></table><p>Sold by: Acme Electronics Pvt Ltd</p></body></html>"""


def test_html_is_an_allowed_upload_and_is_read_as_text_never_rendered():
    assert sniff_and_validate("page.html", ORDER_HTML) == (".html", "text/html", "html")
    text, meta = extraction.extract(ORDER_HTML, "html", "text/html", "page.html", None)
    assert "evil" not in text and "Order ID: OD123456789" in text and meta["method"] == "html"
    r = document_intel.analyze(text, meta)
    assert r["document_type"] == "order_confirmation" and r["fields"]["order_id"]["value"] == "OD123456789"
    assert r["fields"]["total_amount"]["value"] == 4999.0


def test_html_upload_end_to_end_and_binary_disguised_as_html_is_rejected(client, auth, complaint):
    r = _upload(client, auth, complaint["id"], "confirm.html", ORDER_HTML)
    assert r.status_code == 201 and r.json()["extraction_status"] == "completed"
    assert r.json()["meta"]["intel"]["document_type"] == "order_confirmation"
    bad = _upload(client, auth, complaint["id"], "x.html", b"\x00\x01\x02binary")
    assert bad.status_code in (400, 422)


def test_html_only_email_is_converted_and_attachments_are_listed_not_read():
    from email.message import EmailMessage

    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = "shop@acme.example", "asha@example.com", "Your order", "Wed, 15 Jan 2025 10:00:00 +0530"
    m.set_content("<html><body><p>Order OD123456789 shipped</p><script>x()</script></body></html>", subtype="html")
    m.add_attachment(b"%PDF-1.4 fake", maintype="application", subtype="pdf", filename="invoice.pdf")
    text = extraction._extract_eml(m.as_bytes())
    assert "Order OD123456789 shipped" in text and "<p>" not in text and "x()" not in text
    assert "Attachments not read: invoice.pdf" in text and text.startswith("From: shop@acme.example")


@pytest.mark.parametrize("kind", ["html"])
def test_download_of_html_evidence_is_an_attachment_with_nosniff(client, auth, complaint, kind):
    ev = _upload(client, auth, complaint["id"], "confirm.html", ORDER_HTML).json()
    r = client.get(f"{API}/evidence/{ev['id']}/download", headers=auth)
    assert r.headers["content-disposition"].startswith("attachment") and r.headers["x-content-type-options"] == "nosniff"
