# R2MR Transcript Tools

This repository contains two scripts for turning mixed media and document files into structured transcript JSON, then adding short retrieval-oriented summaries to those transcript files.

## What Each Script Does

- `transcript_pipeline.py`
  - Extracts text from supported source files.
  - Supports media files: `.mp4`, `.wmv`, `.mp3`, `.m4a`
  - Supports document files: `.pdf`, `.docx`, `.pptx`
  - Writes one JSON file per source file plus an optional manifest JSON.
  - The `provider` field in each output JSON is saved as `<file extension> extractor`, for example `mp4 extractor` or `pdf extractor`.

- `summarization.py`
  - Reads transcript JSON files from child folders inside a root directory.
  - Creates a `transcripts with summary` subfolder inside each child folder.
  - Writes a copy of each transcript JSON with a `summary` block added.

## Repository Files

- `transcript_pipeline.py`
- `summarization.py`
- `requirements.txt`
- `.env.example`
- `.gitignore`

## Setup

### 1. Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```powershell
pip install -r requirements.txt
```

Optional transcription backends for local speech-to-text:

```powershell
pip install openai-whisper
pip install faster-whisper
```

### 3. Provide your OpenAI API key

You can either set the environment variable directly:

```powershell
$env:OPENAI_API_KEY = "your-api-key"
```

Or copy `.env.example` to `.env` and fill in your key:

```powershell
Copy-Item .env.example .env
```

Then edit `.env` so it contains:

```text
OPENAI_API_KEY=your-api-key
```

Both scripts will load `.env` from the repository root when it is present.

## Recommended Run Order

### Step 1. Generate transcript JSON files

Run `transcript_pipeline.py` on a source file or folder first.

Example for one folder:

```powershell
python transcript_pipeline.py `
  --input "Data\Other content" `
  --recursive `
  --provider openai `
  --output "Transcripts\Other content\manifest.json" `
  --verbose
```

Useful provider options:

- `openai`
- `whisper`
- `faster-whisper`

Notes:

- Per-file transcript JSON files are written next to the source files that were processed.
- The manifest file is written to the path you pass with `--output`.
- If you want a mirrored `Transcripts\<folder>` structure, move the generated per-file JSON files from the source folder into the matching folder under `Transcripts`.

### Step 2. Add summaries to transcript JSON files

After your transcript JSON files are organized into child folders under `Transcripts`, run:

```powershell
python summarization.py `
  --root-dir "Transcripts" `
  --overwrite `
  --verbose
```

This will:

- process each child folder inside `Transcripts`
- skip manifest files
- create a `transcripts with summary` subfolder inside each child folder
- write summary-enriched JSON files there

## Example Output Structure

```text
Transcripts/
  Other content/
    manifest.json
    file1.pdf.json
    file2.pptx.json
    transcripts with summary/
      with summary_file1.pdf.json
      with summary_file2.pptx.json
```

## Command Reference

### `transcript_pipeline.py`

```powershell
python transcript_pipeline.py --help
```

Main options:

- `--input` path to a file or directory
- `--output` manifest output path
- `--provider` one of `whisper`, `faster-whisper`, `openai`
- `--whisper-model` model name for local Whisper backends
- `--openai-model` transcription model for `provider=openai`
- `--language` optional language code
- `--recursive` recursively scan folders
- `--keep-temp` keep intermediate audio files
- `--verbose` verbose logging
- `--check-only` dependency and discovery check without processing

### `summarization.py`

```powershell
python summarization.py --help
```

Main options:

- `--root-dir` directory whose child folders contain transcript JSON files
- `--model` OpenAI model used for summarization
- `--output-folder-name` name of the summary output folder
- `--max-transcript-chars` max transcript characters sent to the model
- `--overwrite` overwrite existing summary outputs
- `--verbose` verbose logging

## Notes

- `summarization.py` uses the OpenAI Responses API to generate structured JSON summaries.
- `transcript_pipeline.py` needs `ffmpeg` for media processing. The repository uses `imageio-ffmpeg` as a fallback if system `ffmpeg` is not installed.
- Files with silent or non-speech audio may produce an empty transcript.
