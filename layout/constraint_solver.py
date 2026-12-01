"""Deterministic Spatiotemporal Constraint Solver (Penrose / LayoutVLM / Mental-Map style).

Solves jointly for:
  1. Elastic Zone container boundaries `(cx, cy, max_w, max_h)` strictly inside
     the usable canvas and strictly above the bottom subtitle safe zone;
  2. Multi-slot sub-allocations inside Zones that host concurrent entities;
  3. Per-entity readable scale factors `s_i` within `[s_min, s_max]`;
  4. Persistent and transient Spatiotemporal Motion Corridors (Swap Arc Lane,
     Pointer Track, Index Lane, Cross-Zone Flight Corridor);
  5. Mental-Map stability objective (`||p_i - p_i_prev||^2`) when recalibrating
     with measured sizes in Agent 4 Tier-1 Repair;
  6. Exact UNSAT feasibility diagnostics when hard readability + non-overlap
     constraints cannot be satisfied simultaneously.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import minimize

from layout.design_tokens import DesignTokens
from layout.interval_scheduler import ZoneScheduleResult
from layout.models import (
    BBox,
    CorridorSpec,
    EntityPlacement,
    EntitySpec,
    EvictionContract,
    LayoutContract,
    MotionActionSpec,
    RelationalConstraint,
    SemanticRole,
    StructureKind,
    TrackSpec,
    ZoneBox,
)
from layout.size_estimator import SizeEstimator


class SpatiotemporalConstraintSolver:
    """Zero-training continuous constraint optimizer for algorithm animation layouts."""

    def __init__(
        self,
        tokens: Optional[DesignTokens] = None,
        estimator: Optional[SizeEstimator] = None,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.estimator = estimator or SizeEstimator(tokens=self.tokens)

    def _effective_scale_bounds(self, entity: EntitySpec) -> Tuple[float, float]:
        t = self.tokens
        s_min = entity.scale_min if entity.scale_min is not None else t.min_scale
        s_max = entity.scale_max if entity.scale_max is not None else t.max_scale
        # Enforce typography readability lower bound
        if entity.structure.kind in {StructureKind.TEXT, StructureKind.CODE, StructureKind.MATH}:
            base_fs = float(
                entity.structure.font_size
                or (t.code_font_size if entity.structure.kind == StructureKind.CODE else t.body_font_size)
            )
            font_s_min = t.min_readable_font_size / max(base_fs, 1.0)
            s_min = max(s_min, min(1.0, font_s_min))
        return s_min, max(s_min, s_max)

    def _zone_required_extents(
        self,
        zone_id: str,
        entities: List[EntitySpec],
        schedule: ZoneScheduleResult,
        intrinsic_sizes: Dict[str, Tuple[float, float]],
    ) -> Tuple[float, float, float, float]:
        """Compute `(desired_w, desired_h, min_w, min_h)` for a zone taking
        interval-scheduled concurrent sub-slots into account.
        """
        if not entities:
            return 0.0, 0.0, 0.0, 0.0

        gap = self.tokens.element_gap
        slot_des_w: List[float] = []
        slot_des_h: List[float] = []
        slot_min_w: List[float] = []
        slot_min_h: List[float] = []

        entity_map = {e.entity_id: e for e in entities}
        for slot_idx in range(max(1, schedule.slot_count)):
            eids = schedule.slot_occupants.get(slot_idx, [])
            if not eids:
                continue
            des_w = max(intrinsic_sizes[eid][0] for eid in eids)
            des_h = max(intrinsic_sizes[eid][1] for eid in eids)
            min_w = max(
                intrinsic_sizes[eid][0] * self._effective_scale_bounds(entity_map[eid])[0]
                for eid in eids
            )
            min_h = max(
                intrinsic_sizes[eid][1] * self._effective_scale_bounds(entity_map[eid])[0]
                for eid in eids
            )
            slot_des_w.append(des_w)
            slot_des_h.append(des_h)
            slot_min_w.append(min_w)
            slot_min_h.append(min_h)

        if not slot_des_w:
            return 0.0, 0.0, 0.0, 0.0

        # Multiple concurrent slots within a zone stack vertically (clean for aux/header/caption)
        n_slots = len(slot_des_w)
        pad = 0.16
        desired_w = max(slot_des_w) + pad
        desired_h = sum(slot_des_h) + gap * max(0, n_slots - 1) + pad
        min_w = max(slot_min_w) + pad
        min_h = sum(slot_min_h) + gap * max(0, n_slots - 1) + pad
        return desired_w, desired_h, min_w, min_h

    def solve(
        self,
        topology: str,
        zone_assignments: Dict[str, List[EntitySpec]],
        schedules: Dict[str, ZoneScheduleResult],
        evictions: List[EvictionContract],
        motions: List[MotionActionSpec],
        constraints: Optional[List[RelationalConstraint]] = None,
        measured_sizes: Optional[Dict[str, Tuple[float, float]]] = None,
        previous_contract: Optional[LayoutContract] = None,
        mental_map_weight: float = 2.5,
    ) -> LayoutContract:
        """Jointly solve zone partitions, per-entity scales, tracks, and motion corridors."""
        t = self.tokens
        gap = t.zone_gap
        measured = measured_sizes or {}

        # Step 1: Gather intrinsic (or true measured!) sizes for every non-pointer entity
        all_entities: List[EntitySpec] = []
        for ents in zone_assignments.values():
            all_entities.extend(ents)
        entity_map = {e.entity_id: e for e in all_entities}

        intrinsic_sizes: Dict[str, Tuple[float, float]] = {}
        for entity in all_entities:
            if entity.entity_id in measured:
                intrinsic_sizes[entity.entity_id] = measured[entity.entity_id]
            else:
                wrap_hint = t.usable_width * 0.85 if entity.role == SemanticRole.STEP_CAPTION else None
                intrinsic_sizes[entity.entity_id] = self.estimator.estimate_entity(entity, max_wrap_width=wrap_hint)

        # Identify which macro zones are active
        active_top = bool(zone_assignments.get("Z_TOP_BANNER"))
        active_primary = bool(zone_assignments.get("Z_PRIMARY"))
        active_aux = bool(zone_assignments.get("Z_AUX_PANEL"))
        active_output = bool(zone_assignments.get("Z_OUTPUT"))

        extents: Dict[str, Tuple[float, float, float, float]] = {}
        for zid in ("Z_TOP_BANNER", "Z_PRIMARY", "Z_AUX_PANEL", "Z_OUTPUT"):
            ents = zone_assignments.get(zid, [])
            sched = schedules.get(zid, ZoneScheduleResult(zone_id=zid, slot_count=0))
            extents[zid] = self._zone_required_extents(zid, ents, sched, intrinsic_sizes)

        # Extract previous anchor splits for Mental Map preservation
        prev_top_h = None
        prev_bottom_h = None
        prev_split_ratio = None
        if previous_contract is not None:
            if "Z_TOP_BANNER" in previous_contract.zones:
                prev_top_h = previous_contract.zones["Z_TOP_BANNER"].max_h
            if "Z_OUTPUT" in previous_contract.zones:
                prev_bottom_h = previous_contract.zones["Z_OUTPUT"].max_h
            if "Z_PRIMARY" in previous_contract.zones and "Z_AUX_PANEL" in previous_contract.zones:
                pw = previous_contract.zones["Z_PRIMARY"].max_w
                aw = previous_contract.zones["Z_AUX_PANEL"].max_w
                if pw + aw > 1e-3:
                    prev_split_ratio = pw / (pw + aw)

        # Step 2: Hard feasibility (UNSAT) check on vertical & horizontal budgets
        unsat_reasons: List[str] = []
        v_gaps = (1 if active_top else 0) + (1 if active_output else 0)
        avail_h = t.usable_height - v_gaps * gap

        top_des_w, top_des_h, top_min_w, top_min_h = extents["Z_TOP_BANNER"]
        pri_des_w, pri_des_h, pri_min_w, pri_min_h = extents["Z_PRIMARY"]
        aux_des_w, aux_des_h, aux_min_w, aux_min_h = extents["Z_AUX_PANEL"]
        out_des_w, out_des_h, out_min_w, out_min_h = extents["Z_OUTPUT"]

        # Reserve inter-zone cross-zone flight corridor when motions move across zones
        has_cross_flight = any(m.corridor_kind == "cross_zone_flight" for m in motions)
        h_gap = gap + (0.20 if (has_cross_flight and active_aux) else 0.0)
        avail_middle_w = t.usable_width - (h_gap if (active_primary and active_aux) else 0.0)

        mid_min_h = max(pri_min_h if active_primary else 0.0, aux_min_h if active_aux else 0.0)
        total_min_h = (top_min_h if active_top else 0.0) + mid_min_h + (out_min_h if active_output else 0.0)
        if total_min_h > avail_h + 1e-4:
            unsat_reasons.append(
                f"Vertical budget UNSAT: minimum required height {total_min_h:.2f} > usable height {avail_h:.2f} "
                f"(top={top_min_h:.2f}, middle={mid_min_h:.2f}, output={out_min_h:.2f})"
            )

        if active_primary and active_aux:
            total_min_w = pri_min_w + aux_min_w
            if total_min_w > avail_middle_w + 1e-4:
                unsat_reasons.append(
                    f"Horizontal budget UNSAT: Z_PRIMARY min_w ({pri_min_w:.2f}) + Z_AUX_PANEL min_w ({aux_min_w:.2f}) "
                    f"= {total_min_w:.2f} > usable width {avail_middle_w:.2f}"
                )
        elif active_primary and pri_min_w > t.usable_width + 1e-4:
            unsat_reasons.append(
                f"Horizontal budget UNSAT: Z_PRIMARY min_w ({pri_min_w:.2f}) > usable width {t.usable_width:.2f}"
            )
        if active_top and top_min_w > max(2.0, t.usable_width - t.top_banner_right_reserve) + 1e-4:
            unsat_reasons.append(
                f"Top banner UNSAT: Z_TOP_BANNER min_w ({top_min_w:.2f}) > usable top width "
                f"{max(2.0, t.usable_width - t.top_banner_right_reserve):.2f}"
            )
        if active_output and out_min_w > t.usable_width + 1e-4:
            unsat_reasons.append(
                f"Output row UNSAT: Z_OUTPUT min_w ({out_min_w:.2f}) > usable width {t.usable_width:.2f}"
            )

        # Step 3: Continuous SLSQP optimization of elastic zone splits (h_top, h_out, split_x_ratio)
        # Decision vector x = [h_top, h_out, ratio_primary_w]
        h_top_lo = min(top_min_h, avail_h * 0.30) if active_top else 0.0
        h_top_hi = min(max(top_des_h * 1.15, h_top_lo + 0.05), avail_h * 0.35) if active_top else 0.0
        h_out_lo = min(out_min_h, avail_h * 0.28) if active_output else 0.0
        h_out_hi = min(max(out_des_h * 1.15, h_out_lo + 0.05), avail_h * 0.32) if active_output else 0.0

        if active_primary and active_aux:
            r_lo = max(0.32, min(0.75, pri_min_w / max(avail_middle_w, 1e-3)))
            r_hi = min(0.78, max(r_lo, 1.0 - aux_min_w / max(avail_middle_w, 1e-3)))
            if r_lo > r_hi:
                mid_r = pri_min_w / max(pri_min_w + aux_min_w, 1e-3)
                r_lo = r_hi = max(0.25, min(0.75, mid_r))
        else:
            r_lo = r_hi = 1.0

        x0 = np.array(
            [
                min(h_top_hi, max(h_top_lo, prev_top_h if prev_top_h is not None else top_des_h)),
                min(h_out_hi, max(h_out_lo, prev_bottom_h if prev_bottom_h is not None else out_des_h)),
                min(
                    r_hi,
                    max(
                        r_lo,
                        prev_split_ratio
                        if prev_split_ratio is not None
                        else (pri_des_w / max(pri_des_w + aux_des_w, 1e-3) if active_aux else 1.0),
                    ),
                ),
            ],
            dtype=float,
        )

        def objective(x: np.ndarray) -> float:
            h_top, h_out, ratio_p = float(x[0]), float(x[1]), float(x[2])
            h_mid = max(0.2, avail_h - h_top - h_out)
            w_pri = avail_middle_w * ratio_p if (active_primary and active_aux) else t.usable_width
            w_aux = avail_middle_w * (1.0 - ratio_p) if (active_primary and active_aux) else 0.0

            def fit_deficit(box_w: float, box_h: float, des_w: float, des_h: float, weight: float) -> float:
                if des_w <= 1e-4 or des_h <= 1e-4:
                    return 0.0
                scale = min(1.0, box_w / des_w, box_h / des_h)
                # Penalize shrinking below 1.0 quadratically + slight excess waste
                return weight * ((1.0 - scale) ** 2 * 12.0 + 0.02 * abs(box_w - des_w))

            loss = 0.0
            top_usable_w = max(2.0, t.usable_width - t.top_banner_right_reserve)
            if active_top:
                loss += fit_deficit(top_usable_w, h_top, top_des_w, top_des_h, weight=2.5)
            if active_primary:
                loss += fit_deficit(w_pri, h_mid, pri_des_w, pri_des_h, weight=5.0)
            if active_aux:
                loss += fit_deficit(w_aux, h_mid, aux_des_w, aux_des_h, weight=3.2)
            if active_output:
                loss += fit_deficit(t.usable_width, h_out, out_des_w, out_des_h, weight=2.2)

            # Soft visual balance: prefer primary zone taking ~60-66% width when aux exists
            if active_primary and active_aux:
                loss += 0.35 * ((ratio_p - 0.62) ** 2)

            # Mental Map stability penalty during recalibration / incremental layout
            if previous_contract is not None:
                if prev_top_h is not None and active_top:
                    loss += mental_map_weight * ((h_top - prev_top_h) ** 2)
                if prev_bottom_h is not None and active_output:
                    loss += mental_map_weight * ((h_out - prev_bottom_h) ** 2)
                if prev_split_ratio is not None and active_primary and active_aux:
                    loss += mental_map_weight * 4.0 * ((ratio_p - prev_split_ratio) ** 2)
            return float(loss)

        scipy_constraints = [
            {
                "type": "ineq",
                "fun": lambda x: (avail_h - x[0] - x[1]) - min(mid_min_h, avail_h * 0.45),
            }
        ]
        bounds = [(h_top_lo, max(h_top_lo, h_top_hi)), (h_out_lo, max(h_out_lo, h_out_hi)), (r_lo, max(r_lo, r_hi))]

        opt = minimize(
            objective,
            x0,
            method="SLSQP",
            bounds=bounds,
            constraints=scipy_constraints,
            options={"maxiter": 80, "ftol": 1e-6},
        )
        best_x = opt.x if opt.success else x0
        h_top = float(best_x[0]) if active_top else 0.0
        h_out = float(best_x[1]) if active_output else 0.0
        ratio_p = float(best_x[2])
        h_mid = max(0.4, avail_h - h_top - h_out)

        # Step 4: Construct exact mutually disjoint ZoneBoxes strictly within [x_min,x_max] x [y_min,y_max]
        zones: Dict[str, ZoneBox] = {}
        cursor_y_top = t.y_max

        if active_top:
            cy = cursor_y_top - 0.5 * h_top
            top_usable_w = max(2.0, t.usable_width - t.top_banner_right_reserve)
            top_cx = t.x_min + 0.5 * top_usable_w if t.top_banner_right_reserve > 1e-4 else 0.0
            zones["Z_TOP_BANNER"] = ZoneBox(
                zone_id="Z_TOP_BANNER",
                role="header_and_caption",
                cx=top_cx,
                cy=cy,
                max_w=top_usable_w,
                max_h=h_top,
                align="center",
                allocated_entities=[e.entity_id for e in zone_assignments["Z_TOP_BANNER"]],
            )
            cursor_y_top -= h_top + gap

        mid_cy = cursor_y_top - 0.5 * h_mid
        if active_primary and active_aux:
            w_pri = avail_middle_w * ratio_p
            w_aux = avail_middle_w * (1.0 - ratio_p)
            if str(t.aux_panel_side).lower() == "left":
                aux_cx = t.x_min + 0.5 * w_aux
                pri_cx = t.x_min + w_aux + h_gap + 0.5 * w_pri
            else:
                pri_cx = t.x_min + 0.5 * w_pri
                aux_cx = t.x_min + w_pri + h_gap + 0.5 * w_aux
            zones["Z_PRIMARY"] = ZoneBox(
                zone_id="Z_PRIMARY",
                role="primary_structure",
                cx=pri_cx,
                cy=mid_cy,
                max_w=w_pri,
                max_h=h_mid,
                align="center",
                allocated_entities=[e.entity_id for e in zone_assignments["Z_PRIMARY"]],
            )
            zones["Z_AUX_PANEL"] = ZoneBox(
                zone_id="Z_AUX_PANEL",
                role="aux_panel",
                cx=aux_cx,
                cy=mid_cy,
                max_w=w_aux,
                max_h=h_mid,
                align="left",
                allocated_entities=[e.entity_id for e in zone_assignments["Z_AUX_PANEL"]],
            )
        elif active_primary:
            zones["Z_PRIMARY"] = ZoneBox(
                zone_id="Z_PRIMARY",
                role="primary_structure",
                cx=0.0,
                cy=mid_cy,
                max_w=t.usable_width,
                max_h=h_mid,
                align="center",
                allocated_entities=[e.entity_id for e in zone_assignments["Z_PRIMARY"]],
            )
        elif active_aux:
            zones["Z_AUX_PANEL"] = ZoneBox(
                zone_id="Z_AUX_PANEL",
                role="aux_panel",
                cx=0.0,
                cy=mid_cy,
                max_w=t.usable_width,
                max_h=h_mid,
                align="center",
                allocated_entities=[e.entity_id for e in zone_assignments["Z_AUX_PANEL"]],
            )

        if active_output:
            out_cy = t.y_min + 0.5 * h_out
            zones["Z_OUTPUT"] = ZoneBox(
                zone_id="Z_OUTPUT",
                role="output_row",
                cx=0.0,
                cy=out_cy,
                max_w=t.usable_width,
                max_h=h_out,
                align="center",
                allocated_entities=[e.entity_id for e in zone_assignments["Z_OUTPUT"]],
            )

        # Step 5: Place entities inside each Zone's sub-slots + compute exact scales, tracks & corridors
        placements: Dict[str, EntityPlacement] = {}
        tracks: Dict[str, TrackSpec] = {}
        corridors: Dict[str, CorridorSpec] = {}
        anchors: Dict[str, Tuple[float, float]] = {}

        for zid, zone in zones.items():
            ents = zone_assignments.get(zid, [])
            sched = schedules.get(zid, ZoneScheduleResult(zone_id=zid, slot_count=1))
            n_slots = max(1, sched.slot_count)
            inner_w = max(0.4, zone.max_w - 2.0 * zone.padding)
            inner_h = max(0.3, zone.max_h - 2.0 * zone.padding)
            slot_gap = t.element_gap if n_slots > 1 else 0.0

            # Weight each sub-slot height proportionally to its max desired height
            slot_des_hs: List[float] = []
            for s_idx in range(n_slots):
                eids = sched.slot_occupants.get(s_idx, [])
                slot_des_hs.append(max((intrinsic_sizes[eid][1] for eid in eids), default=1.0))
            sum_des_h = max(sum(slot_des_hs), 1e-3)
            usable_slots_h = max(0.3, inner_h - slot_gap * (n_slots - 1))

            slot_boxes: Dict[int, BBox] = {}
            cur_y = zone.cy + 0.5 * inner_h
            for s_idx in range(n_slots):
                sh = usable_slots_h * (slot_des_hs[s_idx] / sum_des_h)
                slot_boxes[s_idx] = BBox.from_center(zone.cx, cur_y - 0.5 * sh, inner_w, sh)
                cur_y -= sh + slot_gap

            min_zone_scale = 1.0
            for entity in ents:
                eid = entity.entity_id
                s_idx = sched.entity_to_slot.get(eid, 0)
                sbox = slot_boxes[s_idx]
                iw, ih = intrinsic_sizes[eid]
                s_min, s_max = self._effective_scale_bounds(entity)
                fit_scale = min(s_max, sbox.width / max(iw, 1e-4), sbox.height / max(ih, 1e-4))
                # Do not blow up small texts beyond 1.0 unnecessarily
                scale = min(1.0, fit_scale) if entity.role != SemanticRole.PRIMARY_STRUCTURE else min(1.05, fit_scale)
                if scale < s_min - 1e-3:
                    unsat_reasons.append(
                        f"Entity '{eid}' in {zid} requires scale {scale:.2f} < min readable scale {s_min:.2f} "
                        f"(intrinsic {iw:.2f}x{ih:.2f}, slot {sbox.width:.2f}x{sbox.height:.2f})"
                    )
                min_zone_scale = min(min_zone_scale, scale)

                pw = iw * scale
                ph = ih * scale
                corridor_id = None
                track_id = None

                # For primary structures, carve out explicit Swap Corridor + Pointer/Index Tracks
                # INSIDE the allocated slot so they NEVER spill into adjacent zones!
                body_cy = sbox.cy
                if entity.role == SemanticRole.PRIMARY_STRUCTURE:
                    spec = entity.structure
                    swap_h = t.swap_corridor_min_height * scale if spec.has_swap_arc else 0.0
                    idx_h = t.index_lane_height * scale if spec.has_indices else 0.0
                    ptr_h = t.pointer_lane_height * scale if spec.pointers else 0.0
                    # Shift body slightly if corridors are asymmetric
                    body_cy = sbox.cy + 0.5 * ((idx_h + ptr_h) - swap_h)
                    body_half_h = max(0.25, 0.5 * (ph - swap_h - idx_h - ptr_h))

                    if spec.has_swap_arc or any(m.corridor_kind == "swap_arc" for m in motions):
                        cid = f"C_SWAP_{eid}"
                        c_y_min = body_cy + body_half_h
                        c_y_max = min(sbox.y_max, c_y_min + max(swap_h, t.swap_corridor_min_height * scale))
                        corridors[cid] = CorridorSpec(
                            corridor_id=cid,
                            zone_id=zid,
                            kind="swap_arc",
                            x_min=sbox.x_min,
                            x_max=sbox.x_max,
                            y_min=c_y_min,
                            y_max=c_y_max,
                            max_arc_height=max(0.35, (c_y_max - c_y_min) * 0.85),
                            arc_direction="up",
                            persistent=True,
                            active_beats=[m.beat_index for m in motions if m.corridor_kind == "swap_arc"],
                        )
                        corridor_id = cid

                    if spec.pointers or any(m.corridor_kind == "pointer_track" for m in motions):
                        tid = f"T_PTR_{eid}"
                        ptr_y = max(sbox.y_min + 0.18, body_cy - body_half_h - idx_h - 0.5 * max(ptr_h, 0.35))
                        tracks[tid] = TrackSpec(
                            track_id=tid,
                            zone_id=zid,
                            y=ptr_y,
                            x_min=sbox.x_min,
                            x_max=sbox.x_max,
                            height=max(0.35, ptr_h),
                            direction="below",
                        )
                        track_id = tid

                placements[eid] = EntityPlacement(
                    entity_id=eid,
                    zone_id=zid,
                    slot_index=s_idx,
                    cx=sbox.cx,
                    cy=body_cy,
                    width=pw,
                    height=ph,
                    intrinsic_width=iw,
                    intrinsic_height=ih,
                    scale=scale,
                    role=entity.role,
                    enter_beat=entity.enter_beat,
                    exit_beat=entity.exit_beat,
                    track_id=track_id,
                    corridor_id=corridor_id,
                )
                anchors[eid] = (sbox.cx, body_cy)
            zone.scale = min_zone_scale

        # Step 6: Cross-zone flight corridor (inter-zone clear lane) when needed
        if has_cross_flight and "Z_PRIMARY" in zones and ("Z_OUTPUT" in zones or "Z_AUX_PANEL" in zones):
            pz = zones["Z_PRIMARY"]
            if "Z_OUTPUT" in zones:
                oz = zones["Z_OUTPUT"]
                lane_y = 0.5 * (pz.bbox.y_min + oz.bbox.y_max)
                corridors["C_FLIGHT_PRIMARY_OUTPUT"] = CorridorSpec(
                    corridor_id="C_FLIGHT_PRIMARY_OUTPUT",
                    zone_id="Z_PRIMARY",
                    kind="cross_zone_flight",
                    x_min=t.x_min,
                    x_max=t.x_max,
                    y_min=oz.bbox.y_max,
                    y_max=pz.bbox.y_min,
                    max_arc_height=0.35,
                    persistent=False,
                    active_beats=[m.beat_index for m in motions if m.corridor_kind == "cross_zone_flight"],
                    waypoints=[(pz.cx, lane_y), (oz.cx, lane_y)],
                )
            elif "Z_AUX_PANEL" in zones:
                az = zones["Z_AUX_PANEL"]
                lane_x = 0.5 * (pz.bbox.x_max + az.bbox.x_min)
                corridors["C_FLIGHT_PRIMARY_AUX"] = CorridorSpec(
                    corridor_id="C_FLIGHT_PRIMARY_AUX",
                    zone_id="Z_PRIMARY",
                    kind="cross_zone_flight",
                    x_min=pz.bbox.x_max,
                    x_max=az.bbox.x_min,
                    y_min=min(pz.bbox.y_min, az.bbox.y_min),
                    y_max=max(pz.bbox.y_max, az.bbox.y_max),
                    max_arc_height=0.35,
                    persistent=False,
                    active_beats=[m.beat_index for m in motions if m.corridor_kind == "cross_zone_flight"],
                    waypoints=[(lane_x, pz.cy), (lane_x, az.cy)],
                )

        # Step 7: Place pointer entities onto their parent's solved Pointer Track
        for entity in all_entities:
            if entity.role == SemanticRole.POINTER and entity.parent_id and entity.parent_id in placements:
                parent_p = placements[entity.parent_id]
                tid = parent_p.track_id
                if tid and tid in tracks:
                    tr = tracks[tid]
                    placements[entity.entity_id] = EntityPlacement(
                        entity_id=entity.entity_id,
                        zone_id=parent_p.zone_id,
                        slot_index=parent_p.slot_index,
                        cx=parent_p.cx,
                        cy=tr.y,
                        width=0.55 * parent_p.scale,
                        height=tr.height,
                        intrinsic_width=0.55,
                        intrinsic_height=tr.height,
                        scale=parent_p.scale,
                        role=SemanticRole.POINTER,
                        enter_beat=entity.enter_beat,
                        exit_beat=entity.exit_beat,
                        track_id=tid,
                    )

        return LayoutContract(
            topology=topology,
            design_tokens=t,
            zones=zones,
            tracks=tracks,
            corridors=corridors,
            entity_placements=placements,
            evictions=evictions,
            constraints=list(constraints or []),
            satisfiable=(len(unsat_reasons) == 0),
            unsat_reasons=unsat_reasons,
            solver_objective=float(objective(best_x)),
            mental_map_anchors=anchors,
        )
