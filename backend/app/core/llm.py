# -*- coding: utf-8 -*-
"""统一 LLM 客户端（ads 域所有 LLM 调用的唯一入口）。

- temperature=0，要求 JSON 输出，返回前用 pydantic schema 校验
- 校验失败把错误塞回对话重试一次
- 文件缓存：mock_data/cache/llm/<sha1>.json
- settings.ads_offline=True 时只读缓存，未命中抛 OfflineCacheMiss
- 缓存键包含 profile / model / prompt_version / cache_key
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)

PROFILE_DEFAULTS: dict[str, str] = {
    "deepseek": "deepseek-chat",
    "openai": "gpt-4o-mini",
}


class LLMError(RuntimeError):
    """LLM 调用、解析或配置失败。"""


class OfflineCacheMiss(LLMError):
    """offline 模式下缓存未命中。"""


def _sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _cache_dir() -> Path:
    """相对路径按 backend/ 为基准解析，避免受启动目录影响。"""
    d = Path(get_settings().ads_cache_dir)
    if not d.is_absolute():
        d = (Path(__file__).resolve().parents[2] / d).resolve()
    return d


def cache_path_for(key: str) -> Path:
    return _cache_dir() / "llm" / f"{key}.json"


def build_cache_key(*, profile: str, model: str, prompt_version: str, cache_key: str) -> str:
    raw = f"{profile}|{model}|{prompt_version}|{cache_key}"
    return _sha1(raw)


def read_cache(key: str) -> Any | None:
    path = cache_path_for(key)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))["payload"]
    except Exception:
        return None


def write_cache(key: str, payload: Any) -> None:
    path = cache_path_for(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"key": key, "payload": payload}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def make_client(profile: str):
    """构造 OpenAI 兼容客户端。测试可 monkeypatch 此函数。"""
    settings = get_settings()
    if profile == "deepseek":
        api_key, base_url = settings.deepseek_api_key, settings.deepseek_base_url
    elif profile == "openai":
        api_key, base_url = settings.openai_api_key, settings.openai_base_url
    else:
        raise LLMError(f"unknown llm profile: {profile}")
    if not api_key:
        raise LLMError(f"missing api key for profile: {profile}")
    from openai import OpenAI

    return OpenAI(api_key=api_key, base_url=base_url)


def _chat_once(profile: str, model: str, messages: list[dict[str, str]]) -> str:
    client = make_client(profile)
    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0,
        response_format={"type": "json_object"},
    )
    return resp.choices[0].message.content or ""


def chat_json(
    profile: str,
    *,
    system: str,
    user: str,
    schema: type[T],
    cache_key: str | None = None,
    prompt_version: str = "",
    max_attempts: int = 2,
) -> T:
    """调用 LLM 并返回校验过的结构化结果。"""
    settings = get_settings()
    model = settings.ads_llm_model or PROFILE_DEFAULTS.get(profile)
    if not model:
        raise LLMError(f"unknown llm profile: {profile}")
    key = build_cache_key(
        profile=profile,
        model=model,
        prompt_version=prompt_version,
        cache_key=cache_key or _sha1(system + "\n" + user),
    )

    cached = read_cache(key)
    if cached is not None:
        try:
            return schema.model_validate(cached)
        except ValidationError:
            pass  # 缓存损坏当作未命中

    if settings.ads_offline:
        raise OfflineCacheMiss(f"offline cache miss: {key}")

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    last_err: Exception | None = None
    for _ in range(max_attempts):
        try:
            content = _chat_once(profile, model, messages)
        except LLMError:
            raise
        except Exception as exc:  # 网络 / 鉴权 / 限流
            raise LLMError(str(exc)) from exc

        try:
            payload = json.loads(content)
            result = schema.model_validate(payload)
            write_cache(key, payload)
            return result
        except (json.JSONDecodeError, ValidationError) as exc:
            last_err = exc
            messages = messages + [
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": f"上次输出不合法：{exc}。请只返回符合要求的 JSON，不要附加解释。",
                },
            ]
    raise LLMError(f"invalid llm output after {max_attempts} attempts: {last_err}")
