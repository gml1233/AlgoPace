"""Agent 3 (General LLM CodeGen): Contract-Enforced Codetest-Grade Lecture Synthesizer.

Takes ANY arbitrary algorithm's Agent 1 `AlgorithmScriptPlan` (source code + real
`AlgorithmTrace` + 5-phase teaching beats) and Agent 2 `LayoutContract`, together
with the locked runnable `scaffold_code`, and uses the configured LLM (e.g. DeepSeek)
to generate a complete, algorithm-specific `VoiceoverScene` while enforcing:
  1. Preserved `LAYOUT_CONTRACT` parameter block & `# <<< BEAT_START: ... >>>` markers;
  2. Registered canonical `entity_id`s mounted via `self.mount(...)`;
  3. Zero CJK-in-Consolas font bugs and zero blank `Text(" ")` collapse pitfalls;
  4. Up to 2 automatic AST compliance self-repair passes before handing off to Agent 4.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from agents.base import BaseAgent
from layout.compliance_linter import check_contract_compliance
from layout.models import AlgorithmScriptPlan, LayoutContract
from layout.scaffolding import build_codegen_contract_prompt


def _extract_python_code(text: str) -> str:
    m = re.search(r"```(?:python)?\s*([\s\S]*?)```", text or "", flags=re.IGNORECASE)
    if m:
        return m.group(1).strip() + "\n"
    return (text or "").strip() + "\n"


class LectureCodegenAgent(BaseAgent):
    """General Agent 3 LLM synthesizer for any unseen algorithm under AlgoPace v0.4."""

    SYSTEM_PROMPT = (
        "You are Agent 3 (AlgoPace Contract-Enforced Manim Lecture Engineer).\n"
        "Given Agent 1's 5-phase `AlgorithmScriptPlan` (source code, real execution trace, "
        "narrations, code highlight lines, variable updates) and Agent 2's solved `LayoutContract`, "
        "upgrade the provided locked Manim `VoiceoverScene` scaffold into a vivid, pedagogical, "
        "`codetest`-grade Chinese algorithm lecture tailored specifically to this algorithm.\n\n"
        "HARD ENGINEERING RULES:\n"
        "1. Preserve the EXACT class name, `# <<< LAYOUT_CONTRACT_START >>> ... # <<< LAYOUT_CONTRACT_END >>>` "
        "   block, and EVERY `# <<< BEAT_START: ... >>>` marker.\n"
        "2. Build rich, domain-accurate Manim visualizations inside `Z_PRIMARY` (and `Z_OUTPUT` if present): "
        "   e.g. graphs with perimeter-to-perimeter edges and offset weight labels, 2D matrices/grids with row/col headers, "
        "   linked-list pointer arrows, trees with child edges, stacks/queues, or arrays with live value highlights.\n"
        "3. Use ONLY pure Manim primitives (`Text`, `Square`, `Circle`, `RoundedRectangle`, `Line`, `Arrow`, `Triangle`, "
        "   `VGroup`, `FadeIn`, `FadeOut`, `Create`, `ReplacementTransform`, `Indicate`, `MoveToTarget`) plus helpers from "
        "   `layout.narration_support` (`build_code_walkthrough_panel`, `CodePointerController`, `build_info_card`, "
        "   `build_variable_monitor_bar`, `update_variable_monitor_anims`, `sanitize_font_for_text`). "
        "   Do NOT use `MathTex`, `Tex`, or Manim's `Code(...)` class.\n"
        "4. Mount EVERY top-level entity via `self.mount(entity_id, mobj, zone_id=...)` using ONLY registered entity_ids "
        "   from `ENTITY_MANIFEST`. Never use hardcoded `.move_to([x, y, 0])` for top-level panels.\n"
        "5. Walk through EVERY code phase via `self.speak(narration, *anims)` + `code_ctrl.focus_lines(...)` + "
        "   `update_variable_monitor_anims(...)`.\n"
        "6. NEVER put Chinese characters inside `Text(..., font='Consolas')` — always use `font='Microsoft YaHei'` or "
        "   `sanitize_font_for_text(...)`, and NEVER create empty `Text('')` or `Text(' ')`.\n"
        "7. Return ONLY complete runnable Python code inside ```python ... ```."
    )

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        use_llm: bool = True,
        max_compliance_retries: int = 2,
    ) -> None:
        self.use_llm = bool(use_llm and api_key and base_url and model)
        self.max_compliance_retries = max_compliance_retries
        self.logger = logging.getLogger(self.__class__.__name__)
        if self.use_llm:
            super().__init__(api_key=api_key or "", base_url=base_url or "", model=model or "")
        else:
            self.total_tokens = 0
            self.prompt_tokens = 0
            self.completion_tokens = 0

    def execute(
        self,
        plan: AlgorithmScriptPlan,
        contract: LayoutContract,
        scaffold_code: str,
    ) -> str:
        """Synthesize rich algorithm-specific Manim lecture code, verified by AST compliance linter."""
        if not self.use_llm:
            return scaffold_code

        sys_prompt = self.SYSTEM_PROMPT + "\n" + build_codegen_contract_prompt(plan, contract)
        compact_plan = {
            "algorithm_name": plan.algorithm_name,
            "source_language": plan.source_language,
            "input_summary": plan.trace.input_summary,
            "tracked_variables": plan.tracked_variables,
            "struct_code_lines": plan.struct_code_lines,
            "struct_field_explanations": plan.struct_field_explanations,
            "walkthrough_code_lines": plan.walkthrough_code_lines,
            "analogy_title": plan.analogy_title,
            "analogy_bullets": plan.analogy_bullets,
            "complexity_bullets": plan.complexity_bullets,
            "trace_events": [ev.model_dump() for ev in plan.trace.events[:24]],
            "beats": [
                {
                    "beat_index": b.beat_index,
                    "beat_id": b.beat_id,
                    "phase": b.phase,
                    "caption_text": b.caption_text,
                    "narration": b.narration,
                    "highlight_code_line": b.highlight_code_line,
                    "variable_updates": b.variable_updates,
                    "introduced_entity_ids": b.introduced_entity_ids,
                    "removed_entity_ids": b.removed_entity_ids,
                }
                for b in plan.beats
            ],
        }
        user_msg = (
            f"Algorithm Blueprint (JSON):\n```json\n{json.dumps(compact_plan, ensure_ascii=False, indent=2)}\n```\n\n"
            f"Locked Runnable Scaffold (upgrade visuals & step-by-step code walkthrough while keeping ALL markers & entity_ids):\n"
            f"```python\n{scaffold_code}\n```"
        )

        try:
            raw_resp = self._call_llm(
                system_prompt=sys_prompt,
                user_message=user_msg,
                temperature=0.25,
                max_retries=2,
            )
            candidate = _extract_python_code(raw_resp)
        except Exception as exc:
            self.logger.warning("Agent 3 LectureCodegen LLM failed; falling back to locked scaffold: %s", exc)
            return scaffold_code

        # AST compliance & font/blank-line self-check loop (up to max_compliance_retries)
        for attempt in range(self.max_compliance_retries + 1):
            report = check_contract_compliance(candidate, plan=plan, contract=contract)
            if report.passed:
                return candidate
            if attempt == self.max_compliance_retries:
                self.logger.warning(
                    "Agent 3 LLM code still had %d compliance errors after %d retries; returning candidate for Agent 4 repair.",
                    len(report.error_messages()),
                    attempt,
                )
                return candidate if not any(i.code == "SYNTAX_ERROR" for i in report.issues) else scaffold_code

            fix_msg = (
                "Fix ONLY these AST Contract Compliance errors in your generated scene code:\n"
                + "\n".join(f"- {m}" for m in report.error_messages()[:10])
                + f"\n\nCurrent Code:\n```python\n{candidate}\n```\nReturn ONLY fixed Python inside ```python ... ```."
            )
            try:
                fixed_raw = self._call_llm(
                    system_prompt=sys_prompt,
                    user_message=fix_msg,
                    temperature=0.1,
                    max_retries=1,
                )
                candidate = _extract_python_code(fixed_raw)
            except Exception as exc:
                self.logger.warning("Agent 3 compliance retry %d failed: %s", attempt + 1, exc)
                return candidate if not any(i.code == "SYNTAX_ERROR" for i in report.issues) else scaffold_code

        return candidate
