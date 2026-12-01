"""AlgoPace v0.3/v0.4 Reusable Narration, Wrapped Chinese Subtitles & Code-Walkthrough Primitives.

Provides project-wide `codetest`-grade production primitives shared by ALL algorithms:
  1. Speech vs. Subtitle separation (`spoken_algo_text`) + automatic duplicate-phrase
     guard (`deduplicate_spoken_text`, `audit_spoken_text_redundancy`).
  2. Punctuation- & token-aware Chinese subtitle pagination (`caption_pages`):
     <=24 chars/line, max 2 lines/page strictly reserved inside `y < -2.65`,
     never orphaning punctuation or breaking code tokens.
  3. Automatic Font-CJK Glyph Safety (`sanitize_font_for_text`): guarantees CJK
     characters never render as missing-glyph tofu boxes inside ASCII monospace fonts.
  4. `AlgoPaceNarrationMixin`: seamless `VoiceoverScene` integration with
     `speak(caption, *anims, ...)` synchronization and top-right brand logo tagging.
  5. Reusable visual primitives (`build_code_walkthrough_panel`, `CodePointerController`,
     `build_info_card`, `build_variable_monitor_bar`) that tag child text lines for
     Agent 4's intra-entity text-line overlap verification.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


CJK_PATTERN = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")

# Fonts that lack Chinese CJK glyphs on standard Windows/Linux installations
ASCII_ONLY_MONOSPACE_FONTS = frozenset(
    {
        "consolas",
        "courier",
        "courier new",
        "lucida console",
        "menlo",
        "monaco",
        "dejavu sans mono",
        "liberation mono",
        "fira code",
        "jetbrains mono",
    }
)


def contains_cjk(text: str) -> bool:
    """Return True if `text` contains Chinese/CJK characters or CJK punctuation."""
    return bool(CJK_PATTERN.search(str(text or "")))


def is_ascii_only_font(font_name: Optional[str]) -> bool:
    """Return True if `font_name` is a known ASCII-only monospace font lacking CJK glyphs."""
    if not font_name:
        return False
    return str(font_name).strip().lower() in ASCII_ONLY_MONOSPACE_FONTS


def sanitize_font_for_text(
    text: str,
    preferred_font: str = "Consolas",
    cjk_fallback: str = "Microsoft YaHei",
) -> str:
    """Guarantee CJK text never renders in an ASCII-only monospace font (eliminates tofu boxes)."""
    if contains_cjk(text) and is_ascii_only_font(preferred_font):
        return cjk_fallback
    return preferred_font


def deduplicate_spoken_text(text: str) -> str:
    """Collapse accidental adjacent duplicated words/phrases before TTS synthesis."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    # Collapse repeated English/ASCII tokens (e.g., "LocateVex LocateVex" -> "LocateVex")
    s = re.sub(r"\b([A-Za-z_][A-Za-z0-9_]{1,})\s+\1\b", r"\1", s)
    # Collapse repeated 2-to-8-char Chinese phrases immediately back-to-back
    s = re.sub(r"([\u4e00-\u9fff]{2,8})\s*\1", r"\1", s)
    # Collapse duplicated Chinese/ASCII modifier pairs like "函数 函数" or "矩阵 矩阵"
    s = re.sub(r"(函数|数组|矩阵|节点|顶点|指针|循环|变量)\s+\1", r"\1", s)
    return s.strip()


def audit_spoken_text_redundancy(
    text: str,
    max_segment_chars: int = 120,
) -> List[str]:
    """Audit spoken text for duplicated phrases or overly long single-shot TTS segments."""
    warnings: List[str] = []
    raw = str(text or "").strip()
    if not raw:
        return warnings
    spoken = spoken_algo_text(raw)
    if re.search(r"\b([A-Za-z_][A-Za-z0-9_]{1,})\s+\1\b", raw):
        warnings.append("Detected adjacent duplicated identifier in narration text")
    if re.search(r"([\u4e00-\u9fff]{2,8})\s*\1", raw):
        warnings.append("Detected adjacent duplicated Chinese phrase in narration text")
    if len(spoken) > max_segment_chars:
        warnings.append(
            f"Single voiceover segment is lengthy ({len(spoken)} chars > {max_segment_chars}); "
            "consider splitting into 2 synchronized beats for tighter pacing"
        )
    return warnings


def spoken_algo_text(text: str) -> str:
    """Normalize C++ / Python / algorithm expressions into natural Chinese TTS speech.

    Used ONLY for audio synthesis; on-screen subtitles keep exact code tokens.
    """
    s = str(text)

    # Big-O complexity expressions first
    s = s.replace("O(n² + e·n)", "大O括号恩的平方加e乘恩")
    s = s.replace("O(n^2 + e*n)", "大O括号恩的平方加e乘恩")
    s = s.replace("O(n² + e)", "大O括号恩的平方加e")
    s = s.replace("O(n log n)", "大O恩乘以二为底恩的对数")
    s = s.replace("O(nlogn)", "大O恩乘以二为底恩的对数")
    s = s.replace("O(n²)", "大O恩的平方")
    s = s.replace("O(n^2)", "大O恩的平方")
    s = s.replace("O(e·n)", "大O e乘以恩")
    s = s.replace("O(n + e)", "大O括号恩加e")
    s = s.replace("O(V + E)", "大O括号V加E")
    s = s.replace("O(n)", "大O恩")
    s = s.replace("O(1)", "大O一")
    s = re.sub(r"(?<![A-Za-z])log\s*(?:₂|2)?\s*\(?n\)?", "以二为底的恩的对数", s)

    # C++ / Python operators & streams (keep identifier names crisp without redundant prefixes)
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
        ("->", "指向"),
        ("≤", "小于等于"),
        ("≥", "大于等于"),
        ("<", "小于"),
        (">", "大于"),
        ("=", "等于"),
    ):
        s = s.replace(sym, words)

    return deduplicate_spoken_text(s)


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
        logo_path: str = "resource/Pitcure/front.png",
        height: float = 0.78,
        buff: float = 0.06,
    ) -> Optional[Any]:
        """Add top-right brand logo and tag it in AlgoPace's entity registry so Agent 4 checks collisions."""
        from manim import ImageMobject, UR  # type: ignore

        resolved = Path(logo_path)
        if not resolved.exists():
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
    """Build a `codetest`-grade frosted code panel with dedicated left pointer gutter,
    blank-line height preservation, and automatic CJK font fallback.

    Returns:
        `(panel_vgroup, line_mobjects, bg_rect, gutter_fraction)`
    """
    from manim import DOWN, LEFT, RIGHT, Rectangle, RoundedRectangle, Text, UP, VGroup, WHITE  # type: ignore

    header_font = sanitize_font_for_text(title_text, "Microsoft YaHei")
    header = Text(title_text, font=header_font, font_size=18, color=title_color)
    setattr(header, "_algopace_text_line", True)
    setattr(header, "_algopace_font", header_font)
    setattr(header, "_algopace_raw_text", str(title_text))

    ref_h = max(0.12, float(Text("Ag", font=font, font_size=font_size).height))
    line_mobs: List[Any] = []
    for raw_line in code_lines:
        stripped = raw_line.lstrip(" ")
        if stripped:
            line_font = sanitize_font_for_text(stripped, font)
            txt = Text(stripped, font=line_font, font_size=font_size, color=WHITE)
            setattr(txt, "_algopace_text_line", True)
            setattr(txt, "_algopace_font", line_font)
            setattr(txt, "_algopace_raw_text", stripped)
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
    bg.move_to(content.get_center() + LEFT * ((pad_left - pad_right) * 0.5))

    panel = VGroup(bg, content)
    gutter_fraction = (pad_left * 0.5) / max(bg_w, 1e-3)
    return panel, line_mobs, bg, gutter_fraction


def build_info_card(
    title_text: str,
    bullet_lines: Sequence[str],
    title_color: str = "#8be9fd",
    border_color: str = "#3b82f6",
    bg_color: str = "#111b2b",
    title_font_size: float = 21.0,
    bullet_font_size: float = 16.0,
    line_buff: float = 0.18,
) -> Any:
    """Build a reusable frosted Chinese/code info card (Analogy, Struct summary, or Complexity card)."""
    from manim import BOLD, DOWN, LEFT, RoundedRectangle, Text, VGroup, WHITE  # type: ignore

    t_font = sanitize_font_for_text(title_text, "Microsoft YaHei")
    title = Text(title_text, font=t_font, font_size=title_font_size, color=title_color, weight=BOLD)
    setattr(title, "_algopace_text_line", True)
    setattr(title, "_algopace_font", t_font)
    setattr(title, "_algopace_raw_text", str(title_text))

    palette = [WHITE, "#e2e8f0", "#ffd166", "#80ed99", "#8be9fd", "#cbd5e1"]
    b_mobs = []
    for idx, line in enumerate(bullet_lines):
        clean = str(line or "").strip()
        if not clean:
            continue
        b_font = sanitize_font_for_text(clean, "Microsoft YaHei")
        bm = Text(clean, font=b_font, font_size=bullet_font_size, color=palette[idx % len(palette)])
        setattr(bm, "_algopace_text_line", True)
        setattr(bm, "_algopace_font", b_font)
        setattr(bm, "_algopace_raw_text", clean)
        b_mobs.append(bm)

    bullets = VGroup(*b_mobs).arrange(DOWN, aligned_edge=LEFT, buff=line_buff) if b_mobs else VGroup()
    inner = VGroup(title, bullets).arrange(DOWN, aligned_edge=LEFT, buff=0.24) if b_mobs else VGroup(title)
    bg = RoundedRectangle(
        width=inner.width + 0.46,
        height=inner.height + 0.42,
        corner_radius=0.14,
        color=border_color,
        fill_color=bg_color,
        fill_opacity=0.94,
        stroke_width=2.0,
    ).move_to(inner.get_center())
    return VGroup(bg, inner)


def build_variable_monitor_bar(
    var_names: Sequence[str],
    initial_values: Optional[Dict[str, str]] = None,
    title_text: str = "实时变量监视",
) -> Tuple[Any, Dict[str, Any], Dict[str, Any]]:
    """Build a fixed-width pill bar displaying live scalar variables without overflowing Z_PRIMARY.

    Returns:
        `(bar_vgroup, pill_bg_map, val_text_map)`
    """
    from manim import BOLD, DOWN, LEFT, RIGHT, RoundedRectangle, Text, UP, VGroup  # type: ignore

    init_vals = initial_values or {}
    names = list(var_names)[:8] or ["i", "j"]
    pill_bgs: Dict[str, Any] = {}
    val_mobs: Dict[str, Any] = {}
    pills = VGroup()
    for vn in names:
        bg = RoundedRectangle(
            width=0.94,
            height=0.58,
            corner_radius=0.08,
            color="#334155",
            fill_color="#111827",
            fill_opacity=0.95,
            stroke_width=1.4,
        )
        k_font = sanitize_font_for_text(vn, "Consolas")
        k_txt = Text(str(vn)[:8], font=k_font, font_size=12, color="#94a3b8")
        v_str = str(init_vals.get(vn, "-"))[:8]
        v_font = sanitize_font_for_text(v_str, "Consolas")
        v_txt = Text(v_str, font=v_font, font_size=16, color="#fde68a", weight=BOLD)
        k_txt.move_to(bg.get_top() + DOWN * 0.14)
        v_txt.move_to(bg.get_bottom() + UP * 0.17)
        setattr(k_txt, "_algopace_text_line", True)
        setattr(k_txt, "_algopace_font", k_font)
        setattr(k_txt, "_algopace_raw_text", str(vn)[:8])
        setattr(v_txt, "_algopace_text_line", True)
        setattr(v_txt, "_algopace_font", v_font)
        setattr(v_txt, "_algopace_raw_text", v_str)
        pill_bgs[vn] = bg
        val_mobs[vn] = v_txt
        pills.add(VGroup(bg, k_txt, v_txt))
    pills.arrange(RIGHT, buff=0.10)
    hdr = Text(title_text, font=sanitize_font_for_text(title_text, "Microsoft YaHei"), font_size=14, color="#38bdf8")
    setattr(hdr, "_algopace_text_line", True)
    setattr(hdr, "_algopace_font", "Microsoft YaHei")
    setattr(hdr, "_algopace_raw_text", title_text)
    bar = VGroup(hdr, pills).arrange(DOWN, aligned_edge=LEFT, buff=0.08)
    return bar, pill_bgs, val_mobs


def update_variable_monitor_anims(
    pill_bgs: Dict[str, Any],
    val_mobs: Dict[str, Any],
    updates: Dict[str, str],
    highlight_keys: Sequence[str] = (),
) -> List[Any]:
    """Return Manim ReplacementTransform + stroke highlight animations updating variable pills in place."""
    from manim import BOLD, ReplacementTransform, Text  # type: ignore

    anims: List[Any] = []
    hi_set = set(highlight_keys) or set(updates.keys())
    for k, bg in pill_bgs.items():
        is_hi = k in hi_set
        anims.append(
            bg.animate.set_stroke(
                color="#fbbf24" if is_hi else "#334155",
                width=2.5 if is_hi else 1.4,
            )
        )
    for k, raw_val in updates.items():
        if k not in val_mobs or k not in pill_bgs:
            continue
        old_mob = val_mobs[k]
        bg = pill_bgs[k]
        target_center = old_mob.get_center()
        v_str = str(raw_val)[:10]
        v_font = sanitize_font_for_text(v_str, "Consolas")
        new_mob = Text(
            v_str,
            font=v_font,
            font_size=15,
            color="#80ed99" if k in hi_set else "#fde68a",
            weight=BOLD,
        )
        if new_mob.width > bg.width * 0.78:
            new_mob.scale_to_fit_width(bg.width * 0.78)
        if new_mob.height > bg.height * 0.42:
            new_mob.scale_to_fit_height(bg.height * 0.42)
        new_mob.move_to(target_center)
        setattr(new_mob, "_algopace_text_line", True)
        setattr(new_mob, "_algopace_font", v_font)
        setattr(new_mob, "_algopace_raw_text", v_str)
        val_mobs[k] = new_mob
        anims.append(ReplacementTransform(old_mob, new_mob))
    return anims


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

        safe_idx = max(0, min(len(self.line_mobs) - 1, int(line_idx)))
        gx = float(self.bg_rect.get_left()[0]) + float(self.bg_rect.width) * self.gutter_fraction
        gy = float(self.line_mobs[safe_idx].get_center()[1])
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

        if not self.line_mobs:
            return []
        safe_primary = max(0, min(len(self.line_mobs) - 1, int(primary_idx)))
        anims: List[Any] = []
        new_set = {safe_primary, *[int(s) for s in secondary_indices if 0 <= int(s) < len(self.line_mobs)]}
        for old_idx in self.active_indices:
            if old_idx not in new_set and 0 <= old_idx < len(self.line_mobs):
                anims.append(self.line_mobs[old_idx].animate.set_color(dim_color))

        anims.append(self.line_mobs[safe_primary].animate.set_color(primary_color))
        for sec_idx in new_set:
            if sec_idx != safe_primary:
                anims.append(self.line_mobs[sec_idx].animate.set_color(secondary_color))

        target_pos = self._pointer_pos(safe_primary)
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
