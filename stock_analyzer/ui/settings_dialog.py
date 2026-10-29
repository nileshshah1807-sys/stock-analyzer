"""Settings dialog (theme, AI provider, SEC contact) and backup/restore."""
from __future__ import annotations
import customtkinter as ctk
from datetime import datetime
from tkinter import filedialog, messagebox
import os
import tkinter as tk
import webbrowser
from stock_analyzer.logsetup import LOG_DIR
from stock_analyzer.sources.sec import set_sec_contact
from stock_analyzer.storage import (
    SettingsManager, WatchlistManager, delete_secret, export_user_data_bundle, import_user_data_bundle)
from stock_analyzer.theme import Theme

class SettingsMixin:
    """Settings dialog (theme, AI provider, SEC contact) and backup/restore."""
    def _open_log_folder(self):
        """The log file (warnings + errors) is the first thing to look at when
        something misbehaves."""
        os.makedirs(LOG_DIR, exist_ok=True)
        try:
            os.startfile(LOG_DIR)        # Windows Explorer
        except AttributeError:
            webbrowser.open(LOG_DIR)     # other platforms
        except Exception as e:
            messagebox.showinfo("Log folder", f"Logs are in:\n{LOG_DIR}\n\n({e})")
    # ---- Settings ----
    def open_settings_dialog(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Settings")
        dlg.geometry("560x720")
        dlg.transient(self)
        dlg.grab_set()
        body = ctk.CTkScrollableFrame(dlg, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        def section(text):
            ctk.CTkLabel(body, text=text, font=ctk.CTkFont(size=16, weight="bold"),
                         text_color=Theme.TEXT).pack(pady=(14, 4))
        def hint(parent, text):
            ctk.CTkLabel(parent, text=text, font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED,
                         wraplength=470, justify="left").pack(anchor="w", padx=10, pady=(0, 4))
        section("Theme")
        theme_var = tk.StringVar(value=self.settings.get("theme", "Neon Pro"))
        theme_frame = ctk.CTkFrame(body, fg_color=Theme.CARD)
        theme_frame.pack(fill="x", padx=14, pady=(0, 6))
        for i, t in enumerate(["Neon Pro", "Dark Pro", "Dark Blue", "Midnight", "Light Pro", "High Contrast"]):
            ctk.CTkRadioButton(theme_frame, text=t, variable=theme_var, value=t, text_color=Theme.TEXT,
                               font=ctk.CTkFont(size=12)).grid(row=i // 2, column=i % 2, sticky="w", padx=15, pady=4)
        section("AI Provider")
        provider_var = tk.StringVar(value=self.settings.get("ai_provider", "local"))
        radio_frame = ctk.CTkFrame(body, fg_color=Theme.CARD)
        radio_frame.pack(fill="x", padx=14, pady=(0, 6))
        for val, label in [("local", "Local (free, offline)"), ("openai", "OpenAI"), ("gemini", "Google Gemini")]:
            ctk.CTkRadioButton(radio_frame, text=label, variable=provider_var, value=val, text_color=Theme.TEXT,
                               font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", padx=10, pady=4)
        def field(label, value, secret=False, placeholder=""):
            ctk.CTkLabel(radio_frame, text=label, text_color=Theme.TEXT).pack(anchor="w", padx=10, pady=(8, 0))
            var = tk.StringVar(value=value)
            ctk.CTkEntry(radio_frame, textvariable=var, show="*" if secret else "",
                         placeholder_text=placeholder).pack(fill="x", padx=10, pady=4)
            return var
        openai_var = field("OpenAI API key:", self.settings.get("openai_key", ""), True, "sk-...")
        openai_model_var = field("OpenAI model:", self.settings.get("openai_model", SettingsManager.DEFAULTS["openai_model"]))
        gemini_var = field("Gemini API key:", self.settings.get("gemini_key", ""), True, "AIza...")
        gemini_model_var = field("Gemini model:", self.settings.get("gemini_model", SettingsManager.DEFAULTS["gemini_model"]))
        hint(radio_frame, "Model names change as providers release new ones - if the AI tab reports an unknown "
                          "model, enter a current name from the provider's model list here.")
        section("SEC EDGAR contact (US holdings & backlog data)")
        sec_frame = ctk.CTkFrame(body, fg_color=Theme.CARD)
        sec_frame.pack(fill="x", padx=14, pady=(0, 6))
        sec_var = tk.StringVar(value=self.settings.get("sec_contact", ""))
        ctk.CTkEntry(sec_frame, textvariable=sec_var,
                     placeholder_text="Your Name your.email@example.com").pack(fill="x", padx=10, pady=(10, 4))
        hint(sec_frame, "SEC requires every request to name who is asking. Without your own name + email a generic "
                        "placeholder is sent, and SEC may slow down or block the 13F / backlog lookups. "
                        "It is only sent to sec.gov.")
        btns = ctk.CTkFrame(dlg, fg_color="transparent")
        btns.pack(pady=10)
        def save_settings():
            sec_in = " ".join(sec_var.get().split())
            if sec_in and not set_sec_contact(sec_in):
                messagebox.showwarning("SEC contact", "Please enter a name and an email address, "
                                       "e.g. 'Your Name you@example.com'.", parent=dlg)
                return
            set_sec_contact(sec_in)
            self.settings["sec_contact"] = sec_in
            self.settings["ai_provider"] = provider_var.get()
            for name, var in (("openai", openai_var), ("gemini", gemini_var)):
                new_key = var.get().strip()
                if not new_key and self.settings.get(f"{name}_key"):
                    delete_secret("StockAnalyzerPro", name)   # cleared field = forget the stored key
                self.settings[f"{name}_key"] = new_key
            self.settings["openai_model"] = openai_model_var.get().strip() or SettingsManager.DEFAULTS["openai_model"]
            self.settings["gemini_model"] = gemini_model_var.get().strip() or SettingsManager.DEFAULTS["gemini_model"]
            new_theme = theme_var.get()
            theme_changed = new_theme != self.settings.get("theme")
            self.settings["theme"] = new_theme
            if Theme.PALETTES.get(new_theme, {}).get("MODE") == "Dark":
                self.settings["last_dark_theme"] = new_theme   # the Dark Mode switch returns here
            SettingsManager.save(self.settings)
            dlg.destroy()
            if theme_changed:
                Theme.apply(new_theme)
                self.toast(f"Theme: {new_theme}  AI: {provider_var.get().upper()}", Theme.GREEN)
                self._refresh_theme()   # live re-theme, no restart needed
            else:
                self.toast(f"AI provider: {provider_var.get().upper()}", Theme.GREEN)
            if self.current_ticker:
                self.update_ai_summary()
                self.update_chat_tab()
        ctk.CTkButton(btns, text="Save", fg_color=Theme.GREEN, text_color=Theme.ON_ACCENT, width=120,
                      command=save_settings).pack(side="left", padx=10)
        ctk.CTkButton(btns, text="Cancel", fg_color=Theme.CARD_ALT, text_color=Theme.TEXT, width=120,
                      command=dlg.destroy).pack(side="left", padx=10)
        # ---- Backup & restore (settings + watchlist; API keys stay in the OS keyring) ----
        section("Backup & Restore")
        bk = ctk.CTkFrame(body, fg_color="transparent")
        bk.pack(fill="x", padx=14, pady=(0, 10))
        ctk.CTkLabel(bk, text="One portable JSON: settings + watchlist (API keys are never exported).",
                     font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED).pack()
        bk_btns = ctk.CTkFrame(bk, fg_color="transparent")
        bk_btns.pack(pady=6)
        ctk.CTkButton(bk_btns, text="Export backup...", width=140, fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT,
                      command=self._export_backup).pack(side="left", padx=6)
        ctk.CTkButton(bk_btns, text="Import backup...", width=140, fg_color=Theme.PURPLE, text_color=Theme.ON_ACCENT,
                      command=lambda: self._import_backup(dlg)).pack(side="left", padx=6)
        ctk.CTkButton(bk, text="Open log folder", width=140, fg_color=Theme.CARD_ALT, text_color=Theme.TEXT,
                      command=self._open_log_folder).pack(pady=(2, 6))
        self._raise_toplevel(dlg)
    # ---- Backup & restore ----
    def _export_backup(self):
        """Export settings + watchlist to one portable JSON (keys excluded)."""
        ts = datetime.now().strftime("%Y%m%d_%H%M")
        fpath = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("Backup JSON", "*.json")],
            initialfile=f"stock_analyzer_backup_{ts}.json",
            title="Export backup (settings + watchlist)")
        if not fpath:
            return
        try:
            export_user_data_bundle(fpath, self.settings, self.wl_data)
        except Exception as e:
            messagebox.showerror("Error", f"Backup failed:\n{e}")
            return
        self.toast("Backup saved", Theme.GREEN)
        messagebox.showinfo("Backup", f"Backup saved to:\n{fpath}\n\n(API keys are not exported - they stay in this PC's keyring.)")
    def _import_backup(self, parent=None):
        """Import a backup bundle and apply it live (theme + watchlist)."""
        fpath = filedialog.askopenfilename(
            filetypes=[("Backup JSON", "*.json")], title="Import backup",
            parent=parent if parent is not None else self)
        if not fpath:
            return
        try:
            new_settings, new_wl = import_user_data_bundle(fpath)
        except Exception as e:
            messagebox.showerror("Error", f"Import failed:\n{e}", parent=parent if parent is not None else self)
            return
        # preserve this machine's keyring secrets - imported strings never touch keys
        cur = self.settings or {}
        new_settings["openai_key"] = cur.get("openai_key", "")
        new_settings["gemini_key"] = cur.get("gemini_key", "")
        self.settings = {**SettingsManager.DEFAULTS, **new_settings,
                         "openai_key": new_settings["openai_key"],
                         "gemini_key": new_settings["gemini_key"]}
        set_sec_contact(self.settings.get("sec_contact"))
        SettingsManager.save(self.settings)
        self.wl_data = new_wl
        WatchlistManager.save(self.wl_data)
        self.refresh_watchlist()
        new_theme = self.settings.get("theme")
        if new_theme and new_theme != getattr(Theme, "NAME", None):
            try:
                Theme.apply(new_theme)
                self._refresh_theme()
            except Exception:
                pass
        self.toast("Backup imported", Theme.GREEN)
        messagebox.showinfo("Backup", "Backup imported: settings + watchlist applied.",
                            parent=parent if parent is not None else self)
