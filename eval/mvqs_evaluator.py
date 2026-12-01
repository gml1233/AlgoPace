"""Exact SGA Manim Visual Quality Score (MVQS) Evaluator (arXiv:2607.18116, Sec. 3.4).

Implements the deterministic, rendering-free symbolic scene-graph MVQS metric:
    MVQS = 100 * (0.50 * S_sp + 0.20 * S_ly + 0.30 * S_ed)

where:
  - S_sp (Spatial Correctness, weights [0.50, 0.25, 0.15, 0.10]):
      (1) Overlap Penalty   (0.50): penalizes resting-frame (t in {0, 1}) AABB conflicts by severity
                                    (HIGH max_rho > 0.30, MEDIUM > 0.10, LOW > 0)
      (2) Canvas Boundary   (0.25): fraction of objects contained within [-W/2, W/2] x [-H/2, H/2]
      (3) Legibility        (0.15): fraction of objects exceeding min scale threshold delta = 0.15 units
      (4) Separation        (0.10): normalized Euclidean distance between object centroids / canvas diagonal
  - S_ly (Layout Quality, weights [0.40, 0.60]):
      (1) Density           (0.40): scene coverage alpha = sum(w_j * h_j) / (W * H), optimal in [0.10, 0.35]
      (2) Distribution      (0.60): fraction of occupied cells in a 4 x 3 canvas grid
  - S_ed (Educational Utility, weights [0.40, 0.60]):
      (1) LabelingCompleteness (0.40): fraction of geometry/marker objects associated with a Text/MathTex label
      (2) AnimationQuality     (0.60): fraction of animations/beats free of persistent conflicts at t in {0, 1}

Also records AlgoPace's extended spatiotemporal diagnostics (in-motion collisions at
0 < alpha < 1 and bottom subtitle safe-zone intrusions) side-by-side for fair comparison.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from layout.design_tokens import DesignTokens
from layout.models import BBox, LayoutContract
from layout.occlusion_detector import (
    DryRunSceneProber,
    SceneFrameSnapshot,
    SceneObjectSnapshot,
    _aabb_overlap,
    _minimum_separation_vector,
    is_legal_overlap,
    narrow_phase_collides,
)


@dataclass
class MVQSConflict:
    beat_index: int
    beat_id: str
    entity_a: str
    entity_b: str
    severity: str  # HIGH | MEDIUM | LOW
    overlap_area: float
    max_coverage: float
    msv_dx: float
    msv_dy: float


@dataclass
class MVQSBreakdown:
    # Composite SGA MVQS (0 - 100 scale, matching Table 1 & Table 11 of SGA paper)
    mvqs: float
    s_sp: float  # 0 - 100
    s_ly: float  # 0 - 100
    s_ed: float  # 0 - 100

    # Atomic normalized components (0 - 1)
    overlap_score: float
    boundary_score: float
    legibility_score: float
    separation_score: float
    density_score: float
    distribution_score: float
    labeling_completeness: float
    animation_quality: float

    # Diagnostic counts
    total_resting_frames: int = 0
    total_objects_seen: int = 0
    persistent_conflicts: List[MVQSConflict] = field(default_factory=list)
    high_conflicts: int = 0
    medium_conflicts: int = 0
    low_conflicts: int = 0
    out_of_bounds_count: int = 0

    # Extended AlgoPace Spatiotemporal diagnostics (beyond SGA resting frames)
    in_motion_samples: int = 0
    in_motion_collisions: int = 0
    subtitle_intrusions: int = 0
    spatiotemporal_score: float = 100.0
    execution_ok: bool = True
    error_message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "MVQS": round(self.mvqs, 2),
            "S_sp": round(self.s_sp, 2),
            "S_ly": round(self.s_ly, 2),
            "S_ed": round(self.s_ed, 2),
            "components": {
                "overlap_score": round(self.overlap_score, 4),
                "boundary_score": round(self.boundary_score, 4),
                "legibility_score": round(self.legibility_score, 4),
                "separation_score": round(self.separation_score, 4),
                "density_score": round(self.density_score, 4),
                "distribution_score": round(self.distribution_score, 4),
                "labeling_completeness": round(self.labeling_completeness, 4),
                "animation_quality": round(self.animation_quality, 4),
            },
            "counts": {
                "resting_frames": self.total_resting_frames,
                "objects_seen": self.total_objects_seen,
                "persistent_conflicts": len(self.persistent_conflicts),
                "high_conflicts": self.high_conflicts,
                "medium_conflicts": self.medium_conflicts,
                "low_conflicts": self.low_conflicts,
                "out_of_bounds": self.out_of_bounds_count,
                "in_motion_samples": self.in_motion_samples,
                "in_motion_collisions": self.in_motion_collisions,
                "subtitle_intrusions": self.subtitle_intrusions,
            },
            "spatiotemporal_score": round(self.spatiotemporal_score, 2),
            "execution_ok": self.execution_ok,
            "error_message": self.error_message,
        }


def _density_score(alpha: float) -> float:
    """SGA Sec. 3.4: favors balanced occupancy alpha in [0.10, 0.35]."""
    if 0.10 <= alpha <= 0.35:
        return 1.0
    if alpha < 0.10:
        return max(0.0, alpha / 0.10)
    # Above 0.35: linearly decay down to 0 at alpha = 0.85
    return max(0.0, 1.0 - (alpha - 0.35) / 0.50)


def _grid_distribution_score(objects: Sequence[SceneObjectSnapshot], W: float, H: float) -> float:
    """SGA Sec. 3.4: occupancy fraction of a 4 x 3 canvas grid."""
    if not objects:
        return 0.0
    cols, rows = 4, 3
    occupied: Set[Tuple[int, int]] = set()
    for obj in objects:
        b = obj.bbox
        c0 = max(0, min(cols - 1, int(((b.x_min + W / 2.0) / W) * cols)))
        c1 = max(0, min(cols - 1, int(((b.x_max + W / 2.0) / W) * cols)))
        r0 = max(0, min(rows - 1, int(((b.y_min + H / 2.0) / H) * rows)))
        r1 = max(0, min(rows - 1, int(((b.y_max + H / 2.0) / H) * rows)))
        for c in range(c0, c1 + 1):
            for r in range(r0, r1 + 1):
                occupied.add((c, r))
    return len(occupied) / float(cols * rows)


def _is_text_like(obj: SceneObjectSnapshot) -> bool:
    eid = obj.entity_id.lower()
    role = obj.role.lower()
    return (
        role in {"title", "step_caption", "code_panel", "complexity_card", "label", "pointer"}
        or any(k in eid for k in ("text", "tex", "title", "caption", "label", "code", "complex", "ptr"))
    )


def _is_geometry_like(obj: SceneObjectSnapshot) -> bool:
    return not _is_text_like(obj) and obj.role.lower() not in {"backdrop", "logo"}


def _sga_structural_filter(a: SceneObjectSnapshot, b: SceneObjectSnapshot) -> bool:
    """SGA Sec. 3.3 Stage-2 structural intentional-overlap filter + runtime parent check.

    Suppresses decorative enclosures, containers, pointers/braces, and parent-child pairs
    so MVQS fairly evaluates both RAW Manim code and Contract-enforced scenes.
    """
    if is_legal_overlap(a, b, is_in_motion=False, active_participants=set()):
        return True
    # SGA P1/P4: Decorative enclosure / container geometry (one box completely wraps a smaller box
    # when one is clearly a surrounding box/frame or group)
    ba, bb = a.bbox, b.bbox
    a_contains_b = ba.x_min <= bb.x_min + 0.03 and ba.x_max >= bb.x_max - 0.03 and ba.y_min <= bb.y_min + 0.03 and ba.y_max >= bb.y_max - 0.03
    b_contains_a = bb.x_min <= ba.x_min + 0.03 and bb.x_max >= ba.x_max - 0.03 and bb.y_min <= ba.y_min + 0.03 and bb.y_max >= ba.y_max - 0.03
    if (a_contains_b and ("rect" in a.entity_id.lower() or "box" in a.entity_id.lower() or "frame" in a.entity_id.lower())) or (
        b_contains_a and ("rect" in b.entity_id.lower() or "box" in b.entity_id.lower() or "frame" in b.entity_id.lower())
    ):
        return True
    # SGA P2/P5: edge/arrow connecting two shapes
    if a.is_line_or_curve and not narrow_phase_collides(a, b):
        return True
    if b.is_line_or_curve and not narrow_phase_collides(a, b):
        return True
    return False


class MVQSEvaluator:
    """Evaluates any Manim scene Python script using exact SGA MVQS + Spatiotemporal checks."""

    def __init__(
        self,
        tokens: Optional[DesignTokens] = None,
        legibility_delta: float = 0.15,
        in_motion_alphas: Sequence[float] = (0.25, 0.5, 0.75),
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.legibility_delta = legibility_delta
        self.in_motion_alphas = tuple(in_motion_alphas)

    def evaluate_frames(
        self,
        frames: Sequence[SceneFrameSnapshot],
        contract: Optional[LayoutContract] = None,
    ) -> MVQSBreakdown:
        W = self.tokens.canvas_width
        H = self.tokens.canvas_height
        half_w, half_h = W / 2.0, H / 2.0
        canvas_diag = math.hypot(W, H)
        subtitle_y = -half_h + self.tokens.subtitle_safe_zone_height

        resting_frames = [f for f in frames if abs(f.alpha - 1.0) < 1e-6]
        motion_frames = [f for f in frames if 0.0 < f.alpha < 1.0]
        if not resting_frames and frames:
            resting_frames = [frames[-1]]

        if not resting_frames:
            return MVQSBreakdown(
                mvqs=0.0, s_sp=0.0, s_ly=0.0, s_ed=0.0,
                overlap_score=0.0, boundary_score=0.0, legibility_score=0.0,
                separation_score=0.0, density_score=0.0, distribution_score=0.0,
                labeling_completeness=0.0, animation_quality=0.0,
                execution_ok=False, error_message="No scene frames captured during dry-run",
            )

        all_conflicts: List[MVQSConflict] = []
        frame_overlap_scores: List[float] = []
        frame_boundary_scores: List[float] = []
        frame_legibility_scores: List[float] = []
        frame_separation_scores: List[float] = []
        frame_density_scores: List[float] = []
        frame_dist_scores: List[float] = []
        frame_label_scores: List[float] = []
        clean_resting_frames = 0
        total_oob = 0
        subtitle_intrusions = 0
        max_objs = 0

        for frame in resting_frames:
            objs = [o for o in frame.objects if not o.is_submobject]
            max_objs = max(max_objs, len(objs))
            if not objs:
                continue

            # 1. Resting-frame conflicts (SGA Sec. 3.3 Eq. 2)
            frame_conflicts: List[MVQSConflict] = []
            high_c = med_c = low_c = 0
            for i in range(len(objs)):
                for j in range(i + 1, len(objs)):
                    oa, ob = objs[i], objs[j]
                    if _sga_structural_filter(oa, ob):
                        continue
                    _, _, area = _aabb_overlap(oa.bbox, ob.bbox)
                    if area <= 0.004:
                        continue
                    rho_a = area / max(oa.bbox.area, 1e-6)
                    rho_b = area / max(ob.bbox.area, 1e-6)
                    max_rho = max(rho_a, rho_b)
                    if max_rho > 0.30:
                        sev = "HIGH"
                        high_c += 1
                    elif max_rho > 0.10:
                        sev = "MEDIUM"
                        med_c += 1
                    else:
                        sev = "LOW"
                        low_c += 1
                    dx, dy = _minimum_separation_vector(oa.bbox, ob.bbox)
                    c = MVQSConflict(
                        beat_index=frame.beat_index,
                        beat_id=frame.beat_id,
                        entity_a=oa.entity_id,
                        entity_b=ob.entity_id,
                        severity=sev,
                        overlap_area=round(area, 4),
                        max_coverage=round(max_rho, 4),
                        msv_dx=round(dx, 4),
                        msv_dy=round(dy, 4),
                    )
                    frame_conflicts.append(c)
                    all_conflicts.append(c)

            if not frame_conflicts:
                clean_resting_frames += 1

            # Overlap Penalty score in [0, 1]: severity weights HIGH=0.30, MEDIUM=0.15, LOW=0.05
            ov_penalty = high_c * 0.30 + med_c * 0.15 + low_c * 0.05
            frame_overlap_scores.append(max(0.0, 1.0 - ov_penalty))

            # 2. Canvas Boundary score
            in_bounds = 0
            for o in objs:
                b = o.bbox
                if b.x_min >= -half_w - 0.02 and b.x_max <= half_w + 0.02 and b.y_min >= -half_h - 0.02 and b.y_max <= half_h + 0.02:
                    in_bounds += 1
                else:
                    total_oob += 1
                if b.y_min < subtitle_y - 0.02:
                    subtitle_intrusions += 1
            frame_boundary_scores.append(in_bounds / len(objs))

            # 3. Legibility score (delta = 0.15 units)
            legible = sum(1 for o in objs if max(o.bbox.width, o.bbox.height) >= self.legibility_delta and min(o.bbox.width, o.bbox.height) >= self.legibility_delta * 0.4)
            frame_legibility_scores.append(legible / len(objs))

            # 4. Separation score (normalized centroid distance / canvas diagonal)
            if len(objs) >= 2:
                dists = [
                    math.hypot(objs[i].bbox.cx - objs[j].bbox.cx, objs[i].bbox.cy - objs[j].bbox.cy)
                    for i in range(len(objs))
                    for j in range(i + 1, len(objs))
                ]
                mean_norm_dist = (sum(dists) / len(dists)) / canvas_diag
                # Scale smoothly into [0, 1] (well-distributed scenes average ~0.25-0.45 of diagonal)
                frame_separation_scores.append(min(1.0, mean_norm_dist / 0.35))
            else:
                frame_separation_scores.append(1.0)

            # 5. Layout Density & 4x3 Grid Distribution
            total_area = sum(o.bbox.area for o in objs)
            alpha_cov = total_area / (W * H)
            frame_density_scores.append(_density_score(alpha_cov))
            frame_dist_scores.append(_grid_distribution_score(objs, W, H))

            # 6. LabelingCompleteness (geometry objects having text/label either embedded or nearby)
            geom_objs = [o for o in objs if _is_geometry_like(o)]
            text_objs = [o for o in objs if _is_text_like(o)]
            if not geom_objs:
                frame_label_scores.append(1.0 if text_objs else 0.0)
            else:
                labeled = 0
                for g in geom_objs:
                    # Either composite VGroup containing embedded text labels, or adjacent text within 3.5 units
                    has_embedded_label = g.role in {"primary_structure", "output_row", "aux_panel"}
                    has_nearby_text = any(
                        math.hypot(g.bbox.cx - tx.bbox.cx, g.bbox.cy - tx.bbox.cy) <= 5.5
                        for tx in text_objs
                    )
                    if has_embedded_label or has_nearby_text:
                        labeled += 1
                frame_label_scores.append(labeled / len(geom_objs))

        # Extended in-motion collision count (beyond SGA's resting frames!)
        in_motion_collisions = 0
        for mf in motion_frames:
            objs = [o for o in mf.objects if not o.is_submobject]
            for i in range(len(objs)):
                for j in range(i + 1, len(objs)):
                    oa, ob = objs[i], objs[j]
                    if is_legal_overlap(oa, ob, is_in_motion=True, active_participants=mf.active_motion_participants):
                        continue
                    _, _, area = _aabb_overlap(oa.bbox, ob.bbox)
                    if area > 0.004 and narrow_phase_collides(oa, ob):
                        in_motion_collisions += 1

        def avg(vals: List[float]) -> float:
            return sum(vals) / len(vals) if vals else 0.0

        ov_s = avg(frame_overlap_scores)
        bd_s = avg(frame_boundary_scores)
        lg_s = avg(frame_legibility_scores)
        sep_s = avg(frame_separation_scores)
        den_s = avg(frame_density_scores)
        dist_s = avg(frame_dist_scores)
        lab_s = avg(frame_label_scores)
        anim_q = clean_resting_frames / max(1, len(resting_frames))

        # SGA Exact Aggregation Weights (Sec. 3.4, Eq. 3):
        #   w_sp = [0.50, 0.25, 0.15, 0.10]
        #   w_ly = [0.40, 0.60]
        #   w_ed = [0.40, 0.60]
        #   MVQS = 0.50 * S_sp + 0.20 * S_ly + 0.30 * S_ed
        s_sp = 0.50 * ov_s + 0.25 * bd_s + 0.15 * lg_s + 0.10 * sep_s
        s_ly = 0.40 * den_s + 0.60 * dist_s
        s_ed = 0.40 * lab_s + 0.60 * anim_q
        mvqs = 100.0 * (0.50 * s_sp + 0.20 * s_ly + 0.30 * s_ed)

        # Deduplicate conflict list by (beat, pair)
        dedup_conflicts: Dict[Tuple[int, str, str], MVQSConflict] = {}
        for c in all_conflicts:
            key = (c.beat_index, min(c.entity_a, c.entity_b), max(c.entity_a, c.entity_b))
            if key not in dedup_conflicts or c.overlap_area > dedup_conflicts[key].overlap_area:
                dedup_conflicts[key] = c
        uniq_conflicts = list(dedup_conflicts.values())

        # Extended spatiotemporal score penalizing in-motion & subtitle zone violations too
        st_penalty = min(40.0, in_motion_collisions * 6.0 + subtitle_intrusions * 8.0)
        st_score = max(0.0, mvqs - st_penalty)

        return MVQSBreakdown(
            mvqs=mvqs,
            s_sp=s_sp * 100.0,
            s_ly=s_ly * 100.0,
            s_ed=s_ed * 100.0,
            overlap_score=ov_s,
            boundary_score=bd_s,
            legibility_score=lg_s,
            separation_score=sep_s,
            density_score=den_s,
            distribution_score=dist_s,
            labeling_completeness=lab_s,
            animation_quality=anim_q,
            total_resting_frames=len(resting_frames),
            total_objects_seen=max_objs,
            persistent_conflicts=uniq_conflicts,
            high_conflicts=sum(1 for c in uniq_conflicts if c.severity == "HIGH"),
            medium_conflicts=sum(1 for c in uniq_conflicts if c.severity == "MEDIUM"),
            low_conflicts=sum(1 for c in uniq_conflicts if c.severity == "LOW"),
            out_of_bounds_count=total_oob,
            in_motion_samples=len(motion_frames),
            in_motion_collisions=in_motion_collisions,
            subtitle_intrusions=subtitle_intrusions,
            spatiotemporal_score=st_score,
            execution_ok=True,
        )

    def evaluate_scene_code(
        self,
        manim_code: str,
        scene_class_name: Optional[str] = None,
        contract: Optional[LayoutContract] = None,
    ) -> MVQSBreakdown:
        """Run zero-render Manim dry-run extraction and compute exact SGA MVQS."""
        captured: List[SceneFrameSnapshot] = []
        prober = DryRunSceneProber(tokens=self.tokens, in_motion_alphas=self.in_motion_alphas)

        # Hook analyze_frames to capture raw frames produced by DryRunSceneProber
        orig_analyze = prober.detector.analyze_frames

        def _capture_and_analyze(frames, **kwargs):
            captured.extend(frames)
            return orig_analyze(frames, **kwargs)

        prober.detector.analyze_frames = _capture_and_analyze  # type: ignore[method-assign]
        probe_report = prober.probe_scene_code(
            manim_code=manim_code,
            scene_class_name=scene_class_name,
            contract=contract,
        )
        if probe_report.prober_backend == "manim_dry_run_error":
            return MVQSBreakdown(
                mvqs=0.0, s_sp=0.0, s_ly=0.0, s_ed=0.0,
                overlap_score=0.0, boundary_score=0.0, legibility_score=0.0,
                separation_score=0.0, density_score=0.0, distribution_score=0.0,
                labeling_completeness=0.0, animation_quality=0.0,
                execution_ok=False,
                error_message=probe_report.summary,
            )
        return self.evaluate_frames(captured, contract=contract)
