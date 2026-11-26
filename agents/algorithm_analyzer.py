"""Agent 1: Algorithm Analysis Agent (AST semantic enrichment + targeted sandbox execution).

Architecture Decoupling:
  1. Static AST analyzer extracts exact line numbers and candidate V/C/U/F IDs.
  2. Agent 1 (LLM) reads ONLY source code + AST candidates to explain semantic roles,
     core idea, invariants, and decide the targeted instrumentation checklist (`watch`).
  3. Sandbox execution tracer runs the user's test case strictly against that checklist
     to deterministically emit Table 2 (100% factual runtime states, zero LLM hallucination).
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from agents.algorithm_models import AlgorithmAnalysisTable, CodeElementTable
from agents.base import BaseAgent
from tools.ast_analyzer import (
    ASTAnalysisReport,
    analyze_python_code,
    build_default_code_element_table,
)
from tools.execution_tracer import trace_algorithm_execution


class AlgorithmAnalysisAgent(BaseAgent):
    """Agent 1: Produces Table 1 (semantic code elements + manifest) and Table 2 (deterministic trace)."""

    SYSTEM_PROMPT = """You are the Algorithm Analysis Agent (Agent 1) in an execution-grounded algorithm teaching video pipeline.

YOUR ROLE
Given an algorithm name, line-numbered source code, and static AST candidate elements (with fixed IDs V*, C*, U*, F* and exact line numbers):
1. Identify the algorithm's `core_idea` (1-2 concise sentences) and key `invariants` (loop or data-structure invariants).
2. For each AST candidate element, write a clear, pedagogical `role` explaining what it represents or why this statement matters in the algorithm.
3. Decide `watch` (boolean) for the **targeted instrumentation checklist**:
   - Set `watch: true` for input variables, key state variables, core loop/branch conditions, meaningful initializations/updates, and entry/recursive functions.
   - Set `watch: false` for trivial boilerplate / redundant auxiliary variables (e.g., `n = len(a)` or temporary debug prints) so the runtime trace stays clean and focused.
   - You may refine variable `kind` between `input_var`, `key_var`, and `aux_var`, but DO NOT invent new IDs or alter line numbers.

LANGUAGE DIRECTIVE
Write `core_idea`, `invariants`, and every `role` in {target_language}.

STRICT JSON OUTPUT FORMAT
Return ONLY valid JSON:
{{
  "core_idea": "string",
  "invariants": ["string"],
  "elements": [
    {{
      "id": "V1",
      "kind": "input_var",
      "role": "string",
      "watch": true
    }}
  ]
}}
"""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "",
        model: str = "",
        reasoning_tokens: Optional[float] = None,
        reasoning_effort: Optional[str] = None,
        temperature: float = 0.2,
    ):
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            model=model,
            reasoning_tokens=reasoning_tokens,
            reasoning_effort=reasoning_effort,
        )
        self.temperature = temperature

    def _enrich_code_table_with_llm(
        self,
        ast_report: ASTAnalysisReport,
        baseline: CodeElementTable,
        target_language: str,
    ) -> CodeElementTable:
        candidates_payload = [
            {
                "id": el.id,
                "kind": el.kind,
                "line": el.line,
                "code": el.code,
                "name": el.name,
                "reads": el.reads,
                "writes": el.writes,
                "default_watch": el.watch,
            }
            for el in baseline.elements
        ]
        user_msg = (
            f"Algorithm Name: {ast_report.algorithm_name}\n"
            f"Entry Function: {ast_report.entry_function}\n\n"
            f"Line-Numbered Source Code:\n```python\n{ast_report.line_numbered_code}\n```\n\n"
            f"Static AST Candidate Elements:\n"
            f"{json.dumps(candidates_payload, ensure_ascii=False, indent=2)}"
        )

        resp = self._call_llm_structured(
            system_prompt=self.SYSTEM_PROMPT.format(target_language=target_language),
            user_message=user_msg,
            temperature=self.temperature,
            max_retries=2,
        )

        updates_by_id: Dict[str, Dict[str, Any]] = {}
        for item in resp.get("elements", []) or []:
            if isinstance(item, dict) and item.get("id"):
                updates_by_id[str(item["id"])] = item

        merged_elements = []
        valid_var_kinds = {"input_var", "key_var", "aux_var"}
        for el in baseline.elements:
            upd = updates_by_id.get(el.id)
            if not upd:
                merged_elements.append(el)
                continue
            new_kind = el.kind
            if el.kind in valid_var_kinds and upd.get("kind") in valid_var_kinds:
                new_kind = upd["kind"]
            new_role = str(upd.get("role") or el.role).strip() or el.role
            new_watch = bool(upd["watch"]) if "watch" in upd else el.watch
            merged_elements.append(
                el.model_copy(
                    update={
                        "kind": new_kind,
                        "role": new_role,
                        "watch": new_watch,
                    }
                )
            )

        core_idea = str(resp.get("core_idea") or baseline.core_idea).strip() or baseline.core_idea
        invariants = [str(x).strip() for x in (resp.get("invariants") or []) if str(x).strip()]

        return baseline.model_copy(
            update={
                "core_idea": core_idea,
                "invariants": invariants,
                "elements": merged_elements,
            }
        )

    def execute(
        self,
        algorithm_name: str,
        source_code: str,
        input_case: Any,
        *,
        target_language: str = "Chinese",
        max_steps: int = 300,
        timeout_sec: float = 3.0,
        offline: bool = False,
    ) -> AlgorithmAnalysisTable:
        """Run AST analysis -> Agent 1 semantic table -> deterministic sandbox tracer."""
        ast_report = analyze_python_code(source_code, algorithm_name=algorithm_name)
        code_table = build_default_code_element_table(ast_report)

        if not offline and self.api_key and self.model:
            try:
                code_table = self._enrich_code_table_with_llm(
                    ast_report=ast_report,
                    baseline=code_table,
                    target_language=target_language,
                )
            except Exception as exc:
                self.logger.warning(
                    "Agent 1 LLM semantic enrichment failed; using deterministic AST baseline: %s",
                    exc,
                )

        trace_table = trace_algorithm_execution(
            source_code=source_code,
            code_table=code_table,
            input_case=input_case,
            max_steps=max_steps,
            timeout_sec=timeout_sec,
        )

        return AlgorithmAnalysisTable(
            code_elements=code_table,
            execution_trace=trace_table,
        )
