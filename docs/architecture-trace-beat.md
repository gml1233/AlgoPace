# Execution-Grounded Beat Pipeline Architecture (AlgoPace v0.2)

## Overview

AlgoPace v0.2 introduces an **execution-grounded, 4-table traceable intermediate representation (IR)** that bridges raw algorithm source code and concrete input test cases all the way to Beat-synchronized Manim animations.

```text
User Input (Algorithm Name, Python Code, Input Test Case, Duration Limit)
   │
   ▼
[tools/ast_analyzer.py]
   Static AST Analysis -> Candidate V / C / U / F IDs & exact source line numbers
   │
   ▼
[agents/algorithm_analyzer.py]  Agent 1 (Semantics only)
   Table 1: CodeElementTable (core_idea, invariants, roles, targeted instrumentation manifest `watch`)
   │
   ▼
[tools/execution_tracer.py]     Targeted Sandbox Tracer (100% Deterministic Facts)
   Table 2: ExecutionTraceTable (S01..Sn, call-stack frame_id/depth, node IDs, local StateDiffs, branch coverage)
   │
   ▼
[agents/step_segmenter.py]      Agent 2 (Hierarchical Step Segmentation + Grounding Guard)
   Table 3: AlgorithmStepTable (Phase -> Step, step_type vs step_id, branch_outcomes, skipped_code_ids, pacing_hint)
   │
   ▼
[agents/explanation_planner.py] Agent 3 (3-Layer What->Why->Idea Pedagogy + Duration Pacing)
   Table 4: AlgorithmExplanationTable (Ordered Beats: 1 Beat = 1 screen-state hold = 1 Manim voiceover block)
   │
   ▼
[agents/manim_agent.py + tools/beat_validator.py]
   Beat-Driven Manim CodeGen + Static AST Beat Contract Validator -> Render & Subtitle Burn-in
```

## Key Design Principles

1. **Architecture Decoupling (Semantics by LLM, Facts by Program)**:
   Agent 1 inspects only the line-numbered source code and static AST candidates to assign semantic roles and produce a targeted **instrumentation checklist** (`watch=True/False`). The sandbox tracer then instruments only those watched nodes in memory and deterministically emits Table 2—preventing numeric hallucinations and trace noise.
2. **Support for Recursion & Non-Array Structures**:
   Table 2 records call-stack `frame_id` and `depth` for recursive algorithms (trees, DFS, quicksort) and assigns stable object IDs (`N1, N2, ...`) with local `StateDiff` primitives (`assign`, `array_write`, `swap`, `relink`) for linked lists and trees.
3. **3-Layer Pedagogy & Duration-Aware Beat Pacing**:
   Agent 3 weaves factual state changes (**What**), code rationale (**Why**), and algorithmic invariants (**Idea**), while compressing repeated steps into `FAST_FORWARD` Beats when duration budget is tight.
4. **Beat-Synchronized CodeGen & Static Contract Verification**:
   Each Beat maps 1-to-1 to a `with self.voiceover(text=...) as tracker:` block paired with `highlight_code_line(...)` and abstract `visual_ops`. `tools/beat_validator.py` statically verifies Beat presence, order, narration fidelity, and highlighted line numbers before rendering.
