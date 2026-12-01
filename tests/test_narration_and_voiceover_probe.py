"""Tests for AlgoPace v0.3 codetest-grade narration, subtitle wrapping,
logo/code-left layout solver options, and VoiceoverScene dry-run probing.
"""

from __future__ import annotations

import pytest

from agents.layout_preset_agent import LayoutPresetAgent
from layout.design_tokens import DesignTokens
from layout.lifecycle import compute_entity_lifecycles, normalize_entity_ids
from layout.models import (
    AlgorithmScriptPlan,
    AlgorithmTrace,
    DataStructureSpec,
    EntitySpec,
    ScriptBeat,
    SemanticRole,
    StructureKind,
)
from layout.narration_support import caption_pages, spoken_algo_text


def test_spoken_algo_text_expands_cpp_and_complexity_cleanly():
    raw = "执行 ++i 后写入 G.arcs[i][j] = w，初始化为 ∞，总时间复杂度 O(n² + e·n)，空间 O(n²)。"
    spoken = spoken_algo_text(raw)
    assert "i加一" in spoken
    assert "arcs 第i行第j列" in spoken
    assert "无穷大" in spoken
    assert "大O括号恩的平方加e乘恩" in spoken
    assert "大O恩的平方" in spoken
    # Ensure identifier names are not redundantly duplicated
    assert "CreateUDN" in spoken_algo_text("本节讲解 CreateUDN 与 LocateVex。")
    assert "函数 函数" not in spoken_algo_text("辅助函数 LocateVex 用于查找顶点。")


def test_caption_pages_no_orphan_punctuation_and_intact_tokens():
    text = (
        "结构体 AMGraph 包含四个核心成员：一维字符数组 vexs 保存顶点名称；"
        "二维整型数组 G.arcs[i][j] 作为邻接矩阵保存边的权值；vexnum 与 arcnum 记录数量。"
    )
    pages = caption_pages(text, line_chars=24, lines_per_page=2)
    assert len(pages) >= 2
    for page in pages:
        lines = page.splitlines()
        assert 1 <= len(lines) <= 2
        for line in lines:
            assert line[0] not in "，。；：、！？,.;:!?"
    joined = "".join(p.replace("\n", "") for p in pages)
    assert "G.arcs[i][j]" in joined
    assert "AMGraph" in joined


def test_solver_supports_code_left_and_top_right_logo_reserve():
    tokens = DesignTokens(
        subtitle_safe_zone_height=1.35,
        top_banner_right_reserve=1.60,
        aux_panel_side="left",
        margin_x=0.26,
        margin_y=0.18,
    )
    entities = [
        EntitySpec(
            entity_id="banner_0",
            role=SemanticRole.TITLE,
            structure=DataStructureSpec(kind=StructureKind.TEXT, longest_text="邻接矩阵创建无向网 CreateUDN", font_size=28.0),
        ),
        EntitySpec(
            entity_id="code_panel",
            role=SemanticRole.CODE_PANEL,
            structure=DataStructureSpec(
                kind=StructureKind.CODE,
                code_lines=["int CreateUDN(AMGraph &G) {", "    cin >> G.vexnum;", "    return OK;", "}"],
                font_size=12.0,
            ),
        ),
        EntitySpec(
            entity_id="main_graph",
            role=SemanticRole.PRIMARY_STRUCTURE,
            structure=DataStructureSpec(kind=StructureKind.GRID, rows=4, cols=4),
        ),
        EntitySpec(
            entity_id="vexs_row",
            role=SemanticRole.OUTPUT_ROW,
            structure=DataStructureSpec(kind=StructureKind.ARRAY, count=4, longest_text="[0] A"),
        ),
    ]
    beats = [
        ScriptBeat(
            beat_index=0,
            beat_id="beat_00",
            phase="C_MAIN",
            narration="demo",
            introduced_entity_ids=[e.entity_id for e in entities],
            active_entity_ids=[e.entity_id for e in entities],
        )
    ]
    plan = AlgorithmScriptPlan(
        algorithm_name="CreateUDN",
        trace=AlgorithmTrace(algorithm_name="CreateUDN"),
        entities=entities,
        beats=beats,
    )
    plan = compute_entity_lifecycles(normalize_entity_ids(plan))
    agent2 = LayoutPresetAgent(tokens=tokens, enable_manim_probe=False, use_llm=False)
    contract = agent2.execute(plan)

    assert contract.satisfiable
    assert contract.topology == "left_code_right_main_bottom_output"
    top_box = contract.zones["Z_TOP_BANNER"].bbox
    aux_box = contract.zones["Z_AUX_PANEL"].bbox
    pri_box = contract.zones["Z_PRIMARY"].bbox
    out_box = contract.zones["Z_OUTPUT"].bbox

    # Top banner strictly clear of top-right logo reserve
    assert top_box.x_max <= tokens.x_max - tokens.top_banner_right_reserve + 0.05
    # Code panel strictly left of primary visual
    assert aux_box.x_max < pri_box.x_min
    # All zones strictly above y = -2.65 subtitle safe zone
    for zb in contract.zones.values():
        assert zb.bbox.y_min >= -2.65
    assert out_box.y_min >= -2.65
