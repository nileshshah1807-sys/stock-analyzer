"""Colour palettes and semantic colour roles for every theme."""
from __future__ import annotations
import customtkinter as ctk

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")
# ---------- Theme ----------
class Theme:
    # NEON PROFESSIONAL PALETTE
    ACCENT = "#39ff14"; GREEN = "#39ff14"; RED = "#ff2d95"; YELLOW = "#ffb300"
    BLUE = "#00e5ff"; PURPLE = "#ff2d95"; CARD = "#1a1a1a"
    BG_DARK = "#000000"; BG_PANEL = "#121212"
    TEXT = "#ffffff"; TEXT_MUTED = "#aaaaaa"; SIDEBAR_BG = "#0a0a0a"
    # semantic roles - UI code uses THESE, never raw hex, so every palette
    # (Light Pro included) stays readable:
    #   BORDER card outlines | CARD_ALT stripes / secondary buttons | TEXT_SOFT
    #   secondary text | ON_ACCENT text on accent-coloured buttons/badges |
    #   ROW_TOP / ROW_HI Top-20 highlight rows | DANGER destructive buttons |
    #   TAB_SEL selected tab (must carry TEXT legibly)
    BORDER = "#33ff33"; CARD_ALT = "#222222"; TEXT_SOFT = "#cccccc"; ON_ACCENT = "#000000"
    ROW_TOP = "#1a3a1a"; ROW_HI = "#1a2a3a"; DANGER = "#8b1a1a"; TAB_SEL = "#00788c"
    MODE = "Dark"; NAME = "Neon Pro"
    PALETTES = {
        "Neon Pro": {"ACCENT": "#39ff14", "GREEN": "#39ff14", "RED": "#ff2d95", "YELLOW": "#ffb300", "BLUE": "#00e5ff", "PURPLE": "#ff2d95", "CARD": "#1a1a1a", "BG_DARK": "#000000", "BG_PANEL": "#121212", "TEXT": "#ffffff", "TEXT_MUTED": "#aaaaaa", "SIDEBAR_BG": "#0a0a0a", "MODE": "Dark",
                     "BORDER": "#33ff33", "CARD_ALT": "#222222", "TEXT_SOFT": "#cccccc", "ON_ACCENT": "#000000", "ROW_TOP": "#1a3a1a", "ROW_HI": "#1a2a3a", "DANGER": "#8b1a1a", "TAB_SEL": "#00788c"},
        "Dark Pro": {"ACCENT": "#4da3ff", "GREEN": "#2ecc71", "RED": "#ff6b5b", "YELLOW": "#f1c40f", "BLUE": "#4da3ff", "PURPLE": "#bb8fd6", "CARD": "#1e1e24", "BG_DARK": "#101014", "BG_PANEL": "#16161c", "TEXT": "#f0f0f0", "TEXT_MUTED": "#9a9aa5", "SIDEBAR_BG": "#0c0c10", "MODE": "Dark",
                     "BORDER": "#34343f", "CARD_ALT": "#26262e", "TEXT_SOFT": "#cfcfd6", "ON_ACCENT": "#0b0b0f", "ROW_TOP": "#1c3326", "ROW_HI": "#1c2a3d", "DANGER": "#8b1f1f", "TAB_SEL": "#2a5d97"},
        "Dark Blue": {"ACCENT": "#38bdf8", "GREEN": "#34d399", "RED": "#f87171", "YELLOW": "#fbbf24", "BLUE": "#38bdf8", "PURPLE": "#a78bfa", "CARD": "#0f1f33", "BG_DARK": "#060d17", "BG_PANEL": "#0b1828", "TEXT": "#e8f1fb", "TEXT_MUTED": "#8aa0b8", "SIDEBAR_BG": "#05090f", "MODE": "Dark",
                      "BORDER": "#1f3b5c", "CARD_ALT": "#14283f", "TEXT_SOFT": "#c8d7e8", "ON_ACCENT": "#04111f", "ROW_TOP": "#123626", "ROW_HI": "#133153", "DANGER": "#7f1d1d", "TAB_SEL": "#1d5f8f"},
        "Midnight": {"ACCENT": "#7c8cff", "GREEN": "#3ddc97", "RED": "#ff5c8a", "YELLOW": "#ffd166", "BLUE": "#6cc6ff", "PURPLE": "#b794f6", "CARD": "#14121f", "BG_DARK": "#07060d", "BG_PANEL": "#0e0c17", "TEXT": "#eceaff", "TEXT_MUTED": "#aaa6c4", "SIDEBAR_BG": "#050409", "MODE": "Dark",
                     "BORDER": "#2d2a47", "CARD_ALT": "#1c1a2b", "TEXT_SOFT": "#d2cfea", "ON_ACCENT": "#07060d", "ROW_TOP": "#163424", "ROW_HI": "#1f2547", "DANGER": "#80203c", "TAB_SEL": "#40458f"},
        "Light Pro": {"ACCENT": "#1d4ed8", "GREEN": "#166534", "RED": "#b91c1c", "YELLOW": "#92400e", "BLUE": "#1d4ed8", "PURPLE": "#6d28d9", "CARD": "#ffffff", "BG_DARK": "#f2f4f8", "BG_PANEL": "#e7ebf0", "TEXT": "#111827", "TEXT_MUTED": "#4b5563", "SIDEBAR_BG": "#dde3ea", "MODE": "Light",
                      "BORDER": "#c7d0dc", "CARD_ALT": "#eef2f7", "TEXT_SOFT": "#374151", "ON_ACCENT": "#ffffff", "ROW_TOP": "#dcfce7", "ROW_HI": "#dbeafe", "DANGER": "#b91c1c", "TAB_SEL": "#bfdbfe"},
        "High Contrast": {"ACCENT": "#ffff00", "GREEN": "#00ff00", "RED": "#ff5c5c", "YELLOW": "#ffff00", "BLUE": "#00ffff", "PURPLE": "#ff00ff", "CARD": "#000000", "BG_DARK": "#000000", "BG_PANEL": "#000000", "TEXT": "#ffffff", "TEXT_MUTED": "#ffff00", "SIDEBAR_BG": "#000000", "MODE": "Dark",
                          "BORDER": "#ffffff", "CARD_ALT": "#1a1a1a", "TEXT_SOFT": "#ffffff", "ON_ACCENT": "#000000", "ROW_TOP": "#003300", "ROW_HI": "#00224d", "DANGER": "#b30000", "TAB_SEL": "#0000b3"},
    }
    @classmethod
    def apply(cls, name):
        # Apply the REQUESTED palette (falls back to Neon Pro for unknown names)
        if name not in cls.PALETTES:
            name = "Neon Pro"
        p = cls.PALETTES[name]
        for k, v in p.items():
            setattr(cls, k, v)
        cls.NAME = name
        try:
            ctk.set_appearance_mode(p.get("MODE", "Dark"))
        except Exception:
            pass
        # CustomTkinter's stock segmented-button style is white text on grey
        # in light mode (2.1:1) - style every segmented selector (chart type,
        # forecast sessions...) from the palette instead
        try:
            seg = ctk.ThemeManager.theme["CTkSegmentedButton"]
            for k, v in (("fg_color", cls.CARD_ALT), ("unselected_color", cls.CARD_ALT),
                         ("unselected_hover_color", cls.BORDER), ("selected_color", cls.TAB_SEL),
                         ("selected_hover_color", cls.TAB_SEL), ("text_color", cls.TEXT)):
                seg[k] = [v, v]
        except Exception:
            pass
        return True
    @classmethod
    def mpl_style(cls):
        return "dark_background" if cls.MODE == "Dark" else "default"
    @classmethod
    def chart_face(cls):
        if cls.MODE == "Dark":
            return cls.BG_DARK, cls.BG_PANEL
        return "#ffffff", "#fbfcfe"   # light plot area (was #121212: black lines on black)
