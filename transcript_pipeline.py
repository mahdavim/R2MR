#!/usr/bin/env python3
"""Unified transcript pipeline for media and document files.

Supported input formats:
- Media: .mp4, .wmv, .mp3, .m4a
- Documents: .pdf, .docx, .pptx

Output:
- One JSON file per source file, written next to the source file.
- Optional manifest JSON containing run summary.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


MEDIA_EXTS = {".mp4", ".wmv", ".mp3", ".m4a"}
VIDEO_EXTS = {".mp4", ".wmv"}
DOC_EXTS = {".pdf", ".docx", ".pptx"}
SUPPORTED_EXTS = MEDIA_EXTS | DOC_EXTS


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


def detect_source_type(ext: str) -> str:
    if ext in VIDEO_EXTS:
        return "video"
    if ext in MEDIA_EXTS:
        return "audio"
    return ext.lstrip(".").lower()


def build_extractor_label(ext: str) -> str:
    normalized = ext.lstrip(".").lower()
    return f"{normalized} extractor" if normalized else "unknown extractor"


def safe_word_count(text: str) -> int:
    return len(text.split()) if text else 0


def check_ffmpeg() -> bool:
    if shutil.which("ffmpeg") is not None:
        return True
    try:
        import imageio_ffmpeg  # type: ignore

        _ = imageio_ffmpeg.get_ffmpeg_exe()
        return True
    except Exception:
        return False


def resolve_ffmpeg_executable() -> str:
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(
            "ffmpeg executable not found. Install ffmpeg in PATH or pip install imageio-ffmpeg"
        ) from exc


def run_ffmpeg_to_wav(src: Path, dst: Path) -> None:
    ffmpeg_bin = resolve_ffmpeg_executable()
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(src),
        "-ac",
        "1",
        "-ar",
        "16000",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        stderr_tail = "\n".join(proc.stderr.splitlines()[-8:])
        raise RuntimeError(f"ffmpeg conversion failed for {src.name}: {stderr_tail}")


def run_ffmpeg_to_mp3(src: Path, dst: Path) -> None:
    ffmpeg_bin = resolve_ffmpeg_executable()
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "32k",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        stderr_tail = "\n".join(proc.stderr.splitlines()[-8:])
        raise RuntimeError(f"ffmpeg conversion failed for {src.name}: {stderr_tail}")


@dataclass
class PipelineConfig:
    provider: str
    whisper_model: str
    openai_model: str
    language: Optional[str]
    recursive: bool
    keep_temp: bool


class TranscriptPipeline:
    def __init__(self, config: PipelineConfig, verbose: bool = False) -> None:
        self.config = config
        self.verbose = verbose
        self._whisper_model_obj: Any = None
        self._faster_whisper_model_obj: Any = None

    def log(self, message: str) -> None:
        if self.verbose:
            print(message)

    def _load_whisper(self) -> Any:
        if self._whisper_model_obj is None:
            try:
                import whisper  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "openai-whisper is not installed. Install with: pip install openai-whisper"
                ) from exc
            self.log(f"Loading Whisper model '{self.config.whisper_model}'...")
            self._whisper_model_obj = whisper.load_model(self.config.whisper_model)
        return self._whisper_model_obj

    def _load_faster_whisper(self) -> Any:
        if self._faster_whisper_model_obj is None:
            try:
                from faster_whisper import WhisperModel  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "faster-whisper is not installed. Install with: pip install faster-whisper"
                ) from exc

            self.log(f"Loading faster-whisper model '{self.config.whisper_model}'...")
            self._faster_whisper_model_obj = WhisperModel(self.config.whisper_model)
        return self._faster_whisper_model_obj

    def transcribe_audio(self, audio_path: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        provider = self.config.provider
        if provider == "whisper":
            return self._transcribe_with_whisper(audio_path)
        if provider == "faster-whisper":
            return self._transcribe_with_faster_whisper(audio_path)
        if provider == "openai":
            return self._transcribe_with_openai_api(audio_path)
        raise RuntimeError(f"Unsupported provider: {provider}")

    def _transcribe_with_whisper(self, audio_path: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        model = self._load_whisper()
        kwargs: Dict[str, Any] = {}
        if self.config.language:
            kwargs["language"] = self.config.language

        result = model.transcribe(str(audio_path), **kwargs)
        language = result.get("language")
        sections: List[Dict[str, Any]] = []

        for idx, seg in enumerate(result.get("segments", []), start=1):
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            sections.append(
                {
                    "section_type": "segment",
                    "index": idx,
                    "label": f"Segment {idx}",
                    "text": text,
                    "start_seconds": float(seg.get("start", 0.0)),
                    "end_seconds": float(seg.get("end", 0.0)),
                    "metadata": {
                        "avg_logprob": seg.get("avg_logprob"),
                        "no_speech_prob": seg.get("no_speech_prob"),
                    },
                }
            )
        return sections, language

    def _transcribe_with_faster_whisper(
        self, audio_path: Path
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        model = self._load_faster_whisper()
        kwargs: Dict[str, Any] = {}
        if self.config.language:
            kwargs["language"] = self.config.language

        segments, info = model.transcribe(str(audio_path), **kwargs)
        language = getattr(info, "language", None)
        sections: List[Dict[str, Any]] = []

        for idx, seg in enumerate(segments, start=1):
            text = (getattr(seg, "text", "") or "").strip()
            if not text:
                continue
            sections.append(
                {
                    "section_type": "segment",
                    "index": idx,
                    "label": f"Segment {idx}",
                    "text": text,
                    "start_seconds": float(getattr(seg, "start", 0.0) or 0.0),
                    "end_seconds": float(getattr(seg, "end", 0.0) or 0.0),
                    "metadata": {},
                }
            )
        return sections, language

    def _transcribe_with_openai_api(
        self, audio_path: Path
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        try:
            from openai import OpenAI  # type: ignore
        except ImportError as exc:
            raise RuntimeError("openai package is not installed. Install with: pip install openai") from exc

        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is not set for provider=openai")

        client = OpenAI()
        with audio_path.open("rb") as fobj:
            request_kwargs: Dict[str, Any] = {
                "model": self.config.openai_model,
                "file": fobj,
                "response_format": "verbose_json",
            }
            if self.config.language is not None:
                request_kwargs["language"] = self.config.language
            try:
                response = client.audio.transcriptions.create(**request_kwargs)
            except Exception as exc:
                # Some OpenAI transcription model revisions no longer accept
                # verbose_json and require json/text output instead.
                if "response_format" in str(exc) and "Use 'json' or 'text' instead" in str(exc):
                    request_kwargs["response_format"] = "json"
                    response = client.audio.transcriptions.create(**request_kwargs)
                else:
                    raise

        payload = response.model_dump() if hasattr(response, "model_dump") else response
        if not isinstance(payload, dict):
            payload = {"text": str(payload)}
        language = payload.get("language")
        raw_segments = payload.get("segments") or []
        sections: List[Dict[str, Any]] = []

        if raw_segments:
            for idx, seg in enumerate(raw_segments, start=1):
                text = (seg.get("text") or "").strip()
                if not text:
                    continue
                sections.append(
                    {
                        "section_type": "segment",
                        "index": idx,
                        "label": f"Segment {idx}",
                        "text": text,
                        "start_seconds": float(seg.get("start", 0.0)),
                        "end_seconds": float(seg.get("end", 0.0)),
                        "metadata": {},
                    }
                )
        else:
            text = (payload.get("text") or "").strip()
            if text:
                sections.append(
                    {
                        "section_type": "segment",
                        "index": 1,
                        "label": "Segment 1",
                        "text": text,
                        "start_seconds": None,
                        "end_seconds": None,
                        "metadata": {},
                    }
                )
        return sections, language

    def extract_pdf_sections(self, file_path: Path) -> List[Dict[str, Any]]:
        try:
            import pdfplumber  # type: ignore
        except ImportError as exc:
            raise RuntimeError("pdfplumber is not installed. Install with: pip install pdfplumber") from exc

        sections: List[Dict[str, Any]] = []
        with pdfplumber.open(file_path) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                text = (page.extract_text() or "").strip()
                if not text:
                    continue
                sections.append(
                    {
                        "section_type": "page",
                        "index": idx,
                        "label": f"Page {idx}",
                        "text": text,
                        "start_seconds": None,
                        "end_seconds": None,
                        "metadata": {},
                    }
                )
        return sections

    def extract_docx_sections(self, file_path: Path) -> List[Dict[str, Any]]:
        try:
            from docx import Document  # type: ignore
        except ImportError as exc:
            raise RuntimeError("python-docx is not installed. Install with: pip install python-docx") from exc

        sections: List[Dict[str, Any]] = []
        doc = Document(str(file_path))
        for idx, para in enumerate(doc.paragraphs, start=1):
            text = (para.text or "").strip()
            if not text:
                continue
            sections.append(
                {
                    "section_type": "paragraph",
                    "index": idx,
                    "label": f"Paragraph {idx}",
                    "text": text,
                    "start_seconds": None,
                    "end_seconds": None,
                    "metadata": {},
                }
            )
        return sections

    def extract_pptx_sections(self, file_path: Path) -> List[Dict[str, Any]]:
        try:
            from pptx import Presentation  # type: ignore
        except ImportError as exc:
            raise RuntimeError("python-pptx is not installed. Install with: pip install python-pptx") from exc

        sections: List[Dict[str, Any]] = []
        pres = Presentation(str(file_path))
        for idx, slide in enumerate(pres.slides, start=1):
            blocks: List[str] = []
            for shape in slide.shapes:
                text = getattr(shape, "text", "")
                text = (text or "").strip()
                if text:
                    blocks.append(text)

            if not blocks:
                continue

            sections.append(
                {
                    "section_type": "slide",
                    "index": idx,
                    "label": f"Slide {idx}",
                    "text": "\n".join(blocks),
                    "start_seconds": None,
                    "end_seconds": None,
                    "metadata": {},
                }
            )
        return sections

    def _sections_to_merged_text(self, sections: List[Dict[str, Any]]) -> str:
        return "\n\n".join((sec.get("text") or "").strip() for sec in sections if sec.get("text"))

    def _process_media(self, file_path: Path, temp_dir: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        if not check_ffmpeg():
            raise RuntimeError("ffmpeg is required for media files but was not found in PATH")

        if self.config.provider == "openai":
            # Use compressed audio for OpenAI API uploads to avoid oversized payloads.
            prep_path = temp_dir / f"{file_path.stem}_prep.mp3"
            run_ffmpeg_to_mp3(file_path, prep_path)
        else:
            # Local models use normalized wav for consistent transcription behavior.
            prep_path = temp_dir / f"{file_path.stem}_prep.wav"
            run_ffmpeg_to_wav(file_path, prep_path)

        sections, language = self.transcribe_audio(prep_path)
        if not self.config.keep_temp and prep_path.exists():
            prep_path.unlink()
        return sections, language

    def process_file(self, file_path: Path, temp_dir: Path) -> Dict[str, Any]:
        ext = file_path.suffix.lower()
        source_type = detect_source_type(ext)
        errors: List[str] = []
        sections: List[Dict[str, Any]] = []
        language: Optional[str] = None

        try:
            if ext in MEDIA_EXTS:
                sections, language = self._process_media(file_path, temp_dir)
            elif ext == ".pdf":
                sections = self.extract_pdf_sections(file_path)
            elif ext == ".docx":
                sections = self.extract_docx_sections(file_path)
            elif ext == ".pptx":
                sections = self.extract_pptx_sections(file_path)
            else:
                errors.append(f"Unsupported extension: {ext}")
        except Exception as exc:
            errors.append(str(exc))

        merged_text = self._sections_to_merged_text(sections)
        record = {
            "source_file": file_path.name,
            "source_path": str(file_path),
            "source_type": source_type,
            "provider": build_extractor_label(ext),
            "language": language,
            "transcript": merged_text,
            "sections": sections,
            "errors": errors,
            "stats": {
                "section_count": len(sections),
                "character_count": len(merged_text),
                "word_count": safe_word_count(merged_text),
            },
            "processed_at_utc": utc_now_iso(),
        }
        return record


def discover_input_files(input_path: Path, recursive: bool) -> List[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() in SUPPORTED_EXTS:
            return [input_path]
        return []

    if recursive:
        files = [p for p in input_path.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS]
    else:
        files = [p for p in input_path.glob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS]
    return sorted(files)


def build_dependency_report(files: List[Path], provider: str) -> Dict[str, Any]:
    needed_media = any(p.suffix.lower() in MEDIA_EXTS for p in files)
    needed_pdf = any(p.suffix.lower() == ".pdf" for p in files)
    needed_docx = any(p.suffix.lower() == ".docx" for p in files)
    needed_pptx = any(p.suffix.lower() == ".pptx" for p in files)

    checks: Dict[str, Any] = {
        "ffmpeg": {"required": needed_media, "ok": (check_ffmpeg() if needed_media else True)},
        "imageio-ffmpeg": {"required": needed_media, "ok": True},
        "provider": {"name": provider, "ok": True},
        "pdfplumber": {"required": needed_pdf, "ok": True},
        "python-docx": {"required": needed_docx, "ok": True},
        "python-pptx": {"required": needed_pptx, "ok": True},
    }

    module_checks = [
        ("pdfplumber", needed_pdf, "pdfplumber"),
        ("docx", needed_docx, "python-docx"),
        ("pptx", needed_pptx, "python-pptx"),
        ("imageio_ffmpeg", needed_media, "imageio-ffmpeg"),
        ("whisper", provider == "whisper", "openai-whisper"),
        ("faster_whisper", provider == "faster-whisper", "faster-whisper"),
        ("openai", provider == "openai", "openai"),
    ]

    for module_name, required, display_name in module_checks:
        if not required:
            continue
        try:
            __import__(module_name)
            ok = True
        except Exception:
            ok = False
        key = display_name if display_name != "openai-whisper" else "openai-whisper"
        if key not in checks:
            checks[key] = {"required": True, "ok": ok}
        else:
            checks[key]["ok"] = ok

    checks["provider"]["ok"] = all(
        checks.get(name, {}).get("ok", True)
        for name in ["openai-whisper", "faster-whisper", "openai"]
        if checks.get(name, {}).get("required")
    )

    return checks


def build_per_file_output_path(file_path: Path) -> Path:
    # Preserve original extension in the output name to avoid collisions.
    return file_path.with_name(f"{file_path.name}.json")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Unified transcript JSON pipeline")
    parser.add_argument("--input", required=True, help="Input file or directory")
    parser.add_argument(
        "--output",
        default="transcripts_manifest.json",
        help="Optional manifest JSON output path",
    )
    parser.add_argument(
        "--provider",
        choices=["whisper", "faster-whisper", "openai"],
        default="whisper",
        help="Transcription provider for media files",
    )
    parser.add_argument("--whisper-model", default="small", help="Model name for Whisper providers")
    parser.add_argument(
        "--openai-model",
        default="gpt-4o-transcribe",
        help="Model name for provider=openai",
    )
    parser.add_argument("--language", default=None, help="Optional language code, e.g. en")
    parser.add_argument("--recursive", action="store_true", help="Recursively search directories")
    parser.add_argument("--keep-temp", action="store_true", help="Keep temporary wav files")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Only print dependency report and discovered files, then exit",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    load_env_file(Path.cwd() / ".env")
    input_path = Path(args.input).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()

    if not input_path.exists():
        print(f"Input path does not exist: {input_path}", file=sys.stderr)
        return 2

    files = discover_input_files(input_path, recursive=args.recursive)
    dep_report = build_dependency_report(files, args.provider)

    if args.check_only:
        check_payload = {
            "input": str(input_path),
            "file_count": len(files),
            "files": [str(f) for f in files],
            "dependency_report": dep_report,
        }
        print(json.dumps(check_payload, indent=2, ensure_ascii=False))
        return 0

    config = PipelineConfig(
        provider=args.provider,
        whisper_model=args.whisper_model,
        openai_model=args.openai_model,
        language=args.language,
        recursive=args.recursive,
        keep_temp=args.keep_temp,
    )
    pipeline = TranscriptPipeline(config=config, verbose=args.verbose)

    records: List[Dict[str, Any]] = []
    written_files: List[Path] = []
    with tempfile.TemporaryDirectory(prefix="transcript_pipeline_") as temp_dir_str:
        temp_dir = Path(temp_dir_str)
        for i, file_path in enumerate(files, start=1):
            if args.verbose:
                print(f"[{i}/{len(files)}] Processing: {file_path}")
            record = pipeline.process_file(file_path, temp_dir=temp_dir)
            records.append(record)

            per_file_json_path = build_per_file_output_path(file_path)
            with per_file_json_path.open("w", encoding="utf-8") as fobj:
                json.dump(record, fobj, indent=2, ensure_ascii=False)
            written_files.append(per_file_json_path)

    payload = {
        "generated_at_utc": utc_now_iso(),
        "input": str(input_path),
        "output": str(output_path),
        "per_file_output_pattern": "<source-file-name>.json in same folder as source",
        "settings": {
            "provider": args.provider,
            "whisper_model": args.whisper_model,
            "openai_model": args.openai_model,
            "language": args.language,
            "recursive": args.recursive,
        },
        "dependency_report": dep_report,
        "summary": {
            "total_files": len(records),
            "files_with_errors": sum(1 for r in records if r.get("errors")),
            "total_sections": sum(int(r.get("stats", {}).get("section_count", 0)) for r in records),
            "total_words": sum(int(r.get("stats", {}).get("word_count", 0)) for r in records),
        },
        "per_file_outputs": [str(p) for p in written_files],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fobj:
        json.dump(payload, fobj, indent=2, ensure_ascii=False)

    print(f"Processed {len(records)} file(s).")
    print("Per-file JSON written next to each source file.")
    print(f"Manifest written to: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
