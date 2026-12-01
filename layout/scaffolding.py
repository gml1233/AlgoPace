"""Agent 3 Defense 1 & 3: Deterministic Locked Code Scaffolding.

Compiles Agent 1's `AlgorithmScriptPlan` + Agent 2's `LayoutContract` into a
pre-wired, runnable Python/Manim scene skeleton where:
  - `LAYOUT_CONTRACT` is embedded cleanly between markers (enabling Tier-1/2
    parameter-only recalibration without rewriting animation code);
  - Every entity ID & Beat slot is explicitly locked in order;
  - Scheduled slot evictions (`begin_beat`) are pre-generated;
  - Supports BOTH compact test scenes (`lecture_mode=False`) and full
    `codetest`-grade narrated 5-phase `VoiceoverScene` lectures (`lecture_mode=True`)
    with `AlgoPaceNarrationMixin`, `EdgeTTSService`, `build_code_walkthrough_panel`,
    `CodePointerController`, `build_info_card`, and `build_variable_monitor_bar`.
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


def _build_lecture_scaffold(
    plan: AlgorithmScriptPlan,
    contract: LayoutContract,
    safe_cls: str,
) -> str:
    """Compile a full 5-phase `codetest`-grade runnable VoiceoverScene skeleton for ANY algorithm."""
    contract_block = render_layout_contract_block(contract)
    entity_ids = [e.entity_id for e in plan.entities]
    beat_ids = [b.beat_id for b in plan.beats]

    primary_entity = next(
        (e for e in plan.entities if e.role == SemanticRole.PRIMARY_STRUCTURE),
        None,
    )
    primary_id = primary_entity.entity_id if primary_entity else "main_array"
    output_entity = next((e for e in plan.entities if e.role == SemanticRole.OUTPUT_ROW), None)
    code_entity = next((e for e in plan.entities if e.entity_id == "code_panel"), None)
    struct_entity = next((e for e in plan.entities if e.entity_id == "struct_card"), None)

    init_vals: List[object] = [5, 2, 8, 1, 4]
    if plan.trace.events:
        snap = plan.trace.events[0].snapshot
        init_vals = snap.get("values") or snap.get("items") or snap.get("nodes") or init_vals

    walkthrough_lines = plan.walkthrough_code_lines or plan.pseudocode_lines or ["// algorithm"]
    struct_lines = plan.struct_code_lines or []
    struct_fields = plan.struct_field_explanations or []
    analogy_bullets = plan.analogy_bullets or [f"• 核心目标：{plan.algorithm_name}"]
    complexity_bullets = plan.complexity_bullets or [f"• {plan.complexity_summary}"]
    tracked_vars = plan.tracked_variables or ["i", "j"]

    lines: List[str] = [
        "# coding=utf-8",
        "import json",
        "import warnings",
        "import numpy as np",
        "from manim import *",
        'warnings.filterwarnings("ignore", message="pkg_resources is deprecated.*", category=UserWarning)',
        "",
        "try:",
        "    from manim_voiceover import VoiceoverScene",
        "    from generation.tts.edge_service import EdgeTTSService",
        "except Exception:",
        "    class _SilentTracker:",
        "        duration = 0.4",
        "    class _SilentVO:",
        "        def __enter__(self):",
        "            return _SilentTracker()",
        "        def __exit__(self, exc_type, exc, tb):",
        "            return False",
        "    class VoiceoverScene(Scene):",
        "        def set_speech_service(self, *args, **kwargs): pass",
        "        def voiceover(self, text='', subcaption=None, **kwargs): return _SilentVO()",
        "        def add_subcaption(self, *args, **kwargs): pass",
        "    class EdgeTTSService:",
        "        def __init__(self, *args, **kwargs): pass",
        "",
        "from layout.runtime import LayoutContractSceneMixin",
        "from layout.narration_support import (",
        "    AlgoPaceNarrationMixin,",
        "    CodePointerController,",
        "    build_code_walkthrough_panel,",
        "    build_info_card,",
        "    build_variable_monitor_bar,",
        "    sanitize_font_for_text,",
        "    update_variable_monitor_anims,",
        ")",
        "",
        contract_block,
        "",
        f"ENTITY_MANIFEST = {json.dumps(entity_ids, ensure_ascii=False)}",
        f"BEAT_MANIFEST = {json.dumps(beat_ids, ensure_ascii=False)}",
        f"WALKTHROUGH_CODE = {json.dumps(walkthrough_lines, ensure_ascii=False)}",
        f"STRUCT_CODE = {json.dumps(struct_lines, ensure_ascii=False)}",
        f"STRUCT_FIELDS = {json.dumps(struct_fields, ensure_ascii=False)}",
        f"ANALOGY_BULLETS = {json.dumps(analogy_bullets, ensure_ascii=False)}",
        f"COMPLEXITY_BULLETS = {json.dumps(complexity_bullets, ensure_ascii=False)}",
        f"TRACKED_VARS = {json.dumps(tracked_vars, ensure_ascii=False)}",
        "",
        "",
        f"class {safe_cls}(AlgoPaceNarrationMixin, LayoutContractSceneMixin, VoiceoverScene):",
        f'    """Auto-scaffolded 5-phase codetest-grade lecture scene for {plan.algorithm_name}."""',
        "",
        "    LAYOUT_CONTRACT = LAYOUT_CONTRACT",
        "",
        "    def _build_primary_workspace(self, values):",
        "        var_bar, pill_bgs, val_mobs = build_variable_monitor_bar(TRACKED_VARS)",
        "        cells = VGroup(*[",
        "            VGroup(",
        "                RoundedRectangle(width=0.92, height=0.72, corner_radius=0.08, color='#60a5fa', fill_color='#172554', fill_opacity=1.0, stroke_width=2.2),",
        "                Text(str(v), font=sanitize_font_for_text(str(v), 'Consolas'), font_size=20, color=WHITE),",
        "            )",
        "            for v in values",
        "        ]).arrange(RIGHT, buff=0.12)",
        "        workspace = VGroup(var_bar, cells).arrange(DOWN, buff=0.35)",
        "        return workspace, cells, pill_bgs, val_mobs",
        "",
        "    def construct(self):",
        '        self.camera.background_color = "#0d1117"',
        "        self.init_layout_contract(LAYOUT_CONTRACT)",
        '        self.set_speech_service(EdgeTTSService(voice="zh-CN-YunxiNeural", rate="+15%", volume="+0%", pitch="+0Hz"))',
        '        self.add_brand_logo("resource/Pitcure/front.png", height=0.78, buff=0.06)',
        "        code_ctrl = None",
        "        pill_bgs, val_mobs = {}, {}",
        "        primary_cells = None",
    ]

    for beat in plan.beats:
        lines.append("")
        lines.append(f"        # <<< BEAT_START: {beat.beat_id} (phase={beat.phase}) >>>")
        lines.append(f"        self.begin_beat({beat.beat_index}, {beat.beat_id!r}, auto_evict=True)")

        if beat.phase in {"A_ANALOGY", "A_OPENING"}:
            lines.append(
                f"        title_mobj = Text({plan.algorithm_name!r}, font='Microsoft YaHei', font_size=28, color=WHITE, weight=BOLD)"
            )
            lines.append(
                "        self.mount('intro_title', title_mobj, zone_id='Z_TOP_BANNER', role='title', add_to_scene=False)"
            )
            lines.append(
                f"        analogy_card = build_info_card({(plan.analogy_title or plan.algorithm_name)!r}, ANALOGY_BULLETS)"
            )
            lines.append(
                "        self.mount('analogy_card', analogy_card, zone_id='Z_AUX_PANEL', role='aux_panel', add_to_scene=False)"
            )
            lines.append(
                f"        primary_ws, primary_cells, pill_bgs, val_mobs = self._build_primary_workspace({init_vals!r})"
            )
            lines.append(
                f"        self.mount({primary_id!r}, primary_ws, zone_id='Z_PRIMARY', role='primary_structure', add_to_scene=False)"
            )
            lines.append(
                f"        self.speak({beat.narration!r}, FadeIn(title_mobj), FadeIn(analogy_card), FadeIn(primary_ws), run_time=0.9)"
            )
        elif beat.phase == "B_STRUCT" and struct_entity is not None:
            lines.append("        for _rem in ['intro_title', 'analogy_card', " + repr(primary_id) + "]:")
            lines.append("            self.evict_entity(_rem)")
            lines.append(
                f"        b_struct = Text({beat.caption_text!r}, font='Microsoft YaHei', font_size=24, color='#8be9fd', weight=BOLD)"
            )
            lines.append(
                "        self.mount('banner_struct', b_struct, zone_id='Z_TOP_BANNER', role='step_caption', add_to_scene=False)"
            )
            lines.append(
                "        s_panel, s_lines, s_bg, s_gutter = build_code_walkthrough_panel(STRUCT_CODE, title_text='结构体与常量定义', font_size=13.5, line_buff=0.09)"
            )
            lines.append(
                "        self.mount('struct_card', s_panel, zone_id='Z_AUX_PANEL', role='code_panel', add_to_scene=False)"
            )
            lines.append(
                "        s_bullets = [f\"• {f.get('field', '')} [{f.get('type', '')}]: {f.get('desc', '')}\" for f in STRUCT_FIELDS] or ['• 核心数据结构定义']"
            )
            lines.append(
                "        s_diag = build_info_card('内存组成与字段职责', s_bullets, title_color='#5eead4', border_color='#10b981')"
            )
            lines.append(
                "        self.mount('struct_diagram', s_diag, zone_id='Z_PRIMARY', role='primary_structure', add_to_scene=False)"
            )
            lines.append(
                f"        self.speak({beat.narration!r}, FadeIn(b_struct), FadeIn(s_panel), FadeIn(s_diag), run_time=0.9)"
            )
        elif beat.phase == "B_INIT":
            for rem in beat.removed_entity_ids:
                lines.append(f"        self.evict_entity({rem!r})")
            lines.append("        init_anims = []")
            lines.append(
                f"        cap_init = Text({beat.caption_text!r}, font='Microsoft YaHei', font_size=23, color='#fde68a', weight=BOLD)"
            )
            lines.append(
                "        self.mount('step_caption_init', cap_init, zone_id='Z_TOP_BANNER', role='step_caption', add_to_scene=False)"
            )
            lines.append("        init_anims.append(FadeIn(cap_init))")
            if primary_id in beat.introduced_entity_ids:
                lines.append(
                    f"        primary_ws, primary_cells, pill_bgs, val_mobs = self._build_primary_workspace({init_vals!r})"
                )
                lines.append(
                    f"        self.mount({primary_id!r}, primary_ws, zone_id='Z_PRIMARY', role='primary_structure', add_to_scene=False)"
                )
                lines.append("        init_anims.append(FadeIn(primary_ws))")
            if code_entity is not None:
                lines.append(
                    "        code_panel, code_lines, code_bg, code_gutter = build_code_walkthrough_panel(WALKTHROUGH_CODE, title_text='核心算法代码', font_size=11.5, line_buff=0.058)"
                )
                lines.append(
                    "        self.mount('code_panel', code_panel, zone_id='Z_AUX_PANEL', role='code_panel', add_to_scene=False)"
                )
                lines.append(
                    "        code_ctrl = CodePointerController(self, code_lines, code_bg, code_gutter, parent_entity_id='code_panel')"
                )
                lines.append("        init_anims.append(FadeIn(code_panel))")
                if beat.highlight_code_line is not None:
                    lines.append(f"        init_anims.extend(code_ctrl.focus_lines({int(beat.highlight_code_line)}))")
            if output_entity is not None:
                lines.append(
                    f"        out_mobj = Text('输出/辅助序列: []', font='Microsoft YaHei', font_size=18, color='#fbbf24')"
                )
                lines.append(
                    f"        self.mount({output_entity.entity_id!r}, out_mobj, zone_id='Z_OUTPUT', role='output_row', add_to_scene=False)"
                )
                lines.append("        init_anims.append(FadeIn(out_mobj))")
            lines.append(f"        self.speak({beat.narration!r}, *init_anims, run_time=0.9)")
        elif beat.phase in {"C_MAIN_TRACE", "D_COMPLETION"}:
            lines.append("        step_anims = []")
            cap_eids = [
                eid
                for eid in beat.introduced_entity_ids
                if any(e.entity_id == eid and e.role == SemanticRole.STEP_CAPTION for e in plan.entities)
            ]
            for cid in cap_eids:
                lines.append(
                    f"        cap_{cid} = Text({beat.caption_text!r}, font='Microsoft YaHei', font_size=22, color='#80ed99', weight=BOLD)"
                )
                lines.append(
                    f"        self.mount({cid!r}, cap_{cid}, zone_id='Z_TOP_BANNER', role='step_caption', add_to_scene=False)"
                )
                lines.append(f"        step_anims.append(FadeIn(cap_{cid}))")
            if beat.highlight_code_line is not None:
                lines.append("        if code_ctrl is not None:")
                lines.append(
                    f"            step_anims.extend(code_ctrl.focus_lines({int(beat.highlight_code_line)}, secondary_indices={list(beat.highlight_secondary_lines)!r}))"
                )
            if beat.variable_updates:
                lines.append("        if pill_bgs and val_mobs:")
                lines.append(
                    f"            step_anims.extend(update_variable_monitor_anims(pill_bgs, val_mobs, {beat.variable_updates!r}))"
                )
            beat_swaps = [
                plan.trace.events[si]
                for si in beat.trace_step_indices
                if 0 <= si < len(plan.trace.events) and plan.trace.events[si].action == "swap"
            ]
            if beat_swaps:
                sw = beat_swaps[0]
                i_idx = int(sw.args.get("i", 0))
                j_idx = int(sw.args.get("j", 1))
                lines.append(f"        if primary_cells is not None and len(primary_cells) > max({i_idx}, {j_idx}):")
                lines.append(
                    f"            a1, a2 = self.corridor_swap(primary_cells[{i_idx}], primary_cells[{j_idx}], participant_ids=[{primary_id!r}])"
                )
                lines.append("            step_anims.extend([a1, a2])")
                lines.append(
                    f"            primary_cells.submobjects[{i_idx}], primary_cells.submobjects[{j_idx}] = primary_cells.submobjects[{j_idx}], primary_cells.submobjects[{i_idx}]"
                )
            lines.append(f"        self.speak({beat.narration!r}, *step_anims, run_time=0.85)")
        elif beat.phase == "E_COMPLEXITY":
            lines.append("        if code_ctrl is not None:")
            lines.append("            _clr = code_ctrl.clear()")
            lines.append("            if _clr: self.play(*_clr, run_time=0.25)")
            for rem in beat.removed_entity_ids:
                lines.append(f"        self.evict_entity({rem!r})")
            lines.append("        comp_anims = []")
            for cid in [
                eid
                for eid in beat.introduced_entity_ids
                if any(e.entity_id == eid and e.role == SemanticRole.STEP_CAPTION for e in plan.entities)
            ]:
                lines.append(
                    f"        cap_{cid} = Text({beat.caption_text!r}, font='Microsoft YaHei', font_size=23, color='#80ed99', weight=BOLD)"
                )
                lines.append(
                    f"        self.mount({cid!r}, cap_{cid}, zone_id='Z_TOP_BANNER', role='step_caption', add_to_scene=False)"
                )
                lines.append(f"        comp_anims.append(FadeIn(cap_{cid}))")
            lines.append(
                "        comp_card = build_info_card('时空复杂度与核心总结', COMPLEXITY_BULLETS, title_color='#80ed99', border_color='#34d399', bg_color='#10211a')"
            )
            lines.append(
                "        self.mount('complexity_card', comp_card, zone_id='Z_AUX_PANEL', role='complexity_card', add_to_scene=False)"
            )
            lines.append("        comp_anims.append(FadeIn(comp_card))")
            lines.append(f"        self.speak({beat.narration!r}, *comp_anims, run_time=0.95)")
            lines.append("        self.wait(0.6)")

        lines.append(f"        # <<< BEAT_END: {beat.beat_id} >>>")

    return "\n".join(lines) + "\n"


def build_scene_scaffold(
    plan: AlgorithmScriptPlan,
    contract: LayoutContract,
    class_name: str = "AlgorithmSpatiotemporalScene",
    use_voiceover: bool = False,
    lecture_mode: bool = False,
) -> str:
    """Compile a deterministic, runnable Manim scene skeleton grounded in Agent 1 & 2."""
    safe_cls = _sanitize_class_name(class_name)
    if lecture_mode or plan.lecture_mode:
        return _build_lecture_scaffold(plan=plan, contract=contract, safe_cls=safe_cls)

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
    """Concise, hard-contract system addendum injected into Agent 3 (ManimAgent / LectureCodegenAgent)."""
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

    lecture_rules = ""
    if plan.lecture_mode:
        lecture_rules = (
            "6. Codetest-Grade Narrated Lecture Rules (MANDATORY when lecture_mode=True):\n"
            "   - Inherit `(AlgoPaceNarrationMixin, LayoutContractSceneMixin, VoiceoverScene)`.\n"
            "   - Use `EdgeTTSService(voice='zh-CN-YunxiNeural', rate='+15%', volume='+0%', pitch='+0Hz')` and `self.add_brand_logo('resource/Pitcure/front.png')`.\n"
            "   - Narrate EVERY phase & code step with `self.speak(caption, *anims)` — NEVER produce a silent clip!\n"
            "   - Build ALL code panels using `build_code_walkthrough_panel(...)` + `CodePointerController` (color-only highlight + sliding yellow gutter triangle, zero blank-line collapse).\n"
            "   - Build ALL info/analogy/complexity cards using `build_info_card(...)` and live scalar monitors using `build_variable_monitor_bar(...)`.\n"
            "   - FONT SAFETY (HARD): NEVER pass Chinese/CJK characters to `Text(..., font='Consolas')`; always use `font='Microsoft YaHei'` or `sanitize_font_for_text(s, 'Consolas')`.\n"
            "   - NEVER pass empty/blank strings `Text('')` or `Text(' ')` into a `VGroup.arrange(DOWN)`.\n"
        )

    return (
        "\n=== SPATIOTEMPORAL LAYOUT CONTRACT (HARD CONSTRAINTS — AGENT 2) ===\n"
        "You MUST inherit from `LayoutContractSceneMixin` and obey the following contract:\n"
        f"1. Topology: {contract.topology}\n"
        f"2. Zones (strictly above subtitle safe zone y >= {contract.design_tokens.y_min:.2f}, top-right logo reserve={contract.design_tokens.top_banner_right_reserve:.2f}):\n"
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
        + lecture_rules
    )
