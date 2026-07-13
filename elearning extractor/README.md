# E-Learning SCORM Extractor

Extract learner-facing content from a local Articulate Rise / SCORM export and write raw audit files plus clean RAG-ready outputs.

## Requirements

- Python 3.10 or newer
- No required third-party Python packages
- Optional: an OpenAI API key if you want LLM-generated metadata

Set the optional API key in PowerShell:

```powershell
$env:OPENAI_API_KEY = "your-api-key"
```

You can also create a local `.env` or `.env.txt` file containing:

```text
OPENAI_API_KEY=your-api-key
```

Do not commit `.env` or `.env.txt`.

## Input

Use a local SCORM lesson URL or path that points to `index.html` and includes a Rise lesson ID:

```text
file:///C:/path/to/scormcontent/index.html#/lessons/<lesson_id>
```

The script reads the SCORM files directly. It does not use a browser.

## Run One Lesson

From this folder:

```powershell
python .\main.py "file:///C:/path/to/scormcontent/index.html#/lessons/<lesson_id>" --output "extracted content"
```

With optional LLM metadata:

```powershell
python .\main.py "file:///C:/path/to/scormcontent/index.html#/lessons/<lesson_id>" --output "extracted content" --use-llm --model gpt-5.4-nano
```

## Run All Lessons

```powershell
python .\main.py "file:///C:/path/to/scormcontent/index.html#/lessons/<lesson_id>" --all-lessons --output "extracted content" --use-llm --model gpt-5.4-nano
```

The lesson ID in the URL is used to locate `index.html`; batch mode then processes every content lesson found in the decoded course.

## Outputs

Single lesson mode writes files directly into the output folder.

Batch mode writes:

```text
extracted content/<section-category>/<lesson-title>/
```

Each lesson output folder includes:

- `lesson_raw.json`
- `lesson_content.json`
- `lesson_content.md`
- `course_outline.json`
- `rag_content.json`
- `rag_content.md`
- `rag_chunks.jsonl`

Batch mode also writes:

- `batch_extraction_summary.json`

## Notes

- The main lesson body is extracted deterministically and kept close to the source text.
- LLM calls are used only for metadata such as summary, topic, keywords, takeaways, and search terms.
- French duplicate sections, filenames, UI labels, and implementation metadata are filtered from RAG outputs where possible.

