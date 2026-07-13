from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from .rag import render_rag_markdown
from .source import ordered_unique


def load_openai_api_key() -> str | None:
    for env_name in ("OPENAI_API_KEY",):
        if os.environ.get(env_name):
            return os.environ[env_name]
    for path in (Path(".env"), Path(".env.txt")):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == "OPENAI_API_KEY":
                return value.strip().strip('"').strip("'")
    return None


def default_llm_metadata(section_header: str, model: str, failure_reason: str = "") -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "summary": "",
        "topic": "",
        "keywords": [],
        "takeaways": [],
        "search_terms": [],
        "section_category_header": section_header,
        "model": model,
    }
    if failure_reason:
        metadata["failure_reason"] = failure_reason
    return metadata


def call_openai_json(messages: list[dict[str, str]], api_key: str, model: str, timeout: int = 120) -> dict[str, Any]:
    body = {
        "model": model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(
        "https://api.openai.com/v1/chat/completions",
        data=data,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return json.loads(payload["choices"][0]["message"]["content"])


def add_llm_metadata(rag: dict[str, Any], section_header: str, model: str, enabled: bool) -> dict[str, Any]:
    if not enabled:
        return rag

    api_key = load_openai_api_key()
    if not api_key:
        rag["llm_metadata"] = default_llm_metadata(section_header, model, failure_reason="OPENAI_API_KEY not found")
        return rag

    lesson_text = render_rag_markdown({**rag, "llm_metadata": {}})
    prompt = {
        "task": (
            "Extract metadata for RAG indexing from the provided e-learning lesson text. "
            "Use only facts explicitly supported by the lesson text. Do not add outside knowledge, examples, "
            "interpretations, or explanations. If a field cannot be supported by the lesson text, use an empty "
            "string or empty list. Return strict JSON only."
        ),
        "required_schema": {
            "summary": "string, 3 to 5 concise sentences grounded only in the lesson",
            "topic": "string, short topic label grounded only in the lesson",
            "keywords": "array of 3 to 5 distinct short strings from or directly supported by the lesson",
            "takeaways": "array of concise learner-facing takeaways directly supported by the lesson",
            "search_terms": "array of 3 to 5 distinct brief retrieval phrases using only lesson terminology",
            "section_category_header": section_header,
        },
        "limits": {
            "summary": "Return 3 to 5 sentences based on lesson length and detail. Use 3 sentences for short/simple lessons and up to 5 sentences for longer/more detailed lessons. Do not add unsupported detail just to reach 3 sentences.",
            "keywords": "Return 3 to 5 items based on lesson length and detail. Use 3 for short/simple lessons and up to 5 for longer/more detailed lessons. If fewer than 3 are directly supported, return only the supported items. Avoid duplicating search_terms verbatim.",
            "search_terms": "Return 3 to 5 brief items based on lesson length and detail. Use short search-style phrases, not full sentences. Prefer 2 to 6 words per item. If fewer than 3 are directly supported, return only the supported items.",
        },
        "lesson": {
            "course_title": rag.get("course_title", ""),
            "lesson_title": rag.get("lesson_title", ""),
            "section_category_header": section_header,
            "content": lesson_text,
        },
    }
    try:
        result = call_openai_json(
            [
                {
                    "role": "system",
                    "content": (
                        "You extract conservative metadata from course text. You never invent details. "
                        "Every returned item must be directly supported by the supplied lesson text."
                    ),
                },
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
            api_key=api_key,
            model=model,
            timeout=120,
        )
        metadata = default_llm_metadata(section_header, model)
        for key in ("summary", "topic", "keywords", "takeaways", "search_terms"):
            if key in result:
                metadata[key] = result[key]
        metadata["section_category_header"] = result.get("section_category_header") or section_header
        rag["llm_metadata"] = normalize_llm_metadata(metadata)
    except Exception as exc:
        rag["llm_metadata"] = default_llm_metadata(section_header, model, failure_reason=str(exc))
    return rag


def normalize_llm_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(metadata)
    for key in ("summary", "topic", "section_category_header", "model", "failure_reason"):
        if key in normalized and normalized[key] is not None:
            normalized[key] = str(normalized[key])
    if normalized.get("summary"):
        normalized["summary"] = limit_summary_sentences(normalized["summary"])
    for key in ("keywords", "takeaways", "search_terms"):
        value = normalized.get(key, [])
        if isinstance(value, str):
            value = [value] if value.strip() else []
        if not isinstance(value, list):
            value = []
        values = ordered_unique([str(item) for item in value if str(item).strip()])
        if key in {"keywords", "search_terms"}:
            values = values[:5]
        if key == "search_terms":
            values = [short_search_term(value) for value in values]
            values = ordered_unique([value for value in values if value])
        normalized[key] = values
    return normalized


def limit_summary_sentences(value: str, max_sentences: int = 5) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    if not value:
        return ""
    sentences = re.findall(r"[^.!?]+[.!?]?", value)
    sentences = [sentence.strip() for sentence in sentences if sentence.strip()]
    if len(sentences) <= max_sentences:
        return value
    return " ".join(sentences[:max_sentences]).strip()


def short_search_term(value: str, max_words: int = 6) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"[.!?;:]+$", "", value).strip()
    if not value:
        return ""
    first_clause = re.split(r"[.!?;:]", value, maxsplit=1)[0].strip()
    words = first_clause.split()
    if len(words) > max_words:
        first_clause = " ".join(words[:max_words])
    return first_clause.strip(" ,")

