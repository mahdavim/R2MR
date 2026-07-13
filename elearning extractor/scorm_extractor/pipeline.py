from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from .assets import AssetResolver
from .html_text import html_to_text
from .llm import add_llm_metadata
from .rag import build_rag_content, flatten_chunks, write_rag_outputs
from .raw import extract_blocks, markdown_for_export


def safe_folder_name(value: str, fallback: str = "item", max_length: int = 120) -> str:
    value = html_to_text(value)
    value = re.sub(r"[<>:\"/\\|?*\x00-\x1f]+", " ", value)
    value = re.sub(r"[^\w.\- &'()]+", " ", value, flags=re.UNICODE)
    value = re.sub(r"\s+", " ", value).strip(" .")
    if not value:
        value = fallback
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if value.upper() in reserved:
        value = f"{value}_"
    return value[:max_length].strip(" .") or fallback


def course_outline_records(lessons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = []
    current_section = ""
    for item in lessons:
        if item.get("type") == "section":
            current_section = item.get("title") or ""
        records.append(
            {
                "id": item.get("id"),
                "title": item.get("title"),
                "type": item.get("type"),
                "position": item.get("position"),
                "section_category_header": current_section if item.get("type") == "blocks" else item.get("title"),
            }
        )
    return records


def content_lessons_with_sections(lessons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    entries = []
    current_section = "Uncategorized"
    for item in lessons:
        if item.get("type") == "section":
            current_section = item.get("title") or "Uncategorized"
        elif item.get("type") == "blocks":
            entries.append({"lesson": item, "section": current_section})
    return entries


def write_lesson_outputs(
    *,
    course: dict[str, Any],
    lessons: list[dict[str, Any]],
    lesson: dict[str, Any],
    section_header: str,
    source_url: str,
    output_root: Path,
    resolver: AssetResolver,
    copy_storylines: bool,
    add_metadata: bool,
    model: str,
    replace_existing: bool = False,
) -> dict[str, Any]:
    if replace_existing and output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    resolver.output_root = output_root

    blocks, storylines = extract_blocks(lesson, resolver, copy_storylines=copy_storylines)
    export = {
        "source_url": source_url,
        "course_title": course.get("title") or course.get("name") or "SCORM course",
        "lesson": {
            "id": lesson.get("id"),
            "title": lesson.get("title"),
            "type": lesson.get("type"),
            "position": lesson.get("position"),
            "section_category_header": section_header,
        },
        "blocks": blocks,
        "storylines": storylines,
    }

    (output_root / "lesson_content.json").write_text(json.dumps(export, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_root / "lesson_raw.json").write_text(json.dumps(lesson, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_root / "lesson_content.md").write_text(markdown_for_export(export), encoding="utf-8")
    (output_root / "course_outline.json").write_text(json.dumps(course_outline_records(lessons), indent=2, ensure_ascii=False), encoding="utf-8")

    rag = build_rag_content(export)
    rag["section_category_header"] = section_header
    rag = add_llm_metadata(rag, section_header=section_header, model=model, enabled=add_metadata)
    write_rag_outputs(output_root, rag)

    return {
        "lesson_id": lesson.get("id"),
        "lesson_title": lesson.get("title"),
        "section_category_header": section_header,
        "output_folder": str(output_root.resolve()),
        "blocks": len(blocks),
        "storyline_packages": len(storylines),
        "rag_chunks": len(flatten_chunks(rag)),
        "llm_metadata": rag.get("llm_metadata", {}),
    }


def lesson_url(index_path: Path, lesson_id: str) -> str:
    return index_path.resolve().as_uri() + f"#/lessons/{lesson_id}"


def unique_lesson_folder(base: Path, title: str, lesson_id: str, used: set[str]) -> Path:
    name = safe_folder_name(title, fallback=lesson_id or "lesson")
    key = name.lower()
    if key in used:
        name = f"{name}--{(lesson_id or 'lesson')[:8]}"
        key = name.lower()
    used.add(key)
    return base / name


def run_batch_extraction(
    *,
    course: dict[str, Any],
    lessons: list[dict[str, Any]],
    index_path: Path,
    scorm_root: Path,
    output_root: Path,
    copy_storylines: bool,
    add_metadata: bool,
    model: str,
    lesson_limit: int | None = None,
) -> dict[str, Any]:
    output_root.mkdir(parents=True, exist_ok=True)
    resolver = AssetResolver(scorm_root=scorm_root, output_root=output_root)
    entries = content_lessons_with_sections(lessons)
    total_available = len(entries)
    if lesson_limit is not None:
        entries = entries[:lesson_limit]
    used_by_section: dict[str, set[str]] = {}
    results = []
    deterministic_failures = []

    for entry in entries:
        lesson = entry["lesson"]
        section = entry["section"]
        section_folder = output_root / safe_folder_name(section, fallback="Uncategorized")
        lesson_folder = unique_lesson_folder(
            section_folder,
            lesson.get("title") or lesson.get("id") or "lesson",
            lesson.get("id") or "lesson",
            used_by_section.setdefault(str(section_folder).lower(), set()),
        )
        try:
            result = write_lesson_outputs(
                course=course,
                lessons=lessons,
                lesson=lesson,
                section_header=section,
                source_url=lesson_url(index_path, lesson.get("id") or ""),
                output_root=lesson_folder,
                resolver=resolver,
                copy_storylines=copy_storylines,
                add_metadata=add_metadata,
                model=model,
                replace_existing=True,
            )
            results.append({"status": "success", **result})
            print(f"[OK] {section} / {lesson.get('title')} -> {lesson_folder}")
        except Exception as exc:
            failure = {
                "status": "failed",
                "lesson_id": lesson.get("id"),
                "lesson_title": lesson.get("title"),
                "section_category_header": section,
                "output_folder": str(lesson_folder.resolve()),
                "error": str(exc),
            }
            deterministic_failures.append(failure)
            results.append(failure)
            print(f"[FAILED] {section} / {lesson.get('title')}: {exc}")

    llm_failures = [
        result
        for result in results
        if result.get("status") == "success" and result.get("llm_metadata", {}).get("failure_reason")
    ]
    summary = {
        "total_content_lessons": len(entries),
        "total_available_content_lessons": total_available,
        "lesson_limit": lesson_limit,
        "successes": sum(1 for result in results if result.get("status") == "success"),
        "deterministic_failures": deterministic_failures,
        "llm_failures": llm_failures,
        "model": model,
        "llm_metadata_requested": add_metadata,
        "results": results,
    }
    (output_root / "batch_extraction_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary

