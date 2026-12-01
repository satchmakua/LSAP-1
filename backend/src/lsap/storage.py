"""Local-first, git-diffable persistence (DESIGN.md §3).

Ratings are append-only JSONL (one `Rating` per line, so multiple raters/runs accrue in
`ratings/<segment_id>.jsonl`); segments are markdown with YAML frontmatter under
`corpus/<segment_id>.md`. Data lives at the repo root by default; override with the
`LSAP_DATA_DIR` env var (tests point it at a tmp dir).

This module is analysis-side infrastructure — `lsap.engine` must never import it.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

from lsap.instrument.schema import Rating

# backend/src/lsap/storage.py -> parents[3] == the repo root (…/LSAP-1)
_REPO_ROOT = Path(__file__).resolve().parents[3]

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def data_dir() -> Path:
    """Return the data root: `LSAP_DATA_DIR` if set, else the repository root.

    Returns:
        The directory.
    """
    return Path(os.environ.get("LSAP_DATA_DIR", str(_REPO_ROOT)))


def ratings_dir() -> Path:
    """Return the directory of rating files.

    Returns:
        `ratings/` under the data root.
    """
    return data_dir() / "ratings"


def corpus_dir() -> Path:
    """Return the directory of segment files.

    Returns:
        `corpus/` under the data root.
    """
    return data_dir() / "corpus"


def slugify(title: str, *, fallback: str) -> str:
    """Turn a title into a segment id: lowercased, each run of other characters a hyphen.

    Args:
        title: The title.
        fallback: The id to use when the title leaves nothing.

    Returns:
        The slug, or `fallback`.
    """
    slug = _SLUG_RE.sub("-", title.strip().lower()).strip("-")
    return slug or fallback


# ---- ratings (append-only JSONL) ----------------------------------------------------

def save_rating(rating: Rating) -> Path:
    """Append a rating to its segment's file.

    Args:
        rating: The rating.

    Returns:
        The file's path.
    """
    d = ratings_dir()
    d.mkdir(parents=True, exist_ok=True)
    fp = d / f"{rating.segment_id}.jsonl"
    with fp.open("a", encoding="utf-8") as f:
        f.write(rating.model_dump_json() + "\n")
    return fp


def load_ratings(segment_id: str) -> list[Rating]:
    """Load every rating stored for a segment, oldest first.

    Args:
        segment_id: The segment.

    Returns:
        The ratings; empty when there are none.
    """
    fp = ratings_dir() / f"{segment_id}.jsonl"
    if not fp.exists():
        return []
    out: list[Rating] = []
    for line in fp.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(Rating.model_validate_json(line))
    return out


def latest_ratings(segment_id: str, *, axes_version: int | None = None) -> dict[str, Rating]:
    """The effective rating per rater: newest-wins per (rater, axes_version).

    The file is append-only, so file order is chronological — the last rating a rater
    wrote supersedes its earlier ones. Ratings from different `axes_version` cohorts are
    never pooled (a re-anchored axis changes what a score means): pass `axes_version` to
    select a cohort, or None for the newest version present in this segment's file.

    Args:
        segment_id: The segment.
        axes_version: The cohort; None for the newest one in the file.

    Returns:
        Each rater's effective rating, by rater id; empty when the segment has none.
    """
    ratings = load_ratings(segment_id)
    if not ratings:
        return {}
    if axes_version is None:
        axes_version = max(r.axes_version for r in ratings)
    return {r.rater_id: r for r in ratings if r.axes_version == axes_version}


# ---- corpus (markdown + YAML frontmatter) -------------------------------------------

def save_segment(segment_id: str, text: str, *, source: str, created_at: str) -> Path:
    """Write the segment text once (first rating wins).

    Args:
        segment_id: The segment.
        text: Its text.
        source: Where it came from, for the frontmatter.
        created_at: When, as ISO 8601.

    Returns:
        The file's path, whether it was written now or already existed.
    """
    d = corpus_dir()
    d.mkdir(parents=True, exist_ok=True)
    fp = d / f"{segment_id}.md"
    if fp.exists():
        return fp
    front = {
        "id": segment_id,
        "word_count": word_count(text),
        "source": source,
        "created_at": created_at,
    }
    fm = yaml.safe_dump(front, sort_keys=False).strip()
    fp.write_text(f"---\n{fm}\n---\n\n{text.strip()}\n", encoding="utf-8")
    return fp


def load_segment(segment_id: str) -> dict[str, Any] | None:
    """Load a segment's frontmatter and text.

    Args:
        segment_id: The segment.

    Returns:
        The frontmatter with `id` and `text` added, or None if there is no such segment.
    """
    fp = corpus_dir() / f"{segment_id}.md"
    if not fp.exists():
        return None
    raw = fp.read_text(encoding="utf-8")
    front, body = _split_frontmatter(raw)
    return {**front, "id": segment_id, "text": body}


def list_segments() -> list[dict[str, Any]]:
    """Summarize every segment in the corpus.

    Returns:
        Per segment, in id order: its id, word count, source, rater ids and rating count.
    """
    d = corpus_dir()
    if not d.exists():
        return []
    out: list[dict[str, Any]] = []
    for fp in sorted(d.glob("*.md")):
        seg_id = fp.stem
        front, _ = _split_frontmatter(fp.read_text(encoding="utf-8"))
        ratings = load_ratings(seg_id)
        out.append(
            {
                "id": seg_id,
                "word_count": front.get("word_count"),
                "source": front.get("source"),
                "rater_ids": [r.rater_id for r in ratings],
                "rating_count": len(ratings),
            }
        )
    return out


def word_count(text: str) -> int:
    """Count a text's words, split on whitespace.

    Args:
        text: The text.

    Returns:
        The count.
    """
    return len(text.split())


def _split_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            front = yaml.safe_load(parts[1]) or {}
            return front, parts[2].lstrip("\n")
    return {}, raw
