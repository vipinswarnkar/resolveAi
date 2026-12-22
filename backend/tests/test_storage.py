"""Storage providers: local, S3 (against moto's in-process S3 emulation and a fault-injecting fake), encryption."""
import io

import boto3
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from moto import mock_aws

from app import storage as storage_pkg
from app.core import config
from app.storage.base import InvalidKey, StorageError, StorageNotFound, validate_key
from app.storage.crypto import MAGIC, EncryptedStorage
from app.storage.local import LocalStorage
from app.storage.s3 import S3Storage
from cryptography.fernet import Fernet
from tests.conftest import API

KEY = "u1/c1/file.pdf"


def contract(st):
    """Behaviour every provider must share."""
    assert not st.exists(KEY)
    st.put(KEY, b"hello world", "application/pdf")
    assert st.exists(KEY) and st.get(KEY) == b"hello world"
    assert b"".join(st.stream(KEY, chunk_size=4)) == b"hello world"
    st.put(KEY, b"replaced")  # overwrite
    assert st.get(KEY) == b"replaced"
    st.delete(KEY)
    st.delete(KEY)  # idempotent
    assert not st.exists(KEY)
    with pytest.raises(StorageNotFound):
        st.get(KEY)
    with pytest.raises(StorageNotFound):
        st.stream(KEY)
    st.check()


@pytest.mark.parametrize("bad", ["", "/abs", "../x", "a/../../x", "a//b", "a/./b", "a\\b", "a\x00b", "a/\nb", "x" * 501])
def test_unsafe_keys_are_rejected(bad):
    with pytest.raises(InvalidKey):
        validate_key(bad)


def test_local_contract_and_traversal(tmp_path):
    st = LocalStorage(tmp_path / "root")
    contract(st)
    for bad in ("../outside", "/etc/passwd", "a/../../b"):
        with pytest.raises(InvalidKey):
            st.get(bad)
    (tmp_path / "secret.txt").write_text("nope")
    (tmp_path / "root" / "link").symlink_to(tmp_path)  # a symlink escaping the root must not be followed
    with pytest.raises(StorageNotFound):
        st.get("link/secret.txt")


def test_local_writes_are_atomic_and_leave_no_temp_files(tmp_path):
    st = LocalStorage(tmp_path)
    st.put("a/b.bin", b"x" * 1000)
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == ["b.bin"]


def test_local_check_fails_when_not_writable(tmp_path):
    st = LocalStorage(tmp_path)
    tmp_path.chmod(0o500)
    try:
        import os
        if os.geteuid() == 0:
            pytest.skip("root ignores directory permissions")
        with pytest.raises(StorageError):
            st.check()
    finally:
        tmp_path.chmod(0o700)


@pytest.fixture
def s3():
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="rai-test")
        yield S3Storage("rai-test", prefix="evidence", region="us-east-1",
                        access_key_id="testing", secret_access_key="testing")


def test_s3_contract_prefix_and_server_side_encryption(s3):
    contract(s3)
    s3.put(KEY, b"data", "application/pdf")
    raw = boto3.client("s3", region_name="us-east-1")
    head = raw.head_object(Bucket="rai-test", Key=f"evidence/{KEY}")  # the prefix is applied
    assert head["ServerSideEncryption"] == "AES256" and head["ContentType"] == "application/pdf"


def test_s3_kms_mode_sends_the_key_id():
    calls = []

    class Fake:
        def put_object(self, **kw):
            calls.append(kw)

    S3Storage("b", sse="aws:kms", kms_key_id="alias/rai", client=Fake()).put("a/b", b"x")
    assert calls[0]["ServerSideEncryption"] == "aws:kms" and calls[0]["SSEKMSKeyId"] == "alias/rai"
    calls.clear()
    S3Storage("b", sse="", client=Fake()).put("a/b", b"x")
    assert "ServerSideEncryption" not in calls[0]


def test_s3_missing_bucket_is_a_config_error():
    with pytest.raises(StorageError):
        S3Storage("")


def _client_error(code):
    return ClientError({"Error": {"Code": code, "Message": "secret-bucket-name AKIAIOSFODNN7EXAMPLE"}}, "Op")


class Faulty:
    def __init__(self, exc):
        self.exc = exc

    def __getattr__(self, name):
        def _raise(**kw):
            raise self.exc
        return _raise


@pytest.mark.parametrize("exc,expected", [
    (_client_error("NoSuchKey"), StorageNotFound),
    (_client_error("AccessDenied"), StorageError),
    (_client_error("SlowDown"), StorageError),
    (EndpointConnectionError(endpoint_url="https://s3.example"), StorageError),
])
def test_s3_errors_are_wrapped_and_never_leak_details(exc, expected, caplog):
    st = S3Storage("b", client=Faulty(exc))
    with pytest.raises(expected) as e:
        st.get(KEY)
    assert "AKIA" not in str(e.value) and "secret-bucket" not in str(e.value)
    assert "AKIA" not in caplog.text
    assert (st.exists(KEY) is False) if exc is not None and "NoSuchKey" in str(exc) else True
    if expected is StorageError:
        for op in (lambda: st.put(KEY, b"x"), lambda: st.delete(KEY), st.check):
            with pytest.raises(StorageError):
                op()


def test_s3_exists_distinguishes_missing_from_failure():
    assert S3Storage("b", client=Faulty(_client_error("404"))).exists(KEY) is False
    with pytest.raises(StorageError):
        S3Storage("b", client=Faulty(_client_error("AccessDenied"))).exists(KEY)


def test_s3_stream_failure_midway_is_a_storage_error():
    class Body(io.BytesIO):
        def iter_chunks(self, n):
            yield b"abc"
            raise _client_error("InternalError")

    class C:
        def get_object(self, **kw):
            return {"Body": Body(b"abc")}

    it = S3Storage("b", client=C()).stream(KEY)
    assert next(it) == b"abc"
    with pytest.raises(StorageError):
        next(it)


def test_encrypted_storage_contract_and_ciphertext_on_disk(tmp_path):
    inner = LocalStorage(tmp_path)
    st = EncryptedStorage(inner, [Fernet.generate_key().decode()])
    contract(st)
    st.put(KEY, b"super secret invoice")
    raw = inner.get(KEY)
    assert raw.startswith(MAGIC) and b"super secret invoice" not in raw


def test_encryption_key_rotation_and_legacy_plaintext(tmp_path):
    inner = LocalStorage(tmp_path)
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    EncryptedStorage(inner, [old]).put(KEY, b"v1")
    inner.put("legacy/plain.txt", b"written before encryption was on")
    rotated = EncryptedStorage(inner, [new, old])  # new key encrypts; the old one still decrypts
    assert rotated.get(KEY) == b"v1" and rotated.get("legacy/plain.txt") == b"written before encryption was on"
    rotated.put("k/new", b"v2")
    with pytest.raises(StorageError):
        EncryptedStorage(inner, [old]).get("k/new")  # the old key alone cannot read what the new key wrote
    tampered = bytearray(inner.get("k/new"))
    tampered[-3] ^= 1
    inner.put("k/new", bytes(tampered))
    with pytest.raises(StorageError):
        rotated.get("k/new")


def test_bad_encryption_keys_are_rejected(tmp_path):
    for keys in ([], ["not-a-key"]):
        with pytest.raises(StorageError):
            EncryptedStorage(LocalStorage(tmp_path), keys)


# ----------------------------------------------------------------------------------- wiring into the app
def _env(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()
    storage_pkg.clear_override()


@pytest.fixture(autouse=True)
def _reset():
    yield
    config.get_settings.cache_clear()
    storage_pkg.clear_override()


def test_factory_selects_backend_and_validates_settings(monkeypatch, tmp_path):
    assert storage_pkg.get_storage().name == "local"
    _env(monkeypatch, STORAGE_ENCRYPTION_KEYS=Fernet.generate_key().decode())
    assert storage_pkg.get_storage().name == "local+encrypted"
    monkeypatch.delenv("STORAGE_ENCRYPTION_KEYS")
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="bkt1")
        _env(monkeypatch, STORAGE_BACKEND="s3", S3_BUCKET="bkt1", S3_REGION="us-east-1",
             S3_ACCESS_KEY_ID="testing", S3_SECRET_ACCESS_KEY="testing")
        st = storage_pkg.get_storage()
        assert st.name == "s3" and storage_pkg.get_storage() is st  # cached
        st.check()
    for k in ("STORAGE_BACKEND", "S3_BUCKET", "S3_REGION", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(k)
    for bad in ({"STORAGE_BACKEND": "ftp"}, {"STORAGE_BACKEND": "s3"}, {"S3_SSE": "none"}, {"S3_ACCESS_KEY_ID": "x"}):
        _env(monkeypatch, **bad)
        with pytest.raises(Exception):
            config.get_settings()
        for k in bad:
            monkeypatch.delenv(k)


def test_evidence_end_to_end_on_s3_with_encryption(client, auth, complaint, monkeypatch):
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="e2e")
        _env(monkeypatch, STORAGE_BACKEND="s3", S3_BUCKET="e2e", S3_REGION="us-east-1", S3_ACCESS_KEY_ID="testing",
             S3_SECRET_ACCESS_KEY="testing", STORAGE_ENCRYPTION_KEYS=Fernet.generate_key().decode())
        up = client.post(f"{API}/complaints/{complaint['id']}/evidence", headers=auth,
                         files={"file": ("bill.txt", b"Invoice 77\nTotal Rs 4999\n", "text/plain")})
        assert up.status_code == 201, up.text
        ev = up.json()
        objs = boto3.client("s3", region_name="us-east-1").list_objects_v2(Bucket="e2e")["Contents"]
        assert len(objs) == 1
        stored = boto3.client("s3", region_name="us-east-1").get_object(Bucket="e2e", Key=objs[0]["Key"])["Body"].read()
        assert stored.startswith(MAGIC) and b"Invoice 77" not in stored  # ciphertext in the bucket
        d = client.get(f"{API}/evidence/{ev['id']}/download", headers=auth)
        assert d.status_code == 200 and d.content == b"Invoice 77\nTotal Rs 4999\n"
        assert d.headers["x-content-type-options"] == "nosniff" and "bill.txt" in d.headers["content-disposition"]
        assert client.post(f"{API}/evidence/{ev['id']}/reprocess", headers=auth).status_code == 200
        assert client.get(f"{API}/evidence/{ev['id']}/download", headers=auth.copy() | {"Authorization": "Bearer x"}).status_code == 401
        assert client.delete(f"{API}/evidence/{ev['id']}", headers=auth).status_code == 204
        assert "Contents" not in boto3.client("s3", region_name="us-east-1").list_objects_v2(Bucket="e2e")


def test_download_isolation_and_missing_file(client, auth, other_auth, complaint):
    up = client.post(f"{API}/complaints/{complaint['id']}/evidence", headers=auth,
                     files={"file": ("bill.txt", b"Invoice 1\n", "text/plain")}).json()
    assert client.get(f"{API}/evidence/{up['id']}/download", headers=other_auth).status_code == 404
    storage_pkg.get_storage().delete(
        __import__("app.models", fromlist=["Evidence"]).Evidence and _key_of(up["id"]))
    r = client.get(f"{API}/evidence/{up['id']}/download", headers=auth)
    assert r.status_code == 404 and r.json()["error"]["message"] == "Stored file is missing"


def _key_of(evidence_id):
    import uuid

    from app.db.session import SessionLocal
    from app.models import Evidence
    with SessionLocal() as db:
        return db.get(Evidence, uuid.UUID(evidence_id)).storage_path


def test_storage_outage_is_a_clean_503_and_health_reports_it(client, auth, complaint):
    class Down:
        name = "down"

        def _boom(self, *a, **k):
            raise StorageError("down")
        put = get = stream = exists = delete = check = _boom

    storage_pkg.set_override(Down())
    r = client.post(f"{API}/complaints/{complaint['id']}/evidence", headers=auth,
                    files={"file": ("bill.txt", b"Invoice 1\n", "text/plain")})
    assert r.status_code == 503 and r.json()["error"]["code"] == "storage_unavailable"
    assert client.get(f"{API}/complaints/{complaint['id']}/evidence", headers=auth).json() == []  # nothing half-saved
    h = client.get("/health/ready")
    assert h.status_code == 503 and h.json()["storage"] == "down"
