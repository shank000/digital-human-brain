"""Local protocol tests; no microphone, Qwen or DeepSeek account required."""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

from digitalhuman import full_duplex as live

ORIGIN = "http://127.0.0.1:8765"
HEADERS = {"Origin": ORIGIN}


def client_for(api=None, addr=("127.0.0.1", 1234)):
    app = FastAPI()
    app.include_router(live.router(lambda: SimpleNamespace(model=SimpleNamespace(api=api))))
    return TestClient(app, base_url=ORIGIN, client=addr)


def test_requires_local_origin_and_server_key(monkeypatch):
    monkeypatch.setattr(live, "token_plan_key", lambda: "")
    with client_for() as c:
        assert c.get("/api/full-duplex/status").json()["configured"] is False
        assert c.post("/api/full-duplex/session", json={"sdp": "v=0 test-offer"}).status_code == 403
        assert c.post("/api/full-duplex/session", headers=HEADERS, json={"sdp": "v=0 test-offer"}).status_code == 503
    with client_for(addr=("192.0.2.7", 1234)) as c:
        assert c.get("/api/full-duplex/status").status_code == 403


def test_session_delegates_only_to_existing_deepseek(monkeypatch):
    calls = []

    async def exchange(sdp, key):
        assert sdp == "v=0 test-offer" and key == "mock-server-only-key"
        return "v=0 mock-answer"

    async def complete(messages, **kwargs):
        calls.append(messages)
        return {"answer": "先听你把话说完。"}

    monkeypatch.setattr(live, "token_plan_key", lambda: "mock-server-only-key")
    monkeypatch.setattr(live, "exchange", exchange)
    with client_for(SimpleNamespace(complete=complete)) as c:
        response = c.post("/api/full-duplex/session", headers=HEADERS, json={"sdp": "v=0 test-offer"})
        assert response.status_code == 200 and "mock-server-only-key" not in response.text
        assert response.json()["sdp"] == "v=0 mock-answer"
        ticket = response.json()["ticket"]
        body = {"ticket": ticket, "fragments": ["你：我还没说完。"]}
        result = c.post("/api/full-duplex/think", headers=HEADERS, json=body)
        assert result.json() == {"answer": "先听你把话说完。"}
        assert calls[0][-1]["content"] == "你：我还没说完。"
        assert c.post("/api/full-duplex/end", headers=HEADERS, json={"ticket": ticket}).json()["ok"]
        assert c.post("/api/full-duplex/think", headers=HEADERS, json=body).status_code == 403


def test_wire_format_uses_token_plan_qwen_webrtc(monkeypatch):
    import asyncio
    import json
    actual = httpx.AsyncClient

    def upstream(req):
        assert req.url.host == "token-plan.cn-beijing.maas.aliyuncs.com"
        assert req.url.path == "/api/v1/webrtc/realtime"
        assert req.url.params["model"] == "qwen-audio-3.0-realtime-plus"
        assert req.content == b"v=0 test-offer"
        assert req.headers["Authorization"] == "Bearer mock"
        assert req.headers["Content-Type"] == "application/sdp"
        return httpx.Response(200, text="v=0 mock-answer")

    monkeypatch.setattr(live.httpx, "AsyncClient", lambda **kw: actual(transport=httpx.MockTransport(upstream), **kw))
    assert asyncio.run(live.exchange("v=0 test-offer", "mock")) == "v=0 mock-answer\r\n"
