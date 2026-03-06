"""
Gemini API client using direct REST calls (httpx).
Uses gemini-3.1-pro-preview with vision capabilities.
"""

import base64
import json
import re
import time
from pathlib import Path
from typing import Optional

import httpx

GEMINI_API_KEY = "AIzaSyCPImADzoAciTy6AZK_08kTZW1erzAz8YY"
GEMINI_MODEL = "gemini-3.1-pro-preview"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def encode_image(image_path: str) -> dict:
    """Encode image as base64 inline_data part for Gemini."""
    path = Path(image_path)
    suffix = path.suffix.lower()
    mime_map = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
    }
    mime_type = mime_map.get(suffix, "image/jpeg")
    with open(image_path, "rb") as f:
        data = base64.b64encode(f.read()).decode("utf-8")
    return {"inline_data": {"mime_type": mime_type, "data": data}}


def call_gemini(prompt: str, image_path: Optional[str] = None, retries: int = 3) -> str:
    """
    Call Gemini REST API with optional image. Returns the text response.
    Retries on transient errors with exponential backoff.
    """
    url = f"{GEMINI_BASE_URL}/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

    parts = []
    if image_path:
        parts.append(encode_image(image_path))
    parts.append({"text": prompt})

    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.7,
            "topP": 0.9,
        },
    }

    for attempt in range(retries):
        try:
            with httpx.Client(timeout=120.0) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                # Extract text from response
                candidates = data.get("candidates", [])
                if not candidates:
                    raise ValueError(f"No candidates in response: {data}")
                content = candidates[0].get("content", {})
                parts_out = content.get("parts", [])
                if not parts_out:
                    raise ValueError(f"No parts in candidate: {content}")
                return parts_out[0].get("text", "")
        except httpx.HTTPStatusError as e:
            body = e.response.text[:500] if e.response else ""
            if attempt < retries - 1:
                wait = 2 ** attempt
                time.sleep(wait)
            else:
                raise RuntimeError(
                    f"Gemini API HTTP error {e.response.status_code}: {body}"
                ) from e
        except Exception as e:
            if attempt < retries - 1:
                wait = 2 ** attempt
                time.sleep(wait)
            else:
                raise RuntimeError(f"Gemini API call failed after {retries} attempts: {e}") from e


def call_gemini_json(prompt: str, image_path: Optional[str] = None) -> dict:
    """
    Call Gemini expecting a JSON response. Strips markdown fences if present.
    """
    full_prompt = prompt + "\n\nIMPORTANT: Respond with ONLY valid JSON, no markdown fences or extra text."
    raw = call_gemini(full_prompt, image_path)
    # Strip markdown code fences
    raw = re.sub(r"^```(?:json)?\s*", "", raw.strip(), flags=re.MULTILINE)
    raw = re.sub(r"```\s*$", "", raw.strip(), flags=re.MULTILINE)
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        # Try to extract JSON object/array from the response
        match = re.search(r"(\{.*\}|\[.*\])", raw, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except Exception:
                pass
        raise ValueError(f"Gemini did not return valid JSON: {e}\nRaw response: {raw[:500]}")
