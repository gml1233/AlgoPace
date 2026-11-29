"""Deterministic compiler-style Liveness Analyzer and Entity Registry Normalizer.

Eliminates prompt burden on Agent 1:
  - LLM never manually computes `[enter_beat, exit_beat]` intervals.
  - LLM never has to memorize exact ID spelling across dozens of steps.
"""

from __future__ import annotations

import re
from typing import Dict, List, Set, Tuple

from layout.models import AlgorithmScriptPlan, EntitySpec, SemanticRole


def _slugify_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", (raw or "").strip().lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"elem_{cleaned or 'item'}"
    return cleaned


def normalize_entity_ids(plan: AlgorithmScriptPlan) -> AlgorithmScriptPlan:
    """Ensure every entity has a unique canonical snake_case `entity_id` and
    rewrite references across beats and motions consistently.
    """
    seen: Set[str] = set()
    remap: Dict[str, str] = {}

    for entity in plan.entities:
        orig = entity.entity_id
        cand = _slugify_id(orig)
        if cand in seen:
            suffix = 2
            while f"{cand}_{suffix}" in seen:
                suffix += 1
            cand = f"{cand}_{suffix}"
        seen.add(cand)
        remap[orig] = cand
        entity.entity_id = cand

    for entity in plan.entities:
        if entity.parent_id and entity.parent_id in remap:
            entity.parent_id = remap[entity.parent_id]
        entity.attached_to = [remap.get(ref, ref) for ref in entity.attached_to]

    for beat in plan.beats:
        beat.active_entity_ids = [remap.get(eid, eid) for eid in beat.active_entity_ids]
        beat.introduced_entity_ids = [remap.get(eid, eid) for eid in beat.introduced_entity_ids]
        beat.removed_entity_ids = [remap.get(eid, eid) for eid in beat.removed_entity_ids]

    for motion in plan.motions:
        motion.participant_ids = [remap.get(eid, eid) for eid in motion.participant_ids]

    return plan


def compute_entity_lifecycles(plan: AlgorithmScriptPlan) -> AlgorithmScriptPlan:
    """Compiler-style liveness scan over ordered `ScriptBeat`s.

    Rules:
      1. `enter_beat` = earliest beat index where entity appears in
         `introduced_entity_ids` or `active_entity_ids` (default 0).
      2. If explicitly listed in `removed_entity_ids` at beat `k`, it exits at
         `k` (inclusive of removal animation, inactive starting `k + 1`).
      3. Persistent core structures (`PRIMARY_STRUCTURE`) stay live until the
         final beat unless explicitly removed.
      4. `STEP_CAPTION` entities that are only active for one beat default to
         single-beat lifetime `[enter, enter]` so consecutive captions cleanly
         time-multiplex the same slot via IntervalScheduler.
      5. `TITLE` entities default to Phase A only unless referenced later.
    """
    if not plan.beats:
        return plan

    # Re-index beats sequentially 0..N-1
    for idx, beat in enumerate(plan.beats):
        beat.beat_index = idx

    last_beat_idx = len(plan.beats) - 1
    entity_map: Dict[str, EntitySpec] = {e.entity_id: e for e in plan.entities}

    first_seen: Dict[str, int] = {}
    last_seen: Dict[str, int] = {}
    explicit_removed: Dict[str, int] = {}

    for beat in plan.beats:
        b = beat.beat_index
        referenced = list(beat.introduced_entity_ids) + list(beat.active_entity_ids)
        for eid in referenced:
            if eid not in first_seen:
                first_seen[eid] = b
            last_seen[eid] = max(last_seen.get(eid, b), b)
        for eid in beat.removed_entity_ids:
            explicit_removed[eid] = min(explicit_removed.get(eid, b), b)

    # Also inspect motion participants
    for motion in plan.motions:
        b = motion.beat_index
        for eid in motion.participant_ids:
            if eid not in first_seen:
                first_seen[eid] = b
            last_seen[eid] = max(last_seen.get(eid, b), b)

    for eid, entity in entity_map.items():
        enter = first_seen.get(eid, entity.enter_beat)
        if eid in explicit_removed:
            exit_b = max(enter, explicit_removed[eid] - 1)
        elif entity.role == SemanticRole.PRIMARY_STRUCTURE:
            exit_b = last_beat_idx
        elif entity.role == SemanticRole.STEP_CAPTION:
            exit_b = last_seen.get(eid, enter)
        elif entity.role == SemanticRole.TITLE:
            # Opening title normally exits after Phase A unless kept active
            phase_a_last = max(
                (bt.beat_index for bt in plan.beats if bt.phase.upper().startswith("A")),
                default=0,
            )
            exit_b = min(last_seen.get(eid, phase_a_last), last_beat_idx)
        else:
            exit_b = last_seen.get(eid, last_beat_idx)

        entity.enter_beat = max(0, min(enter, last_beat_idx))
        entity.exit_beat = max(entity.enter_beat, min(exit_b, last_beat_idx))

    return plan


def validate_entity_references(plan: AlgorithmScriptPlan) -> List[str]:
    """Check referential integrity of entity IDs across beats and motions."""
    known = {e.entity_id for e in plan.entities}
    issues: List[str] = []
    for beat in plan.beats:
        for eid in set(beat.active_entity_ids + beat.introduced_entity_ids + beat.removed_entity_ids):
            if eid not in known:
                issues.append(f"Beat {beat.beat_id} references unknown entity_id '{eid}'")
    for motion in plan.motions:
        for eid in motion.participant_ids:
            if eid not in known:
                issues.append(f"Motion at {motion.beat_id} references unknown entity_id '{eid}'")
    return issues
