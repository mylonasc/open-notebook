#!/usr/bin/env python3
"""Docs-to-podcast: turn local documents into a podcast episode via the API.

Point the repo at some documents plus a briefing instruction and get back a
podcast-style recording, with no browser involved:

    python scripts/podcast_from_docs.py paper.md notes.md \
        --briefing "Two hosts, keep it under 4 minutes, focus on limitations" \
        --out episode.mp3

What it does, all through the running Open Notebook API (default
http://localhost:5055):

1. Creates a notebook (or reuses --notebook-id) and adds each document as a
   source — .txt/.md and friends go in as text sources, everything else is
   uploaded as a file (PDFs, docx, …). Embeddings and transformations are
   skipped so the run stays fast and offline.
2. Submits a podcast job (POST /api/podcasts/generate) with the episode and
   speaker profiles, using the notebook as the content source.
3. Polls the job until it completes, then downloads the episode audio.

Profiles, models and credentials must already exist. With the fully-local
setup on this machine that means: a language model reachable from the API
container (Strata via scripts/strata_tcp_relay.py) and an OpenAI-compatible
TTS endpoint (scripts/../local-pocket-tts-oai, registered as an
openai_compatible text_to_speech model). --list-profiles shows what exists.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".csv", ".json"}
POLL_INTERVAL_S = 15


def api_request(
    base_url: str,
    path: str,
    payload: dict | None = None,
    method: str | None = None,
    timeout: int = 120,
) -> dict:
    """Call the Open Notebook API and return the parsed JSON response."""
    url = f"{base_url.rstrip('/')}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url,
        method=method or ("POST" if payload else "GET"),
        data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise SystemExit(f"API error {exc.code} on {method or 'GET'} {path}: {detail}")
    except urllib.error.URLError as exc:
        raise SystemExit(
            f"Cannot reach the Open Notebook API at {base_url} ({exc.reason}). "
            "Is the API running? (make api / docker compose up)"
        )
    return json.loads(body) if body else {}


def upload_multipart(
    base_url: str, path: str, fields: dict[str, str], file_field: str, file_path: Path
) -> dict:
    """POST multipart/form-data with one file part — stdlib only."""
    boundary = f"----podcast-{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    ctype = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="{file_field}"; filename="{file_path.name}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n".encode()
    )
    parts.append(file_path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        method="POST",
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise SystemExit(
            f"API error {exc.code} on POST {path}: {exc.read().decode(errors='replace')[:500]}"
        )


def list_profiles(base_url: str) -> None:
    for kind, path in (
        ("episode", "/api/episode-profiles"),
        ("speaker", "/api/speaker-profiles"),
    ):
        rows = api_request(base_url, path)
        print(f"{kind} profiles:")
        for row in rows:
            print(f"  - {row['name']}")


def slugify(name: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in name).strip("-").lower()


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("docs", nargs="*", type=Path, help="document files to podcast over")
    ap.add_argument("--api-url", default="http://localhost:5055")
    ap.add_argument(
        "--briefing",
        default=None,
        help="extra instructions appended to the profile briefing (briefing_suffix)",
    )
    ap.add_argument(
        "--episode-name", default=None, help="episode name (default: first file stem)"
    )
    ap.add_argument("--episode-profile", default="quick_take")
    ap.add_argument("--speaker-profile", default="local_duo")
    ap.add_argument(
        "--notebook-id",
        default=None,
        help="reuse an existing notebook instead of creating one",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="audio output path (default: <episode slug>.mp3)",
    )
    ap.add_argument(
        "--timeout", type=int, default=1800, help="max seconds to wait for the job"
    )
    ap.add_argument(
        "--list-profiles", action="store_true", help="show profiles and exit"
    )
    args = ap.parse_args()

    if args.list_profiles:
        list_profiles(args.api_url)
        return
    if not args.docs:
        ap.error("at least one document is required (or use --list-profiles)")
    missing = [str(p) for p in args.docs if not p.is_file()]
    if missing:
        raise SystemExit(f"document not found: {', '.join(missing)}")

    episode_name = args.episode_name or args.docs[0].stem

    # 1. Notebook + sources
    if args.notebook_id:
        notebook_id = args.notebook_id
    else:
        notebook = api_request(
            args.api_url,
            "/api/notebooks",
            {
                "name": f"Podcast: {episode_name}",
                "description": "Created by scripts/podcast_from_docs.py",
            },
        )
        notebook_id = str(notebook["id"])
    print(f"notebook: {notebook_id}", file=sys.stderr)

    for doc in args.docs:
        if doc.suffix.lower() in TEXT_SUFFIXES:
            src = api_request(
                args.api_url,
                "/api/sources/json",
                {
                    "type": "text",
                    "title": doc.name,
                    "content": doc.read_text(errors="replace"),
                    "notebooks": [notebook_id],
                    "transformations": [],
                    "embed": False,
                    "async_processing": False,
                },
            )
        else:
            src = upload_multipart(
                args.api_url,
                "/api/sources",
                {
                    "type": "upload",
                    "title": doc.name,
                    "notebooks": json.dumps([notebook_id]),
                    "transformations": "[]",
                    "embed": "false",
                    "async_processing": "false",
                },
                "file",
                doc,
            )
        print(f"source added: {doc.name} -> {src.get('id')}", file=sys.stderr)

    # 2. Generate
    job = api_request(
        args.api_url,
        "/api/podcasts/generate",
        {
            "episode_profile": args.episode_profile,
            "speaker_profile": args.speaker_profile,
            "episode_name": episode_name,
            "notebook_id": notebook_id,
            "briefing_suffix": args.briefing,
        },
    )
    job_id = job["job_id"]
    print(f"job submitted: {job_id}", file=sys.stderr)

    # 3. Poll
    deadline = time.monotonic() + args.timeout
    while True:
        status = api_request(args.api_url, f"/api/podcasts/jobs/{job_id}")
        state = status.get("status")
        if state in ("completed", "failed"):
            break
        if time.monotonic() > deadline:
            raise SystemExit(f"job {job_id} still {state} after {args.timeout}s")
        time.sleep(POLL_INTERVAL_S)

    if state == "failed":
        raise SystemExit(
            f"podcast generation failed: {status.get('error_message') or 'unknown error'}"
        )

    episode_id = str((status.get("result") or {}).get("episode_id") or "")
    if not episode_id:
        raise SystemExit(
            f"job completed but no episode id in result: {status.get('result')}"
        )

    # 4. Download audio
    out = args.out or Path(f"{slugify(episode_name)}.mp3")
    req = urllib.request.Request(
        f"{args.api_url.rstrip('/')}/api/podcasts/episodes/{episode_id}/audio"
    )
    with urllib.request.urlopen(req, timeout=300) as resp, out.open("wb") as fh:
        fh.write(resp.read())
    print(f"episode: {episode_id}", file=sys.stderr)
    print(out)


if __name__ == "__main__":
    main()
