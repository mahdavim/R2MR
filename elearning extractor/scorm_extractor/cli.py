from __future__ import annotations

import argparse
import os
from pathlib import Path

from .assets import AssetResolver
from .config import DEFAULT_URL
from .pipeline import run_batch_extraction, write_lesson_outputs
from .source import decode_course, file_url_to_path, lesson_id_from_url


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract text and media references from a Rise/SCORM lesson.")
    parser.add_argument("url", nargs="?", default=DEFAULT_URL, help="file:/// URL or path to index.html#/lessons/<id>")
    parser.add_argument("--output", default="extracted content", help="Output folder")
    parser.add_argument("--all-lessons", action="store_true", help="Extract every content lesson into section/lesson folders")
    parser.add_argument("--lesson-limit", type=int, default=None, help="Limit batch extraction to the first N content lessons")
    parser.add_argument("--no-copy-storylines", action="store_true", help="Do not copy embedded Storyline package folders")
    parser.add_argument("--use-llm", action="store_true", help="Use OpenAI only for RAG metadata extraction")
    parser.add_argument("--model", default=os.environ.get("OPENAI_MODEL", "gpt-5.4-nano"), help="OpenAI model for --use-llm")
    args = parser.parse_args()

    if not args.url:
        parser.error('Provide a local SCORM URL/path, for example: "file:///C:/path/to/scormcontent/index.html#/lessons/<lesson_id>"')

    index_path = file_url_to_path(args.url)
    scorm_root = index_path.parent if index_path.name.lower() == "index.html" else index_path
    if index_path.is_dir():
        index_path = index_path / "index.html"
    if not index_path.exists():
        raise FileNotFoundError(index_path)

    output_root = Path(args.output)
    output_root.mkdir(parents=True, exist_ok=True)

    course_data = decode_course(index_path)
    course = course_data["course"]
    lessons = course.get("lessons") or []

    if args.all_lessons:
        summary = run_batch_extraction(
            course=course,
            lessons=lessons,
            index_path=index_path,
            scorm_root=scorm_root,
            output_root=output_root,
            copy_storylines=not args.no_copy_storylines,
            add_metadata=args.use_llm,
            model=args.model,
            lesson_limit=args.lesson_limit,
        )
        print(f"Batch content lessons: {summary['total_content_lessons']}")
        print(f"Batch successes: {summary['successes']}")
        print(f"Batch deterministic failures: {len(summary['deterministic_failures'])}")
        print(f"Batch LLM metadata failures: {len(summary['llm_failures'])}")
        print(f"Output: {output_root.resolve()}")
        return

    lesson_id = lesson_id_from_url(args.url)
    lesson = next((item for item in lessons if item.get("id") == lesson_id), None)
    if lesson is None:
        available = "\n".join(f"- {item.get('id')}: {item.get('title')}" for item in lessons)
        raise RuntimeError(f"Could not find lesson ID {lesson_id!r}. Available lessons:\n{available}")

    resolver = AssetResolver(scorm_root=scorm_root, output_root=output_root)
    section_header = "Uncategorized"
    for item in lessons:
        if item.get("type") == "section":
            section_header = item.get("title") or "Uncategorized"
        elif item.get("id") == lesson_id:
            break
    result = write_lesson_outputs(
        course=course,
        lessons=lessons,
        lesson=lesson,
        section_header=section_header,
        source_url=args.url,
        output_root=output_root,
        resolver=resolver,
        copy_storylines=not args.no_copy_storylines,
        add_metadata=args.use_llm,
        model=args.model,
        replace_existing=False,
    )

    print(f"Extracted lesson: {lesson.get('title')}")
    print(f"Blocks: {result['blocks']}")
    print(f"Storyline packages: {result['storyline_packages']}")
    print(f"RAG chunks: {result['rag_chunks']}")
    if result.get("llm_metadata", {}).get("failure_reason"):
        print(f"LLM metadata: failed ({result['llm_metadata'].get('failure_reason')})")
    elif result.get("llm_metadata"):
        print(f"LLM metadata: used {args.model}")
    else:
        print("LLM metadata: not used")
    print(f"Output: {output_root.resolve()}")
