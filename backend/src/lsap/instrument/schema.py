"""The measurement contract (DESIGN.md §4.1).

A segment (~1,000–3,000 words) becomes 30 anchored scores with per-axis confidence.
Axes are DATA (`axes.yaml`), so tuning the instrument is a data change, not a rewrite.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, Field

FieldCode = Literal["L", "N", "C", "P", "A", "S"]
# Language / Narrative / Consciousness / Philosophy / Affective / Stylistic

AXES_PATH = Path(__file__).parent / "axes.yaml"

Score7 = Annotated[int, Field(ge=1, le=8)]  # 7-pt scalar, OR 1-based choice index (A3 has 8)
Confidence = Annotated[int, Field(ge=1, le=5)]  # 1 guessing .. 5 very high


class AxisDef(BaseModel):
    """One of the 30 axes, loaded from `axes.yaml`.

    Attributes:
        id: The axis's id ("L1", "N3", "A3", ...).
        field: The field it belongs to.
        name: Its name.
        kind: Scalar (1 to 7) or forced choice.
        definition: What is present in the text, never whether it is good.
        anchors: The scale's anchor texts by point, for a scalar axis.
        choices: The options, for a forced-choice axis.
        watch_for: Contamination warnings for the rater.
    """

    id: str  # "L1", "N3", "A3", ...
    field: FieldCode
    name: str
    kind: Literal["scalar", "forced_choice"]
    definition: str  # what is PRESENT, never whether it is good
    anchors: dict[int, str] | None = None  # {1: "...", 4: "...", 7: "..."} for scalar
    choices: list[str] | None = None  # options for forced-choice axes
    watch_for: list[str] = Field(default_factory=list)  # contamination warnings


class AxisScore(BaseModel):
    """One axis's score in a rating.

    Attributes:
        axis_id: The axis.
        value: The 1 to 7 score, or the 1-based choice (A3 has eight).
        confidence: The rater's confidence, from 1 (guessing) to 5 (very high).
    """
    axis_id: str
    value: Score7
    confidence: Confidence


class Rating(BaseModel):
    """A complete rating of one segment by one rater.

    Attributes:
        segment_id: The segment.
        rater_id: The rater: a model id, or "human:<handle>".
        axes_version: The anchor revision it was scored under.
        scores: One score per axis, in field order L, N, C, P, A, S.
        flagged: Whether it is flagged for review (confidence 2 or less on over 40% of axes).
        created_at: When it was made, as ISO 8601.
    """

    segment_id: str
    rater_id: str  # "claude-opus-4-8" | "claude-haiku-4-5" | "human:sh"
    axes_version: int = 1  # anchor revision this was scored under (default: the M1 anchors)
    scores: list[AxisScore]  # 30, in fixed field order L -> N -> C -> P -> A -> S
    flagged: bool = False  # True if confidence <= 2 on > 40% of axes
    created_at: str  # ISO 8601, injected by the caller (no wall-clock in pure code)


def load_axes(path: Path = AXES_PATH) -> list[AxisDef]:
    """Load the axis registry.

    Args:
        path: The registry file; defaults to the bundled `axes.yaml`.

    Returns:
        The axes, in file order.
    """
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [AxisDef(**a) for a in data["axes"]]


def load_axes_version(path: Path = AXES_PATH) -> int:
    """The registry's anchor revision.

    It is bumped whenever anchors are rewritten, so ratings scored under different anchors
    can never be silently pooled.

    Args:
        path: The registry file; defaults to the bundled `axes.yaml`.

    Returns:
        The version.
    """
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return int(data.get("version", 1))


def compute_flagged(scores: list[AxisScore]) -> bool:
    """A segment is flagged for review if confidence is <= 2 on more than 40% of axes.

    Args:
        scores: The rating's scores.

    Returns:
        Whether to flag it.
    """
    if not scores:
        return False
    low = sum(1 for s in scores if s.confidence <= 2)
    return low / len(scores) > 0.40
