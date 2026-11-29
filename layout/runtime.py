"""Agent 3 Layout-Aware Runtime Mixin & Parameter Contract Serialization.

Enforces Agent 2's `LayoutContract` directly at Manim execution time:
  1. `mount(...)` -> Container Guardrail (`fit_to_zone`), automatic same-slot
     eviction (prevents forgotten `FadeOut` text stacking), and runtime
     Shared Entity Registry tagging (`_algopace_meta`, survives `for` loops!).
  2. `place_on_track(...)` -> Locks pointers/indices onto solved safe rail `y`.
  3. `corridor_swap(...)` / `corridor_fly(...)` -> Clamps animation paths
     mathematically inside reserved Spatiotemporal Motion Corridors.
  4. `update_layout_contract_in_code(...)` -> Swaps ONLY the parameter block
     in generated Python source for Tier-1 / Tier-2 zero-LLM repair.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from layout.models import LayoutContract

CONTRACT_START_MARKER = "# <<< LAYOUT_CONTRACT_START >>>"
CONTRACT_END_MARKER = "# <<< LAYOUT_CONTRACT_END >>>"


def render_layout_contract_block(contract: LayoutContract | Dict[str, Any]) -> str:
    """Render the embeddable Python assignment for `LAYOUT_CONTRACT`."""
    payload = contract.to_runtime_dict() if isinstance(contract, LayoutContract) else dict(contract)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)
    return (
        f"{CONTRACT_START_MARKER}\n"
        f"LAYOUT_CONTRACT = json.loads({serialized!r})\n"
        f"{CONTRACT_END_MARKER}"
    )


def update_layout_contract_in_code(
    code: str,
    new_contract: LayoutContract | Dict[str, Any],
) -> Tuple[str, bool]:
    """Replace ONLY the parameterized `LAYOUT_CONTRACT` block in source code.

    Enables Tier-1 (real-size calibration re-solve) and Tier-2 (corridor reshape)
    repair with 0 LLM calls and 0 risk of breaking animation logic syntax.
    """
    pattern = re.compile(
        re.escape(CONTRACT_START_MARKER) + r".*?" + re.escape(CONTRACT_END_MARKER),
        re.DOTALL,
    )
    replacement = render_layout_contract_block(new_contract)
    if pattern.search(code):
        updated = pattern.sub(lambda _: replacement, code, count=1)
        return updated, True
    return code, False


def extract_layout_contract_from_code(code: str) -> Optional[Dict[str, Any]]:
    """Extract embedded `LAYOUT_CONTRACT` JSON dict from scene source code."""
    pattern = re.compile(
        re.escape(CONTRACT_START_MARKER) + r"\s*LAYOUT_CONTRACT\s*=\s*json\.loads\((.*?)\)\s*" + re.escape(CONTRACT_END_MARKER),
        re.DOTALL,
    )
    match = pattern.search(code)
    if not match:
        return None
    try:
        import ast
        raw_str = ast.literal_eval(match.group(1).strip())
        return json.loads(raw_str)
    except Exception:
        return None


def _safe_arc_angle(dx: float, max_arc_height: float, direction: str = "up") -> float:
    """Compute a Manim `path_arc` (radians) whose circular chord sagitta never
    exceeds `max_arc_height`.

    For chord length L = |dx| and central angle θ:
        sagitta h = (L / 2) * tan(θ / 4)  =>  θ = 4 * arctan(2 * h / L)
    """
    L = max(abs(dx), 0.1)
    h = max(0.05, abs(max_arc_height))
    theta = 4.0 * math.atan((2.0 * h) / L)
    # Clamp to a clean visual range
    theta = min(theta, math.pi * 0.92)
    # In Manim, positive arc curves counter-clockwise (downward for left->right),
    # negative arc curves upward for left->right.
    sign = -1.0 if direction == "up" else 1.0
    return sign * theta


class LayoutContractSceneMixin:
    """Mixin inherited by generated Manim scenes to enforce Agent 2's contract."""

    LAYOUT_CONTRACT: Dict[str, Any] = {}

    def init_layout_contract(self, contract: Optional[Dict[str, Any]] = None) -> None:
        self._layout_contract: Dict[str, Any] = dict(contract or getattr(self, "LAYOUT_CONTRACT", {}) or {})
        self._entity_registry: Dict[str, Any] = {}
        self._entity_meta: Dict[str, Dict[str, Any]] = {}
        self._slot_occupants: Dict[Tuple[str, int], str] = {}
        self._current_beat_index: int = 0
        self._current_beat_id: str = "beat_00"
        self._active_motion_participants: set[str] = set()
        self._applied_evictions: set[Tuple[int, str]] = set()

    def _ensure_layout_init(self) -> None:
        if not hasattr(self, "_layout_contract"):
            self.init_layout_contract()

    def get_zone(self, zone_id: str) -> Dict[str, Any]:
        self._ensure_layout_init()
        zones = self._layout_contract.get("zones", {})
        if zone_id in zones:
            return zones[zone_id]
        return {"zone_id": zone_id, "cx": 0.0, "cy": 0.0, "max_w": 12.0, "max_h": 5.5, "align": "center", "padding": 0.08}

    def get_track(self, track_id: str) -> Optional[Dict[str, Any]]:
        self._ensure_layout_init()
        return self._layout_contract.get("tracks", {}).get(track_id)

    def get_corridor(self, corridor_id: str) -> Optional[Dict[str, Any]]:
        self._ensure_layout_init()
        return self._layout_contract.get("corridors", {}).get(corridor_id)

    def tag_entity(
        self,
        entity_id: str,
        mobj: Any,
        zone_id: Optional[str] = None,
        role: Optional[str] = None,
        parent_id: Optional[str] = None,
        attached_to: Optional[Sequence[str]] = None,
        slot_index: int = 0,
        raw_size: Optional[Tuple[float, float]] = None,
    ) -> Any:
        """Attach canonical entity metadata directly onto a Manim Mobject (and track it)."""
        self._ensure_layout_init()
        meta = {
            "entity_id": entity_id,
            "zone_id": zone_id,
            "role": role or "primary_structure",
            "parent_id": parent_id,
            "attached_to": list(attached_to or []),
            "slot_index": slot_index,
            "raw_width": raw_size[0] if raw_size else float(getattr(mobj, "width", 0.0)),
            "raw_height": raw_size[1] if raw_size else float(getattr(mobj, "height", 0.0)),
            "beat_index": self._current_beat_index,
        }
        setattr(mobj, "_algopace_meta", meta)
        # Propagate parent group ownership to submobjects so Agent 4 never flags
        # internal cell-box vs. cell-label overlap as an occlusion!
        submobs = getattr(mobj, "submobjects", None)
        if submobs:
            stack = list(submobs)
            while stack:
                sub = stack.pop()
                if not hasattr(sub, "_algopace_meta"):
                    setattr(
                        sub,
                        "_algopace_meta",
                        {
                            "entity_id": f"{entity_id}__sub",
                            "parent_id": entity_id,
                            "zone_id": zone_id,
                            "role": meta["role"],
                            "attached_to": [],
                            "is_submobject": True,
                        },
                    )
                nested = getattr(sub, "submobjects", None)
                if nested:
                    stack.extend(nested)
        self._entity_registry[entity_id] = mobj
        self._entity_meta[entity_id] = meta
        return mobj

    def begin_beat(
        self,
        beat_index: int,
        beat_id: str,
        auto_evict: bool = True,
    ) -> List[Any]:
        """Mark the logical Beat boundary and execute scheduled slot evictions."""
        self._ensure_layout_init()
        self._current_beat_index = beat_index
        self._current_beat_id = beat_id
        evicted_mobs: List[Any] = []
        if auto_evict:
            for ev in self._layout_contract.get("evictions", []):
                if int(ev.get("before_beat", -1)) == beat_index:
                    key = (beat_index, str(ev.get("entering_entity_id", "")))
                    if key in self._applied_evictions:
                        continue
                    self._applied_evictions.add(key)
                    for old_id in ev.get("evict_entity_ids", []):
                        m = self.evict_entity(old_id)
                        if m is not None:
                            evicted_mobs.append(m)
        return evicted_mobs

    def evict_entity(self, entity_id: str) -> Optional[Any]:
        """Remove an evicted entity from the live Manim scene and slot map."""
        self._ensure_layout_init()
        mobj = self._entity_registry.pop(entity_id, None)
        meta = self._entity_meta.pop(entity_id, None)
        if meta:
            slot_key = (str(meta.get("zone_id") or ""), int(meta.get("slot_index", 0)))
            if self._slot_occupants.get(slot_key) == entity_id:
                self._slot_occupants.pop(slot_key, None)
        if mobj is not None and hasattr(self, "remove"):
            try:
                self.remove(mobj)
            except Exception:
                pass
        return mobj

    def mount(
        self,
        entity_id: str,
        mobj: Any,
        zone_id: Optional[str] = None,
        role: Optional[str] = None,
        parent_id: Optional[str] = None,
        attached_to: Optional[Sequence[str]] = None,
        fit_to_zone: bool = True,
        auto_evict: bool = True,
        add_to_scene: bool = False,
    ) -> Any:
        """Container Guardrail: place `mobj` strictly inside its solved Zone/Slot."""
        self._ensure_layout_init()
        placements = self._layout_contract.get("entity_placements", {})
        placement = placements.get(entity_id, {})

        resolved_zone = zone_id or placement.get("zone_id") or "Z_PRIMARY"
        resolved_role = role or placement.get("role") or "primary_structure"
        slot_index = int(placement.get("slot_index", 0))
        zone = self.get_zone(resolved_zone)

        # Record true intrinsic size BEFORE container clamping so Tier-1 calibration
        # knows exact real rendered dimensions!
        raw_w = float(getattr(mobj, "width", 0.0))
        raw_h = float(getattr(mobj, "height", 0.0))

        # Auto-evict previous occupant of the same (zone, slot)
        slot_key = (resolved_zone, slot_index)
        if auto_evict and slot_key in self._slot_occupants:
            prev_id = self._slot_occupants[slot_key]
            if prev_id != entity_id:
                self.evict_entity(prev_id)

        # Enforce container guardrail scaling
        pad = float(zone.get("padding", 0.08))
        avail_w = max(0.2, float(zone.get("max_w", 12.0)) - 2.0 * pad)
        avail_h = max(0.2, float(zone.get("max_h", 5.5)) - 2.0 * pad)
        if fit_to_zone and raw_w > 1e-6 and raw_h > 1e-6:
            target_scale = float(placement.get("scale", 1.0))
            max_fit_scale = min(avail_w / raw_w, avail_h / raw_h)
            final_scale = min(target_scale, max_fit_scale)
            if abs(final_scale - 1.0) > 1e-3 and hasattr(mobj, "scale"):
                mobj.scale(final_scale)

        cx = float(placement.get("cx", zone.get("cx", 0.0)))
        cy = float(placement.get("cy", zone.get("cy", 0.0)))
        if hasattr(mobj, "move_to"):
            mobj.move_to([cx, cy, 0.0])

        self._slot_occupants[slot_key] = entity_id
        self.tag_entity(
            entity_id=entity_id,
            mobj=mobj,
            zone_id=resolved_zone,
            role=resolved_role,
            parent_id=parent_id,
            attached_to=attached_to,
            slot_index=slot_index,
            raw_size=(raw_w, raw_h),
        )
        if add_to_scene and hasattr(self, "add"):
            self.add(mobj)
        return mobj

    def place_on_track(
        self,
        entity_id: str,
        mobj: Any,
        target_mobj: Any,
        track_id: Optional[str] = None,
        parent_id: Optional[str] = None,
        add_to_scene: bool = False,
    ) -> Any:
        """Relational Track Primitive: lock pointer `y` onto solved safe rail."""
        self._ensure_layout_init()
        placements = self._layout_contract.get("entity_placements", {})
        placement = placements.get(entity_id, {})
        tid = track_id or placement.get("track_id")
        track = self.get_track(tid) if tid else None

        target_x = float(target_mobj.get_center()[0]) if hasattr(target_mobj, "get_center") else 0.0
        if track is not None:
            y_pos = float(track["y"])
            x_pos = min(max(target_x, float(track["x_min"])), float(track["x_max"]))
            zone_id = track.get("zone_id", "Z_PRIMARY")
        else:
            y_pos = float(target_mobj.get_bottom()[1]) - 0.45 if hasattr(target_mobj, "get_bottom") else -2.0
            x_pos = target_x
            zone_id = placement.get("zone_id", "Z_PRIMARY")

        raw_w = float(getattr(mobj, "width", 0.0))
        raw_h = float(getattr(mobj, "height", 0.0))
        if hasattr(mobj, "move_to"):
            mobj.move_to([x_pos, y_pos, 0.0])

        self.tag_entity(
            entity_id=entity_id,
            mobj=mobj,
            zone_id=zone_id,
            role="pointer",
            parent_id=parent_id,
            raw_size=(raw_w, raw_h),
        )
        if add_to_scene and hasattr(self, "add"):
            self.add(mobj)
        return mobj

    def corridor_swap(
        self,
        mobj_a: Any,
        mobj_b: Any,
        corridor_id: Optional[str] = None,
        participant_ids: Optional[Sequence[str]] = None,
        run_time: float = 0.8,
    ) -> Tuple[Any, Any]:
        """Build a pair of corridor-clamped Manim swap animations using exact
        height-controlled CubicBezier arches.

        Because a CubicBezier with symmetric control offsets `(4/3) * h` reaches
        peak displacement **exactly `h`** at `alpha = 0.5`, the swap apex is
        guaranteed mathematically never to exceed `corridor["max_arc_height"]`
        regardless of how close `mobj_a` and `mobj_b` are!
        """
        self._ensure_layout_init()
        import numpy as np
        from manim import CubicBezier, MoveAlongPath  # type: ignore

        corridor = self.get_corridor(corridor_id) if corridor_id else None
        if corridor is None:
            for c in self._layout_contract.get("corridors", {}).values():
                if c.get("kind") == "swap_arc":
                    corridor = c
                    break

        pos_a = np.array(mobj_a.get_center(), dtype=float)
        pos_b = np.array(mobj_b.get_center(), dtype=float)
        max_h = float(corridor.get("max_arc_height", 0.85)) if corridor else 0.85
        direction = str(corridor.get("arc_direction", "up")) if corridor else "up"
        sign = 1.0 if direction == "up" else -1.0

        # CubicBezier midpoint displacement = 0.75 * ctrl_offset => ctrl_offset = (4/3) * h
        ctrl_up = np.array([0.0, sign * (4.0 / 3.0) * max_h, 0.0], dtype=float)
        ctrl_ret = np.array([0.0, -sign * (4.0 / 3.0) * min(max_h * 0.35, 0.45), 0.0], dtype=float)

        c1_ab = pos_a * 0.75 + pos_b * 0.25 + ctrl_up
        c2_ab = pos_a * 0.25 + pos_b * 0.75 + ctrl_up
        c1_ba = pos_b * 0.75 + pos_a * 0.25 + ctrl_ret
        c2_ba = pos_b * 0.25 + pos_a * 0.75 + ctrl_ret

        path_ab = CubicBezier(pos_a, c1_ab, c2_ab, pos_b)
        path_ba = CubicBezier(pos_b, c1_ba, c2_ba, pos_a)
        anim_a = MoveAlongPath(mobj_a, path_ab, run_time=run_time)
        anim_b = MoveAlongPath(mobj_b, path_ba, run_time=run_time)

        pids = list(participant_ids or [])
        for m in (mobj_a, mobj_b):
            meta = getattr(m, "_algopace_meta", None)
            if meta and meta.get("entity_id") not in pids:
                pids.append(meta["entity_id"])
        for anim in (anim_a, anim_b):
            setattr(anim, "_algopace_motion_participants", set(pids))
            setattr(anim, "_algopace_corridor_id", corridor.get("corridor_id") if corridor else corridor_id)

        return anim_a, anim_b

    def corridor_fly(
        self,
        mobj: Any,
        target_point: Sequence[float],
        corridor_id: Optional[str] = None,
        participant_ids: Optional[Sequence[str]] = None,
        run_time: float = 0.7,
    ) -> Any:
        """Build a cross-zone flight animation following obstacle-free corridor waypoints."""
        self._ensure_layout_init()
        import numpy as np
        from manim import MoveAlongPath, VMobject  # type: ignore

        corridor = self.get_corridor(corridor_id) if corridor_id else None
        start = np.array(mobj.get_center(), dtype=float)
        end = np.array([float(target_point[0]), float(target_point[1]), 0.0], dtype=float)
        points = [start]
        if corridor and corridor.get("waypoints"):
            for wp in corridor["waypoints"]:
                points.append(np.array([float(wp[0]), float(wp[1]), 0.0], dtype=float))
        points.append(end)

        path = VMobject()
        path.set_points_as_corners(points)
        anim = MoveAlongPath(mobj, path, run_time=run_time)
        pids = list(participant_ids or [])
        meta = getattr(mobj, "_algopace_meta", None)
        if meta and meta.get("entity_id") not in pids:
            pids.append(meta["entity_id"])
        setattr(anim, "_algopace_motion_participants", set(pids))
        setattr(anim, "_algopace_corridor_id", corridor.get("corridor_id") if corridor else corridor_id)
        return anim
