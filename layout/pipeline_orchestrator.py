"""End-to-End 4-Agent Spatiotemporal Occlusion-Aware Pipeline Orchestrator.

Wires together:
  Agent 1 (`ScriptPlannerAgent`)   -> Execution Trace + Script + Liveness Registry
  Agent 2 (`LayoutPresetAgent`)    -> Neuro-Symbolic Spatiotemporal Layout Contract
  Agent 3 (`build_scene_scaffold`) -> Locked Skeleton + Runtime Guardrails + AST Linter
  Agent 4 (`OcclusionGuardAgent`)  -> Zero-Render Spatiotemporal Detector + 4-Tier Repair
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from agents.layout_preset_agent import LayoutPresetAgent
from agents.occlusion_guard_agent import OcclusionGuardAgent
from agents.script_planner_agent import ScriptPlannerAgent
from layout.compliance_linter import ComplianceReport
from layout.design_tokens import DesignTokens
from layout.models import (
    AlgorithmScriptPlan,
    DetectionReport,
    LayoutContract,
    RepairReport,
)
from layout.scaffolding import build_scene_scaffold

logger = logging.getLogger(__name__)


@dataclass
class SpatiotemporalPipelineOutput:
    script_plan: AlgorithmScriptPlan
    layout_contract: LayoutContract
    initial_code: str
    final_code: str
    compliance_report: ComplianceReport
    repair_report: RepairReport


class SpatiotemporalOcclusionPipeline:
    """Self-contained 4-Agent orchestrator for zero-occlusion algorithm animation synthesis."""

    def __init__(
        self,
        tokens: Optional[DesignTokens] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        use_llm: bool = False,
        enable_manim_probe: bool = True,
        max_repair_rounds: int = 3,
        in_motion_alphas=(0.25, 0.5, 0.75),
        output_dir: Optional[Path] = None,
    ) -> None:
        self.tokens = tokens or DesignTokens()
        self.output_dir = Path(output_dir) if output_dir else None

        if use_llm and (not api_key or not base_url or not model):
            try:
                from config import settings
                api_key = api_key or settings.deepseek_api_key or settings.openrouter_api_key
                base_url = base_url or settings.openrouter_base_url or settings.deepseek_base_url
                model = model or settings.reasoning_model or settings.deepseek_model
            except Exception:
                pass

        self.agent1_script_planner = ScriptPlannerAgent(
            api_key=api_key,
            base_url=base_url,
            model=model,
            use_llm=use_llm,
        )
        self.agent2_layout_presetter = LayoutPresetAgent(
            api_key=api_key,
            base_url=base_url,
            model=model,
            tokens=self.tokens,
            enable_manim_probe=enable_manim_probe,
            use_llm=use_llm,
        )
        self.agent4_occlusion_guard = OcclusionGuardAgent(
            preset_agent=self.agent2_layout_presetter,
            tokens=self.tokens,
            in_motion_alphas=in_motion_alphas,
            max_repair_rounds=max_repair_rounds,
            api_key=api_key,
            base_url=base_url,
            model=model,
            use_llm_patcher=use_llm,
        )

    def run(
        self,
        algorithm_name: str,
        target_language: str = "Chinese",
        custom_tracked_code: Optional[str] = None,
        pseudocode_lines: Optional[list[str]] = None,
        complexity_summary: Optional[str] = None,
        class_name: str = "AlgorithmSpatiotemporalScene",
        use_voiceover: bool = False,
        code_generator: Optional[Callable[[AlgorithmScriptPlan, LayoutContract, str], str]] = None,
        custom_detector: Optional[Callable[[str, LayoutContract], DetectionReport]] = None,
    ) -> SpatiotemporalPipelineOutput:
        # Agent 1: Execution trace + pedagogical script + deterministic lifecycles & IDs
        script_plan = self.agent1_script_planner.execute(
            algorithm_name=algorithm_name,
            target_language=target_language,
            custom_tracked_code=custom_tracked_code,
            pseudocode_lines=pseudocode_lines,
            complexity_summary=complexity_summary,
        )

        # Agent 2: Neuro-symbolic spatiotemporal layout presetting + UNSAT negotiation
        layout_contract = self.agent2_layout_presetter.execute(plan=script_plan)

        # Agent 3: Locked skeleton (+ optional LLM enricher) with runtime guardrails
        scaffold_code = build_scene_scaffold(
            plan=script_plan,
            contract=layout_contract,
            class_name=class_name,
            use_voiceover=use_voiceover,
        )
        initial_code = (
            code_generator(script_plan, layout_contract, scaffold_code)
            if code_generator is not None
            else scaffold_code
        )

        # Agent 4: AST compliance + zero-render spatiotemporal probing + 4-tier repair
        compliance_report, repair_report = self.agent4_occlusion_guard.verify_and_repair(
            plan=script_plan,
            contract=layout_contract,
            code=initial_code,
            scene_class_name=class_name,
            custom_detector=custom_detector,
        )

        if self.output_dir is not None:
            self._save_artifacts(
                algorithm_name=algorithm_name,
                script_plan=script_plan,
                layout_contract=repair_report.updated_contract,
                repair_report=repair_report,
            )

        return SpatiotemporalPipelineOutput(
            script_plan=script_plan,
            layout_contract=repair_report.updated_contract,
            initial_code=initial_code,
            final_code=repair_report.updated_code,
            compliance_report=compliance_report,
            repair_report=repair_report,
        )

    def _save_artifacts(
        self,
        algorithm_name: str,
        script_plan: AlgorithmScriptPlan,
        layout_contract: LayoutContract,
        repair_report: RepairReport,
    ) -> None:
        assert self.output_dir is not None
        out = self.output_dir / "spatiotemporal"
        out.mkdir(parents=True, exist_ok=True)
        stem = "".join(c if c.isalnum() else "_" for c in algorithm_name.lower()).strip("_")[:40] or "algo"
        (out / f"{stem}_script_plan.json").write_text(
            json.dumps(script_plan.model_dump(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / f"{stem}_layout_contract.json").write_text(
            json.dumps(layout_contract.to_runtime_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / f"{stem}_occlusion_report.json").write_text(
            json.dumps(
                {
                    "converged": repair_report.converged,
                    "rounds_executed": repair_report.rounds_executed,
                    "tiers_used": repair_report.tiers_used,
                    "initial": repair_report.initial_report.model_dump(),
                    "final": repair_report.final_report.model_dump(),
                    "actions": [a.model_dump() for a in repair_report.actions],
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
