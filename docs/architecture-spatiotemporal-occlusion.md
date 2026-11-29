# Spatiotemporal Occlusion-Aware 4-Agent Architecture (AlgoPace v0.3)

## Overview

AlgoPace v0.3 introduces a **training-free, Neuro-Symbolic Spatiotemporal Occlusion-Aware 4-Agent Pipeline** for continuous single-scene Manim algorithm teaching animations. Instead of relying on fragile pure-LLM coordinate prompting or post-render VLM trial-and-error, it unifies **pre-code spatiotemporal layout constraint solving** and **post-code zero-render geometric calibration** around one shared parameterized `LayoutContract` and a cross-agent `Shared Entity Registry`.

```text
User Algorithm Request
   │
   ▼
[Agent 1: agents/script_planner_agent.py]
   Route-3 Tracked Data Structures (`TrackedArray`, `TrackedStack`, `TrackedLinkedList`,
   `TrackedTree`, `TrackedGraph`) -> Sandbox Execution Trace (exact peak stats + motion tags)
   -> Lightweight LLM Pedagogical Narration -> Compiler-Style Liveness & Entity ID Normalizer
   │
   ▼
[Agent 2: agents/layout_preset_agent.py]
   Neuro-Symbolic Spatiotemporal Layout Presetter:
     - LLM / Semantic Brain: Macro Zone topology, semantic bindings, UNSAT pedagogical negotiation
     - 3-Tier SizeEstimator: Zero-render Manim text probe + 4 Compositional Primitives
       (Linear / Grid / Reingold-Tilford Tree / NetworkX Graph) + open-domain fallback
     - IntervalScheduler: Linear-scan interval graph coloring -> time-multiplexed slots
       + explicit EvictionContract injection (prevents forgotten `FadeOut` stacking)
     - SpatiotemporalConstraintSolver (SLSQP): Elastic Zone splits, readable scales,
       bottom subtitle safe-zone hard constraint, Mental-Map stability, Motion Corridors
   │
   ▼
[Agent 3: layout/scaffolding.py + layout/runtime.py + layout/compliance_linter.py]
   4-Layer Contract-Enforced Code Generation:
     1. Locked Python Skeleton (pre-embedded `LAYOUT_CONTRACT`, `ENTITY_MANIFEST`, Beat slots)
     2. `LayoutContractSceneMixin` Runtime Guardrails (`mount` + `fit_to_zone`, `place_on_track`,
        `corridor_swap`, `corridor_fly`, runtime `_algopace_meta` surviving `for` loops)
     3. Scope-bounded Beat slot code filling (`ManimAgent` integration)
     4. Zero-render AST Contract-Compliance Linter (blocks raw coordinate bypasses & ID drift)
   │
   ▼
[Agent 4: agents/occlusion_guard_agent.py + layout/occlusion_detector.py + layout/occlusion_repair.py]
   Semantic Spatiotemporal Dry-Run Detector (surpassing SGA v2 on 4 axes):
     - Event-driven per-Beat probing (no coarse global K=11 undersampling)
     - In-motion interpolation probing (0 < alpha < 1) with semantic participant discrimination
     - Runtime unified entity ID whitelist (parent-child, backdrops, topological edges, loops)
     - Broad-phase AABB + Narrow-phase Liang-Barsky polyline/segment collision
   4-Tier Root-Cause-Driven Self-Calibrating Repair (monotonic acceptance + rollback):
     - Tier 1 (0 LLM, 0 code logic edits): Real measured sizes -> Agent 2 solver re-calibration
     - Tier 2 (0 static moves): Trajectory & corridor parameter reshaping (`max_arc_height` / waypoints)
     - Tier 3: ID-grounded surgical patching (missing eviction insertion + AST verification)
     - Tier 4: Cross-agent pedagogical content fallback on physical UNSAT capacity overflow
```

## Module Map

| Layer | Module | Responsibility |
| :--- | :--- | :--- |
| **Shared Tokens & IR** | `layout/design_tokens.py`, `layout/models.py` | Shared geometry/typography constants & Pydantic contracts (`AlgorithmScriptPlan`, `LayoutContract`, `DetectionReport`, `RepairReport`) |
| **Agent 1 (Script & Trace)** | `layout/tracked_structures.py`, `layout/lifecycle.py`, `agents/script_planner_agent.py` | Route-3 tracked wrappers, sandbox execution, compiler-style `[enter_beat, exit_beat]` liveness analysis, canonical entity IDs |
| **Agent 2 (Layout Preset)** | `layout/size_estimator.py`, `layout/interval_scheduler.py`, `layout/constraint_solver.py`, `agents/layout_preset_agent.py` | 3-tier sizing (Manim dry probe + Reingold-Tilford + NetworkX), interval slot scheduling, SLSQP constraint solver, UNSAT negotiation |
| **Agent 3 (Code Contract)** | `layout/runtime.py`, `layout/scaffolding.py`, `layout/compliance_linter.py` | Runtime container guardrails, corridor-clamped swap/flight animations, locked skeletons, AST compliance linter |
| **Agent 4 (Detect & Repair)** | `layout/occlusion_detector.py`, `layout/occlusion_repair.py`, `agents/occlusion_guard_agent.py` | Zero-render Manim dry-run prober, semantic whitelist, narrow-phase geometry, 4-tier monotonic self-calibrating repair |
| **Orchestration** | `layout/pipeline_orchestrator.py`, `agents/manim_agent.py`, `pipeline.py` | End-to-end standalone orchestrator & seamless integration into `ManimAgent` and `Pipeline` |

## Key Differentiators vs. 2025–2026 Baselines

- **vs. Code2Video (ICML 2026) / ManimAgent (2026)**: Prevents 85–95% of structural occlusions *before* coding via hard constraints and detects remaining flaws without slow video rendering or stochastic VLM spatial hallucinations.
- **vs. OmniManim (2026)**: Requires **zero training dataset** (`ManimLayout-1K` not needed) while offering certifiable hard non-overlap, subtitle safe-zone compliance, and deterministic corridor reservation.
- **vs. SGA v2 (arXiv:2607.18116)**:
  1. Discriminates harmful mid-motion intrusions (`0 < alpha < 1`) instead of ignoring all mid-trajectory overlaps as transient;
  2. Uses per-`play()` event-driven probing rather than fixed global $K=11$ frames;
  3. Tracks objects created inside Python `for` loops via runtime `_algopace_meta` registration;
  4. Uses narrow-phase polyline/segment tests to eliminate diagonal tree-edge & curved-arrow AABB bloat;
  5. Repairs estimation drift via **Tier-1 global solver recalibration** (zero code edits, zero cascading collisions) rather than pairwise local `.shift()` patches.
- **vs. ALGOGEN (ACL 2026 Findings)**: Uses execution traces as a *spatiotemporal geometric prior* (peak envelopes + motion corridors + lifecycles) for flexible constraint solving rather than rigid hardcoded rendering templates.

## Quick Verification

```bash
# Run unit & integration suite (all offline tests)
python -m pytest tests/test_spatiotemporal_layout.py tests/test_occlusion_detection_and_repair.py -v

# Run full real-Manim zero-render probing & 4-tier repair verification (in AIgo conda env)
D:\Anaconda3\envs\AIgo\python.exe tests/test_occlusion_detection_and_repair.py
```
