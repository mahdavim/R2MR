#!/usr/bin/env python3
"""Add short GPT summaries to transcript JSON files in child folders.

Workflow:
1) Iterate over folders inside a root directory.
2) In each folder, create a "transcripts with summary" subfolder.
3) For each JSON file in that folder, add a summary focused on "transcript".
4) Write the updated JSON to the summary subfolder, keeping originals intact.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_OUTPUT_FOLDER_NAME = "transcripts with summary"
MANIFEST_FILE_STEMS = {"manifest", "transcripts_manifest"}


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def load_env_file(env_path: Path) -> None:
    """Load KEY=VALUE lines from a .env file into environment variables."""
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def collect_target_folders(root_dir: Path) -> List[Path]:
    folders = [p for p in root_dir.iterdir() if p.is_dir()]
    return sorted(folders, key=lambda p: p.name.lower())


def is_manifest_json_file(json_path: Path) -> bool:
    return json_path.suffix.lower() == ".json" and json_path.stem.lower() in MANIFEST_FILE_STEMS


def build_prompt(transcript: str, max_chars: int, category: Optional[str] = None) -> str:
    trimmed = transcript[:max_chars]
    category_text = category.strip() if isinstance(category, str) else ""
    return (
        "Create a short, high-quality summary of the transcript below that is optimized for retrieval in a RAG system.\n"
        "Return only a valid JSON object with this exact shape:\n"
        '{\n'
        '  "topic": string,\n'
        '  "text": string,\n'
        '  "keywords": [string],\n'
        '  "takeaways": [string],\n'
        '  "search_terms": [string]\n'
        '}\n'
        "Requirements:\n"
        '- "topic": a brief high-level description of the main topic using concrete subject terms.\n'
        '- "text": 1 to 2 sentences and 25 to 60 words total, covering the main topic, key ideas, and practical takeaways.\n'
        '- "keywords": 4 to 8 short keywords or phrases from the transcript.\n'
        '- "takeaways": 2 to 4 concise practical takeaways or important points.\n'
        '- "search_terms": 4 to 8 retrieval-friendly search phrases a user might query later.\n'
        "- Prefer specific wording over vague filler.\n"
        "- Use the folder category as helpful context when relevant, but keep everything grounded in the transcript.\n"
        "- Be faithful to the source. Do not invent facts.\n"
        "- Do not wrap the JSON in markdown fences.\n\n"
        f"Folder category: {category_text or 'Unknown'}\n\n"
        f"Transcript:\n{trimmed}"
    )


def extract_json_object(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("Model response did not contain a JSON object.")
    return cleaned[start : end + 1]


def normalize_string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    items: List[str] = []
    for item in value:
        if isinstance(item, str):
            text = item.strip()
            if text:
                items.append(text)
    return items


def normalize_summary_payload(raw_payload: Dict[str, Any]) -> Dict[str, Any]:
    topic = raw_payload.get("topic")
    text = raw_payload.get("text")
    return {
        "topic": topic.strip() if isinstance(topic, str) else "",
        "text": text.strip() if isinstance(text, str) else "",
        "keywords": normalize_string_list(raw_payload.get("keywords")),
        "takeaways": normalize_string_list(raw_payload.get("takeaways")),
        "search_terms": normalize_string_list(raw_payload.get("search_terms")),
    }


def empty_summary_payload() -> Dict[str, Any]:
    return {
        "topic": "",
        "text": "",
        "keywords": [],
        "takeaways": [],
        "search_terms": [],
    }


def summarize_transcript(
    client: Any,
    model: str,
    transcript: str,
    max_chars: int,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    prompt = build_prompt(transcript=transcript, max_chars=max_chars, category=category)
    response = client.responses.create(
        model=model,
        input=prompt,
        temperature=0.2,
    )
    text = getattr(response, "output_text", "") or ""
    json_text = extract_json_object(text)
    payload = json.loads(json_text)
    if not isinstance(payload, dict):
        raise ValueError("Model response JSON was not an object.")
    return normalize_summary_payload(payload)


def summarize_json_file(
    json_path: Path,
    out_path: Path,
    client: Any,
    model: str,
    max_chars: int,
    overwrite: bool,
    verbose: bool,
) -> Dict[str, Any]:
    if out_path.exists() and not overwrite:
        return {"file": str(json_path), "status": "skipped_exists", "error": None}

    try:
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"file": str(json_path), "status": "failed", "error": f"Invalid JSON: {exc}"}

    category = json_path.parent.name
    transcript = payload.get("transcript")
    if not isinstance(transcript, str) or not transcript.strip():
        payload["summary"] = {
            **empty_summary_payload(),
            "model": model,
            "folder category": category,
            "created_at_utc": utc_now_iso(),
            "source_field": "transcript",
            "error": "Missing or empty transcript field.",
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"file": str(json_path), "status": "no_transcript", "error": None}

    try:
        summary_payload = summarize_transcript(
            client=client,
            model=model,
            transcript=transcript,
            max_chars=max_chars,
            category=category,
        )
    except Exception as exc:
        payload["summary"] = {
            **empty_summary_payload(),
            "model": model,
            "folder category": category,
            "created_at_utc": utc_now_iso(),
            "source_field": "transcript",
            "error": str(exc),
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"file": str(json_path), "status": "failed_summary", "error": str(exc)}

    payload["summary"] = {
        **summary_payload,
        "model": model,
        "folder category": category,
        "created_at_utc": utc_now_iso(),
        "source_field": "transcript",
        "transcript_chars": len(transcript),
        "used_chars": min(len(transcript), max_chars),
        "truncated": len(transcript) > max_chars,
    }

    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    if verbose:
        print(f"  summarized: {out_path.name}")
    return {"file": str(json_path), "status": "ok", "error": None}


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Add short GPT summaries to transcript JSON files in child folders.",
    )
    parser.add_argument(
        "--root-dir",
        required=True,
        help="Directory whose child folders will be processed (e.g., Transcripts).",
    )
    parser.add_argument(
        "--model",
        default="gpt-4o-mini",
        help="OpenAI model name for summary generation.",
    )
    parser.add_argument(
        "--output-folder-name",
        default=DEFAULT_OUTPUT_FOLDER_NAME,
        help='Name of per-folder output directory (default: "transcripts with summary").',
    )
    parser.add_argument(
        "--max-transcript-chars",
        type=int,
        default=60000,
        help="Max transcript characters sent to model per file.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite output JSON if it already exists.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Verbose logs.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)

    root_dir = Path(args.root_dir).expanduser().resolve()
    if not root_dir.exists() or not root_dir.is_dir():
        print(f"Root directory not found or not a directory: {root_dir}", file=sys.stderr)
        return 2

    load_env_file(root_dir.parent / ".env")
    if not os.getenv("OPENAI_API_KEY"):
        print("OPENAI_API_KEY not found. Set it in env or .env file.", file=sys.stderr)
        return 2

    try:
        from openai import OpenAI  # type: ignore
    except ImportError:
        print("Missing dependency: openai. Install with: pip install openai", file=sys.stderr)
        return 2

    client = OpenAI()

    folders = collect_target_folders(root_dir)
    if not folders:
        print(f"No child folders found in: {root_dir}")
        return 0

    total_ok = 0
    total_failed = 0
    total_no_transcript = 0
    total_skipped_exists = 0
    total_skipped_manifest = 0
    total_files = 0

    for folder in folders:
        out_dir = folder / args.output_folder_name
        out_dir.mkdir(parents=True, exist_ok=True)

        json_files = sorted(
            [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".json"],
            key=lambda p: p.name.lower(),
        )

        if args.verbose:
            print(f"Processing folder: {folder}")
            print(f"  json files: {len(json_files)}")
            print(f"  output dir: {out_dir}")

        for json_file in json_files:
            if is_manifest_json_file(json_file):
                total_skipped_manifest += 1
                if args.verbose:
                    print(f"  skipped manifest: {json_file.name}")
                continue

            out_path = out_dir / f"with summary_{json_file.name}"
            result = summarize_json_file(
                json_path=json_file,
                out_path=out_path,
                client=client,
                model=args.model,
                max_chars=args.max_transcript_chars,
                overwrite=args.overwrite,
                verbose=args.verbose,
            )

            total_files += 1
            status = result["status"]
            if status == "ok":
                total_ok += 1
            elif status == "no_transcript":
                total_no_transcript += 1
            elif status == "skipped_exists":
                total_skipped_exists += 1
            else:
                total_failed += 1
                print(f"  failed: {json_file} -> {result['error']}", file=sys.stderr)

    print("Done.")
    print(f"Root directory: {root_dir}")
    print(f"Model: {args.model}")
    print(f"Total JSON files seen: {total_files}")
    print(f"Summarized successfully: {total_ok}")
    print(f"Missing transcript field: {total_no_transcript}")
    print(f"Skipped existing outputs: {total_skipped_exists}")
    print(f"Skipped manifest files: {total_skipped_manifest}")
    print(f"Failed summaries: {total_failed}")
    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
