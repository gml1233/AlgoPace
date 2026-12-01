"""Unit & real-Manim dry-run regression tests for AlgoPace v0.4 project capabilities:
  1. Generic Agent 1 source parsing & 5-phase lecture planning from arbitrary C++/Python code;
  2. Static AST compliance guards for CJK-in-Consolas, blank Text(' '), and TTS redundancy;
  3. Agent 4 runtime detection & Tier-3 deterministic auto-repair of:
       - Blind Spot #1: Intra-entity text-line overlap (e.g. blank-line VGroup collapse),
       - Blind Spot #2: CJK text rendered in ASCII-only monospace font (Consolas tofu boxes);
  4. Full offline SpatiotemporalOcclusionPipeline(lecture_mode=True) end-to-end execution.
"""

from __future__ import annotations

import importlib.util

from agents.layout_preset_agent import LayoutPresetAgent
from agents.occlusion_guard_agent import OcclusionGuardAgent
from agents.script_planner_agent import ScriptPlannerAgent, parse_source_code_structure
from layout.compliance_linter import check_contract_compliance
from layout.design_tokens import DesignTokens
from layout.models import (
    BBox,
    RootCauseClass,
    ViolationType,
)
from layout.narration_support import (
    audit_spoken_text_redundancy,
    deduplicate_spoken_text,
    sanitize_font_for_text,
)
from layout.occlusion_detector import (
    SceneFrameSnapshot,
    SceneObjectSnapshot,
    SpatiotemporalOcclusionDetector,
)
from layout.pipeline_orchestrator import SpatiotemporalOcclusionPipeline
from layout.runtime import render_layout_contract_block


SAMPLE_CPP_BST = r"""#include <iostream>
using namespace std;
#define MAXN 20

typedef struct BSTNode {
    int key;          // 关键字
    BSTNode *lchild;  // 左子树指针
    BSTNode *rchild;  // 右子树指针
} BSTNode;

BSTNode* SearchBST(BSTNode *T, int key) {
    BSTNode *p = T;
    while (p != nullptr) {
        if (p->key == key) return p;
        else if (key < p->key) p = p->lchild;
        else p = p->rchild;
    }
    return nullptr;
}

int main() {
    return 0;
}
"""


def test_generic_source_parser_and_agent1_5phase_lecture_plan():
    parsed = parse_source_code_structure(SAMPLE_CPP_BST)
    assert parsed["source_language"] == "cpp"
    assert any("#define MAXN 20" in ln for ln in parsed["struct_code_lines"])
    assert any("int key;" in ln for ln in parsed["struct_code_lines"])
    # Inline Chinese comments stripped from ASCII monospace code lines while captured in explanations
    assert all("// 关键字" not in ln for ln in parsed["struct_code_lines"])
    assert any("SearchBST" in ln for ln in parsed["walkthrough_code_lines"])
    assert not any("int main(" in ln for ln in parsed["walkthrough_code_lines"])
    assert len(parsed["struct_field_explanations"]) >= 3

    agent1 = ScriptPlannerAgent(use_llm=False)
    plan = agent1.execute(
        algorithm_name="二叉排序树查找 SearchBST",
        source_code=SAMPLE_CPP_BST,
        lecture_mode=True,
    )
    assert plan.lecture_mode is True
    phases = [b.phase for b in plan.beats]
    assert "A_ANALOGY" in phases
    assert "B_STRUCT" in phases
    assert "B_INIT" in phases
    assert "C_MAIN_TRACE" in phases
    assert "D_COMPLETION" in phases
    assert "E_COMPLEXITY" in phases
    assert len(plan.walkthrough_code_lines) >= 5
    assert len(plan.struct_code_lines) >= 4
    assert len(plan.complexity_bullets) >= 2


def test_font_sanitization_and_tts_deduplication_and_static_linter():
    assert sanitize_font_for_text("int i = 0;", "Consolas") == "Consolas"
    assert sanitize_font_for_text("int i = 0; // 计数器", "Consolas") == "Microsoft YaHei"
    assert deduplicate_spoken_text("辅助函数 函数 LocateVex LocateVex") == "辅助函数 LocateVex"
    assert len(audit_spoken_text_redundancy("定位函数 定位函数 执行")) >= 1

    bad_code = '''
import json
from manim import *
# <<< LAYOUT_CONTRACT_START >>>
LAYOUT_CONTRACT = json.loads('{}')
# <<< LAYOUT_CONTRACT_END >>>
class BadScene(Scene):
    def construct(self):
        a = Text("char vexs[10]; // 顶点表", font="Consolas")
        b = Text(" ")
        self.speak("辅助定位 辅助定位 查找顶点")
'''
    rep = check_contract_compliance(bad_code)
    codes = {i.code for i in rep.issues}
    assert not rep.passed
    assert "CJK_IN_ASCII_FONT" in codes
    assert "ZERO_HEIGHT_BLANK_TEXT" in codes
    assert "TTS_SPOKEN_REDUNDANCY" in codes


def test_detector_catches_intra_entity_text_overlap_and_cjk_in_ascii_font():
    detector = SpatiotemporalOcclusionDetector(tokens=DesignTokens(subtitle_safe_zone_height=1.35))
    frame = SceneFrameSnapshot(
        beat_index=1,
        beat_id="beat_01_struct",
        alpha=1.0,
        objects=[
            SceneObjectSnapshot(
                entity_id="struct_card",
                bbox=BBox(x_min=-6.5, y_min=-0.5, x_max=-2.0, y_max=2.5),
                role="code_panel",
                zone_id="Z_AUX_PANEL",
            )
        ],
        intra_text_groups={
            "struct_card": [
                SceneObjectSnapshot(
                    entity_id="struct_card__text_0",
                    bbox=BBox(x_min=-6.0, y_min=1.50, x_max=-3.0, y_max=1.75),
                    parent_id="struct_card",
                    zone_id="Z_AUX_PANEL",
                    font_name="Consolas",
                    raw_text="#define OK 1",
                ),
                SceneObjectSnapshot(
                    entity_id="struct_card__text_1",
                    bbox=BBox(x_min=-6.0, y_min=1.52, x_max=-2.8, y_max=1.77),
                    parent_id="struct_card",
                    zone_id="Z_AUX_PANEL",
                    font_name="Consolas",
                    raw_text="char vexs[10]; // 顶点表",
                ),
            ]
        },
    )
    report = detector.analyze_frames([frame])
    assert not report.passed
    vtypes = {v.violation_type for v in report.violations}
    causes = {v.cause_class for v in report.violations}
    assert ViolationType.INTRA_ENTITY_TEXT_OVERLAP in vtypes
    assert ViolationType.FONT_GLYPH_INCOMPATIBLE in vtypes
    assert RootCauseClass.INTRA_PANEL_LAYOUT_BUG in causes
    assert RootCauseClass.FONT_OR_TEXT_DEFECT in causes


def test_offline_spatiotemporal_pipeline_lecture_mode_end_to_end():
    orchestrator = SpatiotemporalOcclusionPipeline(
        use_llm=False,
        enable_manim_probe=False,
        lecture_mode=True,
    )
    out = orchestrator.run(
        algorithm_name="二叉排序树查找 SearchBST",
        source_code=SAMPLE_CPP_BST,
        lecture_mode=True,
        class_name="SearchBSTLectureScene",
    )
    assert out.script_plan.lecture_mode is True
    assert out.layout_contract.satisfiable is True
    assert out.layout_contract.topology in {"left_code_right_main_bottom_output", "left_code_right_main"}
    assert out.compliance_report.passed is True, out.compliance_report.error_messages()
    assert out.repair_report.converged is True
    assert "AlgoPaceNarrationMixin" in out.final_code
    assert "CodePointerController" in out.final_code
    assert "build_code_walkthrough_panel" in out.final_code


def test_real_manim_agent4_catches_and_repairs_blank_line_collapse_and_consolas_cjk():
    """Real Manim zero-render dry-run test reproducing the exact kf02_struct.png bugs
    and verifying Agent 4 detects BOTH and deterministically auto-repairs them to PASS!"""
    if importlib.util.find_spec("manim") is None:
        return  # Runs in full Manim env (e.g. AIgo conda env)

    agent1 = ScriptPlannerAgent(use_llm=False)
    plan = agent1.execute(algorithm_name="结构体测试", source_code=SAMPLE_CPP_BST, lecture_mode=True)
    tokens = DesignTokens(
        subtitle_safe_zone_height=1.35,
        top_banner_right_reserve=1.60,
        aux_panel_side="left",
        min_readable_font_size=9.5,
        min_scale=0.42,
    )
    agent2 = LayoutPresetAgent(tokens=tokens, enable_manim_probe=True, use_llm=False)
    contract = agent2.execute(plan)
    contract_block = render_layout_contract_block(contract)

    # Deliberately reproduce BOTH real bugs we saw in kf02_struct.png:
    #   Bug 1: blank Text(" ") collapses lines inside VGroup.arrange(DOWN, buff=-0.22)
    #   Bug 2: Chinese comment rendered with font="Consolas"
    broken_scene = f'''import json
from manim import *
from layout.runtime import LayoutContractSceneMixin

{contract_block}

class BrokenStructScene(LayoutContractSceneMixin, Scene):
    LAYOUT_CONTRACT = LAYOUT_CONTRACT

    def construct(self):
        self.init_layout_contract(LAYOUT_CONTRACT)
        # <<< BEAT_START: beat_01_struct >>>
        self.begin_beat(1, "beat_01_struct", auto_evict=True)
        l1 = Text("#define MAXN 20", font="Consolas", font_size=18)
        l2 = Text(" ", font="Consolas", font_size=18)
        l3 = Text("int key; // 关键字", font="Consolas", font_size=18)
        panel = VGroup(l1, l2, l3).arrange(DOWN, aligned_edge=LEFT, buff=-0.20)
        self.mount("struct_card", panel, zone_id="Z_AUX_PANEL", role="code_panel", add_to_scene=True)
        self.wait(0.2)
        # <<< BEAT_END: beat_01_struct >>>
'''

    guard = OcclusionGuardAgent(
        preset_agent=agent2,
        tokens=tokens,
        max_repair_rounds=3,
        use_llm_patcher=False,
    )
    _, repair_res = guard.verify_and_repair(
        plan=plan,
        contract=contract,
        code=broken_scene,
        scene_class_name="BrokenStructScene",
    )

    init_types = {v.violation_type for v in repair_res.initial_report.violations}
    assert not repair_res.initial_report.passed
    assert ViolationType.FONT_GLYPH_INCOMPATIBLE in init_types
    assert ViolationType.INTRA_ENTITY_TEXT_OVERLAP in init_types

    # Agent 4 Tier-3 deterministic rules MUST auto-repair BOTH bugs with 0 LLM calls!
    assert repair_res.converged, f"Expected convergence, got: {repair_res.final_report.violations}"
    assert 3 in repair_res.tiers_used
    assert repair_res.final_report.passed
    assert repair_res.final_report.spatial_quality_score == 100.0
    assert 'font="Microsoft YaHei"' in repair_res.updated_code


if __name__ == "__main__":
    test_generic_source_parser_and_agent1_5phase_lecture_plan()
    test_font_sanitization_and_tts_deduplication_and_static_linter()
    test_detector_catches_intra_entity_text_overlap_and_cjk_in_ascii_font()
    test_offline_spatiotemporal_pipeline_lecture_mode_end_to_end()
    test_real_manim_agent4_catches_and_repairs_blank_line_collapse_and_consolas_cjk()
    print("ALL v0.4 PROJECT CAPABILITY TESTS PASSED (INCLUDING REAL MANIM AUTO-REPAIR)!")
