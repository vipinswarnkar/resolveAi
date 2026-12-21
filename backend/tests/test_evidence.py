import pymupdf

from app.utils.files import safe_filename
from tests.conftest import API


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _upload(client, auth, cid, name, data, mime="application/octet-stream", **form):
    return client.post(f"{API}/complaints/{cid}/evidence", headers=auth,
                       files={"file": (name, data, mime)}, data=form)


def test_pdf_text_extraction_and_extracted_info(client, auth, complaint):
    pdf = _pdf("TAX INVOICE Sold by: Acme Electronics Pvt Ltd Order ID: OD123456789 "
               "Date: 15/01/2025 Total Rs 4,999.00 12 month warranty")
    r = _upload(client, auth, complaint["id"], "invoice.pdf", pdf)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["extraction_status"] == "completed" and body["category"] == "invoice"
    assert 4999.0 in body["extracted_info"]["amounts"]
    assert "2025-01-15" in body["extracted_info"]["dates"]
    assert "OD123456789" in body["extracted_info"]["order_ids"]
    detail = client.get(f"{API}/evidence/{body['id']}", headers=auth).json()
    assert "TAX INVOICE" in detail["extracted_text"]


def test_image_uses_mock_ocr_and_is_labelled_simulated(client, auth, complaint):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    r = _upload(client, auth, complaint["id"], "chat_screenshot.png", png)
    assert r.status_code == 201
    body = r.json()
    assert body["extraction_status"] == "completed"
    assert body["meta"]["simulated"] is True
    assert body["category"] == "screenshot"
    detail = client.get(f"{API}/evidence/{body['id']}", headers=auth).json()
    assert "SIMULATED OCR" in detail["extracted_text"]
    assert "Acme Electronics" in detail["extracted_text"]  # hints keep mock output consistent


def test_text_and_eml_files(client, auth, complaint):
    r = _upload(client, auth, complaint["id"], "notes.txt", b"Company refused refund on 2025-02-01.")
    assert r.status_code == 201 and r.json()["extraction_status"] == "completed"
    eml = b"From: support@acme.example\nTo: me@example.com\nSubject: Refund\n\nWe cannot refund this order."
    r = _upload(client, auth, complaint["id"], "mail.eml", eml)
    assert r.status_code == 201
    assert "cannot refund" in client.get(f"{API}/evidence/{r.json()['id']}", headers=auth).json()["extracted_text"]


def test_rejects_bad_files(client, auth, complaint):
    cid = complaint["id"]
    assert _upload(client, auth, cid, "malware.exe", b"MZ\x90\x00").status_code == 422
    assert _upload(client, auth, cid, "fake.pdf", b"this is not a pdf").status_code == 422
    assert _upload(client, auth, cid, "fake.png", b"%PDF-1.4 hello").status_code == 422
    assert _upload(client, auth, cid, "binary.txt", b"\x00\x01\x02\x03binary").status_code == 422
    assert _upload(client, auth, cid, "empty.txt", b"").status_code == 422
    assert _upload(client, auth, cid, "noext", b"hello there").status_code == 422
    assert _upload(client, auth, cid, "ok.txt", b"hello", category="bogus").status_code == 422


def test_size_limit(client, auth, complaint):
    big = b"a" * (1024 * 1024 + 10)  # MAX_UPLOAD_MB=1 in tests
    r = _upload(client, auth, complaint["id"], "big.txt", big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "file_too_large"


def test_filename_sanitisation_and_server_side_storage_name(client, auth, complaint):
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("..\\..\\win\\system32\\x.txt") == "x.txt"
    assert safe_filename("a<b>:c|d?.txt") == "a_b__c_d_.txt"
    assert safe_filename("") == "upload" and safe_filename("...") == "upload"
    r = _upload(client, auth, complaint["id"], "../../evil.txt", b"Refund notes here.")
    assert r.status_code == 201 and r.json()["original_filename"] == "evil.txt"


def test_vault_category_download_reprocess_delete(client, auth, complaint):
    from app.core.config import get_settings
    cid = complaint["id"]
    ev = _upload(client, auth, cid, "receipt.txt", b"Receipt Rs 4999 paid on 2025-01-15").json()
    vault = client.get(f"{API}/evidence", headers=auth).json()
    assert len(vault) == 1 and vault[0]["complaint_title"] == complaint["title"]

    r = client.patch(f"{API}/evidence/{ev['id']}", json={"category": "payment_record"}, headers=auth)
    assert r.json()["category"] == "payment_record"
    assert client.patch(f"{API}/evidence/{ev['id']}", json={"category": "x"}, headers=auth).status_code == 422

    d = client.get(f"{API}/evidence/{ev['id']}/download", headers=auth)
    assert d.status_code == 200 and d.content == b"Receipt Rs 4999 paid on 2025-01-15"
    assert d.headers["x-content-type-options"] == "nosniff"

    assert client.post(f"{API}/evidence/{ev['id']}/reprocess", headers=auth).json()["extraction_status"] == "completed"

    files = [p for p in get_settings().storage_path.rglob("*.txt") if p.is_file()]  # uploads only; excludes checkpoints.sqlite
    assert len(files) == 1
    assert client.delete(f"{API}/evidence/{ev['id']}", headers=auth).status_code == 204
    assert not [p for p in get_settings().storage_path.rglob("*.txt")]
    assert client.get(f"{API}/evidence", headers=auth).json() == []


def test_deleting_complaint_removes_files_and_account_deletion_purges(client, auth, complaint):
    from app.core.config import get_settings
    cid = complaint["id"]
    _upload(client, auth, cid, "a.txt", b"hello evidence")
    assert client.delete(f"{API}/complaints/{cid}", headers=auth).status_code == 204
    assert not [p for p in get_settings().storage_path.rglob("*.txt")]

    c2 = client.post(f"{API}/complaints", json={**complaint, "transaction_amount": "10"}, headers=auth).json()
    _upload(client, auth, c2["id"], "b.txt", b"hello again")
    assert client.request("DELETE", f"{API}/auth/me", headers=auth, json={"password": "Passw0rd!x"}).status_code == 204
    assert not [p for p in get_settings().storage_path.rglob("*.txt")]


def test_corrupt_pdf_marks_failed_but_keeps_upload(client, auth, complaint):
    r = _upload(client, auth, complaint["id"], "broken.pdf", b"%PDF-1.4\n garbage garbage")
    assert r.status_code == 201
    assert r.json()["extraction_status"] == "failed"
