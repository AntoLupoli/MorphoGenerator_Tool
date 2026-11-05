"""
InletColorDialog — Custom color picker for MorphoGenerator inlets.

Provides:
- Multiple curated palettes (Vibrant, Pastel, Warm, Cool, Scientific)
- Interactive color swatches
- Manual HEX input with live preview (supports e.g. '0088FE' or '#0088FE')
- Reset to default option
"""

from typing import Callable, Optional, Sequence
import re
import customtkinter as ctk

try:
    from app.theme import COLORS, FONTS, CORNER_RADIUS
except ImportError:
    from theme import COLORS, FONTS, CORNER_RADIUS


PALETTES = {
    "Vibrant": [
        "#EF4444", "#0088FE", "#00C49F", "#FFBB28", "#FF8042",
        "#8884D8", "#E91E63", "#00E5FF", "#76FF03", "#AB47BC",
        "#26A69A", "#3F51B5", "#8D6E63", "#78909C", "#FDD835",
        "#111827",
    ],
    "Pastel": [
        "#FCA5A5", "#93C5FD", "#6EE7B7", "#FDE68A", "#FDBA74",
        "#C4B5FD", "#F9A8D4", "#67E8F9", "#BEF264", "#D8B4FE",
        "#5EEAD4", "#FDA4AF", "#A5B4FC", "#D6D3D1", "#CBD5E1",
        "#FEF08A",
    ],
    "Warm & Fire": [
        "#7F1D1D", "#991B1B", "#DC2626", "#EF4444", "#F87171",
        "#C2410C", "#EA580C", "#F97316", "#FB923C", "#B45309",
        "#D97706", "#F59E0B", "#FBBF24", "#CA8A04", "#FACC15",
        "#FEF08A",
    ],
    "Cool & Ocean": [
        "#1E3A8A", "#1D4ED8", "#2563EB", "#3B82F6", "#60A5FA",
        "#0E7490", "#06B6D4", "#22D3EE", "#047857", "#059669",
        "#10B981", "#34D399", "#4338CA", "#6366F1", "#818CF8",
        "#A5B4FC",
    ],
    "Scientific": [
        "#440154", "#482878", "#3E4A89", "#31688E", "#26828E",
        "#1F9E89", "#35B779", "#6DCD59", "#B4DE2C", "#FDE725",
        "#30123B", "#466BE3", "#1AE4B6", "#A2FC3C", "#FABA39",
        "#E14418",
    ],
}


def normalize_hex_color(val: str) -> Optional[str]:
    """Validate and return normalized 6-digit hex color like #0088FE. Returns None if invalid."""
    if not val:
        return None
    s = val.strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return f"#{s.upper()}"
    if re.fullmatch(r"[0-9a-fA-F]{3}", s):
        expanded = "".join(ch * 2 for ch in s)
        return f"#{expanded.upper()}"
    return None


class InletColorDialog(ctk.CTkToplevel):
    """Modern modal dialog for choosing or entering an inlet's color."""

    def __init__(
        self,
        parent,
        inlet_name: str,
        current_color: str,
        default_color: str,
        on_apply: Callable[[str], None],
    ):
        super().__init__(parent)

        self._inlet_name = inlet_name
        self._current_color = normalize_hex_color(current_color) or "#0088FE"
        self._default_color = normalize_hex_color(default_color) or "#0088FE"
        self._selected_color = self._current_color
        self._on_apply = on_apply

        self.title(f"Custom Color — {self._inlet_name}")
        self.geometry("460x520")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_primary"])

        # Center on parent window
        self.transient(parent)
        try:
            self.update_idletasks()
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            px = parent.winfo_rootx()
            py = parent.winfo_rooty()
            w, h = 460, 520
            cx = max(50, px + (pw - w) // 2)
            cy = max(50, py + (ph - h) // 2)
            self.geometry(f"{w}x{h}+{cx}+{cy}")
        except Exception:
            pass

        self._build_ui()
        self.grab_set()
        self.focus_force()

    def _build_ui(self):
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=20, pady=20)

        # Header: Inlet Name & Status
        hdr_frame = ctk.CTkFrame(container, fg_color="transparent")
        hdr_frame.pack(fill="x", pady=(0, 14))

        ctk.CTkLabel(
            hdr_frame,
            text=f"🎨 {self._inlet_name}",
            font=FONTS["heading"],
            text_color=COLORS["text_primary"],
            anchor="w",
        ).pack(side="left")

        # Preview of Current vs New Color
        preview_box = ctk.CTkFrame(
            container,
            fg_color=COLORS["bg_secondary"],
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
        )
        preview_box.pack(fill="x", pady=(0, 16))

        p_inner = ctk.CTkFrame(preview_box, fg_color="transparent")
        p_inner.pack(padx=16, pady=12, fill="x")

        # Current swatch
        ctk.CTkLabel(
            p_inner, text="Current:", font=FONTS["caption"], text_color=COLORS["text_secondary"]
        ).pack(side="left", padx=(0, 6))

        self._current_swatch = ctk.CTkFrame(
            p_inner, width=28, height=28, corner_radius=6, fg_color=self._current_color
        )
        self._current_swatch.pack(side="left", padx=(0, 16))

        # Arrow indicator
        ctk.CTkLabel(
            p_inner, text="➔", font=FONTS["body_bold"], text_color=COLORS["text_tertiary"]
        ).pack(side="left", padx=(0, 16))

        # Selected / New swatch
        ctk.CTkLabel(
            p_inner, text="New:", font=FONTS["caption"], text_color=COLORS["text_secondary"]
        ).pack(side="left", padx=(0, 6))

        self._selected_swatch = ctk.CTkFrame(
            p_inner, width=32, height=32, corner_radius=6, fg_color=self._selected_color
        )
        self._selected_swatch.pack(side="left", padx=(0, 8))

        self._hex_badge = ctk.CTkLabel(
            p_inner,
            text=self._selected_color,
            font=FONTS["mono_bold"],
            text_color=COLORS["text_primary"],
        )
        self._hex_badge.pack(side="left")

        # Palette Selector
        ctk.CTkLabel(
            container,
            text="Choose from Palette:",
            font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        self._palette_tabs = ctk.CTkSegmentedButton(
            container,
            values=list(PALETTES.keys()),
            command=self._on_palette_changed,
            font=FONTS["caption"],
            selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"],
            unselected_color=COLORS["bg_secondary"],
            unselected_hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            corner_radius=CORNER_RADIUS,
            height=28,
        )
        self._palette_tabs.set("Vibrant")
        self._palette_tabs.pack(fill="x", pady=(0, 10))

        # Swatch Grid Container
        self._grid_frame = ctk.CTkFrame(
            container,
            fg_color=COLORS["bg_secondary"],
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
        )
        self._grid_frame.pack(fill="x", pady=(0, 16), padx=2)

        self._render_swatch_grid("Vibrant")

        # Manual HEX Entry
        ctk.CTkLabel(
            container,
            text="Or Enter Custom HEX Code:",
            font=FONTS["subheading"],
            text_color=COLORS["text_primary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        hex_entry_frame = ctk.CTkFrame(container, fg_color="transparent")
        hex_entry_frame.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            hex_entry_frame,
            text="#",
            font=FONTS["mono_bold"],
            text_color=COLORS["text_secondary"],
        ).pack(side="left", padx=(0, 4))

        self._entry_hex = ctk.CTkEntry(
            hex_entry_frame,
            width=160,
            height=34,
            font=FONTS["mono"],
            fg_color=COLORS["bg_secondary"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            placeholder_text="0088FE",
        )
        clean_hex = self._selected_color.lstrip("#")
        self._entry_hex.insert(0, clean_hex)
        self._entry_hex.pack(side="left", padx=(0, 10))
        self._entry_hex.bind("<KeyRelease>", self._on_hex_entry_change)
        self._entry_hex.bind("<Return>", lambda e: self._on_apply_clicked())

        self._entry_preview = ctk.CTkFrame(
            hex_entry_frame,
            width=32,
            height=32,
            corner_radius=6,
            fg_color=self._selected_color,
        )
        self._entry_preview.pack(side="left", padx=(0, 10))

        self._status_label = ctk.CTkLabel(
            hex_entry_frame,
            text="✓ Valid HEX",
            font=FONTS["caption"],
            text_color=COLORS["success"],
        )
        self._status_label.pack(side="left")

        # Bottom Action Buttons
        btn_frame = ctk.CTkFrame(container, fg_color="transparent")
        btn_frame.pack(fill="x", side="bottom", pady=(10, 0))

        # Reset button on the left
        ctk.CTkButton(
            btn_frame,
            text="↺ Reset Default",
            font=FONTS["body"],
            fg_color=COLORS["bg_secondary"],
            hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_secondary"],
            corner_radius=CORNER_RADIUS,
            height=34,
            width=120,
            command=self._on_reset_default,
        ).pack(side="left")

        # Apply & Cancel on the right
        self._btn_apply = ctk.CTkButton(
            btn_frame,
            text="Apply",
            font=FONTS["body_bold"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text_on_accent"],
            corner_radius=CORNER_RADIUS,
            height=34,
            width=100,
            command=self._on_apply_clicked,
        )
        self._btn_apply.pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            btn_frame,
            text="Cancel",
            font=FONTS["body"],
            fg_color=COLORS["bg_secondary"],
            hover_color=COLORS["bg_hover"],
            text_color=COLORS["text_primary"],
            corner_radius=CORNER_RADIUS,
            height=34,
            width=80,
            command=self.destroy,
        ).pack(side="right")

    def _render_swatch_grid(self, palette_name: str):
        for w in self._grid_frame.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass

        colors = PALETTES.get(palette_name, PALETTES["Vibrant"])
        cols = 8
        grid_inner = ctk.CTkFrame(self._grid_frame, fg_color="transparent")
        grid_inner.pack(padx=12, pady=12)

        for i, hex_code in enumerate(colors):
            row = i // cols
            col = i % cols
            # Small square swatch button
            is_active = (hex_code.upper() == self._selected_color.upper())
            border_c = COLORS["accent"] if is_active else COLORS["border"]
            border_w = 2 if is_active else 1

            btn = ctk.CTkButton(
                grid_inner,
                text="",
                width=34,
                height=34,
                corner_radius=6,
                fg_color=hex_code,
                hover_color=hex_code,
                border_color=border_c,
                border_width=border_w,
                command=lambda c=hex_code: self._on_swatch_clicked(c),
            )
            btn.grid(row=row, column=col, padx=4, pady=4)

    def _on_palette_changed(self, palette_name: str):
        self._render_swatch_grid(palette_name)

    def _on_swatch_clicked(self, hex_code: str):
        self._set_selected_color(hex_code)
        clean = hex_code.lstrip("#")
        self._entry_hex.delete(0, "end")
        self._entry_hex.insert(0, clean)
        self._status_label.configure(text="✓ Valid HEX", text_color=COLORS["success"])
        self._btn_apply.configure(state="normal")
        # Re-render active border
        self._render_swatch_grid(self._palette_tabs.get())

    def _on_hex_entry_change(self, event=None):
        val = self._entry_hex.get().strip()
        norm = normalize_hex_color(val)
        if norm is not None:
            self._set_selected_color(norm)
            self._status_label.configure(text="✓ Valid HEX", text_color=COLORS["success"])
            self._btn_apply.configure(state="normal")
            self._render_swatch_grid(self._palette_tabs.get())
        else:
            self._status_label.configure(text="⚠ Invalid HEX", text_color=COLORS["error"])
            self._btn_apply.configure(state="disabled")

    def _set_selected_color(self, hex_code: str):
        self._selected_color = hex_code.upper()
        self._selected_swatch.configure(fg_color=self._selected_color)
        self._entry_preview.configure(fg_color=self._selected_color)
        self._hex_badge.configure(text=self._selected_color)

    def _on_reset_default(self):
        self._on_swatch_clicked(self._default_color)

    def _on_apply_clicked(self):
        if self._selected_color:
            try:
                self._on_apply(self._selected_color)
            except Exception as e:
                print("Error applying color:", e)
        self.destroy()
