"""The HTTP surface.

M0: health + the 30-axis registry. M1 adds rating: `POST /api/rate` (a segment → a
validated `Rating`, persisted) and read-back of stored segments/ratings.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from lsap import storage
from lsap.coordinates import projection
from lsap.coordinates.projection import ProjectionModel
from lsap.engine import runtime as engine_runtime
from lsap.engine.compiler import Dials
from lsap.engine.presets import load_presets
from lsap.engine.runtime import EngineError, GenerationRun
from lsap.instrument import rater
from lsap.instrument.rater import RaterError
from lsap.instrument.schema import AxisDef, Rating, load_axes, load_axes_version

app = FastAPI(title="LSAP-1 API", version="0.1.0")

# Local-first dev: the Vite dev server (localhost:5173) calls this on :8000.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_AXES: list[AxisDef] = load_axes()


def _hash_id(text: str) -> str:
    return "seg-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


class RateRequest(BaseModel):
    """A request to rate pasted prose.

    Attributes:
        text: The prose to rate.
        title: A title, slugged into the segment id when no id is given.
        segment_id: The id to store it under; derived from the title or text when omitted.
        rater: The model rater, an alias or a full model id.
    """
    text: str
    title: str | None = None
    segment_id: str | None = None
    rater: str = "claude-opus-4-8"


class RateResponse(BaseModel):
    """A stored rating, with the segment it belongs to.

    Attributes:
        rating: The rating.
        segment_id: The segment's id.
        word_count: The segment's length in words.
    """
    rating: Rating
    segment_id: str
    word_count: int


@app.get("/health")
def health() -> dict[str, Any]:
    """Report that the service is up, and how many axes it loaded.

    \f
    Returns:
        The status, the service's name and the axis count.
    """  # noqa: D301
    return {"status": "ok", "service": "lsap-1", "axes_loaded": len(_AXES)}


@app.get("/api/axes")
def axes() -> list[AxisDef]:
    """The 30 observable-feature axes (blueprint §6).

    \f
    Returns:
        The axis registry, in field order.
    """  # noqa: D301
    return _AXES


@app.post("/api/rate")
def rate_segment(req: RateRequest) -> RateResponse:
    """Rate a pasted segment with a model rater, and store the segment and its rating.

    The segment id is the one given, else a slug of the title, else a hash of the text.

    \f
    Args:
        req: The text, an optional title or segment id, and the rater.

    Returns:
        The rating, the segment's id and its word count.

    Raises:
        HTTPException: 400 when the text is empty or the rater fails; 409 when the id
            already stores different text.
    """  # noqa: D301
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text is required")

    if req.segment_id:
        seg_id = req.segment_id
    elif req.title:
        seg_id = storage.slugify(req.title, fallback=_hash_id(text))
    else:
        seg_id = _hash_id(text)

    # Guard the id ↔ text link: a rating must correspond to the exact text it scored.
    # `save_segment` is write-once, so reusing an id for *different* text (a slug
    # collision, or an edit-then-re-rate) would orphan the new rating from its prose.
    # Reject before paying for a rating that would be mis-attributed.
    existing = storage.load_segment(seg_id)
    if existing is not None and str(existing.get("text", "")).strip() != text:
        raise HTTPException(
            status_code=409,
            detail=(
                f"segment id '{seg_id}' already stores different text — use a distinct "
                "title or segment_id (a revised text is a new segment)."
            ),
        )

    created_at = datetime.now(UTC).isoformat()
    try:
        rating = rater.rate(
            segment_id=seg_id,
            segment_text=text,
            rater=req.rater,
            axes=_AXES,
            created_at=created_at,
        )
    except RaterError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    storage.save_segment(seg_id, text, source=req.title or "pasted", created_at=created_at)
    storage.save_rating(rating)
    return RateResponse(rating=rating, segment_id=seg_id, word_count=storage.word_count(text))


class ManualScore(BaseModel):
    """One axis's score in a human rating.

    Attributes:
        axis_id: The axis.
        value: The score: 1 to 7, or the 1-based choice for a forced-choice axis.
        confidence: The rater's confidence, 1 to 5.
    """
    axis_id: str
    value: int
    confidence: int


class ManualRateRequest(BaseModel):
    """A human rating of an existing corpus segment.

    Attributes:
        segment_id: The segment.
        rater_name: The person's handle; "sh" is stored as rater "human:sh".
        scores: A score for every axis.
    """
    segment_id: str
    rater_name: str  # a person's handle, e.g. "sh" -> rater_id "human:sh"
    scores: list[ManualScore]


@app.post("/api/rate/manual")
def rate_manual(req: ManualRateRequest) -> RateResponse:
    """Persist a HUMAN rating of an existing corpus segment (M7).

    No model call — the scores come from a person applying the manual. Stored as
    `rater_id: "human:<name>"` so the reliability report can compare human↔model
    (Charter P2: where they diverge is data, not error).

    \f
    Args:
        req: The segment, the rater's handle and their scores.

    Returns:
        The rating, the segment's id and its word count.

    Raises:
        HTTPException: 404 when the segment isn't in the corpus; 400 when the handle is
            empty or the scores are incomplete.
    """  # noqa: D301
    seg = storage.load_segment(req.segment_id)
    if seg is None:
        raise HTTPException(
            status_code=404,
            detail="segment not found — manual scoring applies to existing corpus segments",
        )
    name = req.rater_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="rater_name is required")
    rater_id = name if name.startswith("human:") else f"human:{name}"

    created_at = datetime.now(UTC).isoformat()
    try:
        rating = rater.build_rating(
            {s.axis_id: (s.value, s.confidence) for s in req.scores},
            axes=_AXES,
            segment_id=req.segment_id,
            rater_id=rater_id,
            created_at=created_at,
            axes_version=load_axes_version(),
        )
    except RaterError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    storage.save_rating(rating)
    wc = seg.get("word_count") or storage.word_count(str(seg.get("text", "")))
    return RateResponse(rating=rating, segment_id=req.segment_id, word_count=wc)


@app.get("/api/segments")
def get_segments() -> list[dict[str, Any]]:
    """List the corpus segments with their word counts, sources and raters.

    \f
    Returns:
        One summary per segment, in id order.
    """  # noqa: D301
    return storage.list_segments()


@app.get("/api/segments/{segment_id}")
def get_segment(segment_id: str) -> dict[str, Any]:
    """Return one segment's text and frontmatter, with every rating stored for it.

    \f
    Args:
        segment_id: The segment.

    Returns:
        The segment, with its ratings under `ratings`.

    Raises:
        HTTPException: 404 when the segment isn't in the corpus.
    """  # noqa: D301
    seg = storage.load_segment(segment_id)
    if seg is None:
        raise HTTPException(status_code=404, detail="segment not found")
    seg["ratings"] = [r.model_dump() for r in storage.load_ratings(segment_id)]
    return seg


# --- M3: the coordinate system -------------------------------------------------------


def _projection() -> ProjectionModel:
    model = ProjectionModel.load()
    if model is None:
        raise HTTPException(
            status_code=409,
            detail="no fitted projection — run `scripts/fit_projection.py` first",
        )
    return model


@app.get("/api/cspace")
def cspace() -> dict[str, Any]:
    """The fitted C-space map: factors (derived label + variance) and the corpus points.

    Answers 409 when no projection has been fitted yet.

    \f
    Returns:
        The factors, the residual, the segment count, and each fitted segment's
        coordinates, profile and pair.
    """  # noqa: D301
    m = _projection()
    return {
        "factors": m.factors,
        "residual": m.residual,
        "n_segments": m.d["n_segments"],
        "points": [
            {
                "segment_id": p["segment_id"],
                "profile": p.get("profile"),
                "pair": p.get("pair"),
                "coords": p["coords"],
            }
            for p in m.points
        ],
    }


@app.get("/api/segments/{segment_id}/projection")
def segment_projection(segment_id: str, k: int = 5) -> dict[str, Any]:
    """Project a rated segment into C-space and return its nearest corpus neighbours.

    \f
    Args:
        segment_id: The segment.
        k: How many neighbours to return.

    Returns:
        The segment's id, its C-space vector and its nearest neighbours.

    Raises:
        HTTPException: 404 when the segment has no ratings to project; 409 when no
            projection has been fitted.
    """  # noqa: D301
    m = _projection()
    # Consensus from the cohort and rater panel the frame was fitted on (older models
    # carry neither and fall back to the segment's newest ratings from every rater) —
    # never pooled across anchor revisions, never shifted by a partial-coverage rater.
    values = projection.consensus_for_segment(
        segment_id,
        m.axis_ids,
        axes_version=m.d.get("axes_version"),
        raters=m.d.get("raters"),
    )
    if values is None:
        raise HTTPException(status_code=404, detail="segment has no ratings to project")
    nearest = m.neighbors(m.raw_scores(values), k=k, exclude=segment_id)
    return {
        "segment_id": segment_id,
        "vector": m.project(values).model_dump(),
        "neighbors": [n.model_dump() for n in nearest],
    }


# --- M4: the generative engine -------------------------------------------------------
# The API is the ONLY place the two halves meet, and even here they never call each
# other: the engine generates from operators + rules; re-rating its output is a separate,
# one-way trip back through /api/rate (Charter P4).


class GenerateRequest(BaseModel):
    """A request to the generative engine.

    Attributes:
        dials: The five operator dials and the optional style seed.
        situation: What the prose is about.
        paragraphs: How many paragraphs to render, 1 to 8.
    """
    dials: Dials
    situation: str
    paragraphs: int = 5


@app.get("/api/presets")
def presets() -> list[dict[str, Any]]:
    """List the engine's dial presets.

    \f
    Returns:
        Each preset's id, name, description and dials.
    """  # noqa: D301
    return [p.model_dump() for p in load_presets()]


@app.post("/api/generate")
def generate(req: GenerateRequest) -> GenerationRun:
    """Generate prose from the dials: compile them, seed a world, render each paragraph.

    \f
    Args:
        req: The dials, the situation and the paragraph count (1 to 8).

    Returns:
        The run: the dials, the compiled rules, the world and every paragraph.

    Raises:
        HTTPException: 400 when the paragraph count is out of range or the engine fails.
    """  # noqa: D301
    if not 1 <= req.paragraphs <= 8:
        raise HTTPException(status_code=400, detail="paragraphs must be between 1 and 8")
    try:
        return engine_runtime.generate(
            dials=req.dials, situation=req.situation, paragraphs=req.paragraphs
        )
    except EngineError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
