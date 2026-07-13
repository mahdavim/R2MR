from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .cleaning import clean_learning_text, is_english_marker, is_english_section_heading, is_french_marker
from .source import ordered_unique


def is_french_storyline(story: dict[str, Any]) -> bool:
    title = f"{story.get('title', '')} {story.get('src', '')}".lower()
    if re.search(r"\bfr\b|french|mesures|preparation|recuperation", title):
        return True
    sample = " ".join(story.get("text", [])[:12]).lower()
    return any(word in sample for word in [" equipe", "l'equipe", "stress en equipe", "recuper", "preparation"])


def title_from_continue(texts: list[str]) -> str:
    for text in texts:
        first = text.splitlines()[0].strip()
        first = re.sub(r"\s*\|\s*Complete the content above before moving on\.?", "", first, flags=re.I)
        if first and first.upper() == first:
            return first.title()
    return ""


def make_section(title: str, source_blocks: list[int] | None = None) -> dict[str, Any]:
    title = clean_learning_text(title).replace("Mending Stress as Team", "Mending Stress as a Team")
    return {"title": title, "content": [], "subsections": [], "source_blocks": source_blocks or []}


def add_content(section: dict[str, Any], text: str, block_index: int) -> None:
    text = clean_learning_text(text)
    if not text:
        return
    if text not in section["content"]:
        section["content"].append(text)
    if block_index not in section["source_blocks"]:
        section["source_blocks"].append(block_index)


def get_or_add_subsection(section: dict[str, Any], title: str, block_index: int) -> dict[str, Any]:
    title = clean_learning_text(title)
    for child in section["subsections"]:
        if child["title"].lower() == title.lower():
            if block_index not in child["source_blocks"]:
                child["source_blocks"].append(block_index)
            return child
    child = make_section(title, [block_index])
    section["subsections"].append(child)
    return child


def block_texts(block: dict[str, Any]) -> list[str]:
    return ordered_unique([clean_learning_text(item["text"]) for item in block.get("text", []) if clean_learning_text(item["text"])])


def add_storyline_to_section(section: dict[str, Any], story: dict[str, Any], block_index: int) -> None:
    if is_french_storyline(story):
        return
    title = normalized_storyline_title(story)
    child = get_or_add_subsection(section, title, block_index) if title else section
    for text in story.get("text", []):
        add_content(child, text, block_index)


def normalized_storyline_title(story: dict[str, Any]) -> str:
    title = clean_learning_text(story.get("title") or "")
    title = title.replace("_", " ")
    title = re.sub(r"\s+", " ", title).strip()
    known_titles = {
        "Team Actions Prepare Text KG": "Team Actions: Prepare",
        "Team Actions Perform Text KG": "Team Actions: Perform",
        "Team Actions Recover": "Team Actions: Recover",
    }
    if title in known_titles:
        return known_titles[title]
    if "Shared Zone" in title or "Optrimized" in title or "Optimized" in title:
        return "Shared Zone of Performance"
    if title.startswith("KC-cycle") or "--" in title or title.endswith("KG nb"):
        for text in story.get("text", []):
            candidate = clean_learning_text(text).splitlines()[0].strip()
            if 2 <= len(candidate.split()) <= 8 and not re.search(r"performance cycle$", candidate, re.I):
                return candidate
    return title


def build_rag_content(export: dict[str, Any]) -> dict[str, Any]:
    rag = {
        "lesson_id": export["lesson"]["id"],
        "lesson_title": clean_learning_text(export["lesson"]["title"]),
        "course_title": clean_learning_text(export["course_title"]),
        "language": "en",
        "content_policy": "Learner-facing English content only. French duplicate sections, filenames, UI labels, and implementation metadata removed.",
        "sections": [],
    }

    language = "unknown"
    current_section: dict[str, Any] | None = None
    current_subsection: dict[str, Any] | None = None

    for block in export["blocks"]:
        texts = block_texts(block)
        if any(is_french_marker(text) for text in texts):
            language = "fr"
            continue
        if any(is_english_marker(text) for text in texts):
            language = "en"
            label = " ".join(texts).upper()
            if "SUMMARY LIST" in label:
                current_section = make_section("Summary List", [block["index"]])
                rag["sections"].append(current_section)
                current_subsection = None
            elif "SUMMARY DETAIL" in label:
                current_section = make_section("Summary Detail", [block["index"]])
                rag["sections"].append(current_section)
                current_subsection = None
            elif current_section is None:
                current_section = make_section(rag["lesson_title"], [block["index"]])
                rag["sections"].append(current_section)
                current_subsection = None
            continue
        if language == "fr" and any(is_english_section_heading(text) for text in texts):
            language = "en"
        if language != "en":
            continue

        variant = block.get("variant") or ""
        block_type = block.get("type") or ""
        if block_type == "divider" and "continue" in variant:
            title = title_from_continue(texts)
            if title and current_section:
                current_subsection = get_or_add_subsection(current_section, title, block["index"])
            continue

        if block_type == "text" and "heading paragraph" in variant:
            title = texts[0] if texts else ""
            if title and not re.search(r"minute|SL Learning|Text, Images|Video", title, re.I):
                current_section = make_section(title, [block["index"]])
                rag["sections"].append(current_section)
                current_subsection = None
                for extra in texts[1:]:
                    add_content(current_section, extra, block["index"])
            elif current_section:
                for text in texts:
                    add_content(current_section, text, block["index"])
            continue

        if block_type == "text" and "subheading" in variant and texts and current_section:
            current_subsection = get_or_add_subsection(current_section, texts[0], block["index"])
            for extra in texts[1:]:
                add_content(current_subsection, extra, block["index"])
            continue

        target = current_subsection or current_section
        if target is None:
            if block["storylines"]:
                current_section = make_section("Summary", [block["index"]])
                rag["sections"].append(current_section)
                target = current_section
            else:
                continue

        if block["storylines"]:
            for story in block["storylines"]:
                add_storyline_to_section(target, story, block["index"])
            continue

        for text in texts:
            if is_english_marker(text) or is_french_marker(text):
                continue
            add_content(target, text, block["index"])

    rag["sections"] = [prune_section(section) for section in rag["sections"]]
    rag["sections"] = [section for section in rag["sections"] if section["content"] or section["subsections"]]
    return rag


def prune_section(section: dict[str, Any]) -> dict[str, Any]:
    section["content"] = ordered_unique([clean_learning_text(text) for text in section.get("content", []) if clean_learning_text(text)])
    section["subsections"] = [prune_section(child) for child in section.get("subsections", [])]
    section["subsections"] = [child for child in section["subsections"] if child["content"] or child["subsections"]]
    section["source_blocks"] = sorted(set(section.get("source_blocks", [])))
    return section


def render_rag_markdown(rag: dict[str, Any]) -> str:
    lines = [
        f"# {rag['lesson_title']}",
        "",
        f"Course: {rag['course_title']}",
        "",
    ]
    metadata = rag.get("llm_metadata")
    if isinstance(metadata, dict) and metadata:
        lines.extend(["## LLM Metadata", ""])
        lines.append(f"- Model: {metadata.get('model', '')}")
        lines.append(f"- Section/category header: {metadata.get('section_category_header', '')}")
        if metadata.get("failure_reason"):
            lines.append(f"- Failure reason: {metadata.get('failure_reason')}")
        if metadata.get("topic"):
            lines.append(f"- Topic: {metadata.get('topic')}")
        if metadata.get("summary"):
            lines.append(f"- Summary: {metadata.get('summary')}")
        for label, key in (("Keywords", "keywords"), ("Takeaways", "takeaways"), ("Search terms", "search_terms")):
            values = metadata.get(key) or []
            if values:
                lines.append(f"- {label}:")
                for value in values:
                    lines.append(f"  - {value}")
        lines.append("")
    for section in rag["sections"]:
        render_section_markdown(section, lines, level=2)
    return "\n".join(lines).strip() + "\n"


def render_section_markdown(section: dict[str, Any], lines: list[str], level: int) -> None:
    heading = "#" * min(level, 6)
    lines.extend([f"{heading} {section['title']}", ""])
    for text in section.get("content", []):
        lines.append(text)
        lines.append("")
    for child in section.get("subsections", []):
        render_section_markdown(child, lines, level + 1)


def flatten_chunks(rag: dict[str, Any]) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []

    def visit(section: dict[str, Any], path: list[str]) -> None:
        current_path = path + [section["title"]]
        text_parts = [section["title"]] + section.get("content", [])
        text = "\n\n".join(part for part in text_parts if part).strip()
        if len(text) > len(section["title"]) + 20:
            chunks.append(
                {
                    "chunk_id": f"{rag['lesson_id']}::{len(chunks) + 1:04d}",
                    "course_title": rag["course_title"],
                    "lesson_id": rag["lesson_id"],
                    "lesson_title": rag["lesson_title"],
                    "language": "en",
                    "section_path": current_path,
                    "title": section["title"],
                    "content_type": "learning_content",
                    "text": text,
                    "source_blocks": sorted(set(section.get("source_blocks", []))),
                }
            )
        for child in section.get("subsections", []):
            visit(child, current_path)

    for section in rag["sections"]:
        visit(section, [])
    return chunks


def write_rag_outputs(output_root: Path, rag: dict[str, Any]) -> None:
    (output_root / "rag_content.json").write_text(json.dumps(rag, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_root / "rag_content.md").write_text(render_rag_markdown(rag), encoding="utf-8")
    chunks = flatten_chunks(rag)
    with (output_root / "rag_chunks.jsonl").open("w", encoding="utf-8") as handle:
        for chunk in chunks:
            handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")

