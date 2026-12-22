from datetime import datetime, timezone

import pytest

from app.security.pii import luhn_valid, redact, redact_with_report, verhoeff_valid


def with_verhoeff_check(prefix11: str) -> str:
    for d in range(10):
        if verhoeff_valid(prefix11 + str(d)):
            return prefix11 + str(d)
    raise AssertionError


AADHAAR = with_verhoeff_check("23456789012")
BAD_AADHAAR = AADHAAR[:-1] + str((int(AADHAAR[-1]) + 1) % 10)


def test_checksums_against_known_vectors():
    assert verhoeff_valid("2363") and not verhoeff_valid("2364")
    assert luhn_valid("4111111111111111") and luhn_valid("378282246310005") and not luhn_valid("4111111111111112")


def test_aadhaar_grouped_is_redacted_when_the_checksum_holds():
    g = f"{AADHAAR[:4]} {AADHAAR[4:8]} {AADHAAR[8:]}"
    r = redact_with_report(f"My Aadhaar is {g}, please verify.")
    assert g not in r.text and "[AADHAAR REDACTED]" in r.text and r.counts["AADHAAR"] == 1
    assert redact(f"id {AADHAAR[:4]}-{AADHAAR[4:8]}-{AADHAAR[8:]}") == "id [AADHAAR REDACTED]"
    bad = f"{BAD_AADHAAR[:4]} {BAD_AADHAAR[4:8]} {BAD_AADHAAR[8:]}"
    assert redact(bad) == bad  # fails Verhoeff: not an Aadhaar


def test_ungrouped_aadhaar_needs_a_keyword_so_order_ids_survive():
    assert redact(f"order {AADHAAR} was late") == f"order {AADHAAR} was late"
    assert "[AADHAAR REDACTED]" in redact(f"Aadhaar number {AADHAAR}")
    assert "[AADHAAR REDACTED]" in redact(f"UID: {AADHAAR}")


@pytest.mark.parametrize("pan", ["ABCPE1234F", "abcpe1234f"])
def test_pan(pan):
    assert redact(f"PAN {pan} on the invoice") == "PAN [PAN REDACTED] on the invoice"


def test_pan_lookalikes_are_kept():
    for s in ("ABCDE1234F", "ABCPE12345", "ORDERID123"):  # 4th letter not a valid holder type / wrong shape
        assert redact(s) == s


def test_cards():
    assert redact("card 4111 1111 1111 1111 was charged") == "card [CARD NUMBER REDACTED] was charged"
    assert redact("4111-1111-1111-1111") == "[CARD NUMBER REDACTED]"
    assert redact("amex 3782 822463 10005") == "amex [CARD NUMBER REDACTED]"
    assert redact("number 5555555555554444 end") == "number [CARD NUMBER REDACTED] end"
    for keep in ("1111 1111 1111 1111", "4111 1111 1111 1112", "ref 1234567890123456", "OD123456789012", "9999999999999999"):
        assert redact(keep) == keep, keep


def test_cvv_otp_pin_account_password_passport():
    assert redact("CVV 123") == "CVV [CVV REDACTED]"
    assert redact("cvv: 4567") == "cvv: [CVV REDACTED]"
    assert redact("The OTP is 482913, shared by mistake") == "The OTP is [OTP REDACTED], shared by mistake"
    assert redact("UPI PIN 4821") == "UPI PIN [PIN REDACTED]"
    assert redact("A/c No. 123456789012") == "A/c No. [BANK ACCOUNT REDACTED]"
    assert redact("account number: 00112233445566") == "account number: [BANK ACCOUNT REDACTED]"
    assert redact("my password is hunter2!") == "my password is [PASSWORD REDACTED]"
    assert redact("Passport No. K1234567") == "Passport No. [PASSPORT REDACTED]"


def test_ordinary_complaint_text_is_untouched():
    t = ("I bought headphones (order OD123456789) on 15 Jan 2025 for Rs 4,999 from Acme Electronics Pvt Ltd. "
         "Call me on 9876543210 or write to asha@example.com. Transaction id 402512345678, invoice INV-2025-0042, pin code 560001.")
    assert redact(t) == t


def test_idempotent_and_safe_on_empty():
    once = redact("password is abc and CVV 123")
    assert redact(once) == once
    assert redact("") == "" and redact_with_report("").total == 0


def test_multiple_in_one_text_are_counted():
    r = redact_with_report("PAN ABCPE1234F, card 4111 1111 1111 1111, OTP 123456")
    assert r.total == 3 and set(r.counts) == {"PAN", "CARD NUMBER", "OTP"}


# ------------------------------------------------------------------------------------ provider wrappers
from app.integrations.base import SearchResult  # noqa: E402
from app.integrations.redacting import RedactingEmbeddings, RedactingLLM, RedactingSearch  # noqa: E402

SECRET = "PAN ABCPE1234F and card 4111 1111 1111 1111"


class _Rec:
    name, model, is_simulated, dimension = "x", "m", False, 3

    def __init__(self):
        self.seen = []

    def complete_structured(self, **kw):
        self.seen.append(kw["prompt"])
        return "ok"

    def complete_with_tools(self, *, handler, **kw):
        self.seen.append(kw["prompt"])
        self.seen.append(handler("web_search", {"query": "refund ABCPE1234F policy"}))
        return "ok", []

    def search(self, query, **kw):
        self.seen.append(query)
        return [SearchResult(title="t", url="https://a.gov.in", snippet="s", retrieved_at=datetime.now(timezone.utc))]

    def embed(self, texts):
        self.seen.extend(texts)
        return [[0.0, 0.0, 0.0] for _ in texts]


def test_wrappers_clean_what_is_sent_and_pass_results_through():
    inner = _Rec()
    llm = RedactingLLM(inner)
    assert llm.complete_structured(task="t", system="s", prompt=SECRET, schema=str) == "ok"
    assert "ABCPE1234F" not in inner.seen[0] and "4111" not in inner.seen[0] and "[PAN REDACTED]" in inner.seen[0]
    assert llm.name == "x" and llm.model == "m" and llm.is_simulated is False  # attributes still reach the real provider

    inner2 = _Rec()
    seen_by_handler = []
    RedactingLLM(inner2).complete_with_tools(task="t", system="s", prompt=SECRET, tools=[], schema=str,
                                             handler=lambda n, a: seen_by_handler.append(a) or "result")
    assert "ABCPE1234F" not in inner2.seen[0] and seen_by_handler[0]["query"] == "refund [PAN REDACTED] policy"

    s = _Rec()
    res = RedactingSearch(s).search(f"refund {SECRET}")
    assert "4111" not in s.seen[0] and res[0].url == "https://a.gov.in"

    e = _Rec()
    vecs = RedactingEmbeddings(e).embed([SECRET, "plain"])
    assert "4111" not in e.seen[0] and e.seen[1] == "plain" and len(vecs) == 2 and RedactingEmbeddings(e).dimension == 3


def test_factory_wraps_real_providers_only_when_enabled(monkeypatch):
    from app.core import config
    from app.integrations import factory

    env = {"MOCK_MODE": "false", "LLM_PROVIDER": "claude", "ANTHROPIC_API_KEY": "sk-test-key-123456", "ANTHROPIC_MODEL": "claude-test",
           "SEARCH_PROVIDER": "tavily", "TAVILY_API_KEY": "tvly-test"}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    try:
        config.get_settings.cache_clear()
        factory.clear_overrides()
        assert isinstance(factory.get_llm(), RedactingLLM) and isinstance(factory.get_search(), RedactingSearch)
        assert factory.get_llm().name == "claude"
        monkeypatch.setenv("PII_REDACTION", "false")
        config.get_settings.cache_clear()
        factory.clear_overrides()
        assert not isinstance(factory.get_llm(), RedactingLLM)
    finally:
        config.get_settings.cache_clear()
        factory.clear_overrides()
