"""End-to-end tests for Agents 1-3, Beat-driven ScenePlan compilation, and Manim BeatValidator."""

from __future__ import annotations

from agents.algorithm_analyzer import AlgorithmAnalysisAgent
from agents.explanation_planner import (
    AlgorithmExplanationAgent,
    build_concept_analysis_from_tables,
    build_scene_plan_from_beats,
)
from agents.manim_agent import ManimAgent
from agents.step_segmenter import AlgorithmStepAgent
from tools.beat_validator import validate_manim_against_beats


FIND_MAX_CODE = """
def find_max(a):
    best = a[0]
    i = 1
    while i < len(a):
        if a[i] > best:
            best = a[i]
        i += 1
    return best
""".strip()


LINKED_LIST_INSERT_CODE = """
class ListNode:
    def __init__(self, val, nxt=None):
        self.val = val
        self.next = nxt

def build_list(values):
    head = None
    for v in reversed(values):
        head = ListNode(v, head)
    return head

def insert_after(head, target_val, new_val):
    p = head
    while p is not None:
        if p.val == target_val:
            s = ListNode(new_val)
            s.next = p.next
            p.next = s
            return head
        p = p.next
    return head
""".strip()


def test_full_three_agent_offline_pipeline_find_max():
    a1 = AlgorithmAnalysisAgent()
    a2 = AlgorithmStepAgent()
    a3 = AlgorithmExplanationAgent()

    analysis = a1.execute("查找数组最大值", FIND_MAX_CODE, "[3, 7, 5]", offline=True)
    steps = a2.execute(analysis, target_language="Chinese", offline=True)
    explanation = a3.execute(
        analysis, steps, duration_limit_sec=90.0, target_language="Chinese", offline=True
    )

    assert len(steps.steps) >= 4
    # Must detect the branch contrast step where 5 > 7 is False and skips best = a[i]
    contrast_steps = [s for s in steps.steps if s.pacing_hint == "CONTRAST"]
    assert len(contrast_steps) == 1
    assert len(contrast_steps[0].skipped_code_ids) >= 1

    # Explanation table produces ordered Beats linked to valid lines and trace IDs
    assert len(explanation.beats) >= 4
    for beat in explanation.beats:
        assert beat.narration.strip()
        assert len(beat.trace_ids) >= 1
        assert len(beat.highlight_lines) >= 1

    concept = build_concept_analysis_from_tables(analysis, steps, explanation)
    assert concept.main_concept == "查找数组最大值"
    assert len(concept.sub_concepts) == len(steps.steps)

    scene_plan = build_scene_plan_from_beats(analysis, explanation)
    assert scene_plan.id == "algorithm_full"
    beat_actions = [a for a in scene_plan.actions if a.action_type == "beat_step"]
    assert len(beat_actions) == len(explanation.beats)


def test_linked_list_insert_generates_distinct_relink_beats():
    a1 = AlgorithmAnalysisAgent()
    a2 = AlgorithmStepAgent()
    a3 = AlgorithmExplanationAgent()

    analysis = a1.execute(
        "单链表插入",
        LINKED_LIST_INSERT_CODE,
        "head = build_list([1, 2, 3]); target_val = 2; new_val = 99",
        offline=True,
    )
    steps = a2.execute(analysis, target_language="Chinese", offline=True)
    explanation = a3.execute(
        analysis, steps, duration_limit_sec=90.0, target_language="Chinese", offline=True
    )

    relink_beats = [
        b for b in explanation.beats if any(op.op == "link_pointer" for op in b.visual_ops)
    ]
    # s.next = p.next and p.next = s must be separate Beats with distinct highlighted lines
    assert len(relink_beats) == 2
    assert relink_beats[0].highlight_lines != relink_beats[1].highlight_lines
    assert relink_beats[0].teaching_intent == "CODE_LOGIC_WHY"
    assert relink_beats[1].teaching_intent == "CODE_LOGIC_WHY"


def test_tight_duration_triggers_fast_forward_merge():
    a1 = AlgorithmAnalysisAgent()
    a2 = AlgorithmStepAgent()
    a3 = AlgorithmExplanationAgent()

    # Many repetitive False branches after first element 10
    analysis = a1.execute("查找数组最大值", FIND_MAX_CODE, "[10, 1, 2, 3, 4, 5, 6]", offline=True)
    steps = a2.execute(analysis, target_language="Chinese", offline=True)
    explanation = a3.execute(
        analysis, steps, duration_limit_sec=35.0, target_language="Chinese", offline=True
    )

    ff_beats = [b for b in explanation.beats if b.pacing_mode == "FAST_FORWARD"]
    assert len(ff_beats) >= 1
    assert any(len(b.step_ids) > 1 for b in ff_beats)


def test_agent2_grounding_strips_hallucinated_skipped_updates():
    a1 = AlgorithmAnalysisAgent()
    a2 = AlgorithmStepAgent()

    analysis = a1.execute("查找数组最大值", FIND_MAX_CODE, "[3, 7, 5]", offline=True)
    # Find the False branch event for `a[i] > best`
    c2_el = next(e for e in analysis.code_elements.elements if e.code == "a[i] > best")
    u3_el = next(e for e in analysis.code_elements.elements if e.code == "best = a[i]")
    false_ev = next(
        ev for ev in analysis.execution_trace.events if ev.code_id == c2_el.id and ev.condition_value is False
    )

    # Simulate an LLM erroneously claiming U3 executed during the False-branch event
    fake_llm_resp = {
        "step_types": ["处理一个元素"],
        "steps": [
            {
                "step_id": "Step 1",
                "step_index": 1,
                "phase": "主循环",
                "step_type": "处理一个元素",
                "trace_ids": [false_ev.event_id],
                "executed_update_ids": [u3_el.id],  # Hallucination!
                "skipped_code_ids": [],
                "branch_outcomes": {c2_el.id: True},  # Hallucination!
            }
        ],
    }

    grounded = a2._ground_and_validate_steps(fake_llm_resp, analysis)
    st = grounded.steps[0]
    assert u3_el.id not in st.executed_update_ids
    assert st.branch_outcomes[c2_el.id] is False


def test_beat_validator_passes_compliant_code_and_catches_violations():
    a1 = AlgorithmAnalysisAgent()
    a2 = AlgorithmStepAgent()
    a3 = AlgorithmExplanationAgent()

    analysis = a1.execute("查找数组最大值", FIND_MAX_CODE, "[3, 7, 5]", offline=True)
    steps = a2.execute(analysis, target_language="Chinese", offline=True)
    explanation = a3.execute(
        analysis, steps, duration_limit_sec=90.0, target_language="Chinese", offline=True
    )

    # Build compliant Manim scene matching every Beat
    method_lines = [
        "from manim import *",
        "from manim_voiceover import VoiceoverScene",
        "",
        "class FindMaxScene(VoiceoverScene):",
        "    def highlight_code_line(self, line_no):",
        "        pass",
        "",
        "    def construct(self):",
        "        self.step_1_run()",
        "",
        "    def step_1_run(self):",
    ]
    for beat in explanation.beats:
        line_no = beat.highlight_lines[0]
        safe_text = beat.narration.replace('"', '\\"')
        method_lines.extend(
            [
                f"        # Beat {beat.beat_id} | Lines: {beat.highlight_lines}",
                f'        with self.voiceover(text="{safe_text}") as tracker:',
                f"            self.highlight_code_line({line_no})",
                "            self.wait(tracker.duration)",
            ]
        )
    compliant_code = "\n".join(method_lines)

    ok_report = validate_manim_against_beats(compliant_code, explanation)
    assert ok_report.passed is True
    assert ok_report.matched_beats == len(explanation.beats)

    # Now break the code: drop the last Beat and highlight a wrong line on Beat 1
    broken_lines = [
        "from manim import *",
        "from manim_voiceover import VoiceoverScene",
        "",
        "class FindMaxScene(VoiceoverScene):",
        "    def construct(self):",
        f"        # Beat {explanation.beats[0].beat_id}",
        f'        with self.voiceover(text="{explanation.beats[0].narration}") as tracker:',
        "            self.highlight_code_line(999)",
        "            self.wait(tracker.duration)",
    ]
    broken_code = "\n".join(broken_lines)
    bad_report = validate_manim_against_beats(broken_code, explanation)
    assert bad_report.passed is False
    codes = {i.code for i in bad_report.issues}
    assert "MISSING_VOICEOVER_BLOCKS" in codes
    assert "WRONG_CODE_HIGHLIGHT_LINE" in codes


def test_manim_agent_beat_contract_prompt_injection(tmp_path):
    a1 = AlgorithmAnalysisAgent()
    a2 = AlgorithmStepAgent()
    a3 = AlgorithmExplanationAgent()

    analysis = a1.execute("查找数组最大值", FIND_MAX_CODE, "[3, 7, 5]", offline=True)
    steps = a2.execute(analysis, target_language="Chinese", offline=True)
    explanation = a3.execute(
        analysis, steps, duration_limit_sec=90.0, target_language="Chinese", offline=True
    )

    agent = ManimAgent(api_key="dummy", base_url="http://localhost", model="dummy", output_dir=tmp_path)
    section = agent._build_beat_codegen_contract_section(analysis, explanation)
    assert "EXECUTION-GROUNDED BEAT CODEGEN CONTRACT" in section
    assert "highlight_code_line" in section
    assert explanation.beats[0].beat_id in section
