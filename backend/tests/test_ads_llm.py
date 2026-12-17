# -*- coding: utf-8 -*-
"""core.llm：schema 校验、重试、缓存、offline 回放。"""
import json
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.core import llm


class Answer(BaseModel):
    cause: str
    confidence: float


class StubClient:
    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **_kwargs):
        content = self.contents[min(self.calls, len(self.contents) - 1)]
        self.calls += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


@pytest.fixture()
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ADS_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("ADS_OFFLINE", "false")
    monkeypatch.setenv("ADS_LLM_PROFILE", "deepseek")
    from app.config import get_settings

    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def _patch_client(monkeypatch, contents):
    stub = StubClient(contents)
    monkeypatch.setattr(llm, "make_client", lambda profile: stub)
    return stub


def test_chat_json_returns_validated_and_caches(cache_dir, monkeypatch):
    stub = _patch_client(monkeypatch, ['{"cause": "budget_limited", "confidence": 0.9}'])
    result = llm.chat_json(
        "deepseek", system="sys", user="usr", schema=Answer, cache_key="case-1", prompt_version="v1"
    )
    assert isinstance(result, Answer)
    assert result.cause == "budget_limited"
    assert stub.calls == 1

    # 第二次：命中缓存，不再调用
    again = llm.chat_json(
        "deepseek", system="sys", user="usr", schema=Answer, cache_key="case-1", prompt_version="v1"
    )
    assert again.confidence == 0.9
    assert stub.calls == 1


def test_chat_json_retries_after_schema_error(cache_dir, monkeypatch):
    stub = _patch_client(monkeypatch, ["not a json", '{"cause": "x", "confidence": 0.5}'])
    res = llm.chat_json("deepseek", system="s", user="u", schema=Answer, cache_key="retry-case")
    assert res.cause == "x"
    assert stub.calls == 2


def test_offline_reads_cache_and_raises_on_miss(cache_dir, monkeypatch):
    _patch_client(monkeypatch, ['{"cause": "c", "confidence": 0.1}'])
    llm.chat_json("deepseek", system="s", user="u", schema=Answer, cache_key="offline-case")

    monkeypatch.setenv("ADS_OFFLINE", "true")
    from app.config import get_settings

    get_settings.cache_clear()
    hit = llm.chat_json("deepseek", system="s", user="u", schema=Answer, cache_key="offline-case")
    assert hit.cause == "c"

    with pytest.raises(llm.OfflineCacheMiss):
        llm.chat_json("deepseek", system="s", user="u", schema=Answer, cache_key="missing-case")


def test_prompt_version_changes_cache_key(cache_dir, monkeypatch):
    stub = _patch_client(monkeypatch, ['{"cause": "a", "confidence": 0.2}', '{"cause": "b", "confidence": 0.3}'])
    llm.chat_json("deepseek", system="s", user="u", schema=Answer, cache_key="pv", prompt_version="v1")
    llm.chat_json("deepseek", system="s", user="u", schema=Answer, cache_key="pv", prompt_version="v2")
    assert stub.calls == 2
