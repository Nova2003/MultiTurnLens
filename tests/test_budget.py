from concurrent.futures import ThreadPoolExecutor
import pytest
import httpx
from adapters import model
from multiturnlens_core.storage import db, init
from multiturnlens_core.engine import DEFAULT


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "guard.sqlite"))
    init()
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "0.1")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-transport-only")
    return {**DEFAULT, "budget": 0.1, "retries": 0}


def test_zero_before_transport(setup, monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "0")
    with pytest.raises(model.BudgetStop):
        model.call("agent", [], setup, "x", "api")
    with db() as c:
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0


def test_outstanding_reservation_atomic(setup):
    def one(n):
        try:
            return model.reserve(str(n), "judge", "m", 0.1, 0.07, {}, False)
        except model.BudgetStop:
            return None

    with ThreadPoolExecutor(2) as pool:
        res = list(pool.map(one, range(2)))
    assert sum(x is not None for x in res) == 1


def test_single_run_limit(setup):
    model.reserve("x", "simulator", "m", 0.03, 0.02, {}, False)
    with pytest.raises(model.BudgetStop):
        model.reserve("x", "agent", "m", 0.03, 0.02, {}, False)


def test_uncertain_and_retry(setup, monkeypatch):
    class Transport:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, *a, **kw):
            raise httpx.ReadTimeout("test")

    monkeypatch.setattr(model.httpx, "Client", Transport)
    with pytest.raises(model.ModelError):
        model.call(
            "agent",
            [{"role": "user", "content": "x"}],
            {**setup, "retries": 1},
            "x",
            "api",
        )
    with db() as c:
        rows = c.execute("SELECT * FROM ledger").fetchall()
    assert len(rows) == 2 and all(
        r["status"] == "uncertain" and r["cost"] is None and r["reservation"] > 0
        for r in rows
    )


def test_price_mode(setup):
    assert model.prices("deepseek-flash", "api") == (2, 0.04, 8)
    assert model.prices("m", "local") == (0, 0, 0)


def test_compatible_response_accounting(setup, monkeypatch):
    import json

    client = httpx.Client

    def respond(request):
        payload = json.loads(request.content)
        assert payload["model"] == "deepseek-flash"
        assert payload["thinking"] == {"type": "disabled"}
        assert payload["max_tokens"] == setup["max_output"]
        return httpx.Response(
            200,
            json={
                "model": "fixture",
                "choices": [{"message": {"content": "已响应"}}],
                "usage": {
                    "prompt_tokens": 200,
                    "prompt_cache_hit_tokens": 50,
                    "completion_tokens": 20,
                    "total_tokens": 220,
                },
            },
        )

    monkeypatch.setattr(
        model.httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(respond), **kw),
    )
    assert (
        model.call(
            "agent",
            [{"role": "user", "content": "本地传输测试"}],
            setup,
            "transport-test",
            "api",
        )
        == "已响应"
    )
    with db() as c:
        r = c.execute("SELECT * FROM ledger").fetchone()
    assert r["cost"] == pytest.approx((150 * 2 + 50 * 0.04 + 20 * 8) / 1e6)
    assert r["status"] == "returned" and json.loads(r["usage"])["total_tokens"] == 220


def test_explicit_unlimited_keeps_usage_and_optional_per_run_cap(setup, monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "unlimited")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model.reserve("free-of-cap", "agent", "deepseek-flash", 0, 1000000, {}, False)
    with pytest.raises(model.BudgetStop):
        model.reserve("bounded", "agent", "deepseek-flash", 1, 2, {}, False)
    with db() as c:
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 1
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://example.org")
    with pytest.raises(model.BudgetStop):
        model.cap()
