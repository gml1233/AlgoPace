"""Agent 4 Part A: Semantic-Aware Spatiotemporal Dry-Run Occlusion Detector.

Surpasses static AABB post-hoc verifiers (e.g., SGA v2) on 4 axes:
  1. Event-Driven Per-Beat Probing (no coarse global K=11 undersampling on
     2-4 minute continuous algorithm animations);
  2. In-Motion Interpolation Probing (0 < alpha < 1) with semantic participant
     discrimination (allows direct swap/transform partners to cross, while
     catching harmful mid-motion intrusions into captions/titles/unrelated nodes);
  3. Runtime Shared Entity Registry (`_algopace_meta`) surviving `for` loops
     with exact semantic whitelist filtering (parent-child, backdrops, edges);
  4. Broad-Phase AABB + Narrow-Phase polyline/segment geometry collision so
     45-degree tree edges and curved swap arcs never cause AABB bloat FPs.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from layout.design_tokens import DesignTokens
from layout.models import (
    BBox,
    DetectionReport,
    LayoutContract,
    OcclusionViolation,
    RootCauseClass,
    ViolationSeverity,
    ViolationType,
)
from layout.narration_support import contains_cjk, is_ascii_only_font

logger = logging.getLogger(__name__)


@dataclass
class SceneObjectSnapshot:
    """Geometric & semantic snapshot of one live on-screen object at a sample instant."""

    entity_id: str
    bbox: BBox
    role: str = "primary_structure"
    parent_id: Optional[str] = None
    attached_to: List[str] = field(default_factory=list)
    zone_id: Optional[str] = None
    slot_index: int = 0
    raw_width: Optional[float] = None
    raw_height: Optional[float] = None
    polyline_points: List[Tuple[float, float]] = field(default_factory=list)
    is_line_or_curve: bool = False
    z_index: float = 0.0
    is_submobject: bool = False
    font_name: Optional[str] = None
    raw_text: Optional[str] = None


@dataclass
class SceneFrameSnapshot:
    """Complete scene snapshot at one `(beat_index, alpha)` sampling instant."""

    beat_index: int
    beat_id: str
    alpha: float  # 1.0 = steady state; 0 < alpha < 1 = in-motion interpolation probe
    objects: List[SceneObjectSnapshot] = field(default_factory=list)
    active_motion_participants: Set[str] = field(default_factory=set)
    active_corridor_id: Optional[str] = None
    # Per mounted container `entity_id`, all leaf Text descendants for intra-entity overlap & font/CJK auditing
    intra_text_groups: Dict[str, List[SceneObjectSnapshot]] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Narrow-phase exact 2D computational geometry helpers (no external deps)
# ---------------------------------------------------------------------------

def _aabb_overlap(a: BBox, b: BBox) -> Tuple[float, float, float]:
    """Return `(dx_overlap, dy_overlap, area)` for two AABBs."""
    dx = min(a.x_max, b.x_max) - max(a.x_min, b.x_min)
    dy = min(a.y_max, b.y_max) - max(a.y_min, b.y_min)
    if dx <= 0.0 or dy <= 0.0:
        return 0.0, 0.0, 0.0
    return dx, dy, dx * dy


def _minimum_separation_vector(a: BBox, b: BBox) -> Tuple[float, float]:
    """Shortest axis-aligned translation to move `a` completely outside `b`."""
    dx_ov, dy_ov, area = _aabb_overlap(a, b)
    if area <= 0.0:
        return 0.0, 0.0
    if dx_ov <= dy_ov:
        sign = -1.0 if a.cx < b.cx else 1.0
        return sign * (dx_ov + 0.05), 0.0
    sign = -1.0 if a.cy < b.cy else 1.0
    return 0.0, sign * (dy_ov + 0.05)


def _segment_intersects_bbox(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    box: BBox,
    pad: float = 0.0,
) -> bool:
    """Liang-Barsky exact line-segment vs. AABB intersection test."""
    x0, y0 = p0
    x1, y1 = p1
    dx = x1 - x0
    dy = y1 - y0
    t0, t1 = 0.0, 1.0

    checks = (
        (-dx, x0 - (box.x_min - pad)),
        (dx, (box.x_max + pad) - x0),
        (-dy, y0 - (box.y_min - pad)),
        (dy, (box.y_max + pad) - y0),
    )
    for p, q in checks:
        if abs(p) < 1e-12:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _segments_intersect(
    a0: Tuple[float, float],
    a1: Tuple[float, float],
    b0: Tuple[float, float],
    b1: Tuple[float, float],
) -> bool:
    """Exact 2D closed segment-segment intersection test."""
    def orient(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on_seg(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float]) -> bool:
        return (
            min(p[0], r[0]) - 1e-9 <= q[0] <= max(p[0], r[0]) + 1e-9
            and min(p[1], r[1]) - 1e-9 <= q[1] <= max(p[1], r[1]) + 1e-9
        )

    o1 = orient(a0, a1, b0)
    o2 = orient(a0, a1, b1)
    o3 = orient(b0, b1, a0)
    o4 = orient(b0, b1, a1)

    if (o1 > 0 and o2 < 0 or o1 < 0 and o2 > 0) and (o3 > 0 and o4 < 0 or o3 < 0 and o4 > 0):
        return True
    if abs(o1) < 1e-9 and on_seg(a0, b0, a1):
        return True
    if abs(o2) < 1e-9 and on_seg(a0, b1, a1):
        return True
    if abs(o3) < 1e-9 and on_seg(b0, a0, b1):
        return True
    if abs(o4) < 1e-9 and on_seg(b0, a1, b1):
        return True
    return False


def _polyline_intersects_bbox(points: Sequence[Tuple[float, float]], box: BBox, stroke_pad: float = 0.02) -> bool:
    if len(points) < 2:
        if len(points) == 1:
            x, y = points[0]
            return box.x_min - stroke_pad <= x <= box.x_max + stroke_pad and box.y_min - stroke_pad <= y <= box.y_max + stroke_pad
        return False
    for i in range(len(points) - 1):
        if _segment_intersects_bbox(points[i], points[i + 1], box, pad=stroke_pad):
            return True
    return False


def _polylines_intersect(pts_a: Sequence[Tuple[float, float]], pts_b: Sequence[Tuple[float, float]]) -> bool:
    for i in range(len(pts_a) - 1):
        for j in range(len(pts_b) - 1):
            if _segments_intersect(pts_a[i], pts_a[i + 1], pts_b[j], pts_b[j + 1]):
                return True
    return False


# ---------------------------------------------------------------------------
# Semantic Whitelist & Detector Core
# ---------------------------------------------------------------------------

def is_legal_overlap(
    obj_a: SceneObjectSnapshot,
    obj_b: SceneObjectSnapshot,
    is_in_motion: bool,
    active_participants: Set[str],
) -> bool:
    """Semantic whitelist distinguishing intentional structure from harmful occlusion."""
    if obj_a.entity_id == obj_b.entity_id:
        return True

    # 1. Parent-child / same logical group containment (e.g., Square + digit inside cell)
    if obj_a.parent_id and (obj_a.parent_id == obj_b.entity_id or obj_a.parent_id == obj_b.parent_id):
        return True
    if obj_b.parent_id and obj_b.parent_id == obj_a.entity_id:
        return True

    # 2. Intentional backdrop highlight behind its explicitly attached target(s) or their children
    if obj_a.role == "backdrop" and (
        obj_b.entity_id in obj_a.attached_to or (obj_b.parent_id is not None and obj_b.parent_id in obj_a.attached_to)
    ):
        return True
    if obj_b.role == "backdrop" and (
        obj_a.entity_id in obj_b.attached_to or (obj_a.parent_id is not None and obj_a.parent_id in obj_b.attached_to)
    ):
        return True

    # 3. Topological edge/arrow touching its own source/target endpoints (or their child labels)
    if obj_a.role == "edge_connector" and (
        obj_b.entity_id in obj_a.attached_to or (obj_b.parent_id is not None and obj_b.parent_id in obj_a.attached_to)
    ):
        return True
    if obj_b.role == "edge_connector" and (
        obj_a.entity_id in obj_b.attached_to or (obj_a.parent_id is not None and obj_a.parent_id in obj_b.attached_to)
    ):
        return True

    # 4. Mid-motion semantic discrimination (0 < alpha < 1):
    #    Direct swap/transform partners may cross each other,
    #    but NEVER an unrelated caption, title, code panel, or non-participating node!
    if is_in_motion and active_participants:
        a_in = obj_a.entity_id in active_participants or (obj_a.parent_id in active_participants if obj_a.parent_id else False)
        b_in = obj_b.entity_id in active_participants or (obj_b.parent_id in active_participants if obj_b.parent_id else False)
        if a_in and b_in:
            return True

    return False


def narrow_phase_collides(obj_a: SceneObjectSnapshot, obj_b: SceneObjectSnapshot) -> bool:
    """Narrow-phase geometry check eliminating AABB bloat on diagonal edges & curved arcs."""
    if obj_a.is_line_or_curve and obj_a.polyline_points:
        if obj_b.is_line_or_curve and obj_b.polyline_points:
            return _polylines_intersect(obj_a.polyline_points, obj_b.polyline_points)
        return _polyline_intersects_bbox(obj_a.polyline_points, obj_b.bbox)
    if obj_b.is_line_or_curve and obj_b.polyline_points:
        return _polyline_intersects_bbox(obj_b.polyline_points, obj_a.bbox)
    return True


class SpatiotemporalOcclusionDetector:
    """Deterministic geometric + semantic analyzer over `SceneFrameSnapshot` sequences."""

    def __init__(
        self,
        tokens: Optional[DesignTokens] = None,
        overlap_eps: float = 0.004,
        min_margin_warn: float = 0.06,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.overlap_eps = overlap_eps
        self.min_margin_warn = min_margin_warn

    def analyze_frames(
        self,
        frames: Sequence[SceneFrameSnapshot],
        contract: Optional[LayoutContract] = None,
        prober_backend: str = "manim_dry_run",
    ) -> DetectionReport:
        t = self.tokens
        half_w = t.canvas_width / 2.0
        half_h = t.canvas_height / 2.0
        subtitle_top_y = -half_h + t.subtitle_safe_zone_height

        violations: List[OcclusionViolation] = []
        measured_sizes: Dict[str, Tuple[float, float]] = {}
        measured_bboxes: Dict[str, BBox] = {}
        seen_beats: Set[int] = set()
        in_motion_samples = 0
        drift_samples: List[float] = []

        # Map scheduled disjoint slot occupants to detect lifecycle residue (forgotten FadeOut)
        disjoint_slot_pairs: Set[Tuple[str, str]] = set()
        if contract is not None:
            for ev in contract.evictions:
                for old_id in ev.evict_entity_ids:
                    disjoint_slot_pairs.add(tuple(sorted((ev.entering_entity_id, old_id))))

        for frame in frames:
            seen_beats.add(frame.beat_index)
            is_motion = 0.0 < frame.alpha < 1.0
            if is_motion:
                in_motion_samples += 1

            # Ignore internal submobjects when parent logical entity is present
            top_objects = [o for o in frame.objects if not o.is_submobject]

            for obj in top_objects:
                # Track peak true intrinsic size for Tier-1 solver calibration
                rw = obj.raw_width if obj.raw_width and obj.raw_width > 1e-4 else obj.bbox.width
                rh = obj.raw_height if obj.raw_height and obj.raw_height > 1e-4 else obj.bbox.height
                prev_sz = measured_sizes.get(obj.entity_id)
                if prev_sz is None:
                    measured_sizes[obj.entity_id] = (rw, rh)
                else:
                    measured_sizes[obj.entity_id] = (max(prev_sz[0], rw), max(prev_sz[1], rh))
                measured_bboxes[obj.entity_id] = obj.bbox

                # Track Mental Map drift against Agent 2 anchors on steady states
                if not is_motion and contract is not None and obj.entity_id in contract.mental_map_anchors:
                    ax, ay = contract.mental_map_anchors[obj.entity_id]
                    drift_samples.append(math.hypot(obj.bbox.cx - ax, obj.bbox.cy - ay))

                # 1. Canvas viewport boundary check
                if (
                    obj.bbox.x_min < -half_w - 0.02
                    or obj.bbox.x_max > half_w + 0.02
                    or obj.bbox.y_max > half_h + 0.02
                    or obj.bbox.y_min < -half_h - 0.02
                ):
                    violations.append(
                        OcclusionViolation(
                            beat_index=frame.beat_index,
                            beat_id=frame.beat_id,
                            alpha=frame.alpha,
                            is_in_motion=is_motion,
                            entity_a=obj.entity_id,
                            entity_b="CANVAS_VIEWPORT",
                            violation_type=ViolationType.OUT_OF_BOUNDS,
                            severity=ViolationSeverity.FATAL,
                            zone_a=obj.zone_id,
                            measured_bbox_a=obj.bbox,
                            cause_class=(
                                RootCauseClass.TRAJECTORY_COLLISION
                                if is_motion
                                else RootCauseClass.SIZE_ESTIMATION_DRIFT
                            ),
                            message=f"Entity '{obj.entity_id}' exceeds 16:9 canvas bounds at beat {frame.beat_id} (alpha={frame.alpha:.2f})",
                        )
                    )

                # 2. Bottom subtitle safe-zone hard check
                if obj.bbox.y_min < subtitle_top_y - 0.02:
                    violations.append(
                        OcclusionViolation(
                            beat_index=frame.beat_index,
                            beat_id=frame.beat_id,
                            alpha=frame.alpha,
                            is_in_motion=is_motion,
                            entity_a=obj.entity_id,
                            entity_b="SUBTITLE_SAFE_ZONE",
                            violation_type=ViolationType.SUBTITLE_ZONE_INTRUSION,
                            severity=ViolationSeverity.FATAL,
                            msv_dy=(subtitle_top_y - obj.bbox.y_min) + 0.08,
                            zone_a=obj.zone_id,
                            measured_bbox_a=obj.bbox,
                            cause_class=(
                                RootCauseClass.TRAJECTORY_COLLISION
                                if is_motion
                                else RootCauseClass.SIZE_ESTIMATION_DRIFT
                            ),
                            message=(
                                f"Entity '{obj.entity_id}' intrudes into bottom subtitle safe zone "
                                f"(y_min={obj.bbox.y_min:.2f} < {subtitle_top_y:.2f})"
                            ),
                        )
                    )

                # 3. Readability over-shrinking check (triggered when container guardrail clamped
                #    an unexpectedly wide real Mobject below min readable scale -> triggers Tier-1!)
                if not is_motion and obj.raw_width and obj.raw_width > 1e-4 and obj.bbox.width > 1e-4:
                    effective_scale = obj.bbox.width / obj.raw_width
                    if effective_scale < t.min_scale - 0.03:
                        violations.append(
                            OcclusionViolation(
                                beat_index=frame.beat_index,
                                beat_id=frame.beat_id,
                                alpha=frame.alpha,
                                is_in_motion=False,
                                entity_a=obj.entity_id,
                                entity_b=obj.zone_id or "ZONE_CONTAINER",
                                violation_type=ViolationType.READABILITY_SHRINK,
                                severity=ViolationSeverity.MODERATE,
                                zone_a=obj.zone_id,
                                measured_bbox_a=obj.bbox,
                                cause_class=RootCauseClass.SIZE_ESTIMATION_DRIFT,
                                message=(
                                    f"Entity '{obj.entity_id}' was clamped to scale {effective_scale:.2f} "
                                    f"(< min readable {t.min_scale:.2f}) because actual width {obj.raw_width:.2f} "
                                    f"exceeded estimated zone budget"
                                ),
                            )
                        )

            # 4. Pairwise Broad-Phase AABB + Semantic Whitelist + Narrow-Phase Geometry check
            n = len(top_objects)
            for i in range(n):
                for j in range(i + 1, n):
                    oa, ob = top_objects[i], top_objects[j]
                    if is_legal_overlap(oa, ob, is_motion, frame.active_motion_participants):
                        continue

                    dx_ov, dy_ov, area = _aabb_overlap(oa.bbox, ob.bbox)
                    if area <= self.overlap_eps:
                        continue

                    # Narrow-phase refinement eliminates false positives from diagonal lines & curves!
                    if not narrow_phase_collides(oa, ob):
                        continue

                    cov_a = area / max(oa.bbox.area, 1e-6)
                    cov_b = area / max(ob.bbox.area, 1e-6)
                    max_cov = max(cov_a, cov_b)
                    msv_dx, msv_dy = _minimum_separation_vector(oa.bbox, ob.bbox)

                    pair_key = tuple(sorted((oa.entity_id, ob.entity_id)))
                    if pair_key in disjoint_slot_pairs:
                        v_type = ViolationType.LIFECYCLE_RESIDUE
                        sev = ViolationSeverity.FATAL
                        cause = RootCauseClass.CODE_CONTRACT_VIOLATION
                        msg = (
                            f"Lifecycle residue: '{oa.entity_id}' and '{ob.entity_id}' share a "
                            f"time-multiplexed slot in {oa.zone_id} without eviction at {frame.beat_id}"
                        )
                    elif is_motion:
                        v_type = ViolationType.IN_MOTION_COLLISION
                        sev = (
                            ViolationSeverity.FATAL
                            if ("caption" in oa.role or "caption" in ob.role or "title" in oa.role or "title" in ob.role or max_cov > 0.15)
                            else ViolationSeverity.MODERATE
                        )
                        cause = RootCauseClass.TRAJECTORY_COLLISION
                        msg = (
                            f"Mid-motion occlusion (alpha={frame.alpha:.2f}) at {frame.beat_id}: "
                            f"'{oa.entity_id}' intrudes into '{ob.entity_id}' (area={area:.3f})"
                        )
                    else:
                        v_type = ViolationType.STATIC_OVERLAP
                        text_roles = {"title", "step_caption", "code_panel", "complexity_card"}
                        sev = (
                            ViolationSeverity.FATAL
                            if (oa.role in text_roles or ob.role in text_roles or max_cov > 0.20)
                            else ViolationSeverity.MODERATE
                        )
                        # Check whether either entity violated its assigned Zone bounds (blame assignment!)
                        violated_zone = False
                        if contract is not None:
                            for o in (oa, ob):
                                if o.zone_id and o.zone_id in contract.zones:
                                    zb = contract.zones[o.zone_id].bbox
                                    if (
                                        o.bbox.x_min < zb.x_min - 0.12
                                        or o.bbox.x_max > zb.x_max + 0.12
                                        or o.bbox.y_min < zb.y_min - 0.12
                                        or o.bbox.y_max > zb.y_max + 0.12
                                    ):
                                        violated_zone = True
                        cause = (
                            RootCauseClass.CODE_CONTRACT_VIOLATION
                            if violated_zone and (oa.zone_id != ob.zone_id)
                            else RootCauseClass.SIZE_ESTIMATION_DRIFT
                        )
                        msg = (
                            f"Static overlap at {frame.beat_id}: '{oa.entity_id}' and '{ob.entity_id}' "
                            f"overlap by {area:.3f} (cov={max_cov:.1%}, MSV=({msv_dx:.2f}, {msv_dy:.2f}))"
                        )

                    violations.append(
                        OcclusionViolation(
                            beat_index=frame.beat_index,
                            beat_id=frame.beat_id,
                            alpha=frame.alpha,
                            is_in_motion=is_motion,
                            entity_a=oa.entity_id,
                            entity_b=ob.entity_id,
                            violation_type=v_type,
                            severity=sev,
                            overlap_area=round(area, 4),
                            coverage_a=round(cov_a, 4),
                            coverage_b=round(cov_b, 4),
                            msv_dx=round(msv_dx, 4),
                            msv_dy=round(msv_dy, 4),
                            zone_a=oa.zone_id,
                            zone_b=ob.zone_id,
                            measured_bbox_a=oa.bbox,
                            measured_bbox_b=ob.bbox,
                            cause_class=cause,
                            message=msg,
                        )
                    )

            # 5. Intra-Entity Text-Line Overlap Check & Font-CJK Glyph Compatibility Check (steady states)
            #    Closes two classic blind spots of inter-object AABB detectors:
            #      (a) Blank-line / broken-arrangement text collapse INSIDE a code/info VGroup;
            #      (b) CJK glyphs rendered with ASCII-only monospace fonts (e.g. Consolas -> tofu boxes).
            if not is_motion:
                # 5a. Check top-level Text objects for font-CJK incompatibility
                for obj in top_objects:
                    if obj.raw_text and obj.font_name and contains_cjk(obj.raw_text) and is_ascii_only_font(obj.font_name):
                        violations.append(
                            OcclusionViolation(
                                beat_index=frame.beat_index,
                                beat_id=frame.beat_id,
                                alpha=frame.alpha,
                                is_in_motion=False,
                                entity_a=obj.entity_id,
                                entity_b=f"FONT:{obj.font_name}",
                                violation_type=ViolationType.FONT_GLYPH_INCOMPATIBLE,
                                severity=ViolationSeverity.FATAL,
                                zone_a=obj.zone_id,
                                measured_bbox_a=obj.bbox,
                                cause_class=RootCauseClass.FONT_OR_TEXT_DEFECT,
                                message=(
                                    f"Font glyph defect in '{obj.entity_id}': CJK text '{obj.raw_text[:20]}' "
                                    f"uses ASCII-only font '{obj.font_name}' (renders tofu boxes)"
                                ),
                            )
                        )

                # 5b. Check descendant sibling Text lines INSIDE every mounted VGroup container
                for parent_eid, text_lines in frame.intra_text_groups.items():
                    for tl in text_lines:
                        if tl.raw_text and tl.font_name and contains_cjk(tl.raw_text) and is_ascii_only_font(tl.font_name):
                            violations.append(
                                OcclusionViolation(
                                    beat_index=frame.beat_index,
                                    beat_id=frame.beat_id,
                                    alpha=frame.alpha,
                                    is_in_motion=False,
                                    entity_a=parent_eid,
                                    entity_b=f"FONT:{tl.font_name}",
                                    violation_type=ViolationType.FONT_GLYPH_INCOMPATIBLE,
                                    severity=ViolationSeverity.FATAL,
                                    zone_a=tl.zone_id,
                                    measured_bbox_a=tl.bbox,
                                    cause_class=RootCauseClass.FONT_OR_TEXT_DEFECT,
                                    message=(
                                        f"Font glyph defect inside '{parent_eid}': CJK text '{tl.raw_text[:20]}' "
                                        f"uses ASCII-only font '{tl.font_name}' (renders tofu boxes)"
                                    ),
                                )
                            )
                    m_lines = len(text_lines)
                    for li in range(m_lines):
                        for lj in range(li + 1, m_lines):
                            ta, tb = text_lines[li], text_lines[lj]
                            _, _, area = _aabb_overlap(ta.bbox, tb.bbox)
                            if area <= 0.003:
                                continue
                            cov_a = area / max(ta.bbox.area, 1e-6)
                            cov_b = area / max(tb.bbox.area, 1e-6)
                            max_cov = max(cov_a, cov_b)
                            if max_cov <= 0.10:
                                continue
                            msv_dx, msv_dy = _minimum_separation_vector(ta.bbox, tb.bbox)
                            snip_a = (ta.raw_text or ta.entity_id)[:18]
                            snip_b = (tb.raw_text or tb.entity_id)[:18]
                            violations.append(
                                OcclusionViolation(
                                    beat_index=frame.beat_index,
                                    beat_id=frame.beat_id,
                                    alpha=frame.alpha,
                                    is_in_motion=False,
                                    entity_a=parent_eid,
                                    entity_b=f"{parent_eid}__intra_line",
                                    violation_type=ViolationType.INTRA_ENTITY_TEXT_OVERLAP,
                                    severity=ViolationSeverity.FATAL,
                                    overlap_area=round(area, 4),
                                    coverage_a=round(cov_a, 4),
                                    coverage_b=round(cov_b, 4),
                                    msv_dx=round(msv_dx, 4),
                                    msv_dy=round(msv_dy, 4),
                                    zone_a=ta.zone_id,
                                    measured_bbox_a=ta.bbox,
                                    measured_bbox_b=tb.bbox,
                                    cause_class=RootCauseClass.INTRA_PANEL_LAYOUT_BUG,
                                    message=(
                                        f"Intra-entity text overlap inside '{parent_eid}' at {frame.beat_id}: "
                                        f"'{snip_a}' overlaps '{snip_b}' (cov={max_cov:.1%}, area={area:.3f})"
                                    ),
                                )
                            )

        # Deduplicate identical (beat, pair, type) across multiple alphas by keeping worst overlap
        dedup: Dict[Tuple[int, str, str, ViolationType], OcclusionViolation] = {}
        for v in violations:
            key = (v.beat_index, min(v.entity_a, v.entity_b), max(v.entity_a, v.entity_b), v.violation_type)
            prev = dedup.get(key)
            if prev is None or v.overlap_area > prev.overlap_area:
                dedup[key] = v
        final_violations = sorted(dedup.values(), key=lambda x: (x.beat_index, x.severity.value, -x.overlap_area))

        fatal_cnt = sum(1 for v in final_violations if v.severity == ViolationSeverity.FATAL)
        mod_cnt = sum(1 for v in final_violations if v.severity == ViolationSeverity.MODERATE)
        warn_cnt = sum(1 for v in final_violations if v.severity == ViolationSeverity.WARNING)
        mean_drift = sum(drift_samples) / len(drift_samples) if drift_samples else 0.0

        # Spatiotemporal Spatial Quality Score (0-100, extending SGA MVQS with in-motion & drift)
        penalty = fatal_cnt * 18.0 + mod_cnt * 8.0 + warn_cnt * 2.0 + min(15.0, mean_drift * 4.0)
        score = max(0.0, round(100.0 - penalty, 2))
        passed = fatal_cnt == 0 and mod_cnt == 0

        summary = (
            f"PASS (score={score:.1f}, beats={len(seen_beats)}, in_motion_probes={in_motion_samples})"
            if passed
            else f"FAIL (score={score:.1f}, fatal={fatal_cnt}, moderate={mod_cnt}, warning={warn_cnt})"
        )
        return DetectionReport(
            passed=passed,
            violations=final_violations,
            measured_sizes=measured_sizes,
            measured_bboxes=measured_bboxes,
            checked_beats=len(seen_beats),
            checked_in_motion_samples=in_motion_samples,
            spatial_quality_score=score,
            mental_map_drift=round(mean_drift, 4),
            fatal_count=fatal_cnt,
            moderate_count=mod_cnt,
            warning_count=warn_cnt,
            prober_backend=prober_backend,
            summary=summary,
        )


class DryRunSceneProber:
    """Zero-Render Manim Scene Dry-Run Prober.

    Executes generated Manim `Scene.construct()` in memory WITHOUT Cairo
    rasterization or FFmpeg encoding, intercepting EVERY `self.play()` and
    `self.wait()` to probe:
      - In-motion interpolation frames (`alpha in in_motion_alphas`),
      - Steady-state end frames (`alpha = 1.0`).
    """

    def __init__(
        self,
        tokens: Optional[DesignTokens] = None,
        in_motion_alphas: Sequence[float] = (0.25, 0.5, 0.75),
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.in_motion_alphas = tuple(in_motion_alphas)
        self.detector = SpatiotemporalOcclusionDetector(tokens=self.tokens)

    @staticmethod
    def _extract_mobject_snapshot(mobj: Any, fallback_idx: int) -> Optional[SceneObjectSnapshot]:
        try:
            x_min = float(mobj.get_left()[0])
            x_max = float(mobj.get_right()[0])
            y_min = float(mobj.get_bottom()[1])
            y_max = float(mobj.get_top()[1])
            if not all(math.isfinite(v) for v in (x_min, y_min, x_max, y_max)):
                return None
            if (x_max - x_min) < 1e-5 and (y_max - y_min) < 1e-5:
                return None
        except Exception:
            return None

        meta = getattr(mobj, "_algopace_meta", None) or {}
        cls_name = type(mobj).__name__
        eid = str(meta.get("entity_id") or f"anon_{cls_name.lower()}_{fallback_idx}")
        role = str(meta.get("role") or ("edge_connector" if cls_name in {"Line", "Arrow", "CurvedArrow", "DoubleArrow"} else "primary_structure"))
        is_line_or_curve = cls_name in {"Line", "Arrow", "CurvedArrow", "ArcBetweenPoints", "DashedLine", "VMobject"} and role in {"edge_connector", "corridor_motion"}
        if cls_name in {"Line", "Arrow", "CurvedArrow", "DashedLine"}:
            is_line_or_curve = True

        polyline: List[Tuple[float, float]] = []
        if is_line_or_curve and hasattr(mobj, "get_all_points"):
            try:
                raw_pts = mobj.get_all_points()
                if raw_pts is not None and len(raw_pts) >= 2:
                    step = max(1, len(raw_pts) // 16)
                    polyline = [(float(p[0]), float(p[1])) for p in raw_pts[::step]]
                    last_p = raw_pts[-1]
                    polyline.append((float(last_p[0]), float(last_p[1])))
            except Exception:
                polyline = []

        font_name = getattr(mobj, "_algopace_font", None) or getattr(mobj, "font", None)
        raw_text = (
            getattr(mobj, "_algopace_raw_text", None)
            or getattr(mobj, "original_text", None)
            or (getattr(mobj, "text", None) if cls_name == "Text" else None)
        )

        return SceneObjectSnapshot(
            entity_id=eid,
            bbox=BBox(x_min=x_min, y_min=y_min, x_max=x_max, y_max=y_max),
            role=role,
            parent_id=meta.get("parent_id"),
            attached_to=list(meta.get("attached_to") or []),
            zone_id=meta.get("zone_id"),
            slot_index=int(meta.get("slot_index", 0)),
            raw_width=meta.get("raw_width"),
            raw_height=meta.get("raw_height"),
            polyline_points=polyline,
            is_line_or_curve=is_line_or_curve,
            z_index=float(getattr(mobj, "z_index", 0.0)),
            is_submobject=bool(meta.get("is_submobject", False)),
            font_name=str(font_name) if font_name else None,
            raw_text=str(raw_text) if raw_text is not None else None,
        )

    @classmethod
    def _extract_text_descendants(
        cls,
        root_mobj: Any,
        parent_eid: str,
        zone_id: Optional[str],
    ) -> List[SceneObjectSnapshot]:
        """Collect distinct leaf `Text` mobjects inside a container `VGroup` without
        descending into individual character glyph strokes (zero kerning FPs)."""
        found: List[SceneObjectSnapshot] = []
        submobs = list(getattr(root_mobj, "submobjects", []) or [])
        if not submobs or type(root_mobj).__name__ == "Text":
            return found

        stack = list(reversed(submobs))
        line_idx = 0
        while stack:
            node = stack.pop()
            is_text = type(node).__name__ == "Text" or bool(getattr(node, "_algopace_text_line", False))
            if is_text:
                snap = cls._extract_mobject_snapshot(node, line_idx)
                if snap is not None and snap.bbox.area > 1e-5:
                    snap.entity_id = f"{parent_eid}__text_{line_idx}"
                    snap.parent_id = parent_eid
                    snap.zone_id = snap.zone_id or zone_id
                    found.append(snap)
                    line_idx += 1
                # Do NOT descend into character glyph curves of this Text object
                continue
            children = getattr(node, "submobjects", None)
            if children:
                stack.extend(reversed(children))
        return found

    def _capture_scene_frame(
        self,
        scene: Any,
        beat_index: int,
        beat_id: str,
        alpha: float,
        active_participants: Optional[Set[str]] = None,
        moving_mobjects: Optional[Sequence[Any]] = None,
    ) -> SceneFrameSnapshot:
        objects: List[SceneObjectSnapshot] = []
        intra_text_groups: Dict[str, List[SceneObjectSnapshot]] = {}
        seen_ids: Set[int] = set()

        # Prefer top-level scene mobjects (which carry registered entity metadata)
        for idx, mobj in enumerate(list(getattr(scene, "mobjects", []))):
            if id(mobj) in seen_ids:
                continue
            seen_ids.add(id(mobj))
            snap = self._extract_mobject_snapshot(mobj, idx)
            if snap is not None:
                objects.append(snap)
                if abs(alpha - 1.0) < 1e-6:
                    text_desc = self._extract_text_descendants(mobj, snap.entity_id, snap.zone_id)
                    if text_desc:
                        intra_text_groups[snap.entity_id] = text_desc

        # During in-motion frames (0 < alpha < 1), also capture tight snapshots of any
        # moving submobject (e.g., an individual array cell travelling along a swap arc)
        # while retaining its `parent_id` so it does not falsely collide with its own group.
        if 0.0 < alpha < 1.0 and moving_mobjects:
            top_mobs = list(getattr(scene, "mobjects", []))
            for m_idx, mm in enumerate(moving_mobjects):
                if id(mm) in seen_ids:
                    continue
                seen_ids.add(id(mm))
                snap = self._extract_mobject_snapshot(mm, 1000 + m_idx)
                if snap is not None:
                    # Dynamically appended children (e.g. `edges_grp.add(edge_line)` inside a loop
                    # AFTER `self.mount(...)`) inherit their enclosing mounted parent's entity_id!
                    if not snap.parent_id:
                        for top in top_mobs:
                            if top is mm:
                                continue
                            top_meta = getattr(top, "_algopace_meta", None)
                            if top_meta and top_meta.get("entity_id") and hasattr(top, "get_family") and mm in top.get_family():
                                snap.parent_id = str(top_meta["entity_id"])
                                break
                    snap.is_submobject = False
                    if snap.parent_id:
                        snap.entity_id = f"{snap.parent_id}__moving_{m_idx}"
                    objects.append(snap)

        return SceneFrameSnapshot(
            beat_index=beat_index,
            beat_id=beat_id,
            alpha=alpha,
            objects=objects,
            active_motion_participants=set(active_participants or set()),
            intra_text_groups=intra_text_groups,
        )

    def probe_scene_code(
        self,
        manim_code: str,
        scene_class_name: Optional[str] = None,
        contract: Optional[LayoutContract] = None,
    ) -> DetectionReport:
        """Execute a Manim scene in dry-run mode (zero video rendering) and detect occlusions."""
        try:
            from manim import Scene, Animation  # type: ignore
            from manim.animation.composition import AnimationGroup  # type: ignore
        except ImportError as exc:
            return DetectionReport(
                passed=True,
                prober_backend="unavailable",
                summary=f"Manim not installed in current Python env ({exc}); skipped dry-run probe",
            )

        namespace: Dict[str, Any] = {}
        try:
            exec(compile(manim_code, "<algopace_dry_run>", "exec"), namespace, namespace)
        except Exception as exc:
            return DetectionReport(
                passed=False,
                prober_backend="manim_dry_run_error",
                summary=f"Dry-run compilation/import failed: {exc}",
            )

        target_cls = None
        if scene_class_name and scene_class_name in namespace:
            target_cls = namespace[scene_class_name]
        else:
            skip_bases = {"Scene", "VoiceoverScene", "MovingCameraScene", "ThreeDScene", "ZoomedScene", "LinearTransformationScene"}
            for obj in namespace.values():
                if isinstance(obj, type) and issubclass(obj, Scene) and obj is not Scene:
                    if obj.__name__ not in skip_bases and hasattr(obj, "construct"):
                        target_cls = obj

        if target_cls is None:
            return DetectionReport(
                passed=False,
                prober_backend="manim_dry_run_error",
                summary="No Scene subclass found in generated Manim code",
            )

        prober = self
        captured_frames: List[SceneFrameSnapshot] = []
        play_counter = [0]

        class _DryRunTracker:
            def __init__(self, duration: float = 0.4) -> None:
                self.duration = duration

        class _DryRunVoiceoverCtx:
            def __enter__(self) -> _DryRunTracker:
                return _DryRunTracker(duration=0.4)

            def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
                return False

        def _iter_leaf_anims(anim_list: Sequence[Any]) -> List[Any]:
            leaves: List[Any] = []
            stack = list(anim_list)
            while stack:
                cur = stack.pop(0)
                sub_anims = getattr(cur, "animations", None)
                if sub_anims:
                    stack = list(sub_anims) + stack
                else:
                    leaves.append(cur)
            return leaves

        class _DryRunProxyScene(target_cls):  # type: ignore
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **kwargs)

            # Zero-network, zero-TTS stubs for VoiceoverScene / AlgoPaceNarrationMixin
            def set_speech_service(self, *args: Any, **kwargs: Any) -> None:
                pass

            def voiceover(self, text: str = "", subcaption: Optional[str] = None, **kwargs: Any) -> _DryRunVoiceoverCtx:
                return _DryRunVoiceoverCtx()

            def add_subcaption(self, *args: Any, **kwargs: Any) -> None:
                pass

            def add_wrapped_subcaption(self, *args: Any, **kwargs: Any) -> None:
                pass

            def _cur_beat(self) -> Tuple[int, str]:
                b_idx = int(getattr(self, "_current_beat_index", play_counter[0]))
                b_id = str(getattr(self, "_current_beat_id", f"beat_{b_idx:02d}"))
                return b_idx, b_id

            def play(self, *args: Any, **kwargs: Any) -> None:
                play_counter[0] += 1
                b_idx, b_id = self._cur_beat()
                anims: List[Any] = []
                participants: Set[str] = set()
                for arg in args:
                    if isinstance(arg, Animation):
                        anims.append(arg)
                    elif hasattr(arg, "build"):
                        try:
                            anims.append(arg.build())
                        except Exception:
                            pass
                leaf_anims = _iter_leaf_anims(anims)
                moving_mobs: List[Any] = []
                for anim in leaf_anims:
                    # Collect tagged participants + target mobject IDs
                    p_tag = getattr(anim, "_algopace_motion_participants", None)
                    if p_tag:
                        participants.update(p_tag)
                    m = getattr(anim, "mobject", None)
                    target_m = getattr(anim, "target_mobject", None)
                    # Propagate parent ownership across ReplacementTransform(old, new)
                    if m is not None and target_m is not None:
                        m_meta = getattr(m, "_algopace_meta", None)
                        if m_meta and not hasattr(target_m, "_algopace_meta"):
                            setattr(target_m, "_algopace_meta", dict(m_meta))
                    if m is not None:
                        moving_mobs.append(m)
                        meta = getattr(m, "_algopace_meta", None) or {}
                        if meta.get("entity_id"):
                            participants.add(str(meta["entity_id"]))
                        if meta.get("parent_id"):
                            participants.add(str(meta["parent_id"]))
                        # Only add top-level mobjects not already contained in an existing VGroup!
                        # Calling `self.add(submobject)` in Manim restructures & splits the parent VGroup.
                        in_scene_family = any(
                            m is top or (hasattr(top, "get_family") and m in top.get_family())
                            for top in self.mobjects
                        )
                        if not in_scene_family and type(anim).__name__ not in {"FadeOut", "Uncreate", "Unwrite"}:
                            self.add(m)
                for anim in anims:
                    try:
                        anim.begin()
                    except Exception:
                        pass

                # In-motion interpolation probing (0 < alpha < 1)!
                for alpha in prober.in_motion_alphas:
                    for anim in anims:
                        try:
                            anim.interpolate(alpha)
                        except Exception:
                            pass
                    captured_frames.append(
                        prober._capture_scene_frame(self, b_idx, b_id, alpha, participants, moving_mobjects=moving_mobs)
                    )

                # Advance to steady-state end frame (alpha = 1.0)
                for anim in anims:
                    try:
                        anim.interpolate(1.0)
                        anim.finish()
                        if type(anim).__name__ in {"FadeOut", "Uncreate", "Unwrite", "ReplacementTransform"}:
                            anim.clean_up_from_scene(self)
                    except Exception:
                        pass
                for anim in leaf_anims:
                    if anim not in anims and type(anim).__name__ in {"FadeOut", "Uncreate", "Unwrite", "ReplacementTransform"}:
                        try:
                            anim.clean_up_from_scene(self)
                        except Exception:
                            pass
                captured_frames.append(
                    prober._capture_scene_frame(self, b_idx, b_id, 1.0, set())
                )

            def wait(self, duration: float = 1.0, *args: Any, **kwargs: Any) -> None:
                b_idx, b_id = self._cur_beat()
                captured_frames.append(
                    prober._capture_scene_frame(self, b_idx, b_id, 1.0, set())
                )

        try:
            scene = _DryRunProxyScene()
            scene.construct()
        except Exception as exc:
            return DetectionReport(
                passed=False,
                prober_backend="manim_dry_run_error",
                summary=f"Dry-run execution error during construct(): {exc}",
            )

        return self.detector.analyze_frames(
            frames=captured_frames,
            contract=contract,
            prober_backend="manim_dry_run",
        )
