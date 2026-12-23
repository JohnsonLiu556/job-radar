from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.db import get_all_settings


def _extract_json_block(text: str) -> dict[str, Any] | None:
    text = text.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                data = json.loads(m.group(0))
                return data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def is_llm_configured() -> bool:
    s = get_all_settings()
    return s.get("llm_provider") in ("gemini", "openai") and bool(s.get("llm_api_key"))


async def call_llm_json(prompt: str, system_prompt: str = "", timeout: float = 35.0) -> dict[str, Any] | None:
    """Call configured Gemini or OpenAI REST API and return parsed JSON dict, or None on skip/failure."""
    s = get_all_settings()
    provider = s.get("llm_provider", "none")
    api_key = (s.get("llm_api_key") or "").strip()
    model = (s.get("llm_model") or "").strip()

    if provider not in ("gemini", "openai") or not api_key:
        return None

    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            if provider == "gemini":
                mdl = model or "gemini-2.5-flash"
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
                body: dict[str, Any] = {
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
                }
                if system_prompt:
                    body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
                resp = await client.post(url, json=body)
                resp.raise_for_status()
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                return _extract_json_block(text)

            elif provider == "openai":
                mdl = model or "gpt-4o-mini"
                url = "https://api.openai.com/v1/chat/completions"
                messages: list[dict[str, str]] = []
                if system_prompt:
                    messages.append({"role": "system", "content": system_prompt})
                messages.append({"role": "user", "content": prompt})
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": mdl,
                        "messages": messages,
                        "response_format": {"type": "json_object"},
                        "temperature": 0.2,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                text = data["choices"][0]["message"]["content"]
                return _extract_json_block(text)
        except Exception:
            return None
    return None
