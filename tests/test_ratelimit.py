# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import pytest

from qaechi.parser import llm, ratelimit, redisconn


class Clock:
    """A fake clock; sleeping moves it forward."""

    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(ratelimit, "_clock", c)
    monkeypatch.setattr(ratelimit, "_sleep", c.sleep)
    monkeypatch.setattr(ratelimit.random, "random", lambda: 1.0)  # no jitter
    return c


class TooMany(Exception):
    def __init__(self, retry_after=None):
        super().__init__("429 Too Many Requests")
        self.status_code = 429
        headers = {"retry-after": str(retry_after)} if retry_after is not None else {}
        self.response = type("Resp", (), {"headers": headers, "status_code": 429})()


def test_off_unless_a_limit_is_set():
    assert ratelimit.get_limiter() is None
    assert ratelimit.backend_name() == "off"
    assert ratelimit.call(lambda: "ok", kind="chat", model="m", chars=10) == "ok"


def test_settings_pick_the_local_limiter(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_RPM", "60")
    limiter = ratelimit.get_limiter()
    assert isinstance(limiter, ratelimit.LocalLimiter)
    assert ratelimit.get_limiter() is limiter  # one per process
    monkeypatch.setenv("QAECHI_LLM_TPM", "1000")
    assert ratelimit.get_limiter() is not limiter  # settings changed


def test_requests_per_minute(clock):
    lim = ratelimit.LocalLimiter(rpm=2, tpm=0, clock=clock)
    assert lim.try_acquire("m", 10) == 0
    assert lim.try_acquire("m", 10) == 0
    assert lim.try_acquire("m", 10) == pytest.approx(30.0)
    assert lim.try_acquire("other-model", 10) == 0  # buckets are per model
    clock.now += 30
    assert lim.try_acquire("m", 10) == 0


def test_tokens_per_minute(clock):
    lim = ratelimit.LocalLimiter(rpm=0, tpm=600, clock=clock)
    assert lim.try_acquire("m", 500) == 0
    assert lim.try_acquire("m", 200) == pytest.approx(10.0)  # 100 missing at 10/s
    clock.now += 60
    # Bigger than the whole bucket: waits for a full bucket instead of forever.
    assert lim.try_acquire("m", 5000) == 0
    assert lim.try_acquire("m", 1) > 0


def test_pause(clock):
    lim = ratelimit.LocalLimiter(rpm=100, tpm=0, clock=clock)
    lim.pause("m", 5)
    assert lim.try_acquire("m", 1) == pytest.approx(5.0)
    clock.now += 5
    assert lim.try_acquire("m", 1) == 0


def test_calls_wait_their_turn(monkeypatch, clock, metrics):
    monkeypatch.setenv("QAECHI_LLM_RPM", "1")
    ratelimit.set_limiter(ratelimit.LocalLimiter(rpm=1, tpm=0, clock=clock))
    assert ratelimit.call(lambda: 1, kind="chat", model="m", chars=10) == 1
    assert ratelimit.call(lambda: 2, kind="chat", model="m", chars=10) == 2
    assert sum(clock.slept) == pytest.approx(60.0)
    throttled = [(p.attributes["call"], p.attributes["reason"], p.value)
                 for p in metrics("qaechi.llm.throttled")]
    assert throttled == [("chat", "limit", 1)]
    (wait,) = metrics("qaechi.llm.throttle.wait")
    assert wait.sum == pytest.approx(60.0)


def test_waiting_too_long_fails(monkeypatch, clock):
    monkeypatch.setenv("QAECHI_LLM_MAX_WAIT_SECONDS", "10")
    ratelimit.set_limiter(ratelimit.LocalLimiter(rpm=1, tpm=0, clock=clock))
    ratelimit.call(lambda: None, kind="chat", model="m", chars=1)
    with pytest.raises(ratelimit.RateLimitExceeded, match="QAECHI_LLM_MAX_WAIT_SECONDS"):
        ratelimit.call(lambda: None, kind="chat", model="m", chars=1)


def test_backoff_on_429(clock, metrics):
    answers = [TooMany(), TooMany(retry_after=7), "done"]

    def fn():
        item = answers.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    assert ratelimit.call(fn, kind="embed", model="m", chars=1) == "done"
    assert clock.slept == [1.0, 7.0]  # 2**0, then the provider's Retry-After
    reasons = {(p.attributes["call"], p.attributes["reason"]): p.value
               for p in metrics("qaechi.llm.throttled")}
    assert reasons == {("embed", "429"): 2}


def test_429_pauses_the_shared_limiter(monkeypatch, clock):
    lim = ratelimit.LocalLimiter(rpm=1000, tpm=0, clock=clock)
    ratelimit.set_limiter(lim)
    started = clock.now
    held = []

    def fn():
        if not held:
            held.append(1)
            raise TooMany(retry_after=3)
        return "ok"

    assert ratelimit.call(fn, kind="chat", model="m", chars=1) == "ok"
    # Every caller of this limiter was held until the backoff ended.
    assert lim._paused["openai:m"] == pytest.approx(started + 3)


def test_429_retries_run_out(monkeypatch, clock):
    monkeypatch.setenv("QAECHI_LLM_RATE_LIMIT_RETRIES", "2")
    calls = []

    def fn():
        calls.append(1)
        raise TooMany()

    with pytest.raises(TooMany):
        ratelimit.call(fn, kind="chat", model="m", chars=1)
    assert len(calls) == 3


def test_other_errors_are_not_retried(clock):
    calls = []

    def fn():
        calls.append(1)
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        ratelimit.call(fn, kind="chat", model="m", chars=1)
    assert calls == [1] and clock.slept == []


def test_structured_goes_through_the_limiter(monkeypatch):
    from pydantic import BaseModel

    from qaechi.parser.providers import openai

    class Answer(BaseModel):
        n: int

    seen = {}

    def fake_call(fn, *, kind, model, chars, provider):
        seen.update(kind=kind, model=model, chars=chars, provider=provider)
        return fn()

    class Raw:
        usage_metadata = {"input_tokens": 120, "output_tokens": 30}

    class Runnable:
        def invoke(self, messages):
            seen["messages"] = messages
            return {"raw": Raw(), "parsed": Answer(n=len(messages)), "parsing_error": None}

    class Chat:
        def with_structured_output(self, schema, method, include_raw):
            seen["method"] = method
            return Runnable()

    calls = []
    monkeypatch.setattr(llm.telemetry, "record_llm_call", lambda *a: calls.append(a))

    monkeypatch.setattr(ratelimit, "call", fake_call)
    monkeypatch.setattr(openai, "chat_model", lambda model=None: Chat())
    monkeypatch.setenv("QAECHI_LLM_MODEL", "some-model")
    out = llm.structured(Answer, "abc", "defgh")
    assert out == Answer(n=2)
    assert calls[0][:3] == ("chat", "openai", "some-model") and calls[0][4:] == (120, 30)
    assert seen == {"kind": "chat", "model": "some-model", "chars": 8, "provider": "openai",
                    "method": "function_calling",
                    "messages": [{"role": "system", "content": "abc"},
                                 {"role": "user", "content": "defgh"}]}


def test_estimate_grows_with_input():
    assert ratelimit.estimate_tokens(0) == ratelimit.OUTPUT_RESERVE_TOKENS
    assert ratelimit.estimate_tokens(3000) == 1000 + ratelimit.OUTPUT_RESERVE_TOKENS


# --- Redis: buckets shared by several processes --------------------------------------

@pytest.fixture
def redis_server():
    fakeredis = pytest.importorskip("fakeredis")
    pytest.importorskip("lupa")
    return fakeredis.FakeServer()


def test_redis_buckets_are_shared(redis_server):
    import fakeredis

    api = ratelimit.RedisLimiter(fakeredis.FakeRedis(server=redis_server), rpm=2, tpm=0)
    worker = ratelimit.RedisLimiter(fakeredis.FakeRedis(server=redis_server), rpm=2, tpm=0)
    assert api.try_acquire("m", 1) == 0
    assert worker.try_acquire("m", 1) == 0
    wait = api.try_acquire("m", 1)
    assert 29 < wait <= 30
    assert worker.try_acquire("other", 1) == 0


def test_redis_tokens_and_shared_pause(redis_server):
    import fakeredis

    a = ratelimit.RedisLimiter(fakeredis.FakeRedis(server=redis_server), rpm=0, tpm=600)
    b = ratelimit.RedisLimiter(fakeredis.FakeRedis(server=redis_server), rpm=0, tpm=600)
    assert a.try_acquire("m", 500) == 0
    assert 9 < b.try_acquire("m", 200) <= 10
    a.pause("m", 20)
    assert 19 < b.try_acquire("m", 1) <= 20


def test_redis_from_settings(monkeypatch, redis_server):
    import fakeredis

    url = "redis://limit-test:6379/0"
    redisconn.set_client(url, fakeredis.FakeRedis(server=redis_server))
    monkeypatch.setenv("QAECHI_REDIS_URL", url)
    monkeypatch.setenv("QAECHI_LLM_TPM", "1000")
    try:
        assert ratelimit.backend_name() == "redis"
    finally:
        redisconn.set_client(url, None)


def test_redis_down_falls_back_to_local(clock):
    class Down:
        def register_script(self, script):
            def run(**_):
                raise ConnectionError("redis down")
            return run

        def pttl(self, key):
            raise ConnectionError("redis down")

    lim = ratelimit.RedisLimiter(Down(), rpm=1, tpm=0)
    assert lim.try_acquire("m", 1) == 0
    assert lim.try_acquire("m", 1) > 0
    lim.pause("m", 1)  # logged, not raised
