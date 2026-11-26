"""Static AST contract validator verifying generated Manim code adheres to Table 4 Beats."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from agents.algorithm_models import AlgorithmExplanationTable


@dataclass
class BeatValidationIssue:
    severity: str  # "error" | "warning"
    code: str
    beat_id: Optional[str]
    message: str


@dataclass
class BeatValidationReport:
    passed: bool
    total_beats: int
    matched_beats: int
    voiceover_count: int
    issues: List[BeatValidationIssue] = field(default_factory=list)

    def format_for_llm(self) -> str:
        if not self.issues:
            return "All Beat contract checks passed."
        lines = [
            f"Beat Contract Validation: {self.matched_beats}/{self.total_beats} beats matched "
            f"(voiceover blocks found: {self.voiceover_count})."
        ]
        for issue in self.issues:
            tag = f"[{issue.severity.upper()}][{issue.code}]"
            bid = f" ({issue.beat_id})" if issue.beat_id else ""
            lines.append(f"- {tag}{bid} {issue.message}")
        return "\n".join(lines)


def _normalize_text(text: str) -> str:
    return re.sub(r"[\s，。！？、；：,.!?;:'\"`“”‘’()（）\[\]【】]+", "", text or "").lower()


def _extract_str_constant(node: ast.AST, str_vars: Dict[str, str]) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in str_vars:
        return str_vars[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _extract_str_constant(node.left, str_vars)
        right = _extract_str_constant(node.right, str_vars)
        if left is not None and right is not None:
            return left + right
    return None


def _extract_int_args(call: ast.Call) -> Set[int]:
    found: Set[int] = set()
    all_nodes: List[ast.AST] = list(call.args) + [kw.value for kw in call.keywords]
    for node in all_nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            found.add(int(node.value))
        elif isinstance(node, (ast.List, ast.Tuple)):
            for elt in node.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, int):
                    found.add(int(elt.value))
    return found


def _extract_voiceover_blocks(code: str) -> Tuple[List[Dict[str, object]], List[str]]:
    """Parse Manim Python code and extract every `with self.voiceover(...)` block + metadata."""
    tree = ast.parse(code)
    source_lines = code.splitlines()
    blocks: List[Dict[str, object]] = []
    step_methods: List[str] = []

    str_vars: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            val = _extract_str_constant(node.value, str_vars)
            if val is not None:
                str_vars[node.targets[0].id] = val
        elif isinstance(node, ast.FunctionDef) and node.name.startswith("step_"):
            step_methods.append(node.name)

    # Walk in source order
    for node in ast.walk(tree):
        if not isinstance(node, ast.With):
            continue
        for item in node.items:
            call = item.context_expr
            if not isinstance(call, ast.Call):
                continue
            func = call.func
            is_voiceover = (
                isinstance(func, ast.Attribute) and func.attr == "voiceover"
            ) or (isinstance(func, ast.Name) and func.id == "voiceover")
            if not is_voiceover:
                continue

            text_val: Optional[str] = None
            if call.args:
                text_val = _extract_str_constant(call.args[0], str_vars)
            for kw in call.keywords:
                if kw.arg == "text":
                    text_val = _extract_str_constant(kw.value, str_vars)

            # Inspect highlighted code lines inside this voiceover block
            highlighted_lines: Set[int] = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                    attr_low = sub.func.attr.lower()
                    if "code" in attr_low and ("line" in attr_low or "highlight" in attr_low):
                        highlighted_lines.update(_extract_int_args(sub))

            # Check nearby comments (up to 3 lines above) for `# Beat B...` markers
            start_idx = max(0, node.lineno - 4)
            nearby = "\n".join(source_lines[start_idx : node.lineno])
            beat_markers = re.findall(r"\bB\d+\.\d+\b", nearby)

            blocks.append(
                {
                    "lineno": node.lineno,
                    "text": text_val or "",
                    "norm_text": _normalize_text(text_val or ""),
                    "highlighted_lines": highlighted_lines,
                    "beat_markers": beat_markers,
                }
            )

    blocks.sort(key=lambda b: int(b["lineno"]))  # type: ignore[arg-type]
    return blocks, step_methods


def validate_manim_against_beats(
    manim_code: str,
    explanation: AlgorithmExplanationTable,
    *,
    require_code_highlights: bool = True,
) -> BeatValidationReport:
    """Validate that generated Manim code faithfully implements Table 4 Beats."""
    issues: List[BeatValidationIssue] = []
    total_beats = len(explanation.beats)

    try:
        blocks, step_methods = _extract_voiceover_blocks(manim_code)
    except SyntaxError as exc:
        return BeatValidationReport(
            passed=False,
            total_beats=total_beats,
            matched_beats=0,
            voiceover_count=0,
            issues=[
                BeatValidationIssue(
                    severity="error",
                    code="SYNTAX_ERROR",
                    beat_id=None,
                    message=f"Generated Manim code has a syntax error: {exc}",
                )
            ],
        )

    if len(blocks) < total_beats:
        issues.append(
            BeatValidationIssue(
                severity="error",
                code="MISSING_VOICEOVER_BLOCKS",
                beat_id=None,
                message=(
                    f"Expected at least {total_beats} `with self.voiceover(...)` blocks "
                    f"(1 per Beat), but only found {len(blocks)}."
                ),
            )
        )

    matched_beats = 0
    last_matched_idx = -1

    for beat in explanation.beats:
        beat_norm = _normalize_text(beat.narration)
        # Match by explicit `# Beat B...` marker or normalized narration overlap
        match_idx: Optional[int] = None
        for idx, blk in enumerate(blocks):
            markers = blk["beat_markers"]
            norm_blk = str(blk["norm_text"])
            if beat.beat_id in markers:  # type: ignore[operator]
                match_idx = idx
                break
            if beat_norm and norm_blk and (
                beat_norm == norm_blk
                or (len(beat_norm) >= 12 and (beat_norm[:12] in norm_blk or norm_blk[:12] in beat_norm))
            ):
                match_idx = idx
                break

        if match_idx is None:
            issues.append(
                BeatValidationIssue(
                    severity="error",
                    code="BEAT_MISSING_OR_ALTERED",
                    beat_id=beat.beat_id,
                    message=(
                        f"Beat {beat.beat_id} ({beat.step_id}) narration was not found in any "
                        f"`with self.voiceover(...)` block. Expected text starting with: '{beat.narration[:36]}...'"
                    ),
                )
            )
            continue

        matched_beats += 1
        if match_idx < last_matched_idx:
            issues.append(
                BeatValidationIssue(
                    severity="error",
                    code="BEAT_OUT_OF_ORDER",
                    beat_id=beat.beat_id,
                    message=f"Beat {beat.beat_id} appears out of order relative to previous beats.",
                )
            )
        last_matched_idx = match_idx

        if require_code_highlights and beat.highlight_lines:
            blk_lines: Set[int] = blocks[match_idx]["highlighted_lines"]  # type: ignore[assignment]
            expected_lines = set(beat.highlight_lines)
            if not blk_lines:
                issues.append(
                    BeatValidationIssue(
                        severity="warning",
                        code="MISSING_CODE_HIGHLIGHT",
                        beat_id=beat.beat_id,
                        message=(
                            f"Beat {beat.beat_id} expects highlighting source line(s) {sorted(expected_lines)}, "
                            f"but no `highlight_code_line(...)` call was detected in its voiceover block."
                        ),
                    )
                )
            elif not (blk_lines & expected_lines):
                issues.append(
                    BeatValidationIssue(
                        severity="error",
                        code="WRONG_CODE_HIGHLIGHT_LINE",
                        beat_id=beat.beat_id,
                        message=(
                            f"Beat {beat.beat_id} highlighted line(s) {sorted(blk_lines)}, "
                            f"which does not match expected line(s) {sorted(expected_lines)}."
                        ),
                    )
                )

    if total_beats >= 2 and not step_methods:
        issues.append(
            BeatValidationIssue(
                severity="warning",
                code="NO_STEP_METHODS",
                beat_id=None,
                message=(
                    "Recommended to decompose `construct()` into per-step methods (`def step_1_...(self):`) "
                    "matching Table 3 steps for maintainability."
                ),
            )
        )

    has_errors = any(i.severity == "error" for i in issues)
    return BeatValidationReport(
        passed=not has_errors,
        total_beats=total_beats,
        matched_beats=matched_beats,
        voiceover_count=len(blocks),
        issues=issues,
    )
