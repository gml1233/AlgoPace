"""Agent 2: Neuro-Symbolic Spatiotemporal Layout Presetter.

Strict Neuro-Symbolic division of labor:
  - LLM / Semantic Brain ONLY chooses macro topology, semantic Zone bindings,
    declarative relation predicates, and pedagogical tradeoffs on UNSAT.
  - Deterministic Tools handle 100% of:
      1. 3-tier intrinsic bounding-box sizing (`SizeEstimator`),
      2. Interval-graph temporal slot multiplexing & eviction injection (`IntervalScheduler`),
      3. Continuous non-overlap + subtitle-safe-zone + corridor + Mental-Map solving
         (`SpatiotemporalConstraintSolver`).
"""

from __future__ import annotations

import json
import logging
from typing import Dict, List, Optional, Tuple

from agents.base import BaseAgent
from layout.constraint_solver import SpatiotemporalConstraintSolver
from layout.design_tokens import DesignTokens
from layout.interval_scheduler import IntervalScheduler
from layout.models import (
    AlgorithmScriptPlan,
    EntitySpec,
    LayoutContract,
    RelationalConstraint,
    SemanticRole,
    StructureKind,
)
from layout.size_estimator import SizeEstimator


class LayoutPresetAgent(BaseAgent):
    """Agent 2: Produces a mathematically verified `LayoutContract` before codegen."""

    NEGOTIATION_SYSTEM_PROMPT = (
        "You are Agent 2 (Spatiotemporal Layout Negotiator). The deterministic constraint "
        "solver reported UNSAT because too much content is crowded onto the 16:9 canvas.\n"
        "Choose the minimal pedagogical reduction that preserves algorithm understanding.\n"
        "Return JSON with keys: `fold_code_max_lines` (int or null), "
        "`shorten_caption_max_chars` (int or null), `time_multiplex_aux_ids` (list of entity_ids)."
    )

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        tokens: Optional[DesignTokens] = None,
        enable_manim_probe: bool = True,
        use_llm: bool = False,
        max_negotiation_rounds: int = 3,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.estimator = SizeEstimator(tokens=self.tokens, enable_manim_probe=enable_manim_probe)
        self.scheduler = IntervalScheduler()
        self.solver = SpatiotemporalConstraintSolver(tokens=self.tokens, estimator=self.estimator)
        self.max_negotiation_rounds = max_negotiation_rounds
        self.use_llm = bool(use_llm and api_key and base_url and model)
        self.logger = logging.getLogger(self.__class__.__name__)
        if self.use_llm:
            super().__init__(api_key=api_key or "", base_url=base_url or "", model=model or "")
        else:
            self.total_tokens = 0
            self.prompt_tokens = 0
            self.completion_tokens = 0

    def assign_zones_and_relations(
        self,
        plan: AlgorithmScriptPlan,
    ) -> Tuple[str, Dict[str, List[EntitySpec]], List[RelationalConstraint]]:
        """Semantic mapping from entities -> mutually exclusive functional Zones."""
        zone_map: Dict[str, List[EntitySpec]] = {
            "Z_TOP_BANNER": [],
            "Z_PRIMARY": [],
            "Z_AUX_PANEL": [],
            "Z_OUTPUT": [],
        }
        relations: List[RelationalConstraint] = []

        for entity in plan.entities:
            # Pointers attach to their parent inside Z_PRIMARY rather than occupying an independent slot
            if entity.role == SemanticRole.POINTER:
                if entity.parent_id:
                    relations.append(
                        RelationalConstraint(
                            kind="attach_below",
                            source_id=entity.entity_id,
                            target_id=entity.parent_id,
                            params={"track": f"T_PTR_{entity.parent_id}"},
                        )
                    )
                continue

            if entity.preferred_zone and entity.preferred_zone in zone_map:
                zid = entity.preferred_zone
            elif entity.role in {SemanticRole.TITLE, SemanticRole.STEP_CAPTION}:
                zid = "Z_TOP_BANNER"
            elif entity.role == SemanticRole.PRIMARY_STRUCTURE:
                zid = "Z_PRIMARY"
            elif entity.role == SemanticRole.OUTPUT_ROW:
                zid = "Z_OUTPUT"
            elif entity.role in {
                SemanticRole.CODE_PANEL,
                SemanticRole.AUX_PANEL,
                SemanticRole.COMPLEXITY_CARD,
            }:
                zid = "Z_AUX_PANEL"
            else:
                zid = "Z_PRIMARY"

            zone_map[zid].append(entity)
            relations.append(
                RelationalConstraint(
                    kind="inside_zone",
                    source_id=entity.entity_id,
                    target_id=zid,
                )
            )

        # Infer macro topology label
        has_aux = bool(zone_map["Z_AUX_PANEL"])
        has_out = bool(zone_map["Z_OUTPUT"])
        aux_left = str(self.tokens.aux_panel_side).lower() == "left"
        if has_aux and has_out:
            topology = "left_code_right_main_bottom_output" if aux_left else "left_main_right_aux_bottom_output"
        elif has_aux:
            topology = "left_code_right_main" if aux_left else "left_main_right_aux"
        elif has_out:
            topology = "top_main_bottom_output"
        else:
            topology = "single_main_top_caption"

        # Add inter-zone ordering constraints (used for Mental Map orthogonal ordering)
        if zone_map["Z_TOP_BANNER"] and zone_map["Z_PRIMARY"]:
            relations.append(RelationalConstraint(kind="above", source_id="Z_TOP_BANNER", target_id="Z_PRIMARY"))
        if zone_map["Z_PRIMARY"] and zone_map["Z_AUX_PANEL"]:
            if aux_left:
                relations.append(RelationalConstraint(kind="left_of", source_id="Z_AUX_PANEL", target_id="Z_PRIMARY"))
            else:
                relations.append(RelationalConstraint(kind="left_of", source_id="Z_PRIMARY", target_id="Z_AUX_PANEL"))
        if zone_map["Z_PRIMARY"] and zone_map["Z_OUTPUT"]:
            relations.append(RelationalConstraint(kind="above", source_id="Z_PRIMARY", target_id="Z_OUTPUT"))

        for m in plan.motions:
            if m.corridor_kind:
                relations.append(
                    RelationalConstraint(
                        kind="reserve_corridor",
                        source_id=m.participant_ids[0] if m.participant_ids else "Z_PRIMARY",
                        target_id=m.corridor_kind,
                        params={"beat_index": m.beat_index, "arc_direction": m.arc_direction},
                    )
                )

        return topology, zone_map, relations

    def _apply_unsat_negotiation(
        self,
        plan: AlgorithmScriptPlan,
        zone_map: Dict[str, List[EntitySpec]],
        unsat_reasons: List[str],
        round_idx: int,
    ) -> bool:
        """Apply minimal pedagogical content reduction when solver proves UNSAT.

        Returns True if any change was applied so the solver should re-run.
        """
        changed = False

        # Optional LLM negotiation advice
        llm_advice: Dict[str, object] = {}
        if self.use_llm:
            try:
                llm_advice = self._call_llm_structured(
                    system_prompt=self.NEGOTIATION_SYSTEM_PROMPT,
                    user_message=json.dumps(
                        {
                            "round": round_idx,
                            "unsat_reasons": unsat_reasons,
                            "entities": [
                                {
                                    "id": e.entity_id,
                                    "role": e.role.value,
                                    "enter": e.enter_beat,
                                    "exit": e.exit_beat,
                                    "lines": len(e.structure.code_lines),
                                }
                                for e in plan.entities
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    temperature=0.2,
                    max_retries=1,
                )
            except Exception as exc:
                self.logger.warning("UNSAT LLM negotiation fell back to deterministic policy: %s", exc)

        # Strategy 1: Fold verbose code panel to focused sliding window (<= 6 or 5 lines)
        max_code_lines = int(llm_advice.get("fold_code_max_lines") or (6 if round_idx == 1 else 4))
        for ent in plan.entities:
            if ent.role == SemanticRole.CODE_PANEL and len(ent.structure.code_lines) > max_code_lines:
                ent.structure.code_lines = ent.structure.code_lines[:max_code_lines]
                ent.structure.longest_text = max(ent.structure.code_lines, key=len, default="")
                changed = True

        # Strategy 2: Shorten overly long step captions / complexity strings
        max_cap_chars = int(llm_advice.get("shorten_caption_max_chars") or (28 if round_idx == 1 else 20))
        for ent in plan.entities:
            if ent.role in {SemanticRole.STEP_CAPTION, SemanticRole.COMPLEXITY_CARD}:
                if len(ent.structure.longest_text) > max_cap_chars:
                    ent.structure.longest_text = ent.structure.longest_text[:max_cap_chars]
                    ent.structure.sample_texts = [ent.structure.longest_text]
                    changed = True

        # Strategy 3: Time-multiplex concurrent auxiliary panels (e.g. stagger complexity card strictly after code panel)
        aux_ents = zone_map.get("Z_AUX_PANEL", [])
        if len(aux_ents) >= 2:
            aux_ents_sorted = sorted(aux_ents, key=lambda e: (e.enter_beat, -e.priority))
            for idx in range(len(aux_ents_sorted) - 1):
                cur_e = aux_ents_sorted[idx]
                nxt_e = aux_ents_sorted[idx + 1]
                if cur_e.exit_beat >= nxt_e.enter_beat and nxt_e.enter_beat > cur_e.enter_beat:
                    cur_e.exit_beat = nxt_e.enter_beat - 1
                    changed = True

        # Strategy 4: On final negotiation round, relax scale_min slightly on secondary panels
        if not changed and round_idx >= 2:
            for ent in plan.entities:
                if ent.role != SemanticRole.PRIMARY_STRUCTURE:
                    cur_min = ent.scale_min if ent.scale_min is not None else self.tokens.min_scale
                    if cur_min > 0.38:
                        ent.scale_min = max(0.38, cur_min - 0.08)
                        changed = True

        return changed

    def execute(
        self,
        plan: AlgorithmScriptPlan,
        measured_sizes: Optional[Dict[str, Tuple[float, float]]] = None,
        previous_contract: Optional[LayoutContract] = None,
    ) -> LayoutContract:
        """Run the complete Neuro-Symbolic Presetting + UNSAT Negotiation loop."""
        topology, zone_map, relations = self.assign_zones_and_relations(plan)

        # Include pointers for solver placement lookup while keeping slot scheduling clean
        pointer_entities = [e for e in plan.entities if e.role == SemanticRole.POINTER]

        contract: Optional[LayoutContract] = None
        for round_idx in range(self.max_negotiation_rounds + 1):
            schedules, evictions = self.scheduler.schedule_all(zone_map, plan.beats)

            # Attach pointers back only for solver placement map without altering zone slot counts
            solve_zone_map = {k: list(v) for k, v in zone_map.items()}
            if pointer_entities:
                solve_zone_map.setdefault("Z_PRIMARY", [])
                # Store pointers separately? Solver reads them from zone_assignments via role check,
                # so keep slot scheduling clean and pass pointers via a dedicated shadow bucket only if needed.
                # Instead, solver checks all_entities; let's pass pointer_entities safely without inflating slot counts:
            contract = self.solver.solve(
                topology=topology,
                zone_assignments=solve_zone_map,
                schedules=schedules,
                evictions=evictions,
                motions=plan.motions,
                constraints=relations,
                measured_sizes=measured_sizes,
                previous_contract=previous_contract,
            )
            # Attach solved pointer placements onto parent track
            for ptr in pointer_entities:
                if ptr.parent_id and ptr.parent_id in contract.entity_placements:
                    pp = contract.entity_placements[ptr.parent_id]
                    tid = pp.track_id
                    if tid and tid in contract.tracks:
                        tr = contract.tracks[tid]
                        from layout.models import EntityPlacement

                        contract.entity_placements[ptr.entity_id] = EntityPlacement(
                            entity_id=ptr.entity_id,
                            zone_id=pp.zone_id,
                            slot_index=pp.slot_index,
                            cx=pp.cx,
                            cy=tr.y,
                            width=0.55 * pp.scale,
                            height=tr.height,
                            intrinsic_width=0.55,
                            intrinsic_height=tr.height,
                            scale=pp.scale,
                            role=SemanticRole.POINTER,
                            enter_beat=ptr.enter_beat,
                            exit_beat=ptr.exit_beat,
                            track_id=tid,
                        )

            contract.negotiation_rounds = round_idx
            if contract.satisfiable or round_idx == self.max_negotiation_rounds:
                break

            self.logger.info(
                "Agent 2 UNSAT (round %d): %s -> negotiating pedagogical reduction",
                round_idx + 1,
                "; ".join(contract.unsat_reasons),
            )
            if not self._apply_unsat_negotiation(plan, zone_map, contract.unsat_reasons, round_idx + 1):
                break

        assert contract is not None
        return contract
