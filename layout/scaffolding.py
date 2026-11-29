"""Agent 3 Defense 1 & 3: Deterministic Locked Code Scaffolding.

Compiles Agent 1's `AlgorithmScriptPlan` + Agent 2's `LayoutContract` into a
pre-wired, runnable Python/Manim scene skeleton where:
  - `LAYOUT_CONTRACT` is embedded cleanly between markers (enabling Tier-1/2
    parameter-only recalibration without rewriting animation code);
  - Every entity ID & Beat slot is explicitly locked in order;
  - Scheduled slot evictions (`begin_beat`) are pre-generated;
  - Agent 3 only fills structured per-beat slots using `self.mount`,
    `self.place_on_track`, and `self.corridor_swap`.
"""

from __future__ import annotations

import json
import re
from typing import Dict, List

from layout.models import AlgorithmScriptPlan, LayoutContract, SemanticRole
from layout.runtime import render_layout_contract_block


def _sanitize_class_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", " ", name or "AlgorithmScene").strip()
    camel = "".join(part.capitalize() for part in cleaned.split()) or "AlgorithmScene"
    if camel[0].isdigit():
        camel = f"Scene{camel}"
    return camel


def build_scene_scaffold(
    plan: AlgorithmScriptPlan,
    contract: LayoutContract,
    class_name: str = "AlgorithmSpatiotemporalScene",
    use_voiceover: bool = False,
) -> str:
    """Compile a deterministic, runnable Manim scene skeleton grounded in Agent 1 & 2."""
    safe_cls = _sanitize_class_name(class_name)
    contract_block = render_layout_contract_block(contract)
    entity_ids = [e.entity_id for e in plan.entities]
    beat_ids = [b.beat_id for b in plan.beats]

    base_import = (
        "from manim_voiceover import VoiceoverScene\n" if use_voiceover else ""
    )
    scene_base = "VoiceoverScene" if use_voiceover else "Scene"

    lines: List[str] = [
        "import json",
        "from manim import *",
        base_import.rstrip(),
        "from layout.runtime import LayoutContractSceneMixin",
        "",
        contract_block,
        "",
        f"ENTITY_MANIFEST = {json.dumps(entity_ids, ensure_ascii=False)}",
        f"BEAT_MANIFEST = {json.dumps(beat_ids, ensure_ascii=False)}",
        "",
        "",
        f"class {safe_cls}(LayoutContractSceneMixin, {scene_base}):",
        f'    """Auto-scaffolded spatiotemporal layout-enforced scene for {plan.algorithm_name}."""',
        "",
        "    LAYOUT_CONTRACT = LAYOUT_CONTRACT",
        "",
        "    def construct(self):",
        "        self.init_layout_contract(LAYOUT_CONTRACT)",
    ]

    primary_entity = next(
        (e for e in plan.entities if e.role == SemanticRole.PRIMARY_STRUCTURE),
        None,
    )
    primary_id = primary_entity.entity_id if primary_entity else "main_array"
    code_entity = next((e for e in plan.entities if e.role == SemanticRole.CODE_PANEL), None)

    for beat in plan.beats:
        lines.append("")
        lines.append(f"        # <<< BEAT_START: {beat.beat_id} (phase={beat.phase}) >>>")
        lines.append(f"        self.begin_beat({beat.beat_index}, {beat.beat_id!r}, auto_evict=True)")

        if beat.phase == "A_OPENING":
            lines.append(
                f"        title_mobj = Text({plan.algorithm_name!r}, font_size=LAYOUT_CONTRACT['design_tokens']['title_font_size'])"
            )
            lines.append(
                "        self.mount('intro_title', title_mobj, zone_id='Z_TOP_BANNER', role='title', add_to_scene=True)"
            )
            # Instant draw primary placeholder / structure group
            init_vals = []
            if plan.trace.events:
                snap = plan.trace.events[0].snapshot
                init_vals = snap.get("values") or snap.get("items") or [1, 2, 3, 4]
            else:
                init_vals = [5, 2, 8, 1, 4]
            lines.append(f"        cells = VGroup(*[VGroup(Square(side_length=0.8), Text(str(v), font_size=24)) for v in {init_vals!r}]).arrange(RIGHT, buff=0.06)")
            lines.append(
                f"        self.mount({primary_id!r}, cells, zone_id='Z_PRIMARY', role='primary_structure', add_to_scene=True)"
            )
            lines.append("        self.wait(0.2)")
        elif beat.phase == "B_INIT":
            lines.append("        self.evict_entity('intro_title')")
            if code_entity is not None:
                code_str = "\\n".join(code_entity.structure.code_lines[:6])
                lines.append(
                    f"        code_mobj = Text({code_str!r}, font_size=LAYOUT_CONTRACT['design_tokens']['code_font_size'])"
                )
                lines.append(
                    f"        self.mount({code_entity.entity_id!r}, code_mobj, zone_id='Z_AUX_PANEL', role='code_panel', add_to_scene=True)"
                )
            for ptr_ent in [e for e in plan.entities if e.role == SemanticRole.POINTER]:
                lines.append(
                    f"        ptr_mobj_{ptr_ent.entity_id} = Text({ptr_ent.display_name!r}, font_size=20, color=YELLOW)"
                )
                lines.append(
                    f"        self.place_on_track({ptr_ent.entity_id!r}, ptr_mobj_{ptr_ent.entity_id}, self._entity_registry[{primary_id!r}][0], parent_id={primary_id!r}, add_to_scene=True)"
                )
            lines.append("        self.wait(0.2)")
        elif beat.phase in {"C_MAIN_TRACE", "D_COMPLETION"}:
            cap_eids = [
                eid
                for eid in beat.introduced_entity_ids
                if any(e.entity_id == eid and e.role == SemanticRole.STEP_CAPTION for e in plan.entities)
            ]
            for cid in cap_eids:
                lines.append(
                    f"        cap_{cid} = Text({beat.caption_text!r}, font_size=LAYOUT_CONTRACT['design_tokens']['body_font_size'])"
                )
                lines.append(
                    f"        self.mount({cid!r}, cap_{cid}, zone_id='Z_TOP_BANNER', role='step_caption', add_to_scene=True)"
                )
            # If this beat contains a swap event in trace, emit a corridor_swap call
            beat_swaps = [
                plan.trace.events[si]
                for si in beat.trace_step_indices
                if 0 <= si < len(plan.trace.events) and plan.trace.events[si].action == "swap"
            ]
            if beat_swaps:
                sw = beat_swaps[0]
                i_idx = int(sw.args.get("i", 0))
                j_idx = int(sw.args.get("j", 1))
                lines.append(f"        arr_group = self._entity_registry[{primary_id!r}]")
                lines.append(f"        if len(arr_group) > max({i_idx}, {j_idx}):")
                lines.append(
                    f"            a1, a2 = self.corridor_swap(arr_group[{i_idx}], arr_group[{j_idx}], participant_ids=[{primary_id!r}])"
                )
                lines.append("            self.play(a1, a2, run_time=0.6)")
                lines.append(f"            arr_group.submobjects[{i_idx}], arr_group.submobjects[{j_idx}] = arr_group.submobjects[{j_idx}], arr_group.submobjects[{i_idx}]")
            else:
                lines.append("        self.wait(0.2)")
        elif beat.phase == "E_COMPLEXITY":
            for rem in beat.removed_entity_ids:
                lines.append(f"        self.evict_entity({rem!r})")
            comp_ent = next((e for e in plan.entities if e.role == SemanticRole.COMPLEXITY_CARD), None)
            if comp_ent is not None:
                lines.append(
                    f"        comp_mobj = Text({plan.complexity_summary!r}, font_size=22, color=GREEN)"
                )
                lines.append(
                    f"        self.mount({comp_ent.entity_id!r}, comp_mobj, zone_id='Z_AUX_PANEL', role='complexity_card', add_to_scene=True)"
                )
            lines.append("        self.wait(0.3)")

        lines.append(f"        # <<< BEAT_END: {beat.beat_id} >>>")

    return "\n".join([ln for ln in lines if ln is not None]) + "\n"


def build_codegen_contract_prompt(
    plan: AlgorithmScriptPlan,
    contract: LayoutContract,
) -> str:
    """Concise, hard-contract system addendum injected into Agent 3 (ManimAgent)."""
    zones_summary = {
        zid: {
            "cx": round(z.cx, 2),
            "cy": round(z.cy, 2),
            "max_w": round(z.max_w, 2),
            "max_h": round(z.max_h, 2),
        }
        for zid, z in contract.zones.items()
    }
    corridors_summary = {
        cid: {
            "kind": c.kind,
            "max_arc_height": round(c.max_arc_height, 2),
            "arc_direction": c.arc_direction,
            "y_range": [round(c.y_min, 2), round(c.y_max, 2)],
        }
        for cid, c in contract.corridors.items()
    }
    evictions_summary = [
        {
            "before_beat": ev.before_beat_id or ev.before_beat,
            "entering": ev.entering_entity_id,
            "must_evict": ev.evict_entity_ids,
        }
        for ev in contract.evictions
    ]
    return (
        "\n=== SPATIOTEMPORAL LAYOUT CONTRACT (HARD CONSTRAINTS — AGENT 2) ===\n"
        "You MUST inherit from `LayoutContractSceneMixin` and obey the following contract:\n"
        f"1. Topology: {contract.topology}\n"
        f"2. Zones (strictly above subtitle safe zone y >= {contract.design_tokens.y_min:.2f}):\n"
        f"   {json.dumps(zones_summary, ensure_ascii=False)}\n"
        f"3. Reserved Motion Corridors (do NOT place static text inside these y-bands):\n"
        f"   {json.dumps(corridors_summary, ensure_ascii=False)}\n"
        f"4. Mandatory Temporal Slot Evictions (prevents text stacking):\n"
        f"   {json.dumps(evictions_summary, ensure_ascii=False)}\n"
        "5. API Rules (checked by AST Compliance Linter before rendering):\n"
        "   - Place every top-level element with `self.mount(entity_id, mobj, zone_id=...)`.\n"
        "   - Place pointers with `self.place_on_track(entity_id, ptr_mobj, target_mobj)`.\n"
        "   - Perform swaps via `self.corridor_swap(a, b)` so arch height stays inside corridor.\n"
        "   - NEVER bypass containers with raw `.move_to([x, y, 0])` or large `.shift(UP * 3)`.\n"
        "   - Preserve `# <<< LAYOUT_CONTRACT_START >>> ... # <<< LAYOUT_CONTRACT_END >>>` and `# <<< BEAT_START: ... >>>` markers.\n"
    )
