"""Host allowlist: with CONSTELLATION_ALLOWED_HOSTS set, a request under any other Host name is refused, which
stops a DNS-rebinding page from talking to a Constellation served on the tailnet."""

from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.shared.config import Settings


def test_unknown_host_is_refused(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_ALLOWED_HOSTS", "box.tailnet.ts.net, 127.0.0.1")
    client = TestClient(create_app(), base_url="http://evil.example")
    assert client.get("/api/health").status_code == 400
    assert TestClient(create_app(), base_url="http://box.tailnet.ts.net").get("/api/health").status_code == 200
    assert TestClient(create_app(), base_url="http://127.0.0.1:7811").get("/api/health").status_code == 200


def test_no_allowlist_means_loopback_only(monkeypatch):
    """Unset must still stop DNS rebinding: a page on evil.example resolving to 127.0.0.1 sends Host: evil.example."""
    monkeypatch.delenv("CONSTELLATION_ALLOWED_HOSTS", raising=False)
    assert TestClient(create_app(), base_url="http://evil.example").get("/api/health").status_code == 400
    for host in ("127.0.0.1:7811", "localhost:7811"):
        assert TestClient(create_app(), base_url=f"http://{host}").get("/api/health").status_code == 200


def test_star_means_any_host(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_ALLOWED_HOSTS", "*")
    assert TestClient(create_app(), base_url="http://anything.test").get("/api/health").status_code == 200


def test_default_bind_is_loopback(monkeypatch):
    monkeypatch.delenv("CONSTELLATION_HOST", raising=False)
    assert Settings().host == "127.0.0.1"


def test_harness_reaches_mcp_over_the_internal_url(monkeypatch):
    from constellation.workflows.tools.dependencies import get_base_url

    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", "https://box.tailnet.ts.net:8459")
    monkeypatch.delenv("CONSTELLATION_INTERNAL_URL", raising=False)
    assert get_base_url() == "https://box.tailnet.ts.net:8459"
    monkeypatch.setenv("CONSTELLATION_INTERNAL_URL", "http://127.0.0.1:7811/")
    assert get_base_url() == "http://127.0.0.1:7811"
