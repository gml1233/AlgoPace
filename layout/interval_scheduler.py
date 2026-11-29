"""Deterministic Interval-Graph Temporal Slot Scheduler (0 LLM Tokens).

Models each semantic Zone as a finite spatial resource and each entity's
logical lifetime `[enter_beat, exit_beat]` as a live interval (analogous to
linear-scan register allocation / interval graph coloring):
  - Overlapping intervals within a Zone MUST receive distinct spatial sub-slots
    so the downstream constraint solver separates them physically.
  - Disjoint intervals within a Zone share the same spatial slot via
    time-division multiplexing and automatically emit explicit `EvictionContract`
    dependencies (`before_beat(B): must_evict(A)`), eliminating forgotten
    `FadeOut` text-stacking bugs in Manim.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from layout.models import EntitySpec, EvictionContract, ScriptBeat


def intervals_overlap(a: Tuple[int, int], b: Tuple[int, int]) -> bool:
    """Closed-interval intersection check `[a0, a1] ∩ [b0, b1] != ∅`."""
    return max(a[0], b[0]) <= min(a[1], b[1])


@dataclass
class ZoneScheduleResult:
    zone_id: str
    slot_count: int
    entity_to_slot: Dict[str, int] = field(default_factory=dict)
    slot_occupants: Dict[int, List[str]] = field(default_factory=dict)
    concurrent_pairs: List[Tuple[str, str]] = field(default_factory=list)
    evictions: List[EvictionContract] = field(default_factory=list)


class IntervalScheduler:
    """Linear-scan interval allocator per semantic Zone."""

    def schedule_zone(
        self,
        zone_id: str,
        entities: List[EntitySpec],
        beat_id_map: Dict[int, str],
    ) -> ZoneScheduleResult:
        if not entities:
            return ZoneScheduleResult(zone_id=zone_id, slot_count=0)

        ordered = sorted(
            entities,
            key=lambda e: (e.enter_beat, e.exit_beat, -e.priority, e.entity_id),
        )

        # Track each slot's last occupant (exit_beat, entity_id)
        slot_last: List[Tuple[int, str]] = []
        entity_to_slot: Dict[str, int] = {}
        slot_occupants: Dict[int, List[str]] = {}
        evictions: List[EvictionContract] = []

        for entity in ordered:
            assigned_slot = None
            prev_occupant_id = None
            for slot_idx, (last_exit, last_eid) in enumerate(slot_last):
                if last_exit < entity.enter_beat:
                    assigned_slot = slot_idx
                    prev_occupant_id = last_eid
                    slot_last[slot_idx] = (entity.exit_beat, entity.entity_id)
                    break

            if assigned_slot is None:
                assigned_slot = len(slot_last)
                slot_last.append((entity.exit_beat, entity.entity_id))

            entity_to_slot[entity.entity_id] = assigned_slot
            slot_occupants.setdefault(assigned_slot, []).append(entity.entity_id)

            if prev_occupant_id is not None:
                evictions.append(
                    EvictionContract(
                        before_beat=entity.enter_beat,
                        before_beat_id=beat_id_map.get(entity.enter_beat, f"beat_{entity.enter_beat:02d}"),
                        zone_id=zone_id,
                        slot_index=assigned_slot,
                        entering_entity_id=entity.entity_id,
                        evict_entity_ids=[prev_occupant_id],
                    )
                )

        # Compute exact interval-conflict edges (entities simultaneously live in this zone)
        concurrent_pairs: List[Tuple[str, str]] = []
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                ea, eb = ordered[i], ordered[j]
                if intervals_overlap((ea.enter_beat, ea.exit_beat), (eb.enter_beat, eb.exit_beat)):
                    concurrent_pairs.append((ea.entity_id, eb.entity_id))

        return ZoneScheduleResult(
            zone_id=zone_id,
            slot_count=len(slot_last),
            entity_to_slot=entity_to_slot,
            slot_occupants=slot_occupants,
            concurrent_pairs=concurrent_pairs,
            evictions=evictions,
        )

    def schedule_all(
        self,
        zone_assignments: Dict[str, List[EntitySpec]],
        beats: List[ScriptBeat],
    ) -> Tuple[Dict[str, ZoneScheduleResult], List[EvictionContract]]:
        beat_id_map = {b.beat_index: b.beat_id for b in beats}
        results: Dict[str, ZoneScheduleResult] = {}
        all_evictions: List[EvictionContract] = []

        for zone_id, zone_entities in zone_assignments.items():
            res = self.schedule_zone(zone_id, zone_entities, beat_id_map)
            results[zone_id] = res
            all_evictions.extend(res.evictions)

        all_evictions.sort(key=lambda ev: (ev.before_beat, ev.zone_id, ev.slot_index))
        return results, all_evictions
