"""Shared Design Tokens for Agent 2 (size estimation & constraint solving)
and Agent 3 (Manim code generation & runtime layout contract).

Keeping one canonical set of style constants guarantees that intrinsic
bounding-box sizes estimated before coding closely match actual rendered
Manim Mobject sizes.
"""

from __future__ import annotations

from typing import Dict, Any
from pydantic import BaseModel, Field


class DesignTokens(BaseModel):
    """Canonical Manim geometry & typography tokens (in Manim scene units)."""

    # Standard 16:9 Manim frame: width ≈ 14.222 (16/9 * 8), height = 8.0
    canvas_width: float = Field(default=14.222, gt=0)
    canvas_height: float = Field(default=8.0, gt=0)

    # Subtitle safe zone at the bottom of the screen (hard forbidden area)
    subtitle_safe_zone_height: float = Field(default=0.72, ge=0)

    # Optional reserved width on top-right of Z_TOP_BANNER for brand logo (e.g. 1.55)
    top_banner_right_reserve: float = Field(default=0.0, ge=0)
    # Horizontal placement of Z_AUX_PANEL relative to Z_PRIMARY ("right" default, or "left" for codetest style)
    aux_panel_side: str = Field(default="right")

    # Outer viewport margins & inter-zone breathing gap
    margin_x: float = Field(default=0.35, ge=0)
    margin_y: float = Field(default=0.25, ge=0)
    zone_gap: float = Field(default=0.28, ge=0)
    element_gap: float = Field(default=0.20, ge=0)

    # Data-structure atomic geometry tokens
    cell_width: float = Field(default=0.86, gt=0)
    cell_height: float = Field(default=0.86, gt=0)
    cell_gap: float = Field(default=0.06, ge=0)
    node_radius: float = Field(default=0.36, gt=0)
    tree_h_gap: float = Field(default=0.45, gt=0)
    tree_v_gap: float = Field(default=1.05, gt=0)
    linked_list_node_width: float = Field(default=1.18, gt=0)
    linked_list_node_height: float = Field(default=0.74, gt=0)
    arrow_length: float = Field(default=0.52, gt=0)
    stack_cell_width: float = Field(default=1.45, gt=0)
    stack_cell_height: float = Field(default=0.58, gt=0)

    # Dynamic lane / corridor defaults
    index_lane_height: float = Field(default=0.38, gt=0)
    pointer_lane_height: float = Field(default=0.72, gt=0)
    swap_corridor_min_height: float = Field(default=0.85, gt=0)
    swap_corridor_max_height: float = Field(default=1.35, gt=0)

    # Typography & readability lower bounds
    title_font_size: float = Field(default=36.0, gt=0)
    body_font_size: float = Field(default=26.0, gt=0)
    code_font_size: float = Field(default=20.0, gt=0)
    min_readable_font_size: float = Field(default=16.0, gt=0)
    min_scale: float = Field(default=0.48, gt=0, le=1.0)
    max_scale: float = Field(default=1.20, ge=1.0)

    @property
    def x_min(self) -> float:
        return -self.canvas_width / 2.0 + self.margin_x

    @property
    def x_max(self) -> float:
        return self.canvas_width / 2.0 - self.margin_x

    @property
    def y_min(self) -> float:
        """Bottom usable y coordinate strictly above the subtitle safe zone."""
        return -self.canvas_height / 2.0 + self.subtitle_safe_zone_height + self.margin_y

    @property
    def y_max(self) -> float:
        return self.canvas_height / 2.0 - self.margin_y

    @property
    def usable_width(self) -> float:
        return self.x_max - self.x_min

    @property
    def usable_height(self) -> float:
        return self.y_max - self.y_min

    def to_python_dict(self) -> Dict[str, Any]:
        """Serialize tokens with derived viewport bounds for embedding in Manim code."""
        data = self.model_dump()
        data.update(
            {
                "x_min": round(self.x_min, 4),
                "x_max": round(self.x_max, 4),
                "y_min": round(self.y_min, 4),
                "y_max": round(self.y_max, 4),
                "usable_width": round(self.usable_width, 4),
                "usable_height": round(self.usable_height, 4),
            }
        )
        return data
