"""Rate limiter: memory and Redis backends behave the same; Redis is shared; an outage degrades safely."""
import threading
import time

import fakeredis
import pytest

from app.core import config
from app.core.errors import RateLimitError
from app.core.rate_limit import Limiter, MemoryBackend, RedisBackend
from tests.conftest import API


@pytest.fixture(params=["memory", "redis"])
def backend(request):
    if request.param == "memory":
        return MemoryBackend()
    return RedisBackend(fakeredis.FakeRedis())


def test_check_allows_up_to_the_limit_then_denies(backend):
    assert [backend.check("k", 3, 60) for _ in range(5)] == [True, True, True, False, False]
    assert backend.check("other", 3, 60)  # keys are independent


def test_denied_requests_do_not_extend_the_penalty(backend):
    for _ in range(3):
        backend.check("k", 3, 1)
    for _ in range(20):
        assert backend.check("k", 3, 1) is False
    time.sleep(1.15)
    assert backend.check("k", 3, 1) is True  # the window slid; 20 rejected hits were not counted


def test_blocked_hit_clear_semantics(backend):
    assert backend.blocked("login", 2, 60) is False
    backend.hit("login", 60)
    assert backend.blocked("login", 2, 60) is False
    backend.hit("login", 60)
    assert backend.blocked("login", 2, 60) is True
    backend.clear("login")
    assert backend.blocked("login", 2, 60) is False


def test_window_expiry(backend):
    backend.hit("k", 1)
    backend.hit("k", 1)
    assert backend.blocked("k", 2, 1)
    time.sleep(1.15)
    assert not backend.blocked("k", 2, 1)


def test_redis_limit_is_shared_between_processes():
    server = fakeredis.FakeServer()
    a, b = Limiter(), Limiter()
    a.use_redis_client(fakeredis.FakeRedis(server=server))
    b.use_redis_client(fakeredis.FakeRedis(server=server))
    for i in range(6):
        (a if i % 2 else b).check("auth:1.2.3.4:/login", 6, 60)  # six hits, alternating between the two "processes"
    with pytest.raises(RateLimitError):
        a.check("auth:1.2.3.4:/login", 6, 60)
    with pytest.raises(RateLimitError):
        b.check("auth:1.2.3.4:/login", 6, 60)
    b.clear("auth:1.2.3.4:/login")
    a.check("auth:1.2.3.4:/login", 6, 60)


def test_concurrent_checks_never_exceed_the_limit():
    lim = Limiter()
    lim.use_redis_client(fakeredis.FakeRedis())
    allowed, lock = [], threading.Lock()

    def work():
        for _ in range(10):
            try:
                lim.check("burst", 20, 60)
                with lock:
                    allowed.append(1)
            except RateLimitError:
                pass

    ts = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(allowed) == 20


def test_redis_outage_falls_back_to_per_process_limits(caplog):
    class Dead:
        def pipeline(self, *a, **k):
            raise ConnectionError("redis down")

        def __getattr__(self, name):
            raise ConnectionError("redis down")

    lim = Limiter()
    lim.use_redis_client(Dead())
    caplog.set_level("WARNING", logger="resolveai.ratelimit")
    for _ in range(3):
        lim.check("k", 3, 60)
    with pytest.raises(RateLimitError):  # still limited, not fail-open
        lim.check("k", 3, 60)
    assert caplog.text.count("rate_limit_redis_unavailable") == 1  # warned once, not per request
    lim.hit("login", 60)
    assert lim.blocked("login", 1, 60)
    lim.clear("login")
    assert not lim.blocked("login", 1, 60)


def test_backend_selection(monkeypatch):
    lim = Limiter()
    assert lim._backend() is lim.memory  # tests run with the default (auto + inline runner)
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "bogus")
    config.get_settings.cache_clear()
    with pytest.raises(Exception):
        config.get_settings()
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "redis")
    config.get_settings.cache_clear()
    assert isinstance(lim._backend(), RedisBackend)
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "auto")
    monkeypatch.setenv("TASK_RUNNER", "celery")
    config.get_settings.cache_clear()
    assert isinstance(Limiter()._backend(), RedisBackend)
    config.get_settings.cache_clear()


def test_login_lockout_uses_the_shared_limiter(client, monkeypatch):
    from app.core.rate_limit import limiter

    limiter.use_redis_client(fakeredis.FakeRedis())
    try:
        monkeypatch.setenv("LOGIN_MAX_FAILURES", "3")
        monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
        config.get_settings.cache_clear()
        client.post(f"{API}/auth/register", json={"name": "A B", "email": "lock@example.com", "password": "Passw0rd!x"})
        for _ in range(3):
            assert client.post(f"{API}/auth/login", json={"email": "lock@example.com", "password": "wrong-pass1"}).status_code == 401
        r = client.post(f"{API}/auth/login", json={"email": "lock@example.com", "password": "Passw0rd!x"})
        assert r.status_code == 429  # locked even with the right password
    finally:
        limiter.use_redis_client(None)
        limiter.reset()
        config.get_settings.cache_clear()
