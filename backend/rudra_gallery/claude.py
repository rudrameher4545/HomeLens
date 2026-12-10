"""Only typed text requests can cross this boundary. Claude never receives photo data."""
from __future__ import annotations

import http.client
import json
import os
from threading import BoundedSemaphore
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, ValidationError

_SLOTS = BoundedSemaphore(2)


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    person: str | None
    place: str | None
    year: int | None
    expression: Literal["smile"] | None


class AlbumStory(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str
    story: str


def ask_claude(content: str, instructions: str, output: type[SearchFilters] | type[AlbumStory]):
    """Call the fixed Messages API with one text message and validate its structured reply."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "Set ANTHROPIC_API_KEY on the Mac to use Claude")
    if not _SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Claude is busy. Try again in a moment.")
    conn = http.client.HTTPSConnection("api.anthropic.com", timeout=20)
    try:
        conn.request("POST", "/v1/messages", json.dumps({
            "model": os.environ.get("RG_CLAUDE_MODEL") or "claude-haiku-4-5",
            "system": instructions,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": 500,
            "output_config": {"format": {"type": "json_schema", "schema": output.model_json_schema()}},
        }), {
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        })
        response = conn.getresponse()
        if response.status == 429:
            raise HTTPException(503, "Claude is rate limited. Try again shortly.")
        if response.status != 200:
            raise HTTPException(502, "Claude request failed. Check the API key and model on the Mac.")
        payload = json.loads(response.read(128 * 1024))
        if payload["stop_reason"] != "end_turn":
            raise ValueError("Incomplete Claude output")
        raw = next(block["text"] for block in payload["content"] if block["type"] == "text")
        return output.model_validate_json(raw)
    except (OSError, http.client.HTTPException, KeyError, TypeError, StopIteration, ValueError, ValidationError):
        raise HTTPException(502, "Claude did not return a usable response. Try again shortly.") from None
    finally:
        conn.close()
        _SLOTS.release()
