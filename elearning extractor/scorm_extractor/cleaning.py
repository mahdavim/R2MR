from __future__ import annotations

import re


NOISE_LINE_PATTERNS = [
    r"^previous$",
    r"^next$",
    r"^submit$",
    r"^reset activity$",
    r"^rectangle\s+\d+$",
    r"^scroll\s+\d+$",
    r"^right arrow\s+\d+$",
    r"^left arrow\s+\d+$",
    r"^group\s+\d+$",
    r"^freeform hotspot\s+\d+$",
    r"^untitled scene$",
    r"^unified$",
    r"^heading$",
    r"^complete the content above before moving on\.?$",
    r"^insert french$",
    r"^images to change.*$",
    r"^to be approved$",
    r"^mil image$",
    r"^theme updated.*$",
    r"^updated to arial$",
]


def looks_like_path_or_id(text: str) -> bool:
    if len(text) > 120:
        return False
    if re.fullmatch(r"[\w\-]{16,}", text):
        return True
    return bool(re.search(r"\.(mp4|jpg|jpeg|png|gif|svg|js|css|html|vtt|pdf)$", text, re.I))


def clean_learning_text(text: str) -> str:
    text = text.replace("\u00a0", " ")
    text = text.replace("\ufe0e", "")
    text = re.sub(r"[ \t]+", " ", text)
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        line = re.sub(r"^[|:;\- ]+", "", line).strip()
        if not line:
            continue
        if re.match(r"^[^\w]*\d+\s+minutes?(\s*/\s*SL FILE)?(\s*\[[^\]]+\])?$", line, re.I):
            continue
        if any(re.match(pattern, line, re.I) for pattern in NOISE_LINE_PATTERNS):
            continue
        if looks_like_path_or_id(line):
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def is_french_marker(text: str) -> bool:
    return bool(re.match(r"^\s*FRENCH\b", text, re.I))


def is_english_marker(text: str) -> bool:
    return bool(re.match(r"^\s*ENGLISH\b", text, re.I))


def is_english_section_heading(text: str) -> bool:
    return bool(
        re.search(
            r"\b(Minimizing Stress as a Team|Managing Stress as a Team|Mending Stress as Team|Mending Stress as a Team)\b",
            text,
            re.I,
        )
    )

