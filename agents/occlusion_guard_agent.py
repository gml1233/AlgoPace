"""Agent 4: Spatiotemporal Occlusion Guard & Self-Calibrating Repair Agent.

Orchestrates:
  1. Zero-render AST Contract-Compliance Linting (`check_contract_compliance`);
  2. Zero-render Event-Driven Dry-Run Probing (`DryRunSceneProber`) across BOTH
     steady-state beats (alpha=1.0) and in-motion interpolation frames (0<alpha<1);
  3. 4-Tier Root-Cause-Driven Self-Calibrating Repair (`OcclusionRepairEngine`);
  4. Optional post-render VLM perceptual aesthetic final review (`VLMLayoutReviewer`)
     invoked ONLY after geometric occlusions are cleared.
"""

from __future__ import annotations

import logging
from typing import Callable, List, Optional, Sequence, Tuple

from agents.base import BaseAgent
from agents.layout_preset_agent import LayoutPresetAgent
from layout.compliance_linter import ComplianceReport, check_contract_compliance
from layout.design_tokens import DesignTokens
from layout.models import (
    AlgorithmScriptPlan,
    DetectionReport,
    LayoutContract,
    OcclusionViolation,
    RepairReport,
)
from layout.occlusion_detector import DryRunSceneProber
from layout.occlusion_repair import OcclusionRepairEngine


class OcclusionGuardAgent(BaseAgent):
    """Agent 4: Deterministic detection first, tiered self-calibration second, optional VLM last."""

    SURGICAL_PATCH_PROMPT = (
        "You are Agent 4 (Surgical Layout Repairer). You receive a Manim Python file and "
        "exact geometric occlusion violations with entity IDs and Beat markers.\n"
        "Apply the MINIMAL localized edit to fix ONLY the reported code-contract violations "
        "without deleting `# <<< LAYOUT_CONTRACT_START >>>` or `# <<< BEAT_START: ... >>>` markers.\n"
        "Return ONLY valid Python code inside ```python ... ```."
    )

    def __init__(
        self,
        preset_agent: Optional[LayoutPresetAgent] = None,
        tokens: Optional[DesignTokens] = None,
        in_motion_alphas: Sequence[float] = (0.25, 0.5, 0.75),
        max_repair_rounds: int = 3,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        use_llm_patcher: bool = False,
        auto_calibrate_proportions: bool = False,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.preset_agent = preset_agent or LayoutPresetAgent(tokens=self.tokens)
        self.prober = DryRunSceneProber(tokens=self.tokens, in_motion_alphas=in_motion_alphas)
        self.use_llm_patcher = bool(use_llm_patcher and api_key and base_url and model)
        self.logger = logging.getLogger(self.__class__.__name__)
        if self.use_llm_patcher:
            super().__init__(api_key=api_key or "", base_url=base_url or "", model=model or "")
        else:
            self.total_tokens = 0
            self.prompt_tokens = 0
            self.completion_tokens = 0

        self.repair_engine = OcclusionRepairEngine(
            preset_agent=self.preset_agent,
            max_rounds=max_repair_rounds,
            llm_surgical_patcher=self._llm_patch if self.use_llm_patcher else None,
            auto_calibrate_proportions=auto_calibrate_proportions,
        )

    def _llm_patch(self, code: str, violations: List[OcclusionViolation]) -> str:
        summary = "\n".join(f"- {v.message}" for v in violations[:8])
        try:
            resp = self._call_llm(
                system_prompt=self.SURGICAL_PATCH_PROMPT,
                user_message=f"Violations:\n{summary}\n\nCode:\n```python\n{code}\n```",
                temperature=0.1,
                max_retries=1,
            )
            if "```python" in resp:
                return resp.split("```python", 1)[1].split("```", 1)[0].strip() + "\n"
            if "```" in resp:
                return resp.split("```", 1)[1].split("```", 1)[0].strip() + "\n"
            return resp.strip() + "\n"
        except Exception as exc:
            self.logger.warning("Tier-3 LLM surgical patch failed: %s", exc)
            return code

    def check_compliance(
        self,
        code: str,
        plan: Optional[AlgorithmScriptPlan] = None,
        contract: Optional[LayoutContract] = None,
    ) -> ComplianceReport:
        return check_contract_compliance(code=code, plan=plan, contract=contract)

    def detect(
        self,
        code: str,
        contract: Optional[LayoutContract] = None,
        scene_class_name: Optional[str] = None,
    ) -> DetectionReport:
        return self.prober.probe_scene_code(
            manim_code=code,
            scene_class_name=scene_class_name,
            contract=contract,
        )

    def execute(
        self,
        plan: AlgorithmScriptPlan,
        contract: LayoutContract,
        code: str,
        scene_class_name: Optional[str] = None,
        custom_detector: Optional[Callable[[str, LayoutContract], DetectionReport]] = None,
    ) -> Tuple[ComplianceReport, RepairReport]:
        """Standard BaseAgent entrypoint delegating to `verify_and_repair`."""
        return self.verify_and_repair(
            plan=plan,
            contract=contract,
            code=code,
            scene_class_name=scene_class_name,
            custom_detector=custom_detector,
        )

    def verify_and_repair(
        self,
        plan: AlgorithmScriptPlan,
        contract: LayoutContract,
        code: str,
        scene_class_name: Optional[str] = None,
        custom_detector: Optional[Callable[[str, LayoutContract], DetectionReport]] = None,
    ) -> Tuple[ComplianceReport, RepairReport]:
        """Run AST compliance audit + dry-run spatiotemporal detection + 4-tier repair."""
        compliance = self.check_compliance(code, plan=plan, contract=contract)

        def _detect(c_code: str, c_contract: LayoutContract) -> DetectionReport:
            if custom_detector is not None:
                return custom_detector(c_code, c_contract)
            return self.detect(c_code, contract=c_contract, scene_class_name=scene_class_name)

        repair_report = self.repair_engine.repair(
            plan=plan,
            contract=contract,
            code=code,
            detect_fn=_detect,
        )
        return compliance, repair_report

    def optional_vlm_final_review(self, video_path: str, provider: str = "gemini") -> Optional[dict]:
        """Tier-2 optional perceptual final review AFTER geometric violations hit zero."""
        try:
            from visual_critic.vlm_layout_reviewer import VLMLayoutReviewer
            reviewer = VLMLayoutReviewer(provider=provider)
            res = reviewer.review(video_path)
            return {
                "passed": res.passed,
                "severity": res.severity,
                "issues": res.issues,
                "summary": res.summary(),
            }
        except Exception as exc:
            self.logger.info("Optional VLM final review skipped: %s", exc)
            return None
