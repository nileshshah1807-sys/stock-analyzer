"""Shared UI building blocks."""
from __future__ import annotations
import customtkinter as ctk
from stock_analyzer.theme import Theme

def page_heading(parent, icon, title, subtitle="", accent=None):
    if accent is None:
        accent = Theme.BLUE
    bar = ctk.CTkFrame(parent, fg_color="transparent")
    bar.pack(fill="x", padx=10, pady=(10, 8))
    bar.grid_columnconfigure(0, weight=1)
    bar.grid_columnconfigure(1, weight=0)
    left = ctk.CTkFrame(bar, fg_color="transparent")
    left.grid(row=0, column=0, sticky="w")
    accent_bar = ctk.CTkFrame(left, fg_color=accent, width=5, corner_radius=3, height=48)
    accent_bar.pack(side="left", fill="y", padx=(0, 12))
    text_frame = ctk.CTkFrame(left, fg_color="transparent")
    text_frame.pack(side="left", fill="x")
    ctk.CTkLabel(text_frame, text=f"{icon}  {title}", font=ctk.CTkFont(size=24, weight="bold"), text_color=Theme.BLUE).pack(anchor="w")
    if subtitle:
        ctk.CTkLabel(text_frame, text=subtitle, font=ctk.CTkFont(size=11), text_color=Theme.TEXT_MUTED).pack(anchor="w", pady=(0, 2))
    # an empty CTkFrame defaults to 200x200: headings with no buttons were 200 px tall
    right_frame = ctk.CTkFrame(bar, fg_color="transparent", width=1, height=1)
    right_frame.grid(row=0, column=1, sticky="e")
    return right_frame
