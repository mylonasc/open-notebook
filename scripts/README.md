# Scripts Documentation

## podcast_from_docs.py

Headless docs-to-podcast workflow: point it at local documents plus a briefing
instruction and it drives the running Open Notebook API to produce a podcast
episode (audio file), with no browser.

```bash
python scripts/podcast_from_docs.py paper.md notes.md \
    --briefing "Two hosts, keep it under 4 minutes" --out episode.mp3
python scripts/podcast_from_docs.py --list-profiles   # what episode/speaker profiles exist
```

It creates a notebook, adds each document as a source (text sources for
`.txt`/`.md`…, file upload for PDFs and friends), submits
`POST /api/podcasts/generate`, polls the job and downloads the episode audio
from `GET /api/podcasts/episodes/{id}/audio`. Episode and speaker profiles,
models and credentials must already be configured (the defaults expect the
fully-local setup below: Strata for the outline/transcript LLMs and Pocket TTS
registered as an `openai_compatible` text_to_speech model).

## strata_tcp_relay.py

Tiny host-network TCP relay used by the fully-local podcast setup: Strata binds
only a tunnel interface (e.g. `10.8.0.6:8080`) which Docker cannot route to, so
the relay binds the Docker bridge gateway (`172.17.0.1:18080`) and pipes bytes
to it. The Open Notebook container then points its `openai_compatible`
credential at `http://172.17.0.1:18080/v1`. See the script docstring for the
`docker run` command; it carries no credentials — Strata's bearer key is still
required end-to-end.

## export_docs.py

Consolidates markdown documentation files for use with ChatGPT or other platforms with file upload limits.

### What It Does

- Scans all subdirectories in the `docs/` folder
- For each subdirectory, combines all `.md` files (excluding `index.md` files)
- Creates one consolidated markdown file per subdirectory
- Saves all exported files to `doc_exports/` in the project root

### Usage

```bash
# Using Makefile (recommended)
make export-docs

# Or run directly with uv
uv run python scripts/export_docs.py

# Or run with standard Python
python scripts/export_docs.py
```

### Output

The script creates `doc_exports/` directory with consolidated files like:

- `getting-started.md` - All getting-started documentation
- `user-guide.md` - All user guide content
- `features.md` - All feature documentation
- `development.md` - All development documentation
- etc.

Each exported file includes:
- A main header with the folder name
- Section headers for each source file
- Source file attribution
- The complete content from each markdown file
- Visual separators between sections

### Example Output Structure

```markdown
# Getting Started

This document consolidates all content from the getting-started documentation folder.

---

## Installation

*Source: installation.md*

[Full content of installation.md]

---

## Quick Start

*Source: quick-start.md*

[Full content of quick-start.md]

---
```

### Notes

- The `doc_exports/` directory is gitignored and safe to regenerate anytime
- Index files (`index.md`) are automatically excluded
- Files are sorted alphabetically for consistent output
- The script handles subdirectories only (ignores files in the root `docs/` folder)
