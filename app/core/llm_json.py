"""Helpers for extracting JSON payloads from LLM responses."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_OPEN_RE = re.compile(
    r"```[ \t]*([^\n`]*)[ \t]*(?:\r?\n)?",
    re.IGNORECASE,
)
# Used only to strip whole non-json fences for embedded fallback.
_CODE_FENCE_RE = re.compile(
    r"```[ \t]*([^\n`]*)[ \t]*(?:\r?\n)?(.*?)[ \t]*```",
    re.IGNORECASE | re.DOTALL,
)


def normalize_llm_json_payload(raw: str) -> str:
    """Extract a JSON payload from common LLM response formats.

    Supports raw JSON, Markdown-fenced JSON, and JSON embedded in surrounding
    text. The returned string is still validated by the caller.
    """
    text = (raw or "").strip()
    if not text:
        return text

    if _is_valid_json(text):
        return text

    fenced = _extract_fenced_json(text)
    if fenced is not None:
        return fenced

    # Drop non-json language fences (e.g. ```python) so embedded scan does not
    # prefer example snippets over the real answer.
    scan_text = _strip_non_json_fences(text)
    embedded = _extract_embedded_json(scan_text)
    if embedded is not None:
        return embedded

    return text


def parse_llm_json_response(raw: str) -> Any:
    """Parse JSON from a common LLM response wrapper."""
    return json.loads(normalize_llm_json_payload(raw))


def _fence_lang_is_json_candidate(lang: str) -> bool:
    """Accept unlabeled or json fences; skip other languages (e.g. python)."""
    token = (lang or "").strip().split()[0].lower() if (lang or "").strip() else ""
    return token in ("", "json")


def _strip_non_json_fences(text: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        lang = match.group(1) or ""
        if _fence_lang_is_json_candidate(lang):
            return match.group(0)
        return ""

    return _CODE_FENCE_RE.sub(_replace, text)


def _extract_fenced_json(text: str) -> str | None:
    """Extract JSON from markdown fences; tolerate ``` inside JSON string values."""
    preferred: list[str] = []
    bare: list[str] = []
    for match in _FENCE_OPEN_RE.finditer(text):
        lang = match.group(1) or ""
        if not _fence_lang_is_json_candidate(lang):
            continue
        body_start = match.end()
        search_from = body_start
        while True:
            close = text.find("```", search_from)
            if close < 0:
                break
            candidate = text[body_start:close].strip()
            if _is_valid_json(candidate):
                token = lang.strip().split()[0].lower() if lang.strip() else ""
                if token == "json":
                    preferred.append(candidate)
                else:
                    bare.append(candidate)
                break
            search_from = close + 3
    if preferred:
        return preferred[0]
    if bare:
        return bare[0]
    return None


def _extract_embedded_json(text: str) -> str | None:
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        if _is_inside_unclosed_json_container(text[:index]):
            continue
        candidate = text[index:]
        try:
            value, end = decoder.raw_decode(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, (dict, list)):
            return candidate[:end].strip()
    return None


def _is_inside_unclosed_json_container(prefix: str) -> bool:
    stack: list[str] = []
    in_string = False
    escaped = False
    for char in prefix:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append(char)
        elif char in "}]":
            if not stack:
                continue
            opener = stack[-1]
            if (opener, char) in (("{", "}"), ("[", "]")):
                stack.pop()
    return bool(stack) or in_string


def _is_valid_json(text: str) -> bool:
    try:
        json.loads(text)
    except json.JSONDecodeError:
        return False
    return True
