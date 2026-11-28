"""
Select Parameters – Simulate / Optimize view.

• Simulate:        Choose (N, Q) → display all output metrics in styled cards
                   alongside the corresponding streamline image.
• Optimize:        Choose a target metric + value → find (N, Q) pairs that
                   match within a tolerance band, shown as a sorted table.
"""

import sys
from pathlib import Path
from typing import Optional, List, Union, Tuple
_TOOL_ROOT = Path(__file__).resolve().parents[2]
if str(_TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(_TOOL_ROOT))

import math
import customtkinter
from PIL import Image, ImageTk

from app.theme import (
    COLORS, FONTS, MONO_FAMILY as _MONO_FAMILY,
    PAD_SM, PAD_MD, PAD_LG, CORNER_RADIUS,
    get_line_sample_icon,
)
from app.core.solver import forward, inverse, parametric_sweep
from app.core import correlations
from app.core.image_loader import streamline_image_path
import app.i18n as i18n
from app.core.sector_renderer import (
    get_visualizer_for_n,
    calculate_physical_radius,
    CENTRAL_COLOR,
    SIDE_PALETTE,
    BLADE_DOWN_COLOR,
    BLADE_UP_COLOR,
    WALL_COLOR,
)
from app.core.coaxial_renderer import (
    get_visualizer_for_n as get_radial_visualizer_for_n,
    MorphoVisualizerRadially,
    CoaxialLayer,
    RADIAL_PALETTE,
    COAXIAL_COLOR_INNER,
    COAXIAL_COLOR_OUTER,
)
try:
    from app.views.color_picker_dialog import InletColorDialog
except ImportError:
    from color_picker_dialog import InletColorDialog


# Main View

class ParametersView(customtkinter.CTkFrame):
    """'Select Parameters' panel with Simulate / Optimize modes."""

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.configure(fg_color=COLORS["bg_primary"])

        self._photo_ref_central = None  # prevent GC for central PNG
        self._photo_ref_side = None     # prevent GC for side PNG
        self._photo_ref_dual = None     # prevent GC for dynamic dual visualization
        self._current_dual_pil = None   # raw PIL image for responsive resizing
        self._img_resize_timer = None   # debounce timer for configure resize
        self._panel_left_width = 240    # default left panel width (cards)
        self._is_dragging_splitter = False
        self._drag_start_x = 0
        self._drag_start_w = 240
        self._rot_debounce_id = None    # timer ID for debounced slider update
        self._radial_debounce_id = None # timer ID for debounced radial update

        # Auto-rotation state
        self._is_autorotating = False
        self._autorot_timer_id = None
        self._in_autorot_step = False
        self._side_n_var = customtkinter.StringVar(value="2")

        # Inlet configuration variables
        self._inlet_type_var = customtkinter.StringVar(value="Angular")
        self._radial_layers_var = customtkinter.StringVar(value="2")
        self._radial_mode_var = customtkinter.StringVar(value="Equal Area")
        self._radial_color_mode_var = customtkinter.StringVar(value="Alternating")
        self._angular_color_mode_var = customtkinter.StringVar(value="Auto")
        self._radial_top_view_var = customtkinter.StringVar(value="Device")

        # Custom inlet colors state
        self._custom_central_color: str = CENTRAL_COLOR
        self._custom_peripheral_colors: list[str] = list(SIDE_PALETTE)
        self._current_inlet_hitboxes: list[dict] = []
        self._last_img_display_box = (0, 0, 1, 1)

        # Mode selector (top)
        top_bar = customtkinter.CTkFrame(self, fg_color="transparent")
        top_bar.pack(fill="x", padx=PAD_LG, pady=(PAD_LG, PAD_SM))

        self._mode_btn = customtkinter.CTkSegmentedButton(
            top_bar,
            values=["Simulate", "Optimize"],
            command=self._on_mode_change,
            font=FONTS["subheading"],
            selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"],
            unselected_color=COLORS["bg_tertiary"],
            unselected_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            text_color_disabled=COLORS["text_tertiary"],
            corner_radius=CORNER_RADIUS,
        )
        self._mode_btn.set("Simulate")
        self._mode_btn.pack(side="left")

        btn_help = customtkinter.CTkButton(
            top_bar, text=i18n.t("btn_help"), font=FONTS["body"],
            fg_color=COLORS["bg_tertiary"], hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"], width=80,
            command=self._show_info_modal
        )
        btn_help.pack(side="right")

        # Dynamic subtitle (description of the active mode)
        self._MODE_DESCS = {
            "Simulate": "Select N and Q to compute all output metrics.",
            "Optimize": "Specify a target metric and value to find matching (N, Q) pairs.",
        }
        self._subtitle_label = customtkinter.CTkLabel(
            self,
            text=self._MODE_DESCS["Simulate"],
            font=FONTS["body"],
            text_color=COLORS["text_tertiary"],
            anchor="w",
        )
        self._subtitle_label.pack(fill="x", padx=PAD_LG, pady=(0, PAD_SM))

        # Container that swaps between simulate / optimize
        self._container = customtkinter.CTkFrame(self, fg_color="transparent")
        self._container.pack(fill="both", expand=True,
                             padx=PAD_LG, pady=(0, PAD_LG))

        # Build both panels (only one visible at a time)
        self._fwd_frame = self._build_forward_panel(self._container)
        self._inv_frame = self._build_inverse_panel(self._container)

        # Show Simulate panel by default
        self._fwd_frame.pack(fill="both", expand=True)
        self.after(100, self._on_fwd_calculate)

    # ══════════════════════════════════════════════════════════════════════
    #  MODE SWITCH
    # ══════════════════════════════════════════════════════════════════════

    def _on_mode_change(self, mode: str):
        self._stop_autorotation()
        self._subtitle_label.configure(text=self._MODE_DESCS.get(mode, ""))
        if mode == "Simulate":
            self._inv_frame.pack_forget()
            self._fwd_frame.pack(fill="both", expand=True)
        else:
            self._fwd_frame.pack_forget()
            self._inv_frame.pack(fill="both", expand=True)

    def destroy(self):
        self._stop_autorotation()
        super().destroy()

    # ══════════════════════════════════════════════════════════════════════
    #  FORWARD MODE
    # ══════════════════════════════════════════════════════════════════════

    def _build_forward_panel(self, parent) -> customtkinter.CTkFrame:
        frame = customtkinter.CTkFrame(parent, fg_color="transparent")

        # Input controls bar
        ctrl = customtkinter.CTkFrame(frame, fg_color=COLORS["bg_secondary"],
                                      corner_radius=CORNER_RADIUS)
        ctrl.pack(fill="x", pady=(0, PAD_MD))

        # N dropdown
        customtkinter.CTkLabel(
            ctrl, text="N", font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, padx=(PAD_LG, PAD_SM), pady=(PAD_MD, 2),
               sticky="w")

        self._fwd_n_var = customtkinter.StringVar(value="4")
        customtkinter.CTkOptionMenu(
            ctrl,
            variable=self._fwd_n_var,
            values=[str(n) for n in correlations.VALID_N],
            font=FONTS["body"],
            dropdown_font=FONTS["body"],
            fg_color=COLORS["bg_tertiary"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_secondary"],
            dropdown_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            dropdown_text_color=COLORS["text_primary"],
            width=80,
            command=lambda _: self._on_fwd_calculate(),
        ).grid(row=0, column=1, padx=(0, PAD_LG), pady=(PAD_MD, 2))

        # N info label
        customtkinter.CTkLabel(
            ctrl, text="blade pair count",
            font=FONTS["caption"],
            text_color=COLORS["text_secondary"],
        ).grid(row=1, column=0, columnspan=2, padx=(PAD_LG, PAD_LG), pady=(0, PAD_SM), sticky="w")

        # Q entry + slider
        customtkinter.CTkLabel(
            ctrl, text="Q", font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=2, padx=(PAD_LG, PAD_SM), pady=(PAD_MD, 2),
               sticky="w")

        self._fwd_q_entry = customtkinter.CTkEntry(
            ctrl, width=72, font=FONTS["mono"],
            fg_color=COLORS["bg_tertiary"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            placeholder_text="0.50",
        )
        self._fwd_q_entry.insert(0, "0.50")
        self._fwd_q_entry.grid(row=0, column=3, padx=(0, PAD_SM), pady=(PAD_MD, 2))
        self._fwd_q_entry.bind("<KeyRelease>", self._on_fwd_q_entry_typed)

        self._fwd_q_slider = customtkinter.CTkSlider(
            ctrl, from_=0.05, to=0.95, number_of_steps=90, width=170,
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            progress_color=COLORS["accent"],
            fg_color=COLORS["bg_tertiary"],
            command=self._on_fwd_q_slider,
        )
        self._fwd_q_slider.set(0.50)
        self._fwd_q_slider.grid(row=0, column=4, padx=(0, PAD_SM), pady=(PAD_MD, 2))

        # Q info label
        customtkinter.CTkLabel(
            ctrl, text="flow ratio  (0.05 – 0.95)",
            font=FONTS["caption"],
            text_color=COLORS["text_secondary"],
        ).grid(row=1, column=2, columnspan=3, padx=(PAD_LG, PAD_SM), pady=(0, PAD_SM), sticky="w")

        # Inlet Type selector (Angular vs Radial)
        inlet_type_ctrl = customtkinter.CTkFrame(ctrl, fg_color="transparent")
        inlet_type_ctrl.grid(row=0, column=5, padx=(PAD_MD, PAD_SM), pady=(PAD_MD, 2))

        customtkinter.CTkLabel(
            inlet_type_ctrl,
            text="Inlet:",
            font=FONTS["body"],
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, PAD_SM))

        self._inlet_type_btn = customtkinter.CTkSegmentedButton(
            inlet_type_ctrl,
            values=["Angular", "Radial"],
            variable=self._inlet_type_var,
            command=self._on_inlet_type_changed,
            font=FONTS["body"],
            selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"],
            unselected_color=COLORS["bg_tertiary"],
            unselected_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            corner_radius=CORNER_RADIUS,
            height=32,
        )
        self._inlet_type_btn.set("Angular")
        self._inlet_type_btn.pack(side="left")

        customtkinter.CTkLabel(
            ctrl, text="inlet type",
            font=FONTS["caption"],
            text_color=COLORS["text_secondary"],
        ).grid(row=1, column=5, padx=(PAD_MD, PAD_SM), pady=(0, PAD_SM), sticky="w")

        # Inlets / Rings count selector
        side_ctrl = customtkinter.CTkFrame(ctrl, fg_color="transparent")
        side_ctrl.grid(row=0, column=6, padx=(PAD_SM, PAD_LG), pady=(PAD_MD, 2))

        self._inlet_count_label = customtkinter.CTkLabel(
            side_ctrl,
            text="Inlets:",
            font=FONTS["body"],
            text_color=COLORS["text_primary"],
        )
        self._inlet_count_label.pack(side="left", padx=(0, PAD_SM))

        self._side_inlet_box = customtkinter.CTkComboBox(
            side_ctrl,
            values=["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
            width=68,
            height=34,
            font=FONTS["body"],
            dropdown_font=FONTS["body"],
            fg_color=COLORS["bg_tertiary"],
            border_color=COLORS["border"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_secondary"],
            dropdown_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            dropdown_text_color=COLORS["text_primary"],
            command=self._on_side_inlet_box_changed,
        )
        self._side_inlet_box.set("1")
        self._side_inlet_box.pack(side="left")
        self._side_inlet_box.bind("<KeyRelease>", self._on_side_inlet_box_typed)

        self._inlet_count_caption = customtkinter.CTkLabel(
            ctrl, text="number of peripheral inlets (1 – 10)",
            font=FONTS["caption"],
            text_color=COLORS["text_secondary"],
        )
        self._inlet_count_caption.grid(row=1, column=6, padx=(PAD_SM, PAD_LG), pady=(0, PAD_SM), sticky="w")

        # Collapsible Side Inlet Configuration Panel (only active for >= 2)
        self._side_inlet_frame = customtkinter.CTkFrame(
            frame, fg_color=COLORS["bg_secondary"],
            corner_radius=CORNER_RADIUS,
            border_width=1, border_color=COLORS["border"],
        )
        self._build_side_inlet_panel(self._side_inlet_frame)

        # Results area (Cards on LEFT, Draggable Splitter in MIDDLE, Images on RIGHT)
        self._fwd_results_area = customtkinter.CTkFrame(frame, fg_color="transparent")
        self._fwd_results_area.pack(fill="both", expand=True)
        self._fwd_results_area.columnconfigure(0, weight=0, minsize=self._panel_left_width)
        self._fwd_results_area.columnconfigure(1, weight=0, minsize=10)
        self._fwd_results_area.columnconfigure(2, weight=1)
        self._fwd_results_area.rowconfigure(0, weight=1)

        # LEFT: Results Cards Panel
        self._fwd_results_panel = customtkinter.CTkScrollableFrame(
            self._fwd_results_area, fg_color="transparent",
            scrollbar_button_color=COLORS["bg_tertiary"],
            scrollbar_button_hover_color=COLORS["bg_hover"],
            width=self._panel_left_width,
        )
        self._fwd_results_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 2))
        self._fwd_results_panel.columnconfigure(0, weight=1)

        # Metric cards container (shown for count <= 1, hidden for count >= 2)
        self._fwd_cards_frame = customtkinter.CTkFrame(self._fwd_results_panel, fg_color="transparent")
        self._fwd_cards_frame.pack(fill="x", pady=(0, PAD_SM // 2))
        self._fwd_cards_frame.columnconfigure(0, weight=1)
        self._fwd_cards_frame.columnconfigure(1, weight=1)



        # MIDDLE: Interactive Resize Splitter Handle
        self._resize_handle = customtkinter.CTkFrame(
            self._fwd_results_area,
            fg_color="transparent",
            width=10,
            cursor="sb_h_double_arrow",
        )
        self._resize_handle.grid(row=0, column=1, sticky="ns", padx=1)

        self._grip_line = customtkinter.CTkFrame(
            self._resize_handle,
            fg_color=COLORS["border"],
            width=3,
            corner_radius=1,
            cursor="sb_h_double_arrow",
        )
        self._grip_line.place(relx=0.5, rely=0.08, relheight=0.84, anchor="n")

        for w in (self._resize_handle, self._grip_line):
            w.bind("<Enter>", self._on_splitter_enter)
            w.bind("<Leave>", self._on_splitter_leave)
            w.bind("<Button-1>", self._on_splitter_press)
            w.bind("<B1-Motion>", self._on_splitter_motion)
            w.bind("<ButtonRelease-1>", self._on_splitter_release)

        # RIGHT / FULL: Streamline & Dual Visualization Panel
        self._img_panel = customtkinter.CTkScrollableFrame(
            self._fwd_results_area, fg_color=COLORS["bg_secondary"],
            corner_radius=CORNER_RADIUS,
            scrollbar_button_color=COLORS["bg_tertiary"],
            scrollbar_button_hover_color=COLORS["bg_hover"],
        )
        self._img_panel.grid(row=0, column=2, sticky="nsew", padx=(2, 0))
        self._img_panel.columnconfigure(0, weight=1)
        self._img_panel.bind("<Configure>", self._on_img_panel_configure)
        self._fwd_results_area.bind("<Configure>", self._on_img_panel_configure)
        if hasattr(self._img_panel, "_parent_canvas") and self._img_panel._parent_canvas is not None:
            self._img_panel._parent_canvas.bind("<Configure>", self._on_img_panel_configure)

        # Container 1: PNG Streamline previews (Central View & Side View)
        self._png_container = customtkinter.CTkFrame(self._img_panel, fg_color="transparent")
        self._png_container.pack(fill="both", expand=True, padx=PAD_SM, pady=PAD_MD)

        self._fwd_img_label_central = customtkinter.CTkLabel(
            self._png_container, text="Central View", fg_color="transparent",
            font=FONTS["caption"], text_color=COLORS["text_tertiary"]
        )
        self._fwd_img_label_central.pack(side="left", fill="both", expand=True,
                                         padx=(0, PAD_SM // 2))

        self._fwd_img_label_side = customtkinter.CTkLabel(
            self._png_container, text="Side View", fg_color="transparent",
            font=FONTS["caption"], text_color=COLORS["text_tertiary"]
        )
        self._fwd_img_label_side.pack(side="left", fill="both", expand=True,
                                      padx=(PAD_SM // 2, 0))

        # Container 2: Dynamic Dual Colored View (Inlet Plane + Outlet Plane)
        self._colored_container = customtkinter.CTkFrame(self._img_panel, fg_color="transparent")

        self._fwd_colored_image_label = customtkinter.CTkLabel(
            self._colored_container,
            text="Click 'Simulate' to render Visualization",
            fg_color="transparent",
            font=FONTS["body"],
            text_color=COLORS["text_tertiary"],
        )
        self._fwd_colored_image_label.pack(fill="both", expand=True, padx=PAD_MD, pady=(PAD_SM, 0))
        self._fwd_colored_image_label.bind("<Motion>", self._on_colored_image_hover)
        self._fwd_colored_image_label.bind("<Button-1>", self._on_colored_image_click)

        # Under-plot bar: Legend in center, Zoom scale docked in bottom-right
        self._fwd_blade_legend_frame = customtkinter.CTkFrame(
            self._colored_container, fg_color="transparent"
        )
        self._fwd_blade_legend_frame.pack(fill="x", padx=PAD_MD, pady=(4, PAD_SM))

        # Center: Legend bar
        blade_bar = customtkinter.CTkFrame(
            self._fwd_blade_legend_frame,
            fg_color=COLORS["bg_tertiary"],
            corner_radius=8,
        )
        blade_bar.pack(anchor="center", pady=2)

        # Row 1: Inlets (Central + Peripheral) & Blades (Down + Upper)
        self._legend_row_blades = customtkinter.CTkFrame(blade_bar, fg_color="transparent")
        self._legend_row_blades.pack(anchor="center", padx=10, pady=(4, 2))

        # Central inlet item (clickable to customize color)
        self._legend_central_inlet_box = customtkinter.CTkFrame(self._legend_row_blades, fg_color="transparent", cursor="hand2")
        self._legend_central_inlet_box.pack(side="left", padx=(0, 10))
        self._legend_central_dot = customtkinter.CTkLabel(
            self._legend_central_inlet_box,
            text="●",
            font=FONTS["body_bold"],
            text_color=CENTRAL_COLOR,
            cursor="hand2",
        )
        self._legend_central_dot.pack(side="left", padx=(0, 3))
        self._legend_central_label = customtkinter.CTkLabel(
            self._legend_central_inlet_box,
            text="Central inlet",
            font=FONTS["caption"],
            text_color=COLORS["text_primary"],
            cursor="hand2",
        )
        self._legend_central_label.pack(side="left")
        self._legend_central_inlet_box.bind("<Button-1>", lambda e: self._open_inlet_color_dialog("central"))
        self._legend_central_dot.bind("<Button-1>", lambda e: self._open_inlet_color_dialog("central"))
        self._legend_central_label.bind("<Button-1>", lambda e: self._open_inlet_color_dialog("central"))

        # Peripheral inlets item (dynamic colored dots + single label)
        self._legend_peripheral_inlet_box = customtkinter.CTkFrame(self._legend_row_blades, fg_color="transparent")
        self._legend_peripheral_inlet_box.pack(side="left", padx=(0, 10))
        self._legend_peripheral_dots_frame = customtkinter.CTkFrame(
            self._legend_peripheral_inlet_box, fg_color="transparent"
        )
        self._legend_peripheral_dots_frame.pack(side="left", padx=(0, 3))
        self._legend_peripheral_text_label = customtkinter.CTkLabel(
            self._legend_peripheral_inlet_box,
            text="Peripheral inlets",
            font=FONTS["caption"],
            text_color=COLORS["text_primary"],
        )
        self._legend_peripheral_text_label.pack(side="left")

        # Down blade item
        self._legend_down_blade_box = customtkinter.CTkFrame(self._legend_row_blades, fg_color="transparent")
        self._legend_down_blade_box.pack(side="left", padx=(0, 10))
        customtkinter.CTkLabel(
            self._legend_down_blade_box, image=get_line_sample_icon(BLADE_DOWN_COLOR, style="solid"), text=""
        ).pack(side="left", padx=(0, 4))
        customtkinter.CTkLabel(
            self._legend_down_blade_box, text="Down blade", font=FONTS["caption"], text_color=COLORS["text_primary"]
        ).pack(side="left")

        # Upper blade item
        self._legend_upper_blade_box = customtkinter.CTkFrame(self._legend_row_blades, fg_color="transparent")
        self._legend_upper_blade_box.pack(side="left", padx=(0, 0))
        customtkinter.CTkLabel(
            self._legend_upper_blade_box, image=get_line_sample_icon(BLADE_UP_COLOR, style="dotted"), text=""
        ).pack(side="left", padx=(0, 4))
        customtkinter.CTkLabel(
            self._legend_upper_blade_box, text="Upper blade", font=FONTS["caption"], text_color=COLORS["text_primary"]
        ).pack(side="left")

        # Row 2: Nozzle diameter and Distribution chamber boundaries
        self._legend_row_circles = customtkinter.CTkFrame(blade_bar, fg_color="transparent")
        self._legend_row_circles.pack(anchor="center", padx=10, pady=(2, 4))

        customtkinter.CTkLabel(
            self._legend_row_circles, image=get_line_sample_icon((WALL_COLOR, "#E5E7EB"), style="dashed"), text=""
        ).pack(side="left", padx=(0, 4))
        customtkinter.CTkLabel(
            self._legend_row_circles, text="Nozzle diameter: 2.0 mm", font=FONTS["caption"], text_color=COLORS["text_primary"]
        ).pack(side="left", padx=(0, 14))

        self._legend_dist_chamber_box = customtkinter.CTkFrame(self._legend_row_circles, fg_color="transparent")
        self._legend_dist_chamber_box.pack(side="left", padx=(0, 0))

        customtkinter.CTkLabel(
            self._legend_dist_chamber_box, image=get_line_sample_icon((WALL_COLOR, "#E5E7EB"), style="solid"), text=""
        ).pack(side="left", padx=(0, 4))
        customtkinter.CTkLabel(
            self._legend_dist_chamber_box, text="Distribution chamber", font=FONTS["caption"], text_color=COLORS["text_primary"]
        ).pack(side="left", padx=(0, 0))

        return frame

    # Splitter drag & Image resize handlers

    def _on_splitter_enter(self, event=None):
        self._grip_line.configure(fg_color=COLORS["accent"])

    def _on_splitter_leave(self, event=None):
        if not self._is_dragging_splitter:
            self._grip_line.configure(fg_color=COLORS["border"])

    def _on_splitter_press(self, event):
        self._is_dragging_splitter = True
        self._drag_start_x = event.x_root
        self._drag_start_w = self._fwd_results_panel.winfo_width()
        self._grip_line.configure(fg_color=COLORS["accent"])

    def _on_splitter_motion(self, event):
        if not self._is_dragging_splitter:
            return
        delta = event.x_root - self._drag_start_x
        total_w = self._fwd_results_area.winfo_width()
        new_w = max(180, min(total_w - 280, self._drag_start_w + delta))
        self._panel_left_width = new_w
        self._fwd_results_area.columnconfigure(0, minsize=new_w)
        self._fwd_results_panel.configure(width=new_w)
        if self._img_resize_timer is not None:
            self.after_cancel(self._img_resize_timer)
        self._img_resize_timer = self.after(30, self._rescale_and_display_dual_image)

    def _on_splitter_release(self, event=None):
        self._is_dragging_splitter = False
        self._grip_line.configure(fg_color=COLORS["border"])
        self._rescale_and_display_dual_image()

    def _on_img_panel_configure(self, event=None):
        if self._img_resize_timer is not None:
            self.after_cancel(self._img_resize_timer)
        self._img_resize_timer = self.after(40, self._rescale_and_display_dual_image)

    def _build_side_inlet_panel(self, parent):
        """Build the configuration panel for both Angular (sectors) and Radial (concentric) inlets."""
        # 1. Angular configuration sub-panel
        self._angular_config_panel = customtkinter.CTkFrame(parent, fg_color="transparent")

        customtkinter.CTkLabel(
            self._angular_config_panel, text="θ Rotation (°):", font=FONTS["body"],
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, PAD_SM))

        self._side_rot_entry = customtkinter.CTkEntry(
            self._angular_config_panel, width=54, font=FONTS["mono"],
            fg_color=COLORS["bg_tertiary"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            placeholder_text="0",
        )
        self._side_rot_entry.insert(0, "0")
        self._side_rot_entry.pack(side="left", padx=(0, PAD_SM))
        self._side_rot_entry.bind("<KeyRelease>", self._on_side_rot_entry)

        self._side_rot_slider = customtkinter.CTkSlider(
            self._angular_config_panel, from_=0, to=360, number_of_steps=360, width=160,
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            progress_color=COLORS["accent"],
            fg_color=COLORS["bg_tertiary"],
            command=self._on_side_rot_slider,
        )
        self._side_rot_slider.set(0)
        self._side_rot_slider.pack(side="left", padx=(0, PAD_LG))
        self._side_rot_slider.bind("<ButtonRelease-1>", self._on_side_rot_slider_release)

        self._btn_autorot = customtkinter.CTkButton(
            self._angular_config_panel,
            text="Auto-rotate",
            font=FONTS["body"],
            fg_color=COLORS["bg_tertiary"],
            hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            corner_radius=CORNER_RADIUS,
            height=32, width=100,
            command=self._toggle_autorotation,
        )
        self._btn_autorot.pack(side="left", padx=(0, PAD_LG))

        # Color mode selector for Angular
        customtkinter.CTkLabel(
            self._angular_config_panel, text="Colors:", font=FONTS["body"],
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, PAD_SM))

        self._angular_color_btn = customtkinter.CTkSegmentedButton(
            self._angular_config_panel,
            values=["Auto", "Custom"],
            variable=self._angular_color_mode_var,
            command=self._on_angular_color_mode_changed,
            font=FONTS["caption"],
            selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"],
            unselected_color=COLORS["bg_tertiary"],
            unselected_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            corner_radius=CORNER_RADIUS,
            height=30,
        )
        self._angular_color_btn.set("Auto")
        self._angular_color_btn.pack(side="left", padx=(0, PAD_MD))

        # 2. Radial configuration sub-panel
        self._radial_config_panel = customtkinter.CTkFrame(parent, fg_color="transparent")

        # Color mode
        customtkinter.CTkLabel(
            self._radial_config_panel, text="Colors:", font=FONTS["body"],
            text_color=COLORS["text_primary"],
        ).pack(side="left", padx=(0, PAD_SM))

        self._radial_color_btn = customtkinter.CTkSegmentedButton(
            self._radial_config_panel,
            values=["Alternating", "Distinct", "Custom"],
            variable=self._radial_color_mode_var,
            command=self._on_radial_param_changed,
            font=FONTS["caption"],
            selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"],
            unselected_color=COLORS["bg_tertiary"],
            unselected_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            corner_radius=CORNER_RADIUS,
            height=30,
        )
        self._radial_color_btn.set("Alternating")
        self._radial_color_btn.pack(side="left", padx=(0, PAD_MD))

        # 3. Custom Inlets quick bar (shows clickable chips when Custom color is active)
        self._custom_inlets_bar = customtkinter.CTkFrame(parent, fg_color="transparent")
        self._custom_inlets_scroll = customtkinter.CTkFrame(self._custom_inlets_bar, fg_color="transparent")
        self._custom_inlets_scroll.pack(side="left", fill="x", expand=True)

    def _get_selected_inlet_count(self) -> int:
        try:
            val = int(self._side_inlet_box.get().strip())
            return max(1, min(10, val))
        except (ValueError, TypeError):
            return 1

    def _get_selected_radial_layers(self) -> int:
        try:
            val = int(self._side_inlet_box.get().strip())
            return max(1, min(10, val))
        except (ValueError, TypeError):
            return 2

    def _on_inlet_type_changed(self, mode_str: str):
        self._stop_autorotation()
        if mode_str == "Angular":
            self._inlet_count_label.configure(text="Inlets:")
            self._side_inlet_box.configure(values=["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"])
            self._side_inlet_box.set(self._side_n_var.get())
            self._inlet_count_caption.configure(text="number of peripheral inlets (1 – 10)")
        else:
            self._inlet_count_label.configure(text="Rings:")
            self._side_inlet_box.configure(values=["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"])
            self._side_inlet_box.set(self._radial_layers_var.get())
            self._inlet_count_caption.configure(text="concentric radial rings (1 – 10)")
        self._update_display_mode()

    def _on_side_inlet_box_changed(self, value: str):
        """Called when user chooses a number from the count combo box."""
        try:
            val = int(value.strip())
            val = max(1, min(10, val))
        except (ValueError, TypeError):
            val = 1

        if self._inlet_type_var.get() == "Angular":
            self._side_n_var.set(str(val))
        else:
            val = max(1, val)
            self._radial_layers_var.set(str(val))

        self._update_display_mode()

    def _on_side_inlet_box_typed(self, event=None):
        """Handle typing directly into the combo box."""
        text = self._side_inlet_box.get().strip()
        if text.isdigit():
            val = int(text)
            if 1 <= val <= 10:
                self._on_side_inlet_box_changed(str(val))

    def _on_radial_param_changed(self, *args):
        self._update_display_mode()

    def _on_angular_color_mode_changed(self, *args):
        self._update_display_mode()

    def _update_display_mode(self, N: Optional[int] = None, Q: Optional[float] = None):
        """Route to dual visualization for Angular or Radial inlet modes."""
        if N is None:
            try:
                N = int(self._fwd_n_var.get())
            except (ValueError, TypeError):
                N = 4
        if Q is None:
            try:
                Q = float(self._fwd_q_entry.get().strip())
            except (ValueError, TypeError):
                Q = 0.50

        # Always hide PNG container – dual plots are used for all configurations
        self._png_container.pack_forget()

        # Show colored container on right (dual plots)
        self._colored_container.pack(fill="both", expand=True, padx=PAD_SM, pady=(0, PAD_MD))

        inlet_type = self._inlet_type_var.get()

        if inlet_type == "Angular":
            count = self._get_selected_inlet_count()
            if count <= 1:
                self._stop_autorotation()
                self._side_inlet_frame.pack_forget()
                # Single-inlet forward mode: show cards panel and splitter
                self._fwd_results_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 2))
                self._resize_handle.grid(row=0, column=1, sticky="ns", padx=1)
                self._fwd_results_area.columnconfigure(0, weight=0, minsize=self._panel_left_width)
                self._fwd_results_area.columnconfigure(1, weight=0, minsize=10)
                self._fwd_results_area.columnconfigure(2, weight=1)
                self._img_panel.grid(row=0, column=2, sticky="nsew", padx=(2, 0))
                self._fwd_cards_frame.pack(fill="x", pady=(0, PAD_SM // 2))

                self._load_dynamic_dual(N, Q, override_params=(1, 360.0, 0.0, "equispaced"))
            else:
                self._side_inlet_frame.pack(fill="x", pady=(0, PAD_MD), before=self._fwd_results_area)
                self._radial_config_panel.pack_forget()
                self._angular_config_panel.pack(fill="x", padx=PAD_LG, pady=PAD_SM)
                # Multi-inlet mode: hide empty left panel, expand plots to full window width!
                self._fwd_cards_frame.pack_forget()
                self._fwd_results_panel.grid_remove()
                self._resize_handle.grid_remove()
                self._fwd_results_area.columnconfigure(0, weight=0, minsize=0)
                self._fwd_results_area.columnconfigure(1, weight=0, minsize=0)
                self._fwd_results_area.columnconfigure(2, weight=1)
                self._img_panel.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=0)
                self._load_dynamic_dual(N, Q)
        else:
            # Radial inlet
            self._stop_autorotation()
            layers = self._get_selected_radial_layers()
            self._side_inlet_frame.pack(fill="x", pady=(0, PAD_MD), before=self._fwd_results_area)
            self._angular_config_panel.pack_forget()
            self._radial_config_panel.pack(fill="x", padx=PAD_LG, pady=PAD_SM)
            # Radial mode: hide empty left panel, expand plots to full window width!
            self._fwd_cards_frame.pack_forget()
            self._fwd_results_panel.grid_remove()
            self._resize_handle.grid_remove()
            self._fwd_results_area.columnconfigure(0, weight=0, minsize=0)
            self._fwd_results_area.columnconfigure(1, weight=0, minsize=0)
            self._fwd_results_area.columnconfigure(2, weight=1)
            self._img_panel.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=0)
            self._load_dynamic_dual_radial(N, Q)

    def _on_side_rot_slider(self, value):
        if self._is_autorotating and not self._in_autorot_step:
            self._stop_autorotation()
        val = int(round(float(value)))
        self._side_rot_entry.delete(0, "end")
        self._side_rot_entry.insert(0, str(val))
        if self._rot_debounce_id is not None:
            self.after_cancel(self._rot_debounce_id)
        self._rot_debounce_id = self.after(75, self._dynamic_update_dual)

    def _on_side_rot_slider_release(self, event=None):
        if self._is_autorotating and not self._in_autorot_step:
            self._stop_autorotation()
        if self._rot_debounce_id is not None:
            self.after_cancel(self._rot_debounce_id)
            self._rot_debounce_id = None
        self._dynamic_update_dual()

    def _on_side_rot_entry(self, event=None):
        if self._is_autorotating and not self._in_autorot_step:
            self._stop_autorotation()
        try:
            val = float(self._side_rot_entry.get().strip())
            clamped = max(0.0, min(360.0, val))
            self._side_rot_slider.set(clamped)
            if self._rot_debounce_id is not None:
                self.after_cancel(self._rot_debounce_id)
            self._rot_debounce_id = self.after(150, self._dynamic_update_dual)
        except ValueError:
            pass

    def _toggle_autorotation(self):
        """Toggle continuous 0° to 360° rotation animation."""
        if self._is_autorotating:
            self._stop_autorotation()
        else:
            self._start_autorotation()

    def _start_autorotation(self):
        self._is_autorotating = True
        if hasattr(self, "_btn_autorot") and self._btn_autorot.winfo_exists():
            self._btn_autorot.configure(
                text="Pause",
                fg_color="#D97706",
                hover_color="#B45309",
                text_color="#FFFFFF",
            )
        self._step_autorotation()

    def _stop_autorotation(self):
        self._is_autorotating = False
        if self._autorot_timer_id is not None:
            try:
                self.after_cancel(self._autorot_timer_id)
            except Exception:
                pass
            self._autorot_timer_id = None
        if hasattr(self, "_btn_autorot") and self._btn_autorot.winfo_exists():
            self._btn_autorot.configure(
                text="Auto-rotate",
                fg_color=COLORS["bg_tertiary"],
                hover_color=COLORS["bg_hover"],
                text_color=COLORS["text_primary"],
            )

    def _step_autorotation(self):
        """Perform one increment step in auto-rotation loop."""
        if not self._is_autorotating:
            return

        try:
            curr_val = float(self._side_rot_slider.get())
        except (ValueError, TypeError):
            curr_val = 0.0

        # Step by 2° per frame, cycling 0 -> 360
        next_val = int(round(curr_val + 2)) % 360

        self._in_autorot_step = True
        try:
            self._side_rot_slider.set(next_val)
            self._side_rot_entry.delete(0, "end")
            self._side_rot_entry.insert(0, str(next_val))
            self._dynamic_update_dual()
        except Exception as e:
            print("Auto-rotation step error:", e)
            self._stop_autorotation()
            return
        finally:
            self._in_autorot_step = False

        if self._is_autorotating:
            self._autorot_timer_id = self.after(35, self._step_autorotation)

    def _on_side_param_changed(self, *args):
        if self._rot_debounce_id is not None:
            self.after_cancel(self._rot_debounce_id)
        self._rot_debounce_id = self.after(150, self._dynamic_update_dual)

    def _reset_side_inlet_controls(self):
        self._stop_autorotation()
        self._side_inlet_box.set("1")
        self._side_n_var.set("1")
        self._side_rot_entry.delete(0, "end")
        self._side_rot_entry.insert(0, "0")
        self._side_rot_slider.set(0)
        self._update_display_mode()

    def _parse_side_inlet_params(self):
        n_sides = self._get_selected_inlet_count()
        spacing = "equispaced"
        theta = 360.0 / n_sides if n_sides > 0 else 360.0

        # rotation
        try:
            rot_text = self._side_rot_entry.get().strip()
            rotation_deg = float(rot_text) if rot_text else 0.0
        except ValueError:
            rotation_deg = 0.0

        return n_sides, theta, rotation_deg, spacing

    def _dynamic_update_dual(self):
        self._rot_debounce_id = None
        try:
            N = int(self._fwd_n_var.get())
            Q = float(self._fwd_q_entry.get().strip())
            self._update_display_mode(N, Q)
        except (ValueError, TypeError):
            pass

    # Forward callbacks

    def _on_fwd_q_slider(self, value):
        q = round(value, 2)
        self._fwd_q_entry.delete(0, "end")
        self._fwd_q_entry.insert(0, f"{q:.2f}")
        if self._rot_debounce_id is not None:
            self.after_cancel(self._rot_debounce_id)
        self._rot_debounce_id = self.after(50, self._on_fwd_calculate)

    def _on_fwd_q_entry_typed(self, event=None):
        try:
            val = float(self._fwd_q_entry.get().strip())
            if 0.05 <= val <= 0.95:
                self._fwd_q_slider.set(val)
        except (ValueError, TypeError):
            pass
        if self._rot_debounce_id is not None:
            self.after_cancel(self._rot_debounce_id)
        self._rot_debounce_id = self.after(250, self._on_fwd_calculate)

    def _on_fwd_calculate(self):
        """Run forward solver and populate result cards + streamline image."""
        # Clear previous metric cards only
        for w in self._fwd_cards_frame.winfo_children():
            w.destroy()

        # Parse inputs
        try:
            N = int(self._fwd_n_var.get())
            q_text = self._fwd_q_entry.get().strip()
            Q = float(q_text)
        except (ValueError, TypeError):
            self._show_error_card(self._fwd_cards_frame,
                                  "Invalid input — enter numeric N and Q.")
            return

        if not (0.05 <= Q <= 0.95):
            self._show_error_card(self._fwd_cards_frame,
                                  f"Q = {Q} is out of UI range [0.05, 0.95].")
            self._clear_fwd_image()
            return

        # Forward computation
        results = forward(N, Q)
        if "error" in results:
            self._show_error_card(self._fwd_cards_frame, results["error"])
            self._clear_fwd_image()
            return

        # Render cards (compact, half-size)
        row = 0
        col = 0
        for metric, data in results.items():
            short = correlations.get_short_name(metric)
            if "Boundary petal" in short or "Boundary Petal" in short:
                continue
                
            value = data["value"]
            unit  = data["unit"]
            
            card = self._make_result_card(
                self._fwd_cards_frame, short, value, unit,
            )
            card.grid(row=row, column=col, sticky="nsew", padx=3, pady=3)
            
            col += 1
            if col > 1:
                col = 0
                row += 1

        # Update streamline or dual colored view
        self._update_display_mode(N, Q)

    def _make_result_card(self, parent, name, value, unit):
        """Create a compact metric card with well-proportioned typography covering the box width."""
        card = customtkinter.CTkFrame(
            parent, fg_color=COLORS["bg_secondary"],
            corner_radius=8,
        )

        # Metric name – bold, wrapped and centered across the card
        customtkinter.CTkLabel(
            card, text=name, font=FONTS["dsi_label"],
            text_color=COLORS["text_secondary"],
            anchor="center", justify="center",
            wraplength=145,
        ).pack(fill="x", expand=True, padx=PAD_SM, pady=(6, 2))

        # Value – bold accent value (number in DSI)
        unit_str = f" {unit}" if unit else ""
        val_text = f"{value:.2f}{unit_str}"
        customtkinter.CTkLabel(
            card, text=val_text,
            font=FONTS["dsi_value"],
            text_color=COLORS["accent"],
            anchor="center",
        ).pack(fill="x", expand=True, padx=PAD_SM, pady=(2, 6))

        return card

    def _show_error_card(self, parent, message: str):
        card = customtkinter.CTkFrame(
            parent, fg_color=COLORS["bg_secondary"],
            corner_radius=CORNER_RADIUS,
        )
        card.grid(row=0, column=0, sticky="nsew", padx=PAD_SM//2, pady=PAD_SM//2)
        customtkinter.CTkLabel(
            card, text="⚠  " + message, font=FONTS["body"],
            text_color=COLORS["error"], wraplength=500,
        ).pack(padx=PAD_MD, pady=PAD_MD)

    def _load_single_image(self, path, label, default_text):
        if path is None:
            label.configure(
                image=None,
                text=default_text,
                font=FONTS["body"],
                text_color=COLORS["text_tertiary"],
            )
            return None
        try:
            pil = Image.open(path)
            # Reduced preview size by 20% (width 450 -> 360)
            pil.thumbnail((360, 256), Image.LANCZOS)
            photo = customtkinter.CTkImage(light_image=pil, dark_image=pil, size=pil.size)
            label.configure(image=photo, text="")
            return photo
        except Exception as e:
            print("Image load error:", e)
            label.configure(
                image=None, text="Error loading image",
                font=FONTS["body"], text_color=COLORS["error"],
            )
            return None

    def _load_png_streamlines(self, N: int, Q: float):
        """Load precomputed PNG streamline images (Central & Side views)."""
        q_exact = round(Q, 2)
        
        path_central = streamline_image_path(N, q_exact, view="central")
        if path_central is None:
            q_snap_02 = round(round(Q / 0.02) * 0.02, 2)
            path_central = streamline_image_path(N, q_snap_02, view="central")
        if path_central is None:
            q_snap_05 = min(0.95, max(0.05, round(round(Q / 0.05) * 0.05, 2)))
            path_central = streamline_image_path(N, q_snap_05, view="central")

        self._photo_ref_central = self._load_single_image(
            path_central, self._fwd_img_label_central, "No central image available"
        )
        
        path_side = streamline_image_path(N, q_exact, view="side")
        if path_side is None:
            q_snap_02 = round(round(Q / 0.02) * 0.02, 2)
            path_side = streamline_image_path(N, q_snap_02, view="side")
        if path_side is None:
            q_snap_05 = min(0.95, max(0.05, round(round(Q / 0.05) * 0.05, 2)))
            path_side = streamline_image_path(N, q_snap_05, view="side")

        self._photo_ref_side = self._load_single_image(
            path_side, self._fwd_img_label_side, "No side image available"
        )

    def _load_dynamic_dual(self, N: int, Q: float, override_params=None):
        """Generate and display both Inlet & Outlet planes without inside legends, and place legend under DSI cards.

        Args:
            override_params: optional tuple (n_sides, theta, rotation_deg, spacing) to bypass
                             the side inlet config panel (used when count == 2).
        """
        if override_params is not None:
            n_sides, theta, rotation_deg, spacing = override_params
        else:
            n_sides, theta, rotation_deg, spacing = self._parse_side_inlet_params()

        viz = get_visualizer_for_n(N)
        if viz is None:
            self._fwd_colored_image_label.configure(
                image=None,
                text=f"No streamline simulation file found for N = {N}.",
                font=FONTS["body"],
                text_color=COLORS["text_tertiary"],
            )
            self._photo_ref_dual = None
            self._remove_sectors_legend()
            return

        try:
            # Always use white background for clean plots (light theme)
            bg_hex = "#FFFFFF"

            is_custom = (self._angular_color_mode_var.get() == "Custom")
            c_core = self._custom_central_color if is_custom else CENTRAL_COLOR
            p_colors = self._custom_peripheral_colors if is_custom else None

            # Render dual image (Inlet on left, Outlet on right, inside legends disabled to save space)
            pil_img, sectors, r_q, hitboxes = viz.render_dual_pil(
                q_ratio=Q,
                n_sides=n_sides,
                theta=theta,
                rotation_deg=rotation_deg,
                spacing=spacing,
                point_size=1.0,
                alpha=0.75,
                figsize=(9.6, 4.8),
                dpi=120,
                bg_color=bg_hex,
                show_nozzle_circle=True,
                show_grid=True,
                show_legend=False,
                n_blades=viz.n_blades,
                show_blades=True,
                central_color=c_core,
                peripheral_colors=p_colors,
                return_hitboxes=True,
            )
            self._current_inlet_hitboxes = hitboxes

            # Store raw PIL image and rescale responsively to fit available width
            self._current_dual_pil = pil_img
            self._rescale_and_display_dual_image()

            # Under-plot legend: show blades and distribution chamber
            if hasattr(self, "_legend_row_blades") and self._legend_row_blades.winfo_exists():
                self._legend_row_blades.pack(anchor="center", padx=12, pady=(4, 2), before=self._legend_row_circles)
            if hasattr(self, "_legend_dist_chamber_box") and self._legend_dist_chamber_box.winfo_exists():
                self._legend_dist_chamber_box.pack(side="left", padx=(0, 0))

            # Update inlet markers in under-plot legend
            peripheral_colors = [s.color for s in sectors]
            self._update_under_plot_inlet_legend(peripheral_colors)
            self._update_custom_inlets_bar()

        except Exception as e:
            print("Error rendering dual planes:", e)
            try:
                self._fwd_colored_image_label._label.configure(image="")
            except Exception:
                pass
            try:
                self._fwd_colored_image_label.configure(
                    image=None,
                    text=f"Error rendering dual visualization: {e}",
                    font=FONTS["body"],
                    text_color=COLORS["error"],
                )
            except Exception:
                pass
            self._photo_ref_dual = None
            self._remove_sectors_legend()

    def _load_dynamic_dual_radial(self, N: int, Q: float):
        """Generate and display Radial / Coaxial inlet & outlet planes using coaxial_renderer."""
        viz = get_radial_visualizer_for_n(N)
        if viz is None:
            self._fwd_colored_image_label.configure(
                image=None,
                text=f"No streamline simulation file found for N = {N}.",
                font=FONTS["body"],
                text_color=COLORS["text_tertiary"],
            )
            self._photo_ref_dual = None
            self._remove_sectors_legend()
            return

        try:
            n_layers = self._get_selected_radial_layers()
            mode = "equal_area"
            is_custom = (self._radial_color_mode_var.get() == "Custom")
            c_core = self._custom_central_color if is_custom else CENTRAL_COLOR

            if is_custom:
                color_mode = "distinct"
                r_colors = self._custom_peripheral_colors
            else:
                color_mode = "alternating" if self._radial_color_mode_var.get() == "Alternating" else "distinct"
                r_colors = None

            top_view = "morphogenerator"
            r_split = None

            bg_hex = "#FFFFFF"

            pil_img, layers, r_q, hitboxes = viz.render_dual_pil(
                q_ratio=Q,
                n_layers=n_layers,
                mode=mode,
                r_split=r_split,
                color_mode=color_mode,
                colors=r_colors,
                top_view=top_view,
                point_size=1.0,
                alpha=0.75,
                figsize=(9.6, 4.8),
                dpi=120,
                bg_color=bg_hex,
                show_nozzle_circle=True,
                show_grid=True,
                show_legend=False,
                central_color=c_core,
                return_hitboxes=True,
            )
            self._current_inlet_hitboxes = hitboxes

            self._current_dual_pil = pil_img
            self._rescale_and_display_dual_image()

            # Update under-plot legend (blades row + nozzle/chamber)
            if hasattr(self, "_legend_row_blades") and self._legend_row_blades.winfo_exists():
                self._legend_row_blades.pack(anchor="center", padx=12, pady=(4, 2), before=self._legend_row_circles)
            if hasattr(self, "_legend_dist_chamber_box") and self._legend_dist_chamber_box.winfo_exists():
                self._legend_dist_chamber_box.pack(side="left", padx=(0, 0))

            # Update inlet markers in under-plot legend
            peripheral_colors = [l.color for l in layers]
            self._update_under_plot_inlet_legend(peripheral_colors)
            self._update_custom_inlets_bar()

        except Exception as e:
            print("Error rendering radial dual planes:", e)
            try:
                self._fwd_colored_image_label._label.configure(image="")
            except Exception:
                pass
            try:
                self._fwd_colored_image_label.configure(
                    image=None,
                    text=f"Error rendering radial visualization: {e}",
                    font=FONTS["body"],
                    text_color=COLORS["error"],
                )
            except Exception:
                pass
            self._photo_ref_dual = None
            self._remove_sectors_legend()

    def _rescale_and_display_dual_image(self):
        """Dynamically rescale the dual plot image to fit available width and height, applying DPI correction and zoom factor."""
        if self._current_dual_pil is None:
            return

        # 1. Determine visible canvas viewport in physical pixels
        canvas = getattr(self._img_panel, "_parent_canvas", None)
        if canvas is not None and canvas.winfo_exists() and canvas.winfo_width() > 100:
            canvas_w = canvas.winfo_width()
            canvas_h = canvas.winfo_height()
        else:
            total_w = self._fwd_results_area.winfo_width()
            if total_w <= 100:
                total_w = max(600, self.winfo_width() - 40)
            left_w = 0
            if hasattr(self, "_fwd_results_panel") and self._fwd_results_panel.winfo_ismapped():
                left_w = self._fwd_results_panel.winfo_width()
                if left_w <= 10:
                    left_w = getattr(self, "_panel_left_width", 240)
            handle_w = 0
            if hasattr(self, "_resize_handle") and self._resize_handle.winfo_ismapped():
                handle_w = self._resize_handle.winfo_width()
                if handle_w <= 2:
                    handle_w = 10
            canvas_w = max(240, total_w - left_w - handle_w - 24)

            total_h = self._fwd_results_area.winfo_height()
            if total_h <= 100:
                total_h = max(350, self.winfo_height() - 200)
            canvas_h = total_h

        # 2. Subtract legend bar height and vertical paddings
        legend_h = 0
        if hasattr(self, "_fwd_blade_legend_frame") and self._fwd_blade_legend_frame.winfo_exists():
            legend_h = self._fwd_blade_legend_frame.winfo_height()
            if legend_h <= 10:
                legend_h = self._fwd_blade_legend_frame.winfo_reqheight()
        if legend_h <= 10:
            legend_h = 65

        # Reserve space for legend + margins so legend is never pushed below viewport
        avail_pixel_w = max(180, canvas_w - 56)
        avail_pixel_h = max(140, canvas_h - legend_h - 40)

        # 3. Compute best-fit scale based on original PIL dimensions
        orig_w, orig_h = self._current_dual_pil.size
        scale_w = avail_pixel_w / orig_w
        scale_h = avail_pixel_h / orig_h
        base_scale = min(scale_w, scale_h)

        # 4. Target physical dimensions based on best-fit
        target_pw = max(50, int(orig_w * base_scale))
        target_ph = max(40, int(orig_h * base_scale))

        # 5. Convert physical pixels to CustomTkinter logical size using widget scaling
        scaling = 1.0
        if hasattr(self._fwd_colored_image_label, "_get_widget_scaling"):
            scaling = self._fwd_colored_image_label._get_widget_scaling()
        if scaling <= 0.1:
            scaling = 1.0

        logical_w = max(30, int(round(target_pw / scaling)))
        logical_h = max(25, int(round(target_ph / scaling)))

        self._photo_ref_dual = customtkinter.CTkImage(
            light_image=self._current_dual_pil,
            dark_image=self._current_dual_pil,
            size=(logical_w, logical_h),
        )

        try:
            self._fwd_colored_image_label.configure(image=self._photo_ref_dual, text="")
        except Exception:
            try:
                self._fwd_colored_image_label._label.configure(image="")
            except Exception:
                pass
            self._fwd_colored_image_label.configure(image=self._photo_ref_dual, text="")

        # Store display bounding box for click/hover coordinate mapping
        lbl_w = self._fwd_colored_image_label.winfo_width()
        lbl_h = self._fwd_colored_image_label.winfo_height()
        if lbl_w > 1 and lbl_h > 1:
            off_x = max(0, (lbl_w - logical_w) // 2)
            off_y = max(0, (lbl_h - logical_h) // 2)
            self._last_img_display_box = (off_x, off_y, logical_w, logical_h)
        else:
            self._last_img_display_box = (0, 0, logical_w, logical_h)

        # 6. Ensure viewport starts at top so legend is in full view
        if canvas is not None and canvas.winfo_exists():
            try:
                canvas.yview_moveto(0.0)
                canvas.xview_moveto(0.0)
            except Exception:
                pass

    def _update_under_plot_inlet_legend(self, peripheral_colors: list[str]):
        """Update the under-plot legend with Central inlet and dynamic Peripheral inlets markers."""
        if not hasattr(self, "_legend_peripheral_dots_frame") or not self._legend_peripheral_dots_frame.winfo_exists():
            return

        inlet_type = self._inlet_type_var.get()
        is_custom = (
            (inlet_type == "Angular" and self._angular_color_mode_var.get() == "Custom") or
            (inlet_type != "Angular" and self._radial_color_mode_var.get() == "Custom")
        )
        c_core = self._custom_central_color if is_custom else CENTRAL_COLOR

        if hasattr(self, "_legend_central_dot") and self._legend_central_dot.winfo_exists():
            self._legend_central_dot.configure(text_color=c_core)

        for w in self._legend_peripheral_dots_frame.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass

        if not peripheral_colors:
            if hasattr(self, "_legend_peripheral_inlet_box") and self._legend_peripheral_inlet_box.winfo_exists():
                self._legend_peripheral_inlet_box.pack_forget()
            return

        if hasattr(self, "_legend_peripheral_inlet_box") and self._legend_peripheral_inlet_box.winfo_exists():
            self._legend_peripheral_inlet_box.pack(
                side="left", padx=(0, 16), before=self._legend_down_blade_box
            )

        for idx, col in enumerate(peripheral_colors):
            dot = customtkinter.CTkLabel(
                self._legend_peripheral_dots_frame,
                text="●",
                font=FONTS["body_bold"],
                text_color=col,
                cursor="hand2",
            )
            dot.pack(side="left", padx=(0, 2))
            dot.bind("<Button-1>", lambda e, k=idx: self._open_inlet_color_dialog(f"peripheral_{k}"))

    def _find_hitbox_at(self, event_x: int, event_y: int) -> Optional[dict]:
        """Find an inlet hitbox in the Left Top View corresponding to label pixel coordinates."""
        if not self._current_inlet_hitboxes:
            return None

        off_x, off_y, disp_w, disp_h = getattr(self, "_last_img_display_box", (0, 0, 1, 1))
        if disp_w <= 1 or disp_h <= 1:
            disp_w = self._fwd_colored_image_label.winfo_width()
            disp_h = self._fwd_colored_image_label.winfo_height()
            off_x, off_y = 0, 0

        rx = event_x - off_x
        ry = event_y - off_y
        if rx < 0 or ry < 0 or rx > disp_w or ry > disp_h:
            return None

        best_hit = None
        best_dist = 999999.0

        for hit in self._current_inlet_hitboxes:
            cx_px = hit["u"] * disp_w
            cy_px = hit["v"] * disp_h
            r_px = max(16.0, hit["r"] * disp_w * 1.35)
            dist = math.hypot(rx - cx_px, ry - cy_px)
            if dist <= r_px and dist < best_dist:
                best_dist = dist
                best_hit = hit

        return best_hit

    def _on_colored_image_hover(self, event):
        """Update cursor to hand2 when hovering over clickable inlet hitboxes on the Top View."""
        hit = self._find_hitbox_at(event.x, event.y)
        if hit is not None:
            self._fwd_colored_image_label.configure(cursor="hand2")
        else:
            self._fwd_colored_image_label.configure(cursor="")

    def _on_colored_image_click(self, event):
        """Open custom color dialog when clicking directly on an inlet in the Top View."""
        hit = self._find_hitbox_at(event.x, event.y)
        if hit is not None:
            self._open_inlet_color_dialog(hit["id"])

    def _open_inlet_color_dialog(self, inlet_id: str):
        """Open modern color picker for Central or Peripheral inlet."""
        inlet_type = self._inlet_type_var.get()
        # Automatically activate Custom mode
        if inlet_type == "Angular":
            if self._angular_color_mode_var.get() != "Custom":
                self._angular_color_mode_var.set("Custom")
                if hasattr(self, "_angular_color_btn") and self._angular_color_btn.winfo_exists():
                    self._angular_color_btn.set("Custom")
        else:
            if self._radial_color_mode_var.get() != "Custom":
                self._radial_color_mode_var.set("Custom")
                if hasattr(self, "_radial_color_btn") and self._radial_color_btn.winfo_exists():
                    self._radial_color_btn.set("Custom")

        if inlet_id == "central":
            name = "Central Inlet"
            curr_c = self._custom_central_color
            def_c = CENTRAL_COLOR
            def apply_cb(new_c: str):
                self._custom_central_color = new_c
                self._dynamic_update_dual()
        else:
            try:
                idx = int(inlet_id.replace("peripheral_", ""))
            except ValueError:
                idx = 0
            name = f"Peripheral Inlet {idx + 1}" if inlet_type == "Angular" else f"Radial Ring {idx + 1}"
            while len(self._custom_peripheral_colors) <= idx:
                self._custom_peripheral_colors.append(SIDE_PALETTE[len(self._custom_peripheral_colors) % len(SIDE_PALETTE)])
            curr_c = self._custom_peripheral_colors[idx]
            def_c = SIDE_PALETTE[idx % len(SIDE_PALETTE)]
            def apply_cb(new_c: str, target_idx=idx):
                self._custom_peripheral_colors[target_idx] = new_c
                self._dynamic_update_dual()

        InletColorDialog(
            parent=self,
            inlet_name=name,
            current_color=curr_c,
            default_color=def_c,
            on_apply=apply_cb,
        )

    def _reset_all_custom_colors(self):
        """Reset all custom colors back to factory defaults."""
        self._custom_central_color = CENTRAL_COLOR
        self._custom_peripheral_colors = list(SIDE_PALETTE)
        self._dynamic_update_dual()

    def _update_custom_inlets_bar(self):
        """Update clickable inlet chips bar when Custom color mode is active."""
        if not hasattr(self, "_custom_inlets_bar") or not self._custom_inlets_bar.winfo_exists():
            return

        inlet_type = self._inlet_type_var.get()
        is_custom = (
            (inlet_type == "Angular" and self._angular_color_mode_var.get() == "Custom") or
            (inlet_type != "Angular" and self._radial_color_mode_var.get() == "Custom")
        )

        if not is_custom:
            self._custom_inlets_bar.pack_forget()
            return

        self._custom_inlets_bar.pack(fill="x", padx=PAD_LG, pady=(2, PAD_SM))

        for w in self._custom_inlets_scroll.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass

        customtkinter.CTkLabel(
            self._custom_inlets_scroll,
            text="Inlets:",
            font=FONTS["body_bold"],
            text_color=COLORS["text_secondary"],
        ).pack(side="left", padx=(0, 6))

        # Central inlet chip
        c_chip = customtkinter.CTkButton(
            self._custom_inlets_scroll,
            text="● Central",
            font=FONTS["caption_bold"],
            fg_color=COLORS["bg_tertiary"],
            hover_color=COLORS["bg_hover"],
            text_color=self._custom_central_color,
            corner_radius=CORNER_RADIUS,
            height=28,
            width=75,
            command=lambda: self._open_inlet_color_dialog("central"),
        )
        c_chip.pack(side="left", padx=(0, 4))

        count = self._get_selected_inlet_count() if inlet_type == "Angular" else self._get_selected_radial_layers()
        for idx in range(count):
            if idx >= len(self._custom_peripheral_colors):
                self._custom_peripheral_colors.append(SIDE_PALETTE[idx % len(SIDE_PALETTE)])
            col = self._custom_peripheral_colors[idx]
            lbl = f"● Inlet {idx + 1}" if inlet_type == "Angular" else f"● Ring {idx + 1}"
            p_chip = customtkinter.CTkButton(
                self._custom_inlets_scroll,
                text=lbl,
                font=FONTS["caption_bold"],
                fg_color=COLORS["bg_tertiary"],
                hover_color=COLORS["bg_hover"],
                text_color=col,
                corner_radius=CORNER_RADIUS,
                height=28,
                width=72,
                command=lambda k=idx: self._open_inlet_color_dialog(f"peripheral_{k}"),
            )
            p_chip.pack(side="left", padx=(0, 4))

        customtkinter.CTkButton(
            self._custom_inlets_scroll,
            text="↺ Reset",
            font=FONTS["caption"],
            fg_color=COLORS["bg_secondary"],
            hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_tertiary"],
            corner_radius=CORNER_RADIUS,
            height=28,
            width=64,
            command=self._reset_all_custom_colors,
        ).pack(side="left", padx=(8, 0))

    def _remove_sectors_legend(self):
        """Cleanup helper kept for backwards compatibility."""
        self._update_under_plot_inlet_legend([])

    def _clear_fwd_image(self):
        self._stop_autorotation()
        for lbl in (self._fwd_img_label_central, self._fwd_img_label_side, self._fwd_colored_image_label):
            try:
                lbl._label.configure(image="")
            except Exception:
                pass
        try:
            self._fwd_img_label_central.configure(image=None, text="Central View")
            self._fwd_img_label_side.configure(image=None, text="Side View")
            self._fwd_colored_image_label.configure(image=None, text="Click 'Simulate' to render Visualization")
        except Exception:
            pass
        self._photo_ref_central = None
        self._photo_ref_side = None
        self._photo_ref_dual = None
        self._remove_sectors_legend()

    # ══════════════════════════════════════════════════════════════════════
    #  INVERSE MODE
    # ══════════════════════════════════════════════════════════════════════

    def _build_inverse_panel(self, parent) -> customtkinter.CTkFrame:
        frame = customtkinter.CTkFrame(parent, fg_color="transparent")

        # Input controls
        ctrl = customtkinter.CTkFrame(frame, fg_color=COLORS["bg_secondary"],
                                      corner_radius=CORNER_RADIUS)
        ctrl.pack(fill="x", pady=(0, PAD_MD))

        # Metric dropdown
        customtkinter.CTkLabel(
            ctrl, text="Metric", font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, padx=(PAD_LG, PAD_SM), pady=PAD_MD,
               sticky="w")

        all_metrics = correlations.get_all_metrics()
        self._inv_metric_var = customtkinter.StringVar(
            value=all_metrics[0] if all_metrics else "",
        )
        customtkinter.CTkOptionMenu(
            ctrl,
            variable=self._inv_metric_var,
            values=all_metrics,
            font=FONTS["body"],
            dropdown_font=FONTS["body"],
            fg_color=COLORS["bg_tertiary"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_secondary"],
            dropdown_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            dropdown_text_color=COLORS["text_primary"],
            width=240,
        ).grid(row=0, column=1, padx=(0, PAD_LG), pady=PAD_MD)

        # Target value
        customtkinter.CTkLabel(
            ctrl, text="Value", font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=2, padx=(PAD_LG, PAD_SM), pady=PAD_MD,
               sticky="w")

        self._inv_target_entry = customtkinter.CTkEntry(
            ctrl, width=90, font=FONTS["mono"],
            fg_color=COLORS["bg_tertiary"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            placeholder_text="1.00",
        )
        self._inv_target_entry.grid(row=0, column=3, padx=(0, PAD_LG),
                                     pady=PAD_MD)

        # Tolerance
        customtkinter.CTkLabel(
            ctrl, text="Tolerance", font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=4, padx=(PAD_LG, PAD_SM), pady=PAD_MD,
               sticky="w")

        self._inv_tol_entry = customtkinter.CTkEntry(
            ctrl, width=72, font=FONTS["mono"],
            fg_color=COLORS["bg_tertiary"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            placeholder_text="0.05",
        )
        self._inv_tol_entry.insert(0, "0.05")
        self._inv_tol_entry.grid(row=0, column=5, padx=(0, PAD_LG),
                                  pady=PAD_MD)

        # N filter
        customtkinter.CTkLabel(
            ctrl, text="N", font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=6, padx=(PAD_LG, PAD_SM), pady=PAD_MD,
               sticky="w")

        self._inv_n_var = customtkinter.StringVar(value="All")
        customtkinter.CTkOptionMenu(
            ctrl,
            variable=self._inv_n_var,
            values=["All"] + [str(n) for n in correlations.VALID_N],
            font=FONTS["body"],
            dropdown_font=FONTS["body"],
            fg_color=COLORS["bg_tertiary"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_secondary"],
            dropdown_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            dropdown_text_color=COLORS["text_primary"],
            width=80,
        ).grid(row=0, column=7, padx=(0, PAD_LG), pady=PAD_MD)

        # Optimize button
        customtkinter.CTkButton(
            ctrl, text="Optimize", font=FONTS["subheading"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text_on_accent"],
            corner_radius=CORNER_RADIUS,
            height=36, width=150,
            command=self._on_inv_find,
        ).grid(row=0, column=8, padx=(PAD_SM, PAD_LG), pady=PAD_MD)

        # Results table
        self._inv_results_scroll = customtkinter.CTkScrollableFrame(
            frame, fg_color=COLORS["bg_primary"],
            corner_radius=CORNER_RADIUS,
            scrollbar_button_color=COLORS["bg_tertiary"],
            scrollbar_button_hover_color=COLORS["bg_hover"],
        )
        self._inv_results_scroll.pack(fill="both", expand=True)

        return frame

    # Inverse callbacks

    def _on_inv_find(self):
        """Run parametric sweep and display results as a sorted table."""
        # Clear previous results
        for w in self._inv_results_scroll.winfo_children():
            w.destroy()

        metric = self._inv_metric_var.get()
        try:
            target = float(self._inv_target_entry.get().strip())
        except (ValueError, TypeError):
            self._show_error_card(self._inv_results_scroll,
                                  "Enter a valid numeric target value.")
            return

        try:
            tol_text = self._inv_tol_entry.get().strip()
            tolerance = float(tol_text) if tol_text else 0.05
        except (ValueError, TypeError):
            tolerance = 0.05

        n_sel = self._inv_n_var.get()
        if n_sel == "All":
            n_values = None  # parametric_sweep defaults to all
        else:
            n_values = [int(n_sel)]

        try:
            results = parametric_sweep(
                metric=metric,
                target=target,
                tolerance=tolerance,
                N_values=n_values,
            )
        except Exception as exc:
            self._show_error_card(self._inv_results_scroll, str(exc))
            return

        if not results:
            self._show_error_card(
                self._inv_results_scroll,
                "No matching parameters found within tolerance.",
            )
            return

        if not hasattr(self, '_inv_photo_refs'):
            self._inv_photo_refs = []
        self._inv_photo_refs.clear()

        # Result cards (capped at 50 for performance)
        for i, row in enumerate(results[:50]):
            n_val = row["N"]
            q_val = row["Q"]

            card = customtkinter.CTkFrame(
                self._inv_results_scroll,
                fg_color=COLORS["bg_secondary"],
                corner_radius=8,
            )
            card.pack(fill="x", pady=(0, PAD_MD))

            txt_clr = COLORS["success"] if i == 0 else COLORS["text_primary"]
            
            # Title with N and Q
            title = customtkinter.CTkLabel(
                card, text=f"N = {n_val}   |   Q = {q_val:.2f}",
                font=FONTS["subheading"], text_color=txt_clr
            )
            title.pack(padx=PAD_MD, pady=(PAD_MD, PAD_SM), anchor="w")

            # Content frame (Metrics on left, Images on right)
            content_frame = customtkinter.CTkFrame(card, fg_color="transparent")
            content_frame.pack(fill="x", padx=PAD_MD, pady=(0, PAD_MD))
            
            # Left side: Metrics
            metrics_frame = customtkinter.CTkFrame(content_frame, fg_color="transparent")
            metrics_frame.pack(side="left", fill="y", padx=(0, PAD_MD))
            
            results_fwd = forward(n_val, q_val)
            if "error" not in results_fwd:
                for met, data in results_fwd.items():
                    short = correlations.get_short_name(met)
                    if "Boundary petal" in short or "Boundary Petal" in short:
                        continue
                    unit_str = f" {data['unit']}" if data['unit'] else ""
                    val_text = f"{data['value']:.2f}{unit_str}"
                    lbl = customtkinter.CTkLabel(
                        metrics_frame, text=f"• {short}: {val_text}",
                        font=FONTS["body"], text_color=COLORS["text_secondary"]
                    )
                    lbl.pack(anchor="w", pady=1)
            
            # Right side: Images
            img_frame = customtkinter.CTkFrame(content_frame, fg_color="transparent")
            img_frame.pack(side="left", fill="both", expand=True)
            
            lbl_central = customtkinter.CTkLabel(img_frame, text="")
            lbl_central.pack(side="left", padx=(0, PAD_MD))
            
            lbl_side = customtkinter.CTkLabel(img_frame, text="")
            lbl_side.pack(side="left")

            # Load images for matched N and Q (trying exact Q, 0.02 step, then 0.05 step)
            q_exact = round(q_val, 2)
            path_central = streamline_image_path(n_val, q_exact, view="central")
            if path_central is None:
                q_snap_02 = round(round(q_val / 0.02) * 0.02, 2)
                path_central = streamline_image_path(n_val, q_snap_02, view="central")
            if path_central is None:
                q_snap_05 = min(0.95, max(0.05, round(round(q_val / 0.05) * 0.05, 2)))
                path_central = streamline_image_path(n_val, q_snap_05, view="central")

            photo_c = self._load_single_image(path_central, lbl_central, "Central View Not Available")
            if photo_c:
                self._inv_photo_refs.append(photo_c)
                
            path_side = streamline_image_path(n_val, q_exact, view="side")
            if path_side is None:
                q_snap_02 = round(round(q_val / 0.02) * 0.02, 2)
                path_side = streamline_image_path(n_val, q_snap_02, view="side")
            if path_side is None:
                q_snap_05 = min(0.95, max(0.05, round(round(q_val / 0.05) * 0.05, 2)))
                path_side = streamline_image_path(n_val, q_snap_05, view="side")

            photo_s = self._load_single_image(path_side, lbl_side, "Side View Not Available")
            if photo_s:
                self._inv_photo_refs.append(photo_s)

        # Show count if truncated
        if len(results) > 50:
            customtkinter.CTkLabel(
                self._inv_results_scroll,
                text=f"Showing 50 of {len(results)} matches — "
                     "reduce tolerance for fewer results.",
                font=FONTS["caption"],
                text_color=COLORS["text_tertiary"],
            ).pack(pady=PAD_SM)

    def _show_info_modal(self):
        modal = customtkinter.CTkToplevel(self)
        modal.title(i18n.t("modal_params_title"))
        modal.geometry("450x300")
        modal.transient(self.winfo_toplevel())
        modal.grab_set()
        
        modal.update_idletasks()
        x = self.winfo_toplevel().winfo_x() + (self.winfo_toplevel().winfo_width() - 450) // 2
        y = self.winfo_toplevel().winfo_y() + (self.winfo_toplevel().winfo_height() - 300) // 2
        modal.geometry(f"+{x}+{y}")
        
        frame = customtkinter.CTkFrame(modal, fg_color=COLORS["bg_primary"])
        frame.pack(fill="both", expand=True, padx=PAD_MD, pady=PAD_MD)
        
        customtkinter.CTkLabel(
            frame, text=i18n.t("modal_params_title"), font=FONTS["subheading"], text_color=COLORS["text_primary"]
        ).pack(anchor="w", pady=(0, PAD_MD))
        
        customtkinter.CTkLabel(
            frame, text=i18n.t("modal_params_text"), font=FONTS["body"], text_color=COLORS["text_secondary"],
            justify="left", wraplength=400
        ).pack(anchor="w")
        
        customtkinter.CTkButton(
            frame, text="Close", command=modal.destroy, fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"], text_color=COLORS["text_on_accent"]
        ).pack(side="bottom", pady=PAD_MD)
