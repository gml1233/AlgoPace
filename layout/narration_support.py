"""AlgoPace v0.3 Reusable Narration, Wrapped Chinese Subtitles & Code-Walkthrough Primitives.

Brings `codetest/`-grade pedagogical production quality into AlgoPace's
Spatiotemporal Occlusion-Aware Architecture:
  1. Speech vs. Subtitle separation (`spoken_algo_text`): expands C++ / algorithm
     symbols (`++i`, `O(n² + e·n)`, `G.arcs[i][j]`, `MaxInt`, `∞`, `cin >>`, etc.)
     so EdgeTTS pronounces them naturally in Chinese while subtitles show exact code.
  2. Punctuation- & token-aware Chinese subtitle pagination (`caption_pages`):
     <=24 chars/line, max 2 lines/page strictly reserved inside `y < -2.65`.
  3. `AlgoPaceNarrationMixin`: seamless `VoiceoverScene` integration with
     `speak(caption, *anims, ...)` synchronization and optional top-right logo.
  4. `CodeWalkthroughPanel`: dark frosted `RoundedRectangle` + `Consolas` manual
     indentation + dedicated left pointer gutter + sliding yellow `Triangle`
     pointer with color-only highlighting (zero horizontal border spill,
     guaranteed container-safe inside Agent 2's `Z_AUX_PANEL`!).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple


def spoken_algo_text(text: str) -> str:
    """Normalize C++ / algorithm expressions into natural Chinese TTS speech.

    Used ONLY for audio synthesis; on-screen subtitles keep exact code tokens.
    """
    s = str(text)

    # Big-O complexity expressions first
    s = s.replace("O(n² + e·n)", "大O括号恩的平方加e乘恩")
    s = s.replace("O(n^2 + e*n)", "大O括号恩的平方加e乘恩")
    s = s.replace("O(n² + e)", "大O括号恩的平方加e")
    s = s.replace("O(n²)", "大O恩的平方")
    s = s.replace("O(n^2)", "大O恩的平方")
    s = s.replace("O(e·n)", "大O e乘以恩")
    s = s.replace("O(n)", "大O恩")
    s = s.replace("O(1)", "大O一")
    s = re.sub(r"(?<![A-Za-z])log\s*(?:₂|2)?\s*\(?n\)?", "以二为底的恩的对数", s)

    # C++ graph & matrix operators / streams (keep identifier names crisp without redundant Chinese prefixes)
    s = s.replace("numeric_limits<int>::max()", "整型最大值")
    s = s.replace("AMGraph &G", "AMGraph 引用 G")
    s = s.replace("return OK", "返回 OK")
    s = s.replace("return -1", "返回负一")
    s = s.replace("cin >>", "输入")
    s = s.replace("cout <<", "输出")

    # Array / matrix subscript expansion
    s = re.sub(
        r"(?:G\.)?arcs\[([^\]]+)\]\[([^\]]+)\]",
        r"arcs 第\1行第\2列",
        s,
    )
    s = re.sub(r"(?:G\.)?vexs\[([^\]]+)\]", r"vexs 第\1项", s)
    s = s.replace("G.vexnum", "G点vexnum")
    s = s.replace("G.arcnum", "G点arcnum")
    s = s.replace("vexs[]", "vexs 数组")
    s = s.replace("arcs[][]", "arcs 矩阵")

    # Pre/post increment & decrement
    s = re.sub(
        r"(\+\+|--)([A-Za-z_][A-Za-z0-9_]*)|([A-Za-z_][A-Za-z0-9_]*)(\+\+|--)",
        lambda m: (m[2] or m[3]) + ("加一" if (m[1] or m[4]) == "++" else "减一"),
        s,
    )

    # Mathematical / comparison symbols
    s = s.replace("∞", "无穷大")
    s = s.replace("×", "乘")
    s = s.replace("·", "乘")
    for sym, words in (
        ("<=", "小于等于"),
        (">=", "大于等于"),
        ("!=", "不等于"),
        ("==", "等于"),
        ("&&", "并且"),
        ("||", "或者"),
        ("≤", "小于等于"),
        ("≥", "大于等于"),
        ("<", "小于"),
        (">", "大于"),
        ("=", "等于"),
    ):
        s = s.replace(sym, words)

    # Clean redundant whitespace
    s = re.sub(r"\s+", " ", s).strip()
    return s


def caption_pages(text: str, line_chars: int = 24, lines_per_page: int = 2) -> List[str]:
    """Split Chinese + code subtitles into balanced pages without truncation or broken tokens."""
    if line_chars < 1 or lines_per_page < 1:
        raise ValueError("line_chars and lines_per_page must be positive")
    remaining = " ".join(str(text).split())
    if not remaining:
        return []
    lines: List[str] = []
    while remaining:
        end = min(line_chars, len(remaining))
        if end < len(remaining):
            candidates = [
                i + 1
                for i, ch in enumerate(remaining[:end])
                if ch in "，。；：、！？,;!?" and i + 1 >= line_chars // 2
            ]
            if candidates:
                end = candidates[-1]
            else:
                # Keep code tokens like G.arcs[i][j], LocateVex, MaxInt intact
                for match in re.finditer(r"[A-Za-z0-9_.]+(?:\[[^\]]*\])*", remaining):
                    if 0 < match.start() < end < match.end():
                        end = match.start()
                        break
        # Never leave a Chinese/ASCII punctuation mark orphaned at the start of the next line
        while end < len(remaining) and remaining[end] in "，。；：、！？,.;:!?）)】」":
            end += 1
        lines.append(remaining[:end].strip())
        remaining = remaining[end:].lstrip()
    return [
        "\n".join(lines[i : i + lines_per_page])
        for i in range(0, len(lines), lines_per_page)
    ]


class AlgoPaceNarrationMixin:
    """VoiceoverScene mixin providing `codetest`-grade Chinese TTS + wrapped subtitles."""

    def voiceover(self, text: str = "", subcaption: Optional[str] = None, **kwargs: Any) -> Any:
        display_sub = text if subcaption is None else subcaption
        spoken = spoken_algo_text(text)
        return super().voiceover(text=spoken, subcaption=display_sub, **kwargs)  # type: ignore[misc]

    def add_wrapped_subcaption(
        self,
        subcaption: str,
        duration: float,
        subcaption_buff: float = 0.1,
        max_subcaption_len: int = 70,
    ) -> None:
        pages = caption_pages(subcaption, line_chars=min(24, max_subcaption_len), lines_per_page=2)
        if not pages:
            return
        weights = [max(1, len(p.replace("\n", ""))) for p in pages]
        total = float(sum(weights))
        offset = 0.0
        for page, weight in zip(pages, weights):
            part_duration = max(0.15, float(duration) * (weight / total))
            self.add_subcaption(page, duration=part_duration, offset=offset)  # type: ignore[attr-defined]
            offset += part_duration

    def speak(
        self,
        caption: str,
        *animations: Any,
        spoken_text: Optional[str] = None,
        run_time: float = 0.85,
        tail_pause: float = 0.12,
    ) -> None:
        """Speak `caption` via EdgeTTS while playing synchronized animations and waiting out the voice."""
        anims = [a for a in animations if a is not None]
        tts_src = caption if spoken_text is None else spoken_text
        with self.voiceover(text=tts_src, subcaption=caption) as tracker:
            if anims:
                play_rt = min(float(run_time), max(0.25, float(tracker.duration) * 0.85))
                self.play(*anims, run_time=play_rt)  # type: ignore[attr-defined]
                remain = max(float(tail_pause), float(tracker.duration) - play_rt)
                self.wait(remain)  # type: ignore[attr-defined]
            else:
                self.wait(max(0.35, float(tracker.duration)))  # type: ignore[attr-defined]

    def add_brand_logo(
        self,
        logo_path: str = r"resource\Pitcure\front.png",
        height: float = 0.78,
        buff: float = 0.06,
    ) -> Optional[Any]:
        """Add top-right brand logo and tag it in AlgoPace's entity registry so Agent 4 checks collisions."""
        from manim import ImageMobject, UR  # type: ignore

        resolved = Path(logo_path)
        if not resolved.exists():
            # Fallback relative to repository root
            repo_root = Path(__file__).resolve().parent.parent
            alt = repo_root / logo_path
            if alt.exists():
                resolved = alt
            else:
                return None

        logo = ImageMobject(str(resolved)).scale_to_fit_height(height).to_corner(UR, buff=buff)
        if hasattr(self, "tag_entity"):
            self.tag_entity(  # type: ignore[attr-defined]
                entity_id="brand_logo",
                mobj=logo,
                zone_id="Z_LOGO_CORNER",
                role="logo",
            )
        self.add(logo)  # type: ignore[attr-defined]
        return logo


def build_code_walkthrough_panel(
    code_lines: Sequence[str],
    title_text: str = "C++ 核心代码",
    font: str = "Consolas",
    font_size: float = 12.5,
    line_buff: float = 0.068,
    space_width: float = 0.088,
    gutter_width: float = 0.28,
    title_color: str = "#8be9fd",
    border_color: str = "#4d6b66",
    bg_color: str = "#111820",
) -> Tuple[Any, List[Any], Any, float]:
    """Build a `codetest`-grade frosted C++ code panel with a dedicated left pointer gutter.

    Returns:
        `(panel_vgroup, line_mobjects, bg_rect, gutter_rel_offset)`
    Note:
        Mount `panel_vgroup` via `self.mount("code_panel", panel_vgroup, zone_id="Z_AUX_PANEL")`.
        After mounting (and scaling), compute the live pointer x-coordinate directly from
        `bg_rect.get_left()[0] + 0.16 * (bg_rect.width / orig_bg_w)` so the yellow pointer
        stays strictly inside the left gutter and NEVER touches code text or spills outside!
    """
    from manim import DOWN, LEFT, RIGHT, Rectangle, RoundedRectangle, Text, UP, VGroup, WHITE  # type: ignore

    header = Text(title_text, font="Microsoft YaHei", font_size=18, color=title_color)
    ref_h = max(0.12, float(Text("Ag", font=font, font_size=font_size).height))
    line_mobs: List[Any] = []
    for raw_line in code_lines:
        stripped = raw_line.lstrip(" ")
        if stripped:
            txt = Text(stripped, font=font, font_size=font_size, color=WHITE)
        else:
            # Preserve exact vertical line height on blank lines (Manim Text(" ") has 0 height!)
            txt = Rectangle(width=0.1, height=ref_h * 0.75, stroke_opacity=0.0, fill_opacity=0.0)
        line_mobs.append(txt)

    code_group = VGroup(*line_mobs).arrange(DOWN, aligned_edge=LEFT, buff=line_buff)
    for idx, raw_line in enumerate(code_lines):
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if indent > 0:
            line_mobs[idx].shift(RIGHT * (indent * space_width))

    header.next_to(code_group, UP, buff=0.16, aligned_edge=LEFT)
    content = VGroup(header, code_group)

    # Extra left padding creates a clean dedicated gutter for the sliding yellow triangle pointer
    pad_left = gutter_width + 0.14
    pad_right = 0.22
    pad_y = 0.20
    bg_w = content.width + pad_left + pad_right
    bg_h = content.height + 2.0 * pad_y

    bg = RoundedRectangle(
        width=bg_w,
        height=bg_h,
        corner_radius=0.12,
        color=border_color,
        fill_color=bg_color,
        fill_opacity=0.92,
        stroke_width=1.8,
    )
    # Position bg so content sits right of the dedicated left gutter
    bg.move_to(content.get_center() + LEFT * ((pad_left - pad_right) * 0.5))

    panel = VGroup(bg, content)
    gutter_fraction = (pad_left * 0.5) / max(bg_w, 1e-3)
    return panel, line_mobs, bg, gutter_fraction


class CodePointerController:
    """Manages color-only line highlight & sliding yellow triangle pointer inside a mounted code panel."""

    def __init__(
        self,
        scene: Any,
        line_mobs: Sequence[Any],
        bg_rect: Any,
        gutter_fraction: float,
        parent_entity_id: str = "code_panel",
    ) -> None:
        self.scene = scene
        self.line_mobs = list(line_mobs)
        self.bg_rect = bg_rect
        self.gutter_fraction = gutter_fraction
        self.parent_entity_id = parent_entity_id
        self.active_indices: List[int] = []
        self.pointer: Optional[Any] = None

    def _pointer_pos(self, line_idx: int) -> Any:
        import numpy as np

        gx = float(self.bg_rect.get_left()[0]) + float(self.bg_rect.width) * self.gutter_fraction
        gy = float(self.line_mobs[line_idx].get_center()[1])
        return np.array([gx, gy, 0.0])

    def focus_lines(
        self,
        primary_idx: int,
        secondary_indices: Sequence[int] = (),
        primary_color: str = "#FFD166",
        secondary_color: str = "#80ED99",
        dim_color: str = "#E2E8F0",
    ) -> List[Any]:
        """Return animations highlighting `primary_idx` (and optional `secondary_indices`) with sliding pointer."""
        from manim import FadeIn, MoveToTarget, PI, Triangle, YELLOW  # type: ignore

        anims: List[Any] = []
        new_set = {primary_idx, *secondary_indices}
        for old_idx in self.active_indices:
            if old_idx not in new_set and 0 <= old_idx < len(self.line_mobs):
                anims.append(self.line_mobs[old_idx].animate.set_color(dim_color))

        if 0 <= primary_idx < len(self.line_mobs):
            anims.append(self.line_mobs[primary_idx].animate.set_color(primary_color))
        for sec_idx in secondary_indices:
            if sec_idx != primary_idx and 0 <= sec_idx < len(self.line_mobs):
                anims.append(self.line_mobs[sec_idx].animate.set_color(secondary_color))

        target_pos = self._pointer_pos(primary_idx)
        if self.pointer is None:
            tri = Triangle(fill_opacity=1.0, color=YELLOW, stroke_width=0).scale(0.085).rotate(-PI / 2)
            tri.move_to(target_pos)
            if hasattr(self.scene, "tag_entity"):
                self.scene.tag_entity(
                    entity_id=f"{self.parent_entity_id}_pointer",
                    mobj=tri,
                    zone_id="Z_AUX_PANEL",
                    role="pointer",
                    parent_id=self.parent_entity_id,
                )
            self.pointer = tri
            anims.append(FadeIn(tri))
        else:
            self.pointer.generate_target()
            self.pointer.target.move_to(target_pos)
            anims.append(MoveToTarget(self.pointer))

        self.active_indices = list(new_set)
        return anims

    def clear(self, dim_color: str = "#E2E8F0") -> List[Any]:
        from manim import FadeOut  # type: ignore

        anims: List[Any] = []
        for idx in self.active_indices:
            if 0 <= idx < len(self.line_mobs):
                anims.append(self.line_mobs[idx].animate.set_color(dim_color))
        self.active_indices = []
        if self.pointer is not None:
            anims.append(FadeOut(self.pointer))
            self.pointer = None
        return anims
