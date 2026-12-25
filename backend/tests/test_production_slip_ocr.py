"""Reading slip photos: which models are offered, what is sent, and that the answer is cleaned before it reaches the
grid. No test talks to a real model."""
from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from fastapi import HTTPException

from app import models as m
from app.core.config import Settings, get_settings
from app.services import production_slip_ocr as ocr

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
TODAY = date(2026, 12, 24)
NAMES = ("GEMINI", "OPENROUTER", "CLAUDE", "OLLAMA", "CUSTOM")


def answer(**over) -> str:
    body = {"supplier": "Xưởng A", "slip_no": "12", "receipt_date": "2026-12-23", "checked_at": "2026-12-23T09:30",
            "inspectors": ["Lan + Hoa"], "note": "", "warnings": [],
            "lines": [{"bag": "1", "sku": "Miu 37", "color": "Đen cam", "S": 10, "M": "20", "L": 0, "XL": "", "total": 30, "note": "", "unsure": []}]}
    return json.dumps({**body, **over}, ensure_ascii=False)


@pytest.fixture()
def keys(monkeypatch):
    """Only what a test sets is configured, whatever the developer's own .env holds."""
    for p in NAMES:
        for suffix in ("API_KEY", "MODELS", "URL", "NAME"):
            monkeypatch.setenv(f"OCR_{p}_{suffix}", "")

    def _set(**values):
        for k, v in values.items():
            monkeypatch.setenv(k.upper(), v)
        get_settings.cache_clear()
    _set()
    yield _set
    get_settings.cache_clear()


def test_only_configured_providers_are_offered():
    assert ocr.available(Settings(_env_file=None)) == []
    s = Settings(_env_file=None, ocr_gemini_api_key="g", ocr_openrouter_api_key="o", ocr_openrouter_models=" a/b:free , c/d ",
                 ocr_ollama_url="http://localhost:11434/v1/")
    models = ocr.available(s)
    assert [x.id for x in models] == ["gemini:gemini-4-hydrogen", "gemini:gemini-3.6-flash", "openrouter:a/b:free", "openrouter:c/d"]  # Ollama needs a model name
    assert all("key" not in row and "g" != row.get("key") for row in ocr.public(models))


def test_the_answer_is_cleaned_before_it_reaches_the_grid():
    out = ocr.parse("```json\n" + answer() + "\n```", TODAY)
    assert out["inspectors"] == ["Lan", "Hoa"] and out["receipt_date"] == "2026-12-23" and out["checked_at"] == "2026-12-23T09:30"
    assert out["lines"] == [{"bag": "1", "sku": "Miu 37", "color": "Đen cam", "note": "", "qty": {"S": 10, "M": 20, "L": 0, "XL": 0}, "unsure": []}]
    assert out["warnings"] == []


def test_wrong_totals_and_impossible_values_are_flagged_not_hidden():
    line = {"sku": "MIU01", "color": "Trắng", "S": "năm", "M": -3, "L": 5, "XL": 2, "total": 99, "unsure": ["color", "nope"]}
    out = ocr.parse(answer(receipt_date="2027-01-01", checked_at="hôm qua", lines=[line, {"sku": "", "color": ""}]), TODAY)
    assert out["receipt_date"] == "" and out["checked_at"] == ""  # a future or unreadable date is left for the person
    assert len(out["lines"]) == 1
    assert out["lines"][0]["qty"] == {"S": 0, "M": 0, "L": 5, "XL": 2}
    assert out["lines"][0]["unsure"] == ["color", "S", "M", "total"]
    assert "99" in out["warnings"][0]


@pytest.mark.parametrize("bad_answer", ["xin lỗi, tôi không đọc được", '{"lines": "x"}', answer(lines=[]), "{" * 5000])
def test_an_unusable_answer_is_an_error_not_an_empty_grid(bad_answer):
    with pytest.raises(HTTPException) as e:
        ocr.parse(bad_answer, TODAY)
    assert e.value.status_code == 502


def test_reading_a_photo_books_nothing(client, auth, keys, db_session, monkeypatch):
    assert client.get("/api/production/incoming-ocr/models", headers=auth).json() == []
    keys(ocr_gemini_api_key="secret-key")
    models = client.get("/api/production/incoming-ocr/models", headers=auth).json()
    assert [x["id"] for x in models] == ["gemini:gemini-4-hydrogen", "gemini:gemini-3.6-flash"] and "secret-key" not in json.dumps(models)
    sent = {}

    def post(url, **kw):
        sent.update(url=url, **kw)
        return httpx.Response(200, json={"choices": [{"message": {"content": answer()}, "finish_reason": "stop"}]})
    monkeypatch.setattr(ocr.httpx, "post", post)

    r = client.post("/api/production/incoming-ocr", headers=auth, data={"model": "gemini:gemini-4-hydrogen"}, files={"images": ("p.png", PNG, "image/png")})
    assert r.status_code == 200, r.text
    assert r.json()["lines"][0]["qty"]["M"] == 20
    assert sent["url"].endswith("/openai/chat/completions") and sent["headers"] == {"Authorization": "Bearer secret-key"}
    assert sent["json"]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    with db_session() as db:
        assert db.query(m.AuditLog).filter_by(action="production.slip_ocr").count() == 1
    assert client.get("/api/production/incoming", headers=auth).json() == []


def test_provider_errors_and_bad_requests(client, auth, keys, make_user, monkeypatch):
    keys(ocr_openrouter_api_key="k", ocr_openrouter_models="a/b:free")
    monkeypatch.setattr(ocr.httpx, "post", lambda url, **kw: httpx.Response(429, text="slow down"))
    send = lambda model="openrouter:a/b:free", data=PNG, who=auth: client.post(
        "/api/production/incoming-ocr", headers=who, data={"model": model}, files={"images": ("p.png", data, "image/png")})
    r = send()
    assert r.status_code == 502 and "hết lượt" in r.json()["detail"]["message"]
    assert send(model="claude:claude-opus-5-6").status_code == 422  # not configured
    assert send(data=b"%PDF-1.7").status_code == 422
    assert send(who=make_user("v@example.com", "viewer")).status_code == 403


def test_claude_is_called_through_its_sdk_with_a_schema(monkeypatch):
    seen = {}

    class Block:
        type, text = "text", answer()

    class Reply:
        stop_reason, content = "end_turn", [Block()]

    class Client:
        def __init__(self, **kw):
            seen.update(client=kw)
            self.beta = self
            self.messages = self

        def create(self, **kw):
            seen.update(kw)
            return Reply()
    monkeypatch.setattr(ocr.anthropic, "Anthropic", Client)
    model = ocr.available(Settings(_env_file=None, ocr_claude_api_key="c"))[0]
    out = ocr.read(model, [{"mime": "image/png", "data": PNG}])
    assert out["lines"][0]["sku"] == "Miu 37"
    assert seen["model"] == "claude-opus-5-6" and seen["fallbacks"] == "default" and seen["client"]["api_key"] == "c"
    assert seen["output_config"]["format"]["type"] == "json_schema" and seen["output_config"]["effort"] == "medium"
    assert [c["type"] for c in seen["messages"][0]["content"]] == ["image", "text"]
