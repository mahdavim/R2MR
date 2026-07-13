from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from .assets import AssetResolver
from .cleaning import clean_learning_text, looks_like_path_or_id
from .html_text import html_to_text
from .source import ordered_unique, walk


TEXT_KEYS = {
    "heading",
    "paragraph",
    "description",
    "caption",
    "title",
    "subtitle",
    "label",
    "buttonText",
    "buttonLabel",
    "completeHint",
    "question",
    "answer",
    "feedback",
    "prompt",
    "altText",
    "Text",
    "text",
    "name",
}

MEDIA_KEYS = {"image", "video", "audio", "storyline", "attachment", "file", "pdf"}
SKIP_TEXT_KEYS = {"id", "courseId", "originalId", "duplicatedFromId", "author", "selectedAuthorId"}


def collect_text_segments(node: Any) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []

    def visit(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            if "vartext" in value:
                text = extract_storyline_vartext(value.get("vartext"))
                if text:
                    segments.append({"field": key or "vartext", "text": text})
            for child_key, child in value.items():
                if child_key in TEXT_KEYS and child_key not in SKIP_TEXT_KEYS and isinstance(child, (str, int, float, bool)):
                    text = html_to_text(child)
                    if text and not looks_like_path_or_id(text):
                        segments.append({"field": child_key, "text": text})
                visit(child, child_key)
        elif isinstance(value, list):
            for child in value:
                visit(child, key)

    visit(node)
    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for segment in segments:
        marker = (segment["field"], segment["text"])
        if marker not in seen:
            seen.add(marker)
            deduped.append(segment)
    return deduped


def collect_media(node: Any, resolver: AssetResolver) -> list[dict[str, Any]]:
    media_items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(kind: str, media: dict[str, Any]) -> None:
        item = {
            "kind": kind,
            "title": html_to_text(media.get("title") or media.get("name") or media.get("originalUrl") or ""),
            "source": media.get("src") or media.get("url") or media.get("key") or media.get("crushedKey") or "",
            "metadata": {k: v for k, v in media.items() if k not in {"src", "url", "key", "crushedKey"}},
        }
        local = resolver.resolve(media)
        if local:
            subfolder = "media"
            if kind == "video":
                subfolder = "media/videos"
            elif kind == "image":
                subfolder = "media/images"
            elif kind in {"attachment", "file", "pdf"}:
                subfolder = "media/attachments"
            elif kind == "audio":
                subfolder = "media/audio"
            item["local_source"] = resolver.copy_file(local, subfolder)
        if not item.get("source") and not item.get("title") and not item.get("local_source"):
            return
        marker = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if marker not in seen:
            seen.add(marker)
            media_items.append(item)

    for value in walk(node):
        if not isinstance(value, dict):
            continue
        for kind in MEDIA_KEYS:
            media = value.get(kind)
            if isinstance(media, dict):
                add(kind, media)
                for caption in media.get("captions") or []:
                    if isinstance(caption, dict):
                        add("caption", caption)
            elif isinstance(media, list):
                for child in media:
                    if isinstance(child, dict):
                        add(kind, child)
    return media_items


def extract_storyline_vartext(value: Any) -> str:
    texts: list[str] = []
    if isinstance(value, str):
        return html_to_text(value)
    if isinstance(value, dict):
        for block in value.get("blocks", []):
            if not isinstance(block, dict):
                continue
            spans = block.get("spans") or []
            line = "".join(str(span.get("text", "")) for span in spans if isinstance(span, dict))
            if line.strip():
                texts.append(line.strip())
    return "\n".join(texts).strip()


def collect_storyline_text_segments(data: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for value in walk(data):
        if not isinstance(value, dict):
            continue
        for text_data in value.get("textLib") or []:
            if not isinstance(text_data, dict):
                continue
            text = extract_storyline_vartext(text_data.get("vartext"))
            if text:
                texts.append(text)
        image_data = value.get("imagedata")
        if isinstance(image_data, dict):
            alt_text = clean_learning_text(html_to_text(image_data.get("altText") or ""))
            if alt_text and len(alt_text.split()) > 3 and not looks_like_path_or_id(alt_text):
                texts.append(alt_text)
    return reduce_near_duplicates(texts)


def reduce_near_duplicates(texts: list[str]) -> list[str]:
    cleaned = ordered_unique([clean_learning_text(text) for text in texts if clean_learning_text(text)])
    result: list[str] = []
    for text in sorted(cleaned, key=len, reverse=True):
        if any(text != other and text in other for other in result):
            continue
        result.append(text)
    result.sort(key=lambda item: cleaned.index(item))
    return result


def parse_global_provide_data(js_path: Path) -> dict[str, Any] | None:
    text = js_path.read_text(encoding="utf-8", errors="ignore")
    match = re.search(r"globalProvideData\(\s*['\"][^'\"]+['\"]\s*,\s*'(.+)'\s*\)\s*;", text, re.S)
    if not match:
        return None
    encoded = match.group(1)
    try:
        decoded = ast.literal_eval("'" + encoded + "'")
        return json.loads(decoded)
    except Exception:
        return None


def extract_storyline_text(story_dir: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "folder": story_dir.name,
        "text": [],
        "slides": [],
        "images": [],
    }
    js_root = story_dir / "html5" / "data" / "js"
    if not js_root.exists():
        return result

    for js_path in sorted(js_root.glob("*.js")):
        if js_path.name.lower() in {"data.js", "frame.js", "paths.js"}:
            continue
        data = parse_global_provide_data(js_path)
        if not isinstance(data, dict):
            continue
        slide_title = html_to_text(data.get("title", ""))
        texts = collect_storyline_text_segments(data)
        images = []
        for value in walk(data):
            if isinstance(value, dict):
                image_data = value.get("imagedata") or {}
                if isinstance(image_data, dict) and image_data.get("altText"):
                    images.append(html_to_text(image_data.get("altText")))
        if slide_title or texts:
            result["slides"].append(
                {
                    "file": js_path.relative_to(story_dir).as_posix(),
                    "title": slide_title,
                    "text": texts,
                    "image_alt_text": ordered_unique(images),
                }
            )
            result["text"].extend(texts)
            result["images"].extend(images)

    result["text"] = ordered_unique(result["text"])
    result["images"] = ordered_unique(result["images"])
    return result


def vtt_to_text(path: Path) -> str:
    lines = []
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.upper() == "WEBVTT" or "-->" in line or line.isdigit():
            continue
        if line.startswith(("NOTE", "STYLE", "REGION")):
            continue
        lines.append(re.sub(r"<[^>]+>", "", line))
    return "\n".join(ordered_unique(lines))


def extract_blocks(lesson: dict[str, Any], resolver: AssetResolver, copy_storylines: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    blocks: list[dict[str, Any]] = []
    storylines: list[dict[str, Any]] = []
    copied_story_dirs: set[Path] = set()

    for index, block in enumerate(lesson.get("items") or [], start=1):
        media = collect_media(block, resolver)
        block_record = {
            "index": index,
            "id": block.get("id", ""),
            "type": block.get("type", ""),
            "family": block.get("family", ""),
            "variant": block.get("variant", ""),
            "text": collect_text_segments(block),
            "media": media,
            "storylines": [],
        }

        for item in media:
            if item["kind"] == "caption" and item.get("local_source"):
                caption_path = resolver.output_root / item["local_source"]
                if caption_path.exists() and caption_path.suffix.lower() == ".vtt":
                    item["transcript"] = vtt_to_text(caption_path)

        for value in walk(block):
            if not isinstance(value, dict):
                continue
            storyline = value.get("storyline")
            if not isinstance(storyline, dict):
                continue
            src = storyline.get("src")
            if not isinstance(src, str):
                continue
            story_dir = resolver.assets_root / src.split("/", 1)[0]
            if not story_dir.exists():
                continue
            story_result = extract_storyline_text(story_dir)
            story_result["title"] = storyline.get("title") or storyline.get("meta", {}).get("title") or story_dir.name
            story_result["src"] = src
            story_result["block_index"] = index
            if copy_storylines and story_dir not in copied_story_dirs:
                story_result["copied_package"] = resolver.copy_directory(story_dir, "storyline_packages")
                copied_story_dirs.add(story_dir)
            block_record["storylines"].append(story_result)
            storylines.append(story_result)

        blocks.append(block_record)
    return blocks, storylines


def markdown_for_export(export: dict[str, Any]) -> str:
    lines = [
        f"# {export['course_title']}",
        "",
        f"## {export['lesson']['title']}",
        "",
        f"- Lesson ID: `{export['lesson']['id']}`",
        f"- Blocks extracted: {len(export['blocks'])}",
        f"- Storyline packages referenced: {len(export['storylines'])}",
        "",
    ]

    for block in export["blocks"]:
        label = " / ".join(part for part in [block["type"], block["variant"]] if part)
        lines.extend([f"### {block['index']:03d}. {label or 'block'}", ""])
        text_lines = ordered_unique([segment["text"] for segment in block["text"]])
        if text_lines:
            for text in text_lines:
                lines.append(text)
                lines.append("")
        if block["media"]:
            lines.append("Media:")
            for item in block["media"]:
                title = f" - {item.get('title')}" if item.get("title") else ""
                source = item.get("local_source") or item.get("source") or ""
                lines.append(f"- {item['kind']}{title}: `{source}`")
                transcript = item.get("transcript")
                if transcript:
                    lines.append("")
                    lines.append("Transcript/captions:")
                    lines.append(transcript)
            lines.append("")

    if export["storylines"]:
        lines.extend(["## Embedded Storyline Text", ""])
        for story in export["storylines"]:
            lines.extend([f"### {story.get('title') or story['folder']}", ""])
            if story.get("copied_package"):
                lines.append(f"- Copied package: `{story['copied_package']}`")
            if story.get("src"):
                lines.append(f"- Source: `{story['src']}`")
            lines.append("")
            for text in story.get("text", []):
                lines.append(text)
                lines.append("")
            if story.get("images"):
                lines.append("Image alt text:")
                for alt in story["images"]:
                    lines.append(f"- {alt}")
                lines.append("")
    return "\n".join(lines).strip() + "\n"

