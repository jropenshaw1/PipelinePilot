# pipelinepilot.py — PipelinePilot main application
# SRS NFR-01: Native Windows desktop application
# SRS NFR-02: CRUD operations complete within 2 seconds
# SRS §5.1: List view, detail view, dashboard, settings screen

import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk
from datetime import date
from pathlib import Path

import config
import database
import filesystem
import fit_analysis_engine
import ob_bridge
import vault
from filesystem import ArchiveError
from models import (
    POST_APPLICATION_STATUSES,
    DEFAULT_STATUS,
    DEFAULT_STATUS_FILTER,
    DONE_STATUSES,
    STATUS_FILTER_OPTIONS,
    APP_NAME,
    APP_VERSION,
    STATUS_VALUES,
    TERMINAL_STATUSES,
    SOURCE_VALUES,
    LOCATION_TYPES,
    LAST_COMM_TYPES,
    RESTRICTION_OPTIONS,
    OB_SUPABASE_URL_KEY,
    AGENT_VAULT_ACCOUNT_KEY,
    OB_KEY_VAULT_ID_KEY,
    ANTHROPIC_KEY_VAULT_ID_KEY,
    DCLI_PATH_KEY,
    DEFAULT_JFA_MODEL,
    JFA_MODEL_KEY,
    RESUME_POOL_PATH_KEY,
    FILE_OWNER_KEY,
)

# Date fields entered by hand in the detail view (YYYY-MM-DD)
DATE_FIELDS = ("date_applied", "follow_up_date", "interview_date", "last_communication_date")


def _safe_date(value):
    """Parse a YYYY-MM-DD string. Returns a date, or None if empty or malformed."""
    if not value or value == "\u2014":
        return None
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None

# ─────────────────────────────────────────────
# Appearance
# ─────────────────────────────────────────────

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# Color palette
C_BG = "#1a1a2e"          # Deep navy background
C_SIDEBAR = "#16213e"     # Sidebar panel
C_PANEL = "#0f3460"       # Card/panel accent
C_ACCENT = "#e94560"      # Primary accent (alerts, CTAs)
C_BLUE = "#4da6ff"        # Secondary accent (links, highlights)
C_TEXT = "#e0e0e0"        # Primary text
C_MUTED = "#8a8a9a"       # Muted/secondary text
C_SUCCESS = "#4caf50"     # Green (above threshold)
C_WARNING = "#ff9800"     # Orange (warnings)
C_CARD = "#1e2a4a"        # Card background


# ─────────────────────────────────────────────
# Main Application Window
# ─────────────────────────────────────────────

class PipelinePilotApp(ctk.CTk):
    """
    Main application window.
    Left sidebar navigation + right content area.
    """

    def __init__(self):
        super().__init__()

        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1280x800")
        self.minsize(1024, 700)

        # Load config
        self.cfg = config.load_config()
        self.db_path = None

        # Initialize database if configured
        if config.is_configured(self.cfg):
            self.db_path = database.get_db_path(self.cfg["job_search_root"])
            database.initialize_database(self.db_path)

        self._build_layout()

        # Route to first launch setup or dashboard
        if not config.is_configured(self.cfg):
            self._show_first_launch()
        else:
            self._show_dashboard()
            self.after(300, self._run_consistency_check)

    def _run_consistency_check(self):
        """ADR-014: at startup, list records whose folder location disagrees
        with archived. Nothing is repaired without the user's choice."""
        try:
            issues = database.check_consistency(self.db_path)
        except ArchiveError as error:
            messagebox.showerror("Archive Root", str(error))
            return
        if any(issues.values()):
            ConsistencyWindow(self, self.db_path, issues)

    # ── Layout ────────────────────────────────

    def _build_layout(self):
        """Build the two-column sidebar + content layout."""
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left sidebar
        self.sidebar = ctk.CTkFrame(self, width=220, fg_color=C_SIDEBAR, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(10, weight=1)
        self._build_sidebar()

        # Right content area
        self.content = ctk.CTkFrame(self, fg_color=C_BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

    def _build_sidebar(self):
        """Populate the left navigation sidebar."""
        # App title
        title_label = ctk.CTkLabel(
            self.sidebar,
            text="✈ PipelinePilot",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=C_BLUE,
        )
        title_label.grid(row=0, column=0, padx=20, pady=(24, 4))

        version_label = ctk.CTkLabel(
            self.sidebar,
            text=f"v{APP_VERSION}",
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
        )
        version_label.grid(row=1, column=0, padx=20, pady=(0, 20))

        # Navigation buttons
        nav_items = [
            ("📊  Dashboard", self._show_dashboard),
            ("📋  Opportunities", self._show_list),
            ("⚡  Quick-Fit Log", self._show_quick_fit_log),
            ("📅  Follow-ups Due", self._show_followups),
            ("🎯  Application Queue", self._show_application_queue),
            ("📥  Import from OB", self._run_ob_import),
            ("⚙️  Settings", self._show_settings),
        ]

        self._nav_buttons = {}
        for i, (label, command) in enumerate(nav_items):
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                command=command,
                anchor="w",
                fg_color="transparent",
                text_color=C_TEXT,
                hover_color=C_PANEL,
                font=ctk.CTkFont(size=13),
                height=40,
                corner_radius=8,
            )
            btn.grid(row=i + 2, column=0, padx=12, pady=3, sticky="ew")
            self._nav_buttons[label] = btn

        # Update follow-ups badge on startup (and after every nav)
        self._refresh_followup_badge()

        # Capture button at bottom of sidebar
        self.sidebar.grid_rowconfigure(12, weight=1)
        capture_btn = ctk.CTkButton(
            self.sidebar,
            text="＋  Capture Opportunity",
            command=self._open_capture_dialog,
            fg_color=C_ACCENT,
            hover_color="#c73652",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=44,
            corner_radius=8,
        )
        capture_btn.grid(row=13, column=0, padx=12, pady=(0, 12), sticky="ew")

    def _clear_content(self):
        """Remove all widgets from the content area."""
        for widget in self.content.winfo_children():
            widget.destroy()
        # Keep sidebar badge current after every navigation
        if hasattr(self, "_nav_buttons"):
            self._refresh_followup_badge()

    def _refresh_followup_badge(self):
        """Update the Follow-ups Due sidebar button text and state."""
        btn_key = "📅  Follow-ups Due"
        btn = self._nav_buttons.get(btn_key)
        if not btn:
            return
        if not self.db_path:
            btn.configure(text="📅  Follow-ups Due (0)", state="disabled",
                          text_color=C_MUTED)
            return
        count = database.get_followups_due_count(self.db_path)
        btn.configure(text=f"📅  Follow-ups Due ({count})")
        if count > 0:
            btn.configure(state="normal", text_color=C_ACCENT)
        else:
            btn.configure(state="disabled", text_color=C_MUTED)

    # ── Navigation ────────────────────────────

    def _show_first_launch(self):
        """First launch setup — prompt for job search root folder."""
        self._clear_content()
        frame = ctk.CTkFrame(self.content, fg_color="transparent")
        frame.place(relx=0.5, rely=0.5, anchor="center")

        ctk.CTkLabel(
            frame,
            text="Welcome to PipelinePilot",
            font=ctk.CTkFont(size=28, weight="bold"),
            text_color=C_BLUE,
        ).pack(pady=(0, 8))

        ctk.CTkLabel(
            frame,
            text="Let's get you set up. Choose your job search root folder.\n"
                 "This folder must be inside OneDrive or another cloud-synced location.",
            font=ctk.CTkFont(size=14),
            text_color=C_MUTED,
            justify="center",
        ).pack(pady=(0, 32))

        ctk.CTkButton(
            frame,
            text="Choose Job Search Folder",
            command=self._configure_root_folder,
            fg_color=C_ACCENT,
            hover_color="#c73652",
            font=ctk.CTkFont(size=14, weight="bold"),
            width=260,
            height=48,
        ).pack()

    def _show_dashboard(self):
        """FR-23, FR-24: Render the pipeline metrics dashboard."""
        self._clear_content()

        if not self.db_path:
            self._show_first_launch()
            return

        metrics = database.get_dashboard_metrics(self.db_path)

        # Scrollable container
        scroll = ctk.CTkScrollableFrame(self.content, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=24, pady=24)
        scroll.columnconfigure((0, 1, 2, 3), weight=1)

        # Header
        ctk.CTkLabel(
            scroll,
            text="PipelinePilot Dashboard",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=C_TEXT,
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 20))

        # Top metric cards
        cards = [
            ("Total Opportunities", str(metrics["total"]), C_BLUE),
            ("Fit Analyses Complete", str(metrics["analyzed"]), C_SUCCESS),
            (
                "Avg Fit Score",
                f"{metrics['avg_fit']:.0%}" if metrics["avg_fit"] else "—",
                C_BLUE,
            ),
            (
                "Follow-ups Due",
                str(metrics["follow_ups_due"]),
                C_ACCENT if metrics["follow_ups_due"] > 0 else C_SUCCESS,
                self._show_followups if metrics["follow_ups_due"] > 0 else None,
            ),
        ]

        for col, card_args in enumerate(cards):
            if len(card_args) == 4:
                label, value, color, command = card_args
                self._metric_card(scroll, label, value, color, row=1, col=col, command=command)
            else:
                label, value, color = card_args
                self._metric_card(scroll, label, value, color, row=1, col=col)

        # Status breakdown
        ctk.CTkLabel(
            scroll,
            text="By Status",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=C_TEXT,
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(28, 12))

        status_frame = ctk.CTkFrame(scroll, fg_color=C_CARD, corner_radius=12)
        status_frame.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        status_frame.columnconfigure(list(range(len(STATUS_VALUES))), weight=1)

        active_statuses = [
            s for s in STATUS_VALUES if s not in TERMINAL_STATUSES
        ]
        terminal_statuses = TERMINAL_STATUSES

        for i, status in enumerate(active_statuses):
            count = metrics["by_status"].get(status, 0)
            self._status_pill(status_frame, status, count, row=0, col=i)

        ctk.CTkLabel(
            scroll,
            text="Closed",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=C_MUTED,
        ).grid(row=4, column=0, columnspan=4, sticky="w", pady=(16, 8))

        terminal_frame = ctk.CTkFrame(scroll, fg_color=C_CARD, corner_radius=12)
        terminal_frame.grid(row=5, column=0, columnspan=4, sticky="ew")

        for i, status in enumerate(terminal_statuses):
            count = metrics["by_status"].get(status, 0)
            self._status_pill(terminal_frame, status, count, row=0, col=i)

        # Refresh button
        ctk.CTkButton(
            scroll,
            text="↻  Refresh",
            command=self._show_dashboard,
            fg_color="transparent",
            border_color=C_BLUE,
            border_width=1,
            text_color=C_BLUE,
            width=120,
            height=32,
        ).grid(row=6, column=0, sticky="w", pady=(24, 0))

    def _show_list(self):
        """FR-07: Sortable, filterable opportunity list view."""
        self._clear_content()

        if not self.db_path:
            self._show_first_launch()
            return

        opportunities = database.get_all_opportunities(
            self.db_path, status_filter=STATUS_FILTER_OPTIONS[DEFAULT_STATUS_FILTER]
        )

        outer = ctk.CTkFrame(self.content, fg_color="transparent")
        outer.pack(fill="both", expand=True, padx=24, pady=24)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        # Header row
        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))

        ctk.CTkLabel(
            header,
            text=f"Opportunities  ({len(opportunities)})",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=C_TEXT,
        ).pack(side="left")

        ctk.CTkButton(
            header,
            text="＋  Capture New",
            command=self._open_capture_dialog,
            fg_color=C_ACCENT,
            hover_color="#c73652",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=36,
            width=140,
        ).pack(side="right")

        # Filter bar — status dropdown + search box
        filter_frame = ctk.CTkFrame(outer, fg_color="transparent")
        filter_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        ctk.CTkLabel(filter_frame, text="Status:", text_color=C_MUTED).pack(side="left", padx=(0, 8))

        self._status_filter_var = ctk.StringVar(value=DEFAULT_STATUS_FILTER)
        status_options = list(STATUS_FILTER_OPTIONS) + STATUS_VALUES
        filter_menu = ctk.CTkOptionMenu(
            filter_frame,
            values=status_options,
            variable=self._status_filter_var,
            command=lambda _: self._refresh_list(outer),
            width=160,
            fg_color=C_CARD,
        )
        filter_menu.pack(side="left", padx=(0, 20))

        # Sort dropdown
        ctk.CTkLabel(filter_frame, text="Sort:", text_color=C_MUTED).pack(side="left", padx=(0, 8))

        self._sort_var = ctk.StringVar(value=database.DEFAULT_SORT)
        sort_options = list(database.SORT_OPTIONS.keys())
        sort_menu = ctk.CTkOptionMenu(
            filter_frame,
            values=sort_options,
            variable=self._sort_var,
            command=lambda _: self._refresh_list(outer),
            width=160,
            fg_color=C_CARD,
        )
        sort_menu.pack(side="left", padx=(0, 20))

        ctk.CTkLabel(filter_frame, text="Search:", text_color=C_MUTED).pack(side="left", padx=(0, 8))

        self._search_var = ctk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._refresh_list(outer))
        ctk.CTkEntry(
            filter_frame,
            textvariable=self._search_var,
            placeholder_text="Company or role...",
            width=240,
            font=ctk.CTkFont(size=12),
        ).pack(side="left")

        # List container
        list_container = ctk.CTkScrollableFrame(outer, fg_color="transparent")
        list_container.grid(row=2, column=0, sticky="nsew")
        outer.rowconfigure(2, weight=1)
        list_container.columnconfigure(0, weight=1)

        self._list_container = list_container
        self._render_list_rows(opportunities)

    def _refresh_list(self, outer_frame=None):
        """Re-render list rows based on status filter, sort order, and search query."""
        selected = self._status_filter_var.get()
        if selected in STATUS_FILTER_OPTIONS:
            status_filter = STATUS_FILTER_OPTIONS[selected]
        else:
            status_filter = [selected]
        # Done records are archived (ADR-014); include archived rows only when
        # the selection can contain a Done status.
        include_archived = status_filter is None or any(
            s in DONE_STATUSES for s in status_filter
        )
        sort_by = self._sort_var.get()
        opportunities = database.get_all_opportunities(
            self.db_path,
            include_archived=include_archived,
            status_filter=status_filter,
            sort_by=sort_by,
        )
        # Apply search filter client-side
        search = getattr(self, "_search_var", None)
        query = search.get().strip().lower() if search else ""
        if query:
            opportunities = [
                o for o in opportunities
                if query in o.get("company_name", "").lower()
                or query in o.get("role_title", "").lower()
            ]
        for w in self._list_container.winfo_children():
            w.destroy()
        self._render_list_rows(opportunities)

    def _render_list_rows(self, opportunities: list):
        """Render opportunity rows into the list container."""
        if not opportunities:
            ctk.CTkLabel(
                self._list_container,
                text="No opportunities found. Use '＋ Capture New' to add one.",
                text_color=C_MUTED,
                font=ctk.CTkFont(size=13),
            ).pack(pady=40)
            return

        # Column headers
        header_row = ctk.CTkFrame(self._list_container, fg_color="transparent")
        header_row.pack(fill="x", pady=(0, 4))
        col_widths = [280, 200, 100, 90, 80]
        col_labels = ["Company / Role", "Status", "Fit Score", "Applied", "Discovered"]
        for w, lbl in zip(col_widths, col_labels):
            ctk.CTkLabel(
                header_row,
                text=lbl,
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color=C_MUTED,
                width=w,
                anchor="w",
            ).pack(side="left", padx=4)

        for opp in opportunities:
            self._list_row(opp)

    def _list_row(self, opp: dict):
        """Render a single opportunity row."""
        row = ctk.CTkFrame(
            self._list_container,
            fg_color=C_CARD,
            corner_radius=8,
            cursor="hand2",
        )
        row.pack(fill="x", pady=3)
        row.bind("<Button-1>", lambda *args, o=opp: self._open_detail(o["folder_name"]))

        # Company / Role
        name_frame = ctk.CTkFrame(row, fg_color="transparent", width=280)
        name_frame.pack(side="left", padx=(12, 4), pady=10)
        name_frame.pack_propagate(False)

        ctk.CTkLabel(
            name_frame,
            text=opp["company_name"],
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=C_TEXT,
            anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            name_frame,
            text=opp["role_title"],
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            anchor="w",
        ).pack(fill="x")

        # Status badge
        status = opp.get("status", DEFAULT_STATUS)
        status_color = C_ACCENT if status in TERMINAL_STATUSES else C_BLUE
        status_lbl = ctk.CTkLabel(
            row,
            text=status,
            font=ctk.CTkFont(size=11),
            fg_color=status_color,
            corner_radius=6,
            text_color="white",
            width=100,
        )
        status_lbl.pack(side="left", padx=4)

        # Fit score
        fit = opp.get("fit_score")
        threshold = opp.get("fit_threshold", 0.65)
        if fit is not None:
            fit_color = C_SUCCESS if fit >= threshold else C_WARNING
            fit_text = f"{fit:.0%}"
        else:
            fit_color = "transparent"
            fit_text = "—"
        ctk.CTkLabel(
            row,
            text=fit_text,
            font=ctk.CTkFont(size=12),
            text_color=fit_color if fit else C_MUTED,
            width=90,
        ).pack(side="left", padx=4)

        # Date applied
        ctk.CTkLabel(
            row,
            text=opp.get("date_applied") or "—",
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            width=80,
        ).pack(side="left", padx=4)

        # Date discovered
        ctk.CTkLabel(
            row,
            text=opp.get("date_discovered") or "—",
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            width=80,
        ).pack(side="left", padx=4)

        # Click handler on all children too
        for child in row.winfo_children():
            child.bind("<Button-1>", lambda *args, o=opp: self._open_detail(o["folder_name"]))

    def _show_settings(self):
        """FR-30, FR-31, FR-32: Settings screen."""
        self._clear_content()

        frame = ctk.CTkScrollableFrame(self.content, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=32, pady=32)

        ctk.CTkLabel(
            frame,
            text="Settings",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=C_TEXT,
        ).pack(anchor="w", pady=(0, 24))

        # ── Job Search Root ──
        self._settings_section(frame, "Job Search Root Folder")

        root_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        root_frame.pack(fill="x", pady=(0, 20))

        root_inner = ctk.CTkFrame(root_frame, fg_color="transparent")
        root_inner.pack(fill="x", padx=16, pady=16)

        self._root_var = ctk.StringVar(value=self.cfg.get("job_search_root", ""))
        root_entry = ctk.CTkEntry(
            root_inner,
            textvariable=self._root_var,
            width=500,
            font=ctk.CTkFont(size=12),
            state="readonly",
        )
        root_entry.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            root_inner,
            text="Browse",
            command=self._configure_root_folder,
            width=90,
            fg_color=C_PANEL,
        ).pack(side="left")

        # Cloud sync warning
        if not config.check_cloud_sync(self.cfg.get("job_search_root", "")):
            ctk.CTkLabel(
                root_frame,
                text="⚠  This path does not appear to be inside a cloud-synced folder. "
                     "PipelinePilot requires OneDrive, Google Drive, or equivalent.",
                text_color=C_WARNING,
                font=ctk.CTkFont(size=11),
                wraplength=560,
                justify="left",
            ).pack(padx=16, pady=(0, 12), anchor="w")

        # ── Fit Threshold ──
        self._settings_section(frame, "Fit Threshold")

        threshold_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        threshold_frame.pack(fill="x", pady=(0, 20))

        t_inner = ctk.CTkFrame(threshold_frame, fg_color="transparent")
        t_inner.pack(fill="x", padx=16, pady=16)

        ctk.CTkLabel(
            t_inner,
            text="Minimum fit score to display visual pass indicator (0.00 – 1.00):",
            text_color=C_TEXT,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 8))

        self._threshold_var = ctk.StringVar(
            value=str(self.cfg.get("fit_threshold", 0.65))
        )
        ctk.CTkEntry(
            t_inner,
            textvariable=self._threshold_var,
            width=100,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w")

        # ── Follow-up Offset ──
        self._settings_section(frame, "Follow-up Offset (days)")

        fu_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        fu_frame.pack(fill="x", pady=(0, 20))

        fu_inner = ctk.CTkFrame(fu_frame, fg_color="transparent")
        fu_inner.pack(fill="x", padx=16, pady=16)

        ctk.CTkLabel(
            fu_inner,
            text="Auto-set follow-up date this many days after application (then snapped to the next Monday):",
            text_color=C_TEXT,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 8))

        self._followup_var = ctk.StringVar(
            value=str(config.get_follow_up_offset_days())
        )
        ctk.CTkEntry(
            fu_inner,
            textvariable=self._followup_var,
            width=100,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w")

        # ── Resume Path ──
        self._settings_section(frame, "Master Resume Path")

        rp_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        rp_frame.pack(fill="x", pady=(0, 20))
        rp_inner = ctk.CTkFrame(rp_frame, fg_color="transparent")
        rp_inner.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            rp_inner,
            text="Path to your master resume .docx (used by the fit analysis engine):",
            text_color=C_TEXT,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 8))
        rp_row = ctk.CTkFrame(rp_inner, fg_color="transparent")
        rp_row.pack(anchor="w")
        self._resume_path_var = ctk.StringVar(value=self.cfg.get("resume_path", ""))
        ctk.CTkEntry(
            rp_row, textvariable=self._resume_path_var, width=440, font=ctk.CTkFont(size=11),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            rp_row, text="Browse", command=self._browse_resume, width=90, fg_color=C_PANEL,
        ).pack(side="left")

        # ── Personal Context Skill ──
        self._settings_section(frame, "Personal Context Skill")

        cs_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        cs_frame.pack(fill="x", pady=(0, 20))
        cs_inner = ctk.CTkFrame(cs_frame, fg_color="transparent")
        cs_inner.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            cs_inner,
            text="Optional — path to a personal SKILL.md file. When set, the fit analysis engine\n"
                 "loads this file at runtime and injects it into the prompt for personalized output.\n"
                 "Leave blank for neutral output.",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))
        cs_row = ctk.CTkFrame(cs_inner, fg_color="transparent")
        cs_row.pack(anchor="w")
        self._context_skill_var = ctk.StringVar(value=self.cfg.get("context_skill_path", ""))
        ctk.CTkEntry(
            cs_row, textvariable=self._context_skill_var, width=440, font=ctk.CTkFont(size=11),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            cs_row, text="Browse", command=self._browse_context_skill, width=90, fg_color=C_PANEL,
        ).pack(side="left")

        # ── Resume Pool Folder (ADR-015) ──
        self._settings_section(frame, "Resume Pool Folder")

        rpf_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        rpf_frame.pack(fill="x", pady=(0, 20))
        rpf_inner = ctk.CTkFrame(rpf_frame, fg_color="transparent")
        rpf_inner.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            rpf_inner,
            text="Optional — folder of approved resume pool items with its role_map.yaml.\n"
                 "Resume tailoring may draw on these bullets as well as the master resume.\n"
                 "Leave blank to tailor from the master resume alone.",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))
        rpf_row = ctk.CTkFrame(rpf_inner, fg_color="transparent")
        rpf_row.pack(anchor="w")
        self._resume_pool_var = ctk.StringVar(value=self.cfg.get(RESUME_POOL_PATH_KEY, ""))
        ctk.CTkEntry(
            rpf_row, textvariable=self._resume_pool_var, width=440, font=ctk.CTkFont(size=11),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            rpf_row, text="Browse", command=self._browse_resume_pool, width=90, fg_color=C_PANEL,
        ).pack(side="left")

        # ── File Name Owner (ADR-015 Amendment 5) ──
        self._settings_section(frame, "File Name Owner")

        fo_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        fo_frame.pack(fill="x", pady=(0, 20))
        fo_inner = ctk.CTkFrame(fo_frame, fg_color="transparent")
        fo_inner.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            fo_inner,
            text="Optional — a short name (for example your last name) that starts the resume and\n"
                 "cover letter file names: smith_resume_Acme.docx. Letters, digits and hyphens are\n"
                 "kept, lower-cased, up to 12 characters. Leave blank for resume_Acme.docx.",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))
        self._file_owner_var = ctk.StringVar(value=str(self.cfg.get(FILE_OWNER_KEY, "") or ""))
        ctk.CTkEntry(
            fo_inner, textvariable=self._file_owner_var, width=200, font=ctk.CTkFont(size=11),
        ).pack(anchor="w")

        # ── JFA Model (ADR-016) ──
        self._settings_section(frame, "JFA Model")

        jm_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        jm_frame.pack(fill="x", pady=(0, 20))
        jm_inner = ctk.CTkFrame(jm_frame, fg_color="transparent")
        jm_inner.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            jm_inner,
            text=f"Exact Anthropic model ID used for fit analysis and resume tailoring.\n"
                 f"Leave blank for the default ({DEFAULT_JFA_MODEL}). When you change it,\n"
                 f"update the agent CMDB row in the same sitting.",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))
        self._jfa_model_var = ctk.StringVar(value=self.cfg.get(JFA_MODEL_KEY, DEFAULT_JFA_MODEL))
        ctk.CTkEntry(
            jm_inner, textvariable=self._jfa_model_var, width=440, font=ctk.CTkFont(size=11),
        ).pack(anchor="w")

        # ── Agent Vault ──
        self._settings_section(frame, "Agent Vault Configuration")

        vault_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        vault_frame.pack(fill="x", pady=(0, 20))
        vault_inner = ctk.CTkFrame(vault_frame, fg_color="transparent")
        vault_inner.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            vault_inner,
            text="PipelinePilot retrieves credentials by Dashlane item ID. Key values are never saved here.",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            vault_inner, text="Agent vault account", text_color=C_TEXT,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 2))
        self._vault_account_var = ctk.StringVar(
            value=self.cfg.get(AGENT_VAULT_ACCOUNT_KEY, "")
        )
        ctk.CTkEntry(
            vault_inner, textvariable=self._vault_account_var, width=540,
            font=ctk.CTkFont(size=11),
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            vault_inner, text="OpenBrain key vault item ID", text_color=C_TEXT,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 2))
        self._ob_vault_id_var = ctk.StringVar(value=self.cfg.get(OB_KEY_VAULT_ID_KEY, ""))
        ctk.CTkEntry(
            vault_inner, textvariable=self._ob_vault_id_var, width=540,
            font=ctk.CTkFont(size=11, family="Courier"),
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            vault_inner, text="Anthropic key vault item ID", text_color=C_TEXT,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 2))
        self._anthropic_vault_id_var = ctk.StringVar(
            value=self.cfg.get(ANTHROPIC_KEY_VAULT_ID_KEY, "")
        )
        ctk.CTkEntry(
            vault_inner, textvariable=self._anthropic_vault_id_var, width=540,
            font=ctk.CTkFont(size=11, family="Courier"),
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            vault_inner, text="dcli path (optional)", text_color=C_TEXT,
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 2))
        self._dcli_path_var = ctk.StringVar(value=self.cfg.get(DCLI_PATH_KEY, "dcli"))
        ctk.CTkEntry(
            vault_inner, textvariable=self._dcli_path_var, width=540,
            font=ctk.CTkFont(size=11),
        ).pack(anchor="w", pady=(0, 8))

        self._vault_test_status_var = ctk.StringVar(value="")
        ctk.CTkLabel(
            vault_inner, textvariable=self._vault_test_status_var,
            text_color=C_MUTED, font=ctk.CTkFont(size=11), justify="left",
        ).pack(anchor="w", pady=(0, 6))
        ctk.CTkButton(
            vault_inner, text="Test vault access", command=self._test_vault_access,
            width=160, fg_color=C_PANEL,
        ).pack(anchor="w")

        # ── OpenBrain (Supabase) Configuration ──
        self._settings_section(frame, "OpenBrain Configuration")

        ob_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        ob_frame.pack(fill="x", pady=(0, 20))
        ob_inner = ctk.CTkFrame(ob_frame, fg_color="transparent")
        ob_inner.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            ob_inner,
            text="Connect to OpenBrain (Supabase) for quick-fit log import.\n"
                 "The OpenBrain access key is retrieved from the configured agent-vault item.",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            ob_inner, text="Supabase URL", text_color=C_TEXT, font=ctk.CTkFont(size=12),
        ).pack(anchor="w", pady=(0, 2))
        self._ob_url_var = ctk.StringVar(value=self.cfg.get(OB_SUPABASE_URL_KEY, ""))
        ctk.CTkEntry(
            ob_inner, textvariable=self._ob_url_var, width=540,
            font=ctk.CTkFont(size=11), placeholder_text="https://xxxxx.supabase.co",
        ).pack(anchor="w", pady=(0, 8))

        # ── Rebuild Index ──
        self._settings_section(frame, "Database")

        rebuild_frame = ctk.CTkFrame(frame, fg_color=C_CARD, corner_radius=10)
        rebuild_frame.pack(fill="x", pady=(0, 20))

        rb_inner = ctk.CTkFrame(rebuild_frame, fg_color="transparent")
        rb_inner.pack(fill="x", padx=16, pady=16)

        ctk.CTkLabel(
            rb_inner,
            text="Rebuild the database index from the filesystem. Use this to import\n"
                 "opportunities that were added outside of PipelinePilot, or to recover\n"
                 "from database corruption. Existing records are preserved (INSERT OR REPLACE).",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        self._rebuild_status_var = ctk.StringVar(value="")
        self._rebuild_status_lbl = ctk.CTkLabel(
            rb_inner,
            textvariable=self._rebuild_status_var,
            font=ctk.CTkFont(size=11),
            text_color=C_SUCCESS,
            justify="left",
        )
        self._rebuild_status_lbl.pack(anchor="w", pady=(0, 8))

        ctk.CTkButton(
            rb_inner,
            text="↺  Rebuild Index",
            command=self._rebuild_index,
            fg_color=C_PANEL,
            hover_color=C_BLUE,
            text_color=C_TEXT,
            font=ctk.CTkFont(size=12, weight="bold"),
            width=160,
            height=36,
        ).pack(anchor="w")

        # Save button
        ctk.CTkButton(
            frame,
            text="Save Settings",
            command=self._save_settings,
            fg_color=C_ACCENT,
            hover_color="#c73652",
            font=ctk.CTkFont(size=13, weight="bold"),
            width=160,
            height=40,
        ).pack(anchor="w", pady=(8, 0))

    def _test_vault_access(self):
        """Confirm both configured item IDs by title without reading either password."""
        self._vault_test_status_var.set("Checking vault item titles...")
        self.update_idletasks()
        while True:
            try:
                ob_title = vault.get_item_title(vault.OB_KEY_ITEM)
                anthropic_title = vault.get_item_title(vault.ANTHROPIC_KEY_ITEM)
                self._vault_test_status_var.set(
                    f"OpenBrain: OK — {ob_title}\nAnthropic: OK — {anthropic_title}"
                )
                return
            except vault.VaultError as error:
                self._vault_test_status_var.set(f"Vault access: {error.reason}")
                if not messagebox.askretrycancel("Vault Access", str(error)):
                    return

    def _rebuild_index(self):
        """FR-25 through FR-29: Trigger database rebuild from filesystem."""
        if not self.db_path or not config.is_configured(self.cfg):
            messagebox.showerror("Not Configured", "Job search root folder must be set before rebuilding.")
            return

        self._rebuild_status_var.set("Rebuilding — please wait...")
        self._rebuild_status_lbl.configure(text_color=C_WARNING)
        self.update_idletasks()

        try:
            report = database.rebuild_index(
                self.db_path,
                self.cfg["job_search_root"],
                fit_threshold=self.cfg.get("fit_threshold", 0.65),
            )
            summary = (
                f"Done — {report['records_indexed']} indexed, "
                f"{report['folders_scanned']} scanned, "
                f"{len(report['warnings'])} warnings, "
                f"{len(report['failures'])} failures."
            )
            self._rebuild_status_var.set(summary)
            self._rebuild_status_lbl.configure(text_color=C_SUCCESS)

            if report["warnings"] or report["failures"]:
                detail = "\n".join(report["warnings"] + report["failures"])
                messagebox.showwarning("Rebuild Complete with Issues", f"{summary}\n\n{detail}")
        except Exception as e:
            self._rebuild_status_var.set(f"Rebuild failed: {e}")
            self._rebuild_status_lbl.configure(text_color=C_ACCENT)
            messagebox.showerror("Rebuild Failed", str(e))

    def _settings_section(self, parent, title: str):
        ctk.CTkLabel(
            parent,
            text=title,
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=C_MUTED,
        ).pack(anchor="w", pady=(12, 4))

    # ── Quick-Fit Log View ──────────────────────

    def _show_quick_fit_log(self):
        """Display quick-fit-log entries in a scrollable table."""
        self._clear_content()

        if not self.db_path:
            self._show_first_launch()
            return

        outer = ctk.CTkFrame(self.content, fg_color="transparent")
        outer.pack(fill="both", expand=True, padx=24, pady=24)
        outer.columnconfigure(0, weight=1)

        # Metrics bar
        metrics = database.get_quick_fit_metrics(self.db_path)
        metrics_frame = ctk.CTkFrame(outer, fg_color="transparent")
        metrics_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))

        ctk.CTkLabel(
            metrics_frame,
            text=f"⚡ Quick-Fit Log  ({metrics['total']})",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=C_TEXT,
        ).pack(side="left")

        # Decision summary pills
        pill_frame = ctk.CTkFrame(metrics_frame, fg_color="transparent")
        pill_frame.pack(side="right")
        pill_colors = {"pursue": C_SUCCESS, "pass": C_ACCENT, "parked": C_WARNING}
        for dec, cnt in metrics.get("by_decision", {}).items():
            ctk.CTkLabel(
                pill_frame,
                text=f" {dec}: {cnt} ",
                font=ctk.CTkFont(size=11),
                fg_color=pill_colors.get(dec, C_PANEL),
                corner_radius=6,
                text_color="white",
            ).pack(side="left", padx=3)

        # Archive toggle state
        self._qfl_show_archived = False

        # Filter bar
        filter_frame = ctk.CTkFrame(outer, fg_color="transparent")
        filter_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        ctk.CTkLabel(filter_frame, text="Decision:", text_color=C_MUTED).pack(side="left", padx=(0, 8))
        self._qfl_filter_var = ctk.StringVar(value="All")
        ctk.CTkOptionMenu(
            filter_frame,
            values=["All", "pursue", "pass", "parked"],
            variable=self._qfl_filter_var,
            command=lambda _: self._refresh_qfl(outer),
            width=120,
            fg_color=C_CARD,
        ).pack(side="left")

        # Archive toggle button
        self._qfl_archive_btn = ctk.CTkButton(
            filter_frame,
            text="\U0001f4e6 View Archive",
            command=lambda: self._toggle_qfl_archive(outer),
            fg_color="transparent",
            border_color=C_WARNING,
            border_width=1,
            text_color=C_WARNING,
            width=140,
            height=30,
            corner_radius=6,
        )
        self._qfl_archive_btn.pack(side="right", padx=(12, 0))

        # List container
        list_container = ctk.CTkScrollableFrame(outer, fg_color="transparent")
        list_container.grid(row=2, column=0, sticky="nsew")
        outer.rowconfigure(2, weight=1)
        list_container.columnconfigure(0, weight=1)
        self._qfl_container = list_container

        entries = database.get_quick_fit_entries(self.db_path)
        self._render_qfl_rows(entries)

    def _refresh_qfl(self, outer_frame=None):
        """Re-render quick-fit-log rows based on filter and archive toggle."""
        decision_filter = self._qfl_filter_var.get()
        d = decision_filter if decision_filter != "All" else None
        show_archived = getattr(self, "_qfl_show_archived", False)
        entries = database.get_quick_fit_entries(
            self.db_path, decision_filter=d, show_archived=show_archived
        )
        for w in self._qfl_container.winfo_children():
            w.destroy()
        self._render_qfl_rows(entries)

    def _render_qfl_rows(self, entries: list):
        """Render quick-fit-log entries into the list container."""
        if not entries:
            ctk.CTkLabel(
                self._qfl_container,
                text="No quick-fit entries yet.\nUse 'quick fit' in Claude, then Import from OB.",
                text_color=C_MUTED,
                font=ctk.CTkFont(size=13),
                justify="center",
            ).pack(pady=40)
            return

        # Column headers
        header_row = ctk.CTkFrame(self._qfl_container, fg_color="transparent")
        header_row.pack(fill="x", pady=(0, 4))
        col_widths = [200, 180, 80, 70, 70, 150, 100]
        col_labels = ["Company", "Role", "Fit", "Decision", "Level", "Location", "Action"]
        for w, lbl in zip(col_widths, col_labels):
            ctk.CTkLabel(
                header_row,
                text=lbl,
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color=C_MUTED,
                width=w,
                anchor="w",
            ).pack(side="left", padx=4)

        for entry in entries:
            self._qfl_row(entry)

    def _qfl_row(self, entry: dict):
        """Render a single quick-fit-log row."""
        row = ctk.CTkFrame(self._qfl_container, fg_color=C_CARD, corner_radius=8)
        row.pack(fill="x", pady=3)

        # Company (truncate to fit)
        company = entry.get("company_name", "?")
        if len(company) > 24:
            company = company[:22] + "\u2026"
        ctk.CTkLabel(
            row,
            text=company,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=C_TEXT,
            width=200,
            anchor="w",
        ).pack(side="left", padx=(12, 4), pady=10)

        # Role (truncate to fit)
        role = entry.get("role_title", "?")
        if len(role) > 28:
            role = role[:26] + "\u2026"
        ctk.CTkLabel(
            row,
            text=role,
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            width=180,
            anchor="w",
        ).pack(side="left", padx=4)

        # Fit score badge
        fit = entry.get("quick_fit", "?")
        fit_colors = {
            "strong": C_SUCCESS,
            "moderate": C_WARNING,
            "weak": "#e67e22",
            "no-fit": C_ACCENT,
        }
        ctk.CTkLabel(
            row,
            text=f" {fit} ",
            font=ctk.CTkFont(size=11),
            fg_color=fit_colors.get(fit, C_PANEL),
            corner_radius=6,
            text_color="white",
            width=80,
        ).pack(side="left", padx=4)

        # Decision badge
        dec = entry.get("decision", "?")
        dec_colors = {"pursue": C_SUCCESS, "pass": C_ACCENT, "parked": C_WARNING}
        ctk.CTkLabel(
            row,
            text=f" {dec} ",
            font=ctk.CTkFont(size=11),
            fg_color=dec_colors.get(dec, C_PANEL),
            corner_radius=6,
            text_color="white",
            width=70,
        ).pack(side="left", padx=4)

        # Level
        ctk.CTkLabel(
            row,
            text=entry.get("role_level", "?"),
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            width=70,
            anchor="w",
        ).pack(side="left", padx=4)

        # Location (truncate to fit)
        location = entry.get("location_remote_status", "?")
        if len(location) > 20:
            location = location[:18] + "\u2026"
        ctk.CTkLabel(
            row,
            text=location,
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            width=150,
            anchor="w",
        ).pack(side="left", padx=4)

        # Promote button or promoted label
        if entry.get("promoted_to_pipeline") == 1:
            ctk.CTkLabel(
                row,
                text="✓ Promoted",
                font=ctk.CTkFont(size=10),
                text_color=C_SUCCESS,
                width=90,
                anchor="w",
            ).pack(side="left", padx=4)
        else:
            qfl_id = entry.get("id")
            ctk.CTkButton(
                row,
                text="🚀 Promote",
                command=lambda eid=qfl_id: self._promote_qfl_entry(eid),
                fg_color=C_BLUE,
                hover_color="#3a8ad9",
                font=ctk.CTkFont(size=11, weight="bold"),
                width=90,
                height=28,
                corner_radius=6,
            ).pack(side="left", padx=4)

        # Archive button (only in active view, not archive view)
        show_archived = getattr(self, "_qfl_show_archived", False)
        if not show_archived:
            qfl_id_arch = entry.get("id")
            ctk.CTkButton(
                row,
                text="\U0001f4e6",
                command=lambda eid=qfl_id_arch, r=row: self._archive_qfl_entry(eid, r),
                fg_color="transparent",
                border_color=C_MUTED,
                border_width=1,
                text_color=C_MUTED,
                hover_color=C_WARNING,
                width=36,
                height=28,
                corner_radius=6,
            ).pack(side="left", padx=4)

    # ── Quick-Fit Promotion ───────────────────

    def _promote_qfl_entry(self, qfl_id: int):
        """Promote a quick-fit entry to a full pipeline opportunity."""
        print(f"[PROMOTE] Called with qfl_id={qfl_id} (type={type(qfl_id).__name__})")

        if not self.db_path or not self.cfg.get("job_search_root"):
            print(f"[PROMOTE] Not configured: db_path={self.db_path}, "
                  f"job_search_root={self.cfg.get('job_search_root')}")
            messagebox.showwarning(
                "Not Configured",
                "Set your job search root folder in Settings first.",
            )
            return

        # Fetch the entry for confirmation dialog
        # Look up by id directly. The list helper returns only the 100 newest
        # active entries, so filtered, archived or older rows were "not found".
        entry = database.get_quick_fit_entry(self.db_path, qfl_id)

        if not entry:
            print(f"[PROMOTE] Entry id={qfl_id} not in quick_fit_log")
            messagebox.showerror("Not Found", f"Quick-fit entry #{qfl_id} not found.")
            return

        print(f"[PROMOTE] Found entry: {entry.get('company_name')} / "
              f"{entry.get('role_title')} / promoted={entry.get('promoted_to_pipeline')}")

        company = entry.get("company_name", "Unknown")
        role = entry.get("role_title", "?")
        folder_preview = database.preview_folder_name(self.db_path, company, role)
        has_artifact = bool((entry.get("opportunity_artifact") or "").strip())

        # Confirmation dialog
        artifact_note = (
            "JD text will be pre-populated from the captured artifact."
            if has_artifact
            else "No JD artifact captured — a blank JD file will be created."
        )

        if not messagebox.askyesno(
            "Promote to Pipeline",
            f"Promote this quick-fit entry to the pipeline?\n\n"
            f"Company: {company}\n"
            f"Role: {role}\n"
            f"Folder: {folder_preview}\n\n"
            f"{artifact_note}\n\n"
            f"This will create the opportunity folder and database record.",
        ):
            return

        try:
            print(f"[PROMOTE] Calling database.promote_quick_fit({qfl_id})")
            result = database.promote_quick_fit(self.db_path, qfl_id)
            print(f"[PROMOTE] Success: {result}")
            messagebox.showinfo(
                "Promoted",
                f"✅ Promoted to pipeline.\n\n"
                f"Folder: {result['folder_name']}\n\n"
                f"The JD file is ready — you can run JFA from the "
                f"Opportunities view.",
            )
            # Refresh the QFL view
            self._show_quick_fit_log()

        except ValueError as e:
            print(f"[PROMOTE] ValueError: {e}")
            messagebox.showwarning("Cannot Promote", str(e))
        except Exception as e:
            print(f"[PROMOTE] Exception: {type(e).__name__}: {e}")
            messagebox.showerror("Promotion Failed", f"An error occurred:\n\n{e}")

    # ── Quick-Fit Archive ─────────────────────

    def _toggle_qfl_archive(self, outer_frame):
        """Toggle between active and archived quick-fit-log views."""
        self._qfl_show_archived = not self._qfl_show_archived
        if self._qfl_show_archived:
            self._qfl_archive_btn.configure(
                text="\U0001f4cb View Active",
                border_color=C_BLUE,
                text_color=C_BLUE,
            )
        else:
            self._qfl_archive_btn.configure(
                text="\U0001f4e6 View Archive",
                border_color=C_WARNING,
                text_color=C_WARNING,
            )
        self._refresh_qfl(outer_frame)

    def _archive_qfl_entry(self, qfl_id: int, row_widget=None):
        """Archive a single quick-fit-log entry. Removes the row in-place without full refresh."""
        database.archive_quick_fit_entry(self.db_path, qfl_id)
        if row_widget:
            row_widget.destroy()

    # ── OpenBrain Import ──────────────────────

    def _run_ob_import(self):
        """Fetch [quick-fit-log] entries from OpenBrain and import into SQLite."""
        if not self.db_path:
            messagebox.showwarning(
                "Not Configured",
                "Set your job search root folder in Settings first.",
            )
            return

        ob_url = self.cfg.get(OB_SUPABASE_URL_KEY, "").strip()

        if not ob_url:
            messagebox.showwarning(
                "OB Not Configured",
                "Add your OpenBrain Supabase URL in Settings.\n\n"
                "URL: https://<your-project-ref>.supabase.co",
            )
            return

        while True:
            try:
                ob_key = vault.get_secret(vault.OB_KEY_ITEM, "desktop-ob-import")
                break
            except vault.VaultError as error:
                if not messagebox.askretrycancel("Vault Access", str(error)):
                    return

        # Show progress
        self._clear_content()
        frame = ctk.CTkFrame(self.content, fg_color="transparent")
        frame.place(relx=0.5, rely=0.5, anchor="center")

        status_label = ctk.CTkLabel(
            frame,
            text="📡 Fetching from OpenBrain...",
            font=ctk.CTkFont(size=16),
            text_color=C_BLUE,
        )
        status_label.pack(pady=20)
        self.update()

        # Run import
        try:
            result = ob_bridge.run_import(self.db_path, ob_url, ob_key)
        except ob_bridge.OpenBrainFetchError as error:
            status_label.destroy()
            messagebox.showerror("OB Import Failed", str(error))
            self._show_dashboard()
            return

        # Clear progress and show results
        status_label.destroy()

        # Build result message
        lines = [
            f"Fetched:  {result['fetched']} thoughts from OB",
            f"Parsed:   {result['parsed']} valid [quick-fit-log] entries",
            f"Imported: {result['imported']} new records",
            f"Skipped:  {result['skipped']} (already imported)",
        ]

        non_qfl = result.get("non_qfl_skipped", [])
        if non_qfl:
            lines.append(f"Not QFL:  {len(non_qfl)} (no [quick-fit-log] block — skipped)")
            for nq in non_qfl[:5]:
                lines.append(f"  • {nq}")

        if result["parse_failures"]:
            lines.append(f"Parse failures: {len(result['parse_failures'])}")
            for pf in result["parse_failures"][:5]:
                lines.append(f"  • {pf}")

        if result["errors"]:
            lines.append(f"Errors: {len(result['errors'])}")
            for err in result["errors"][:5]:
                lines.append(f"  • {err}")

        # Determine icon and color
        if result["imported"] > 0:
            icon = "✅"
            color = C_SUCCESS
        elif result["fetched"] == 0:
            icon = "⚠️"
            color = C_WARNING
        else:
            icon = "📋"
            color = C_BLUE

        ctk.CTkLabel(
            frame,
            text=f"{icon} OB Import Complete",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=color,
        ).pack(pady=(0, 12))

        ctk.CTkLabel(
            frame,
            text="\n".join(lines),
            font=ctk.CTkFont(size=13, family="Consolas"),
            text_color=C_TEXT,
            justify="left",
        ).pack(pady=(0, 20))

        # Back to dashboard button
        ctk.CTkButton(
            frame,
            text="← Back to Dashboard",
            command=self._show_dashboard,
            fg_color=C_PANEL,
            hover_color=C_BLUE,
            font=ctk.CTkFont(size=13),
            height=36,
            corner_radius=8,
        ).pack()

    # ── Capture Dialog ─────────────────────────

    def _open_capture_dialog(self):
        """FR-01 through FR-06: Capture new opportunity dialog."""
        if not config.is_configured(self.cfg):
            messagebox.showwarning(
                "Not Configured",
                "Please set your job search root folder in Settings first.",
            )
            self._show_settings()
            return

        dialog = CaptureDialog(self, self.cfg, self.db_path)
        self.wait_window(dialog)

        # Refresh list if we came from there
        if hasattr(self, "_list_container"):
            self._show_list()

    # ── Detail View ────────────────────────────

    def _show_followups(self):
        """Drill-down view: opportunities with follow-up dates on or before today."""
        self._clear_content()

        opportunities = database.get_followups_due(self.db_path) if self.db_path else []

        outer = ctk.CTkFrame(self.content, fg_color="transparent")
        outer.pack(fill="both", expand=True, padx=24, pady=24)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        # Header
        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))

        ctk.CTkLabel(
            header,
            text=f"Follow-ups Due  ({len(opportunities)})",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=C_ACCENT,
        ).pack(side="left")

        ctk.CTkButton(
            header,
            text="← Dashboard",
            command=self._show_dashboard,
            fg_color="transparent",
            border_color=C_BLUE,
            border_width=1,
            text_color=C_BLUE,
            width=120,
            height=32,
        ).pack(side="right")

        list_container = ctk.CTkScrollableFrame(outer, fg_color="transparent")
        list_container.grid(row=1, column=0, sticky="nsew")
        list_container.columnconfigure(0, weight=1)
        self._list_container = list_container

        if not opportunities:
            ctk.CTkLabel(
                list_container,
                text="No follow-ups due. You're all caught up.",
                text_color=C_MUTED,
                font=ctk.CTkFont(size=13),
            ).pack(pady=40)
            return

        # Column headers
        header_row = ctk.CTkFrame(list_container, fg_color="transparent")
        header_row.pack(fill="x", pady=(0, 4))
        for width, lbl in [(280, "Company / Role"), (120, "Status"), (100, "Follow-up Date"), (100, "Fit Score"), (80, "Applied")]:
            ctk.CTkLabel(
                header_row,
                text=lbl,
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color=C_MUTED,
                width=width,
                anchor="w",
            ).pack(side="left", padx=4)

        for opp in opportunities:
            row = ctk.CTkFrame(list_container, fg_color=C_CARD, corner_radius=8, cursor="hand2")
            row.pack(fill="x", pady=3)
            row.bind("<Button-1>", lambda *args, o=opp: self._open_detail(o["folder_name"]))

            name_frame = ctk.CTkFrame(row, fg_color="transparent", width=280)
            name_frame.pack(side="left", padx=(12, 4), pady=10)
            name_frame.pack_propagate(False)
            ctk.CTkLabel(name_frame, text=opp["company_name"], font=ctk.CTkFont(size=13, weight="bold"), text_color=C_TEXT, anchor="w").pack(fill="x")
            ctk.CTkLabel(name_frame, text=opp["role_title"], font=ctk.CTkFont(size=11), text_color=C_MUTED, anchor="w").pack(fill="x")

            status = opp.get("status", DEFAULT_STATUS)
            ctk.CTkLabel(row, text=status, font=ctk.CTkFont(size=11), fg_color=C_BLUE, corner_radius=6, text_color="white", width=120).pack(side="left", padx=4)

            fu_date = opp.get("follow_up_date", "—")
            fu = _safe_date(fu_date)
            if fu_date and fu_date != "—" and fu is None:
                print(f"[FOLLOWUPS] Malformed follow-up date for {opp.get('folder_name')}: {fu_date!r}")
            days_overdue = (date.today() - fu).days if fu else 0
            fu_color = C_ACCENT if days_overdue > 0 else C_WARNING
            fu_text = f"{fu_date}  ({days_overdue}d overdue)" if days_overdue > 0 else fu_date
            ctk.CTkLabel(row, text=fu_text, font=ctk.CTkFont(size=11), text_color=fu_color, width=100).pack(side="left", padx=4)

            fit = opp.get("fit_score")
            fit_text = f"{fit:.0%}" if fit is not None else "—"
            fit_color = C_SUCCESS if (fit and fit >= opp.get("fit_threshold", 0.65)) else C_MUTED
            ctk.CTkLabel(row, text=fit_text, font=ctk.CTkFont(size=11), text_color=fit_color, width=100).pack(side="left", padx=4)

            ctk.CTkLabel(row, text=opp.get("date_applied") or "—", font=ctk.CTkFont(size=11), text_color=C_MUTED, width=80).pack(side="left", padx=4)

            for child in row.winfo_children():
                child.bind("<Button-1>", lambda *args, o=opp: self._open_detail(o["folder_name"]))

    def _open_detail(self, folder_name: str):
        """FR-08: Open full detail/edit screen for an opportunity."""
        detail = DetailWindow(self, folder_name, self.db_path, self.cfg)
        self.wait_window(detail)
        # Return to wherever the user navigated from
        if hasattr(self, "_return_to_queue") and self._return_to_queue:
            self._return_to_queue = False
            self._show_application_queue()
        else:
            self._show_list()

    # ── Application Queue View (ADR-014) ──────

    def _show_application_queue(self):
        """Application Queue: Ready then Analyzing opportunities, with the preparation checklist columns."""
        self._clear_content()

        if not self.db_path:
            self._show_first_launch()
            return

        # Ready first (decided, waiting to be submitted), then Analyzing (ADR-014)
        ready = database.get_all_opportunities(self.db_path, status_filter="Ready")
        analyzing = database.get_all_opportunities(self.db_path, status_filter="Analyzing")
        opportunities = ready + analyzing

        outer = ctk.CTkFrame(self.content, fg_color="transparent")
        outer.pack(fill="both", expand=True, padx=24, pady=24)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        # Header
        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))

        ctk.CTkLabel(
            header,
            text=f"🎯 Application Queue  ({len(opportunities)})",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=C_TEXT,
        ).pack(side="left")

        # List container
        list_container = ctk.CTkScrollableFrame(outer, fg_color="transparent")
        list_container.grid(row=1, column=0, sticky="nsew")
        list_container.columnconfigure(0, weight=1)

        if not opportunities:
            ctk.CTkLabel(
                list_container,
                text="Nothing in Ready or Analyzing.\n"
                     "Promote a quick-fit or capture an opportunity to get started.",
                text_color=C_MUTED,
                font=ctk.CTkFont(size=13),
                justify="center",
            ).pack(pady=40)
            return

        # Column headers
        header_row = ctk.CTkFrame(list_container, fg_color="transparent")
        header_row.pack(fill="x", pady=(0, 4))
        col_defs = [
            (200, "Company / Role"),
            (70,  "Score"),
            (80,  "Status"),
            (50,  "JFA"),
            (50,  "CL"),
            (50,  "Resume"),
            (90,  "Action"),
        ]
        for w, lbl in col_defs:
            ctk.CTkLabel(
                header_row,
                text=lbl,
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color=C_MUTED,
                width=w,
                anchor="w",
            ).pack(side="left", padx=4)

        for opp in opportunities:
            self._queue_row(list_container, opp)

    def _queue_row(self, container, opp: dict):
        """Render a single Application Queue row with checklist columns."""
        row = ctk.CTkFrame(container, fg_color=C_CARD, corner_radius=8, cursor="hand2")
        row.pack(fill="x", pady=3)

        def open_detail(*_):
            self._return_to_queue = True
            self._open_detail(opp["folder_name"])

        row.bind("<Button-1>", open_detail)

        # Company / Role
        name_frame = ctk.CTkFrame(row, fg_color="transparent", width=200)
        name_frame.pack(side="left", padx=(12, 4), pady=10)
        name_frame.pack_propagate(False)
        ctk.CTkLabel(
            name_frame, text=opp["company_name"],
            font=ctk.CTkFont(size=13, weight="bold"), text_color=C_TEXT, anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            name_frame, text=opp["role_title"],
            font=ctk.CTkFont(size=11), text_color=C_MUTED, anchor="w",
        ).pack(fill="x")

        # Fit score
        fit = opp.get("fit_score")
        threshold = opp.get("fit_threshold", 0.65)
        if fit is not None:
            fit_color = C_SUCCESS if fit >= threshold else C_WARNING
            fit_text = f"{fit:.0%}"
        else:
            fit_color = C_MUTED
            fit_text = "--"
        ctk.CTkLabel(
            row, text=fit_text, font=ctk.CTkFont(size=12),
            text_color=fit_color, width=70,
        ).pack(side="left", padx=4)

        # Status badge
        status = opp.get("status", DEFAULT_STATUS)
        ctk.CTkLabel(
            row, text=status, font=ctk.CTkFont(size=11),
            fg_color=C_BLUE, corner_radius=6, text_color="white", width=80,
        ).pack(side="left", padx=4)

        # Checkbox columns: JFA, CL Reviewed, Resume Reviewed
        for col_key in ("jfa_completed", "cl_reviewed", "resume_reviewed"):
            checked = opp.get(col_key, 0)
            icon = "\u2713" if checked else "\u25CB"
            color = C_SUCCESS if checked else C_MUTED
            ctk.CTkLabel(
                row, text=icon, font=ctk.CTkFont(size=14),
                text_color=color, width=50,
            ).pack(side="left", padx=4)

        # Mark Applied button (only if not already Applied or beyond)
        if opp.get("status") not in POST_APPLICATION_STATUSES:
            all_checked = (
                opp.get("jfa_completed", 0) == 1
                and opp.get("cl_reviewed", 0) == 1
                and opp.get("resume_reviewed", 0) == 1
            )
            btn_color = C_ACCENT if all_checked else C_PANEL
            ctk.CTkButton(
                row,
                text="Mark Applied",
                command=lambda fn=opp["folder_name"]: self._mark_applied(fn),
                fg_color=btn_color,
                hover_color="#c73652" if all_checked else C_BLUE,
                font=ctk.CTkFont(size=10, weight="bold"),
                width=90, height=28, corner_radius=6,
            ).pack(side="left", padx=4)
        else:
            ctk.CTkLabel(
                row, text=f"\u2713 {opp.get('status')}",
                font=ctk.CTkFont(size=10), text_color=C_SUCCESS, width=90,
            ).pack(side="left", padx=4)

        # Bind click on all children too
        for child in row.winfo_children():
            if not isinstance(child, ctk.CTkButton):
                child.bind("<Button-1>", open_detail)

    def _mark_applied(self, folder_name: str):
        """One-click: set status=Applied, date_applied=today, follow_up=today+offset."""
        today_str = date.today().isoformat()
        follow_up = database.initial_follow_up(date.today()).isoformat()
        database.update_opportunity(self.db_path, folder_name, {
            "status": "Applied",
            "date_applied": today_str,
            "follow_up_date": follow_up,
        })
        self._show_application_queue()

    # ── Config helpers ─────────────────────────

    def _browse_resume(self):
        """Browse and set the master resume path."""
        path = filedialog.askopenfilename(
            title="Select Master Resume",
            filetypes=[("Word Documents", "*.docx"), ("All Files", "*.*")],
        )
        if path:
            self._resume_path_var.set(path)

    def _browse_resume_pool(self):
        """Browse and set the resume pool folder (ADR-015)."""
        folder = filedialog.askdirectory(title="Select Resume Pool Folder")
        if folder:
            self._resume_pool_var.set(folder)

    def _browse_context_skill(self):
        """Browse and set the personal context skill path."""
        path = filedialog.askopenfilename(
            title="Select Personal Context SKILL.md",
            filetypes=[("Markdown Files", "*.md"), ("All Files", "*.*")],
        )
        if path:
            self._context_skill_var.set(path)

    def _configure_root_folder(self):
        """Browse and set the job search root folder."""
        folder = filedialog.askdirectory(title="Select Job Search Root Folder")
        if not folder:
            return

        self.cfg["job_search_root"] = folder
        config.save_config(self.cfg)

        self.db_path = database.get_db_path(folder)
        database.initialize_database(self.db_path)

        if not config.check_cloud_sync(folder):
            messagebox.showwarning(
                "Cloud Sync Warning",
                "This folder does not appear to be inside a cloud-synced directory.\n\n"
                "PipelinePilot's filesystem-first architecture requires OneDrive, "
                "Google Drive, Dropbox, or equivalent to protect your data.\n\n"
                "Please ensure your job search folder is cloud-synced.",
            )

        if hasattr(self, "_root_var"):
            self._root_var.set(folder)

        self._show_dashboard()

    def _save_settings(self):
        """Validate and save settings."""
        try:
            threshold = float(self._threshold_var.get())
            if not 0.0 <= threshold <= 1.0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Input", "Fit threshold must be a number between 0.00 and 1.00.")
            return

        try:
            offset = int(self._followup_var.get())
            if offset < 1:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Input", "Follow-up offset must be a whole number of days (minimum 1).")
            return

        self.cfg["fit_threshold"] = threshold
        self.cfg["follow_up_offset_days"] = offset
        self.cfg["resume_path"] = self._resume_path_var.get().strip()
        self.cfg["context_skill_path"] = self._context_skill_var.get().strip()
        self.cfg[JFA_MODEL_KEY] = self._jfa_model_var.get().strip()
        self.cfg[RESUME_POOL_PATH_KEY] = self._resume_pool_var.get().strip()
        self.cfg[FILE_OWNER_KEY] = self._file_owner_var.get().strip()
        self.cfg[OB_SUPABASE_URL_KEY] = self._ob_url_var.get().strip()
        self.cfg[AGENT_VAULT_ACCOUNT_KEY] = self._vault_account_var.get().strip()
        self.cfg[OB_KEY_VAULT_ID_KEY] = self._ob_vault_id_var.get().strip()
        self.cfg[ANTHROPIC_KEY_VAULT_ID_KEY] = self._anthropic_vault_id_var.get().strip()
        self.cfg[DCLI_PATH_KEY] = self._dcli_path_var.get().strip() or "dcli"
        config.save_config(self.cfg)
        messagebox.showinfo("Saved", "Settings saved successfully.")

    # ── Widget helpers ─────────────────────────

    def _metric_card(self, parent, label: str, value: str, color: str, row: int, col: int, command=None):
        """Render a single dashboard metric card. Pass command to make it clickable."""
        card = ctk.CTkFrame(
            parent,
            fg_color=C_CARD,
            corner_radius=12,
            cursor="hand2" if command else "arrow",
        )
        card.grid(row=row, column=col, padx=8, pady=4, sticky="ew")

        value_lbl = ctk.CTkLabel(
            card,
            text=value,
            font=ctk.CTkFont(size=32, weight="bold"),
            text_color=color,
        )
        value_lbl.pack(pady=(16, 4))

        hint = f"{label}  ↗" if command else label
        label_lbl = ctk.CTkLabel(
            card,
            text=hint,
            font=ctk.CTkFont(size=12),
            text_color=C_MUTED,
        )
        label_lbl.pack(pady=(0, 16))

        if command:
            for widget in (card, value_lbl, label_lbl):
                widget.bind("<Button-1>", lambda e, cmd=command: cmd())

    def _status_pill(self, parent, status: str, count: int, row: int, col: int):
        """Render a status count pill in the dashboard."""
        pill = ctk.CTkFrame(parent, fg_color="transparent")
        pill.grid(row=row, column=col, padx=12, pady=12)

        ctk.CTkLabel(
            pill,
            text=str(count),
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=C_TEXT if count > 0 else C_MUTED,
        ).pack()

        ctk.CTkLabel(
            pill,
            text=status,
            font=ctk.CTkFont(size=10),
            text_color=C_MUTED,
        ).pack()


# ─────────────────────────────────────────────
# Capture Dialog
# ─────────────────────────────────────────────

class CaptureDialog(ctk.CTkToplevel):
    """
    FR-01 through FR-06: Modal dialog for capturing a new opportunity.
    Shows folder preview and existing folder list before creation.
    """

    def __init__(self, parent, cfg: dict, db_path):
        super().__init__(parent)
        self.cfg = cfg
        self.db_path = db_path

        self.title("Capture New Opportunity")
        self.geometry("640x680")
        self.resizable(False, False)
        self.grab_set()
        self.focus_set()

        self._build()

    def _build(self):
        frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=24, pady=24)

        ctk.CTkLabel(
            frame,
            text="Capture New Opportunity",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=C_TEXT,
        ).pack(anchor="w", pady=(0, 20))

        # Company name
        ctk.CTkLabel(frame, text="Company Name *", text_color=C_MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w")
        self._company_var = ctk.StringVar()
        self._company_var.trace_add("write", self._update_preview)
        ctk.CTkEntry(frame, textvariable=self._company_var, width=400, placeholder_text="e.g. Choice Hotels International").pack(anchor="w", pady=(2, 12))

        # Role title
        ctk.CTkLabel(frame, text="Role Title *", text_color=C_MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w")
        self._role_var = ctk.StringVar()
        self._role_var.trace_add("write", self._update_preview)
        ctk.CTkEntry(frame, textvariable=self._role_var, width=400, placeholder_text="e.g. Director of Cloud Infrastructure").pack(anchor="w", pady=(2, 12))

        # Folder name preview (FR-04)
        ctk.CTkLabel(frame, text="Folder Name Preview", text_color=C_MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w")
        self._preview_var = ctk.StringVar(value="—")
        preview_lbl = ctk.CTkLabel(
            frame,
            textvariable=self._preview_var,
            font=ctk.CTkFont(size=12, family="Courier"),
            text_color=C_BLUE,
            fg_color=C_CARD,
            corner_radius=6,
            width=400,
            anchor="w",
        )
        preview_lbl.pack(anchor="w", pady=(2, 4), ipadx=8, ipady=6)

        self._duplicate_warn = ctk.CTkLabel(
            frame,
            text="",
            text_color=C_ACCENT,
            font=ctk.CTkFont(size=11),
        )
        self._duplicate_warn.pack(anchor="w", pady=(0, 12))

        # Source
        ctk.CTkLabel(frame, text="Source", text_color=C_MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w")
        self._source_var = ctk.StringVar(value="LinkedIn")
        ctk.CTkOptionMenu(frame, values=SOURCE_VALUES, variable=self._source_var, width=200, fg_color=C_CARD).pack(anchor="w", pady=(2, 12))

        # Location type
        ctk.CTkLabel(frame, text="Location Type", text_color=C_MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w")
        self._location_var = ctk.StringVar(value="Remote")
        ctk.CTkOptionMenu(frame, values=LOCATION_TYPES, variable=self._location_var, width=200, fg_color=C_CARD).pack(anchor="w", pady=(2, 12))

        # Job URL
        ctk.CTkLabel(frame, text="Job URL", text_color=C_MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w")
        self._url_var = ctk.StringVar()
        ctk.CTkEntry(frame, textvariable=self._url_var, width=400, placeholder_text="https://...").pack(anchor="w", pady=(2, 20))

        # Existing folders (FR-02)
        ctk.CTkLabel(
            frame,
            text="Existing Opportunities (verify no duplicate before capturing)",
            text_color=C_MUTED,
            font=ctk.CTkFont(size=11),
        ).pack(anchor="w")

        existing_box = ctk.CTkTextbox(frame, width=400, height=120, font=ctk.CTkFont(size=13, family="Courier"), state="normal")
        existing_box.pack(anchor="w", pady=(2, 20))
        existing = filesystem.get_existing_folders(self.cfg["job_search_root"])
        existing_box.insert("end", "\n".join(existing) if existing else "(none yet)")
        existing_box.configure(state="disabled")

        # Buttons
        btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
        btn_frame.pack(anchor="w")

        ctk.CTkButton(
            btn_frame,
            text="Capture",
            command=self._capture,
            fg_color=C_ACCENT,
            hover_color="#c73652",
            font=ctk.CTkFont(size=13, weight="bold"),
            width=120,
            height=40,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_frame,
            text="Cancel",
            command=self.destroy,
            fg_color="transparent",
            border_color=C_MUTED,
            border_width=1,
            text_color=C_MUTED,
            width=100,
            height=40,
        ).pack(side="left")

    def _update_preview(self, *_):
        """FR-04: Live folder name preview as user types."""
        company = self._company_var.get()
        role = self._role_var.get()

        if company and role:
            base = filesystem.generate_folder_name(company, role)
            try:
                folder_name = database.preview_folder_name(self.db_path, company, role)
            except ArchiveError as error:
                self._preview_var.set(base)
                self._duplicate_warn.configure(text=f"⚠  {error}")
                return
            self._preview_var.set(folder_name)

            # ADR-014: a name in use (active or archived) gets a date suffix
            if folder_name != base:
                self._duplicate_warn.configure(
                    text=f"⚠  '{base}' is in use (active or archived); a date suffix is added."
                )
            else:
                self._duplicate_warn.configure(text="")
        else:
            self._preview_var.set("—")
            self._duplicate_warn.configure(text="")

    def _capture(self):
        """Execute the capture — create folder and database record."""
        company = self._company_var.get().strip()
        role = self._role_var.get().strip()

        if not company or not role:
            messagebox.showerror("Required Fields", "Company name and role title are both required.")
            return

        try:
            # FR-05/FR-06: folder, JD document and record created together;
            # the name is chosen under the lock (ADR-014)
            record = {
                "company_name": company,
                "role_title": role,
                "source": self._source_var.get(),
                "location_type": self._location_var.get(),
                "job_url": self._url_var.get().strip() or None,
                "fit_threshold": self.cfg.get("fit_threshold", 0.65),
                "status": DEFAULT_STATUS,
            }
            folder_name = database.create_opportunity_with_folder(
                self.db_path, record,
                lambda root, name: filesystem.create_opportunity_folder(str(root), name),
            )

            self.destroy()
            messagebox.showinfo(
                "Captured",
                f"Opportunity captured successfully.\n\nFolder: {folder_name}\n\n"
                "A blank job description document has been created in the folder.",
            )

        except Exception as e:
            messagebox.showerror("Capture Failed", f"An error occurred:\n\n{e}")


# ─────────────────────────────────────────────
# Detail / Edit Window
# ─────────────────────────────────────────────

class DetailWindow(ctk.CTkToplevel):
    """
    FR-08: View and edit all fields on a single detail screen.
    FR-10: Auto-updates date_modified on any field change.
    """

    def __init__(self, parent, folder_name: str, db_path, cfg: dict):
        super().__init__(parent)
        self.folder_name = folder_name
        self.db_path = db_path
        self.cfg = cfg

        self.opp = database.get_opportunity(db_path, folder_name)
        if not self.opp:
            messagebox.showerror("Not Found", f"Opportunity '{folder_name}' not found.")
            self.destroy()
            return

        self.title(f"{self.opp['company_name']} — {self.opp['role_title']}")
        self.geometry("760x860")
        self.grab_set()
        self.focus_set()

        self._fields = {}  # field_name → StringVar or widget
        self._build()

    def _build(self):
        main = ctk.CTkScrollableFrame(self, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=24, pady=24)
        main.columnconfigure(1, weight=1)

        opp = self.opp

        # Title
        ctk.CTkLabel(
            main,
            text=f"{opp['company_name']}",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=C_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            main,
            text=opp["role_title"],
            font=ctk.CTkFont(size=15),
            text_color=C_MUTED,
        ).pack(anchor="w", pady=(0, 4))
        ctk.CTkLabel(
            main,
            text=f"Folder: {opp['folder_name']}",
            font=ctk.CTkFont(size=10, family="Courier"),
            text_color=C_MUTED,
        ).pack(anchor="w", pady=(0, 4))

        # Job URL — editable
        url_frame = ctk.CTkFrame(main, fg_color="transparent")
        url_frame.pack(anchor="w", pady=(0, 16), fill="x")
        ctk.CTkLabel(url_frame, text="Job URL:", text_color=C_MUTED, font=ctk.CTkFont(size=11)).pack(side="left", padx=(0, 8))
        self._url_var = ctk.StringVar(value=opp.get("job_url") or "")
        self._fields["job_url"] = self._url_var
        ctk.CTkEntry(url_frame, textvariable=self._url_var, width=520, font=ctk.CTkFont(size=11)).pack(side="left")

        # ── Status & Dates ──
        self._section(main, "Status & Lifecycle")
        self._field_option(main, "Status", "status", STATUS_VALUES,
                         on_change=self._on_status_change)
        self._field_text(main, "Date Applied", "date_applied", placeholder="YYYY-MM-DD")
        self._field_text(main, "Follow-up Date", "follow_up_date", placeholder="YYYY-MM-DD")
        self._field_text(main, "Interview Date", "interview_date", placeholder="YYYY-MM-DD")

        # ── Fit Analysis ──
        fit_header_row = ctk.CTkFrame(main, fg_color="transparent")
        fit_header_row.pack(fill="x", pady=(16, 4))
        ctk.CTkLabel(
            fit_header_row,
            text="Fit Analysis (populated by Job Fit Analyst)",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=C_BLUE,
        ).pack(side="left")
        # ADR-017: three owner-started actions on their own row under the
        # heading (three buttons do not fit beside it). Packed right to left, so
        # the on-screen order is Run Fit Analysis, Tailor Resume, Write Cover Letter.
        fit_button_row = ctk.CTkFrame(main, fg_color="transparent")
        fit_button_row.pack(fill="x", padx=(0, 14), pady=(0, 6))
        for text, command, color, hover, width in (
            ("Write Cover Letter", self._write_cover_letter, C_PANEL, C_BLUE, 140),
            ("Tailor Resume", self._tailor_resume, C_PANEL, C_BLUE, 120),
            ("⚡  Run Fit Analysis", self._run_fit_analysis, C_ACCENT, "#c73652", 150),
        ):
            ctk.CTkButton(
                fit_button_row,
                text=text,
                command=command,
                fg_color=color,
                hover_color=hover,
                text_color="white",
                font=ctk.CTkFont(size=11, weight="bold"),
                height=30,
                width=width,
                corner_radius=6,
            ).pack(side="right", padx=(6, 0))
        ctk.CTkFrame(main, height=1, fg_color=C_PANEL).pack(fill="x", pady=(0, 8))
        fit = opp.get("fit_score")
        threshold = opp.get("fit_threshold", 0.65)
        fit_display = f"{fit:.0%}" if fit is not None else "Not yet analyzed"
        fit_color = C_SUCCESS if (fit and fit >= threshold) else (C_WARNING if fit else C_MUTED)

        ctk.CTkLabel(
            main,
            text=f"Fit Score: {fit_display}   Recommendation: {opp.get('recommendation') or '—'}",
            font=ctk.CTkFont(size=13),
            text_color=fit_color,
        ).pack(anchor="w", pady=(0, 4))

        ctk.CTkLabel(
            main,
            text=f"Strengths: {opp.get('top_strengths') or '—'}",
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            wraplength=680,
            justify="left",
        ).pack(anchor="w")
        ctk.CTkLabel(
            main,
            text=f"Gaps: {opp.get('top_gaps') or '—'}",
            font=ctk.CTkFont(size=11),
            text_color=C_MUTED,
            wraplength=680,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        self._field_check(main, "Decision Override (overrides Job Fit Analyst recommendation)", "decision_override")
        self._field_area(main, "Decision Notes", "decision_notes")

        # ── Application Checklist ──
        self._section(main, "Application Checklist")
        self._field_check(main, "JFA completed", "jfa_completed")
        self._field_check(main, "Cover letter reviewed", "cl_reviewed")
        self._field_check(main, "Resume reviewed", "resume_reviewed")

        # Mark Applied one-click (only if not already Applied or beyond)
        if opp.get("status") not in POST_APPLICATION_STATUSES:
            mark_btn = ctk.CTkButton(
                main,
                text="Mark Applied",
                command=self._mark_applied_from_detail,
                fg_color=C_ACCENT,
                hover_color="#c73652",
                font=ctk.CTkFont(size=12, weight="bold"),
                width=140, height=36, corner_radius=8,
            )
            mark_btn.pack(anchor="w", pady=(4, 8))

        # ── Contact ──
        self._section(main, "Contact")
        self._field_text(main, "Contact Name", "contact_name")
        self._field_text(main, "Contact Email", "contact_email")

        # ── Communications ──
        self._section(main, "Employer Communications")
        self._field_text(main, "Last Communication Date", "last_communication_date", placeholder="YYYY-MM-DD")
        self._field_option(main, "Last Communication Type", "last_communication_type", [""] + LAST_COMM_TYPES)
        self._field_area(main, "Communication Notes (append dated entries)", "communication_notes", height=100)

        # ── Action Items ──
        self._section(main, "Action Items & Notes")
        self._field_area(main, "Action Items", "action_items", height=80)
        self._field_area(main, "Interview Notes", "interview_notes", height=80)

        # ── Confirmation Email ──
        self._section(main, "Confirmation Email")
        self._field_area(main, "Paste confirmation email text here", "confirmation_email", height=120)

        # ── Buttons ──
        btn_row = ctk.CTkFrame(main, fg_color="transparent")
        btn_row.pack(anchor="w", pady=(20, 0))

        ctk.CTkButton(
            btn_row,
            text="Save Changes",
            command=self._save,
            fg_color=C_ACCENT,
            hover_color="#c73652",
            font=ctk.CTkFont(size=13, weight="bold"),
            width=140,
            height=40,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_row,
            text="Cancel",
            command=self.destroy,
            fg_color="transparent",
            border_color=C_MUTED,
            border_width=1,
            text_color=C_MUTED,
            width=100,
            height=40,
        ).pack(side="left")

    # ── Field helpers ──────────────────────────

    def _section(self, parent, title: str):
        ctk.CTkLabel(
            parent,
            text=title,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=C_BLUE,
        ).pack(anchor="w", pady=(16, 4))
        ctk.CTkFrame(parent, height=1, fg_color=C_PANEL).pack(fill="x", pady=(0, 8))

    def _field_text(self, parent, label: str, key: str, placeholder: str = ""):
        ctk.CTkLabel(parent, text=label, text_color=C_MUTED, font=ctk.CTkFont(size=11)).pack(anchor="w")
        var = ctk.StringVar(value=self.opp.get(key) or "")
        self._fields[key] = var
        ctk.CTkEntry(parent, textvariable=var, width=460, placeholder_text=placeholder).pack(anchor="w", pady=(2, 8))

    def _field_option(self, parent, label: str, key: str, values: list,
                      on_change=None):
        ctk.CTkLabel(parent, text=label, text_color=C_MUTED, font=ctk.CTkFont(size=11)).pack(anchor="w")
        current = self.opp.get(key) or values[0]
        if current not in values:
            current = values[0]
        var = ctk.StringVar(value=current)
        self._fields[key] = var
        ctk.CTkOptionMenu(
            parent, values=values, variable=var, width=240, fg_color=C_CARD,
            command=on_change,
        ).pack(anchor="w", pady=(2, 8))

    def _field_area(self, parent, label: str, key: str, height: int = 80):
        ctk.CTkLabel(parent, text=label, text_color=C_MUTED, font=ctk.CTkFont(size=11)).pack(anchor="w")
        box = ctk.CTkTextbox(parent, width=660, height=height, font=ctk.CTkFont(size=11))
        box.pack(anchor="w", pady=(2, 8))
        if self.opp.get(key):
            box.insert("end", self.opp[key])
        self._fields[key] = box

    def _field_check(self, parent, label: str, key: str):
        var = ctk.IntVar(value=int(self.opp.get(key) or 0))
        self._fields[key] = var
        ctk.CTkCheckBox(parent, text=label, variable=var, text_color=C_TEXT, font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(2, 8))

    # ── Status Change Handler ─────────────────

    def _on_status_change(self, new_status: str):
        """Auto-fill date_applied and follow_up_date when status changes to Applied."""
        if new_status != "Applied":
            return

        # Only auto-fill if date_applied is currently empty
        date_applied_var = self._fields.get("date_applied")
        if date_applied_var and not date_applied_var.get().strip():
            today_str = date.today().isoformat()
            date_applied_var.set(today_str)

            # Also auto-fill follow_up_date if empty
            follow_up_var = self._fields.get("follow_up_date")
            if follow_up_var and not follow_up_var.get().strip():
                follow_up_str = database.initial_follow_up(date.today()).isoformat()
                follow_up_var.set(follow_up_str)

    # ── Actions ───────────────────────────────

    def _save(self):
        """Collect all field values and persist to database."""
        updates = {}
        for key, widget in self._fields.items():
            if isinstance(widget, ctk.StringVar):
                val = widget.get().strip() or None
                updates[key] = val
            elif isinstance(widget, ctk.IntVar):
                updates[key] = widget.get()
            elif isinstance(widget, ctk.CTkTextbox):
                val = widget.get("1.0", "end").strip() or None
                updates[key] = val

        # Reject malformed dates before they reach the database
        bad = [k for k in DATE_FIELDS if updates.get(k) and _safe_date(updates[k]) is None]
        if bad:
            names = ", ".join(k.replace("_", " ") for k in bad)
            messagebox.showerror(
                "Invalid date",
                f"Use YYYY-MM-DD format (for example 2026-09-17).\n\nCheck: {names}",
            )
            return

        # Auto-fill date_applied when status changes to Applied and field is empty
        if updates.get("status") == "Applied" and not updates.get("date_applied"):
            updates["date_applied"] = date.today().isoformat()

        # FR-18: follow_up_date auto-set is handled by database.update_opportunity()
        # (ADR-010: next_monday(date_applied + live config offset)).
        # ADR-014: changing to a Done status moves the folder to the archive
        # root, and Done is final, so confirm first.
        new_status = updates.get("status")
        if (new_status in DONE_STATUSES and new_status != self.opp["status"]
                and not self.opp["archived"]):
            if not messagebox.askyesno(
                "Archive on Done",
                f"Saving as {new_status} moves this opportunity's folder and all its "
                "files to the archive.\n\nDone is final: the record stays in your "
                "history but can't be reopened.\n\nContinue?",
                parent=self,
            ):
                return  # nothing saved; the window stays open

        try:
            database.update_opportunity(self.db_path, self.folder_name, updates)
        except ArchiveError as error:
            messagebox.showerror("Not Saved", str(error))
            return  # keep the window open; nothing changed
        messagebox.showinfo("Saved", "Changes saved successfully.")
        self.destroy()

    def _mark_applied_from_detail(self):
        """One-click Mark Applied from the detail view."""
        today_str = date.today().isoformat()
        follow_up = database.initial_follow_up(date.today()).isoformat()

        # Also save any pending checkbox state before marking applied
        updates = {
            "status": "Applied",
            "date_applied": today_str,
            "follow_up_date": follow_up,
        }
        # Capture current checkbox values
        for key in ("jfa_completed", "cl_reviewed", "resume_reviewed", "decision_override"):
            widget = self._fields.get(key)
            if isinstance(widget, ctk.IntVar):
                updates[key] = widget.get()

        try:
            database.update_opportunity(self.db_path, self.folder_name, updates)
        except ArchiveError as error:
            messagebox.showerror("Not Saved", str(error))
            return
        messagebox.showinfo("Applied", "Status set to Applied. Follow-up date auto-set.")
        self.destroy()

    def _run_fit_analysis(self):
        """Validate config and launch the fit analysis."""
        self._run_action("fit")

    def _tailor_resume(self):
        """Validate config and launch resume tailoring (ADR-017)."""
        self._run_action("resume")

    def _write_cover_letter(self):
        """Validate config and launch the cover letter (ADR-017)."""
        self._run_action("cover_letter")

    def _run_action(self, action: str):
        cfg = self.cfg
        resume_path = cfg.get("resume_path", "").strip()
        if not resume_path:
            messagebox.showerror(
                "Resume Path Required",
                "Set your master resume path in Settings → Resume Path."
            )
            return
        if not cfg.get(AGENT_VAULT_ACCOUNT_KEY, "").strip() or not cfg.get(
            ANTHROPIC_KEY_VAULT_ID_KEY, ""
        ).strip():
            messagebox.showerror(
                "Agent Vault Settings Required",
                "Set the agent vault account and Anthropic key vault item ID in Settings."
            )
            return
        AnalysisProgressDialog(self, self.opp, self.db_path, self.cfg, action=action)


# ─────────────────────────────────────────────
# Consistency Check Window (ADR-014)
# ─────────────────────────────────────────────

class ConsistencyWindow(ctk.CTkToplevel):
    """
    Lists records whose folder location disagrees with archived, with the
    repairs ADR-014 allows. Each repair is an explicit choice; nothing is
    repaired automatically.
    """

    CASES = {
        "archive_only_active": "Folder in archive, record active (archive interrupted)",
        "active_only_archived": "Folder in job search root, record archived",
        "both_or_neither": "Folder in both roots, or in neither (resolve by hand)",
        "folder_no_record": "Folder with no record (report only: add a record or move the folder)",
        "resume_pair": "Resume and trace need attention (report only: first check for a renamed or removed resume; use Tailor Resume to regenerate the resume)",
    }

    def __init__(self, parent, db_path, issues: dict):
        super().__init__(parent)
        self.db_path = db_path
        self.title("Consistency Check")
        self.geometry("900x560")
        self.configure(fg_color=C_BG)
        self.transient(parent)
        self._frame = None
        self._render(issues)

    def _render(self, issues: dict):
        if self._frame is not None:
            self._frame.destroy()
        self._frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self._frame.pack(fill="both", expand=True, padx=20, pady=20)
        if not any(issues.values()):
            ctk.CTkLabel(self._frame, text="No issues. Every folder matches its record.",
                         text_color=C_SUCCESS, font=ctk.CTkFont(size=14)).pack(anchor="w")
            self._close_row("Close", "All clear.")
            return
        for case, items in issues.items():
            if not items:
                continue
            ctk.CTkLabel(self._frame, text=self.CASES[case], text_color=C_WARNING,
                         font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", pady=(8, 4))
            for item in items:
                self._row(case, item)
        self._close_row(
            "Decide later",
            "Nothing changes until you choose. Anything left here is listed again at the next launch.",
        )

    def _close_row(self, text: str, note: str):
        """Close button and note directly under the list (not pinned to the window bottom)."""
        row = ctk.CTkFrame(self._frame, fg_color="transparent")
        row.pack(anchor="w", pady=(14, 0))
        ctk.CTkButton(row, text=text, command=self.destroy, width=150, height=30,
                      fg_color=C_ACCENT, hover_color="#c73652").pack(side="left")
        ctk.CTkLabel(row, text=note, text_color=C_MUTED,
                     font=ctk.CTkFont(size=12)).pack(side="left", padx=12)

    def _row(self, case: str, item: dict):
        card = ctk.CTkFrame(self._frame, fg_color=C_CARD, corner_radius=6)
        card.pack(fill="x", pady=3)
        ctk.CTkLabel(card, text=f"{item['folder_name']}  ({item['status']})", text_color=C_TEXT,
                     font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", padx=10, pady=(6, 0))
        ctk.CTkLabel(card, text=f"Job search root: {item['job_path']}\nArchive root:    {item['archive_path']}",
                     text_color=C_MUTED, justify="left",
                     font=ctk.CTkFont(size=11, family="Courier")).pack(anchor="w", padx=10)
        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(anchor="w", padx=10, pady=6)
        name = item["folder_name"]
        if case == "archive_only_active":
            done_var = ctk.StringVar(value=DONE_STATUSES[0])
            self._button(actions, "Archive opp as",
                         lambda: database.repair_complete_archive(self.db_path, name, done_var.get()))
            ctk.CTkOptionMenu(actions, values=DONE_STATUSES, variable=done_var, width=130, height=30,
                              fg_color=C_PANEL).pack(side="left")
            ctk.CTkLabel(actions, text="or", text_color=C_MUTED).pack(side="left", padx=12)
            self._button(actions, "Restore folder to job search",
                         lambda: database.repair_restore(self.db_path, name))
        elif case == "active_only_archived":
            self._button(actions, "Return folder to archive",
                         lambda: database.repair_return_to_archive(self.db_path, name))
            ctk.CTkLabel(actions, text="or", text_color=C_MUTED).pack(side="left", padx=(6, 12))
            active = [s for s in STATUS_VALUES if s not in DONE_STATUSES]
            status_var = ctk.StringVar(value=active[0])
            self._button(actions, "Reactivate opp as",
                         lambda: database.repair_reactivate(self.db_path, name, status_var.get()))
            ctk.CTkOptionMenu(actions, values=active, variable=status_var, width=130, height=30,
                              fg_color=C_PANEL).pack(side="left")

    def _button(self, parent, text: str, repair):
        ctk.CTkButton(parent, text=text, width=190, height=30, fg_color=C_PANEL,
                      hover_color=C_BLUE, command=lambda: self._apply(repair)).pack(side="left", padx=(0, 6))

    def _apply(self, repair):
        try:
            repair()
        except (ArchiveError, ValueError) as error:
            messagebox.showerror("Not Repaired", str(error), parent=self)
        self._render(database.check_consistency(self.db_path))


# ─────────────────────────────────────────────
# Analysis Progress Dialog
# ─────────────────────────────────────────────

class AnalysisProgressDialog(ctk.CTkToplevel):
    """
    Progress dialog for one of the three actions (ADR-017): the fit analysis,
    resume tailoring, or the cover letter.
    Kicks off fit_analysis_engine in a background thread.
    Shows live step-by-step status. On success displays the result and the
    file list, then closes and refreshes the parent detail view.
    """

    # Wording and stage cards per action.
    ACTIONS = {
        "fit": {
            "stages": fit_analysis_engine.FIT_STAGES,
            "title": "Analyzing",
            "done": "Analysis complete.",
            "done_warn": "Analysis complete, with warnings.",
            "failed": "Analysis failed.",
            "busy_title": "Analysis Running",
            "busy": "Please wait for the analysis to complete.",
        },
        "resume": {
            "stages": fit_analysis_engine.RESUME_STAGES,
            "title": "Tailoring Resume",
            "headline": "Tailored Resume",
            "done": "Resume tailoring complete.",
            "done_warn": "Resume tailoring complete, with warnings.",
            "failed": "Resume tailoring failed.",
            "busy_title": "Resume Tailoring Running",
            "busy": "Please wait for the resume tailoring to complete.",
        },
        "cover_letter": {
            "stages": fit_analysis_engine.COVER_LETTER_STAGES,
            "title": "Writing Cover Letter",
            "headline": "Cover Letter",
            "done": "Cover letter complete.",
            "done_warn": "Cover letter complete, with warnings.",
            "failed": "Cover letter failed.",
            "busy_title": "Cover Letter Running",
            "busy": "Please wait for the cover letter to complete.",
        },
    }

    def __init__(self, parent, opp: dict, db_path, cfg: dict, action: str = "fit"):
        super().__init__(parent)
        self.parent_window = parent
        self.opp = opp
        self.db_path = db_path
        self.cfg = cfg
        self.action = action
        self._words = self.ACTIONS[action]
        self._stages = self._words["stages"]
        self._done = False

        self.title(f"{self._words['title']} — {opp['company_name']}")
        self.geometry("540x580")
        self.resizable(False, False)
        self.grab_set()
        self.focus_set()
        self.protocol("WM_DELETE_WINDOW", self._on_close_attempt)

        self._build()
        self._start()

    def _build(self):
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.pack(fill="both", expand=True, padx=28, pady=28)

        ctk.CTkLabel(
            f, text=self.opp["company_name"],
            font=ctk.CTkFont(size=18, weight="bold"), text_color=C_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            f, text=self.opp["role_title"],
            font=ctk.CTkFont(size=12), text_color=C_MUTED,
        ).pack(anchor="w", pady=(0, 20))

        # Stage cards grid (2 columns), one card per stage of this action
        self._stage_cards = {}
        stages = self._stages
        grid = ctk.CTkFrame(f, fg_color="transparent")
        grid.pack(fill="x", pady=(0, 16))
        grid.columnconfigure((0, 1), weight=1)

        for i, (stage_id, label, sub) in enumerate(stages):
            row, col = divmod(i, 2)
            card = ctk.CTkFrame(grid, fg_color=C_CARD, corner_radius=10, height=72)
            card.grid(row=row, column=col, padx=6, pady=6, sticky="ew")
            card.grid_propagate(False)
            card.columnconfigure(1, weight=1)

            icon_lbl = ctk.CTkLabel(
                card, text="\u25CB", font=ctk.CTkFont(size=16),
                text_color=C_MUTED, width=32,
            )
            icon_lbl.grid(row=0, column=0, rowspan=2, padx=(12, 4), pady=8)

            name_lbl = ctk.CTkLabel(
                card, text=label,
                font=ctk.CTkFont(size=12, weight="bold"), text_color=C_MUTED,
                anchor="w",
            )
            name_lbl.grid(row=0, column=1, sticky="w", padx=(0, 12), pady=(10, 0))

            sub_lbl = ctk.CTkLabel(
                card, text=sub,
                font=ctk.CTkFont(size=10), text_color=C_MUTED,
                anchor="w",
            )
            sub_lbl.grid(row=1, column=1, sticky="w", padx=(0, 12), pady=(0, 10))

            self._stage_cards[stage_id] = {
                "card": card, "icon": icon_lbl,
                "name": name_lbl, "sub": sub_lbl,
                "state": "pending",
            }

        # Current step text (below grid)
        self._step_var = ctk.StringVar(value="Starting...")
        ctk.CTkLabel(
            f, textvariable=self._step_var,
            font=ctk.CTkFont(size=11), text_color=C_BLUE,
        ).pack(anchor="w", pady=(0, 2))

        self._detail_var = ctk.StringVar(value="")
        ctk.CTkLabel(
            f, textvariable=self._detail_var,
            font=ctk.CTkFont(size=10), text_color=C_MUTED,
        ).pack(anchor="w", pady=(0, 8))

        # Results card (shown on success)
        self._results_card = ctk.CTkFrame(f, fg_color=C_CARD, corner_radius=10)
        self._score_var = ctk.StringVar()
        ctk.CTkLabel(
            self._results_card, textvariable=self._score_var,
            font=ctk.CTkFont(size=22, weight="bold"), text_color=C_SUCCESS,
        ).pack(pady=(14, 2))
        self._rec_var = ctk.StringVar()
        ctk.CTkLabel(
            self._results_card, textvariable=self._rec_var,
            font=ctk.CTkFont(size=13), text_color=C_TEXT,
            wraplength=440, justify="center",
        ).pack(padx=14)
        self._files_var = ctk.StringVar()
        ctk.CTkLabel(
            self._results_card, textvariable=self._files_var,
            font=ctk.CTkFont(size=10), text_color=C_MUTED, justify="left",
        ).pack(padx=14, pady=(6, 14))

        # Error label (shown on failure)
        self._error_var = ctk.StringVar()
        self._error_lbl = ctk.CTkLabel(
            f, textvariable=self._error_var,
            font=ctk.CTkFont(size=11), text_color=C_ACCENT,
            wraplength=460, justify="left",
        )

        # Close button (shown after completion)
        self._close_btn = ctk.CTkButton(
            f, text="Close", command=self._finish,
            fg_color=C_ACCENT, hover_color="#c73652",
            font=ctk.CTkFont(size=13, weight="bold"), width=120, height=36,
        )
        self._retry_btn = ctk.CTkButton(
            f, text="Retry", command=self._retry,
            fg_color=C_PANEL, hover_color=C_BLUE,
            font=ctk.CTkFont(size=13, weight="bold"), width=120, height=36,
        )

    def _start(self):
        common = dict(
            db_path=self.db_path,
            # ADR-014: resolve the folder (archive root when archived)
            job_search_root=str(database.get_folder_path(self.db_path, self.opp).parent),
            folder_name=self.opp["folder_name"],
            resume_path=self.cfg.get("resume_path", ""),
            on_success=self._handle_success,
            on_error=self._handle_error,
            progress_cb=self._handle_progress,
            context_skill_path=self.cfg.get("context_skill_path", ""),
            model=self.cfg.get(JFA_MODEL_KEY, ""),
        )
        if self.action == "resume":
            fit_analysis_engine.run_resume_tailoring(
                resume_pool_path=self.cfg.get(RESUME_POOL_PATH_KEY, ""),
                file_owner=self.cfg.get(FILE_OWNER_KEY, ""),
                **common,
            )
        elif self.action == "cover_letter":
            fit_analysis_engine.run_cover_letter(
                file_owner=self.cfg.get(FILE_OWNER_KEY, ""),
                **common,
            )
        else:
            fit_analysis_engine.run_fit_analysis(
                fit_threshold=self.cfg.get("fit_threshold", 0.65),
                **common,
            )

    def _handle_progress(self, step: str, detail: str = "", stage: str = None):
        def _update():
            self._step_var.set(step)
            self._detail_var.set(detail)
            if stage and stage != "complete":
                stage_ids = [s[0] for s in self._stages]
                if stage in stage_ids:
                    current_idx = stage_ids.index(stage)
                    for i, sid in enumerate(stage_ids):
                        if i < current_idx:
                            self._set_card_state(sid, "complete")
                        elif i == current_idx:
                            self._set_card_state(sid, "active")
        self.after(0, _update)

    def _set_card_state(self, stage_id: str, state: str):
        """Update a stage card's visual state: pending, active, complete, or stopped."""
        card_info = self._stage_cards.get(stage_id)
        if not card_info or card_info["state"] == state:
            return
        card_info["state"] = state
        if state == "pending":
            card_info["card"].configure(fg_color=C_CARD)
            card_info["icon"].configure(text="\u25CB", text_color=C_MUTED)
            card_info["name"].configure(text_color=C_MUTED)
            card_info["sub"].configure(text_color=C_MUTED)
        elif state == "active":
            card_info["card"].configure(fg_color=C_PANEL)
            card_info["icon"].configure(text="\u2699", text_color=C_BLUE)
            card_info["name"].configure(text_color=C_BLUE)
            card_info["sub"].configure(text_color=C_BLUE)
        elif state == "complete":
            card_info["card"].configure(fg_color=C_CARD)
            card_info["icon"].configure(text="\u2713", text_color=C_SUCCESS)
            card_info["name"].configure(text_color=C_SUCCESS)
            card_info["sub"].configure(text_color=C_MUTED)
        elif state == "stopped":
            card_info["card"].configure(fg_color=C_CARD)
            card_info["icon"].configure(text="\u2715", text_color=C_ACCENT)
            card_info["name"].configure(text_color=C_ACCENT)
            card_info["sub"].configure(text_color=C_MUTED)

    def _handle_success(self, result: dict, output_files):
        def _update():
            self._done = True
            # Mark all stages complete
            for stage_id, _, _ in self._stages:
                self._set_card_state(stage_id, "complete")
            self._step_var.set(self._words["done"])
            self._detail_var.set("")
            warnings = result.get("warnings") or []
            if warnings:  # ADR-015 Amendment 6: a file left in place is never shown as all green
                self._step_var.set(self._words["done_warn"])
                self._error_var.set("\n".join(warnings))
                self._error_lbl.pack(anchor="w", pady=(14, 8))
            if self.action == "fit":
                rec = ("APPLY" if result["fit_score"] >= 0.75 else
                       "HOLD" if result["fit_score"] >= 0.60 else "PASS")
                self._score_var.set(f"Fit Score: {result['fit_score']:.0%}")
                self._rec_var.set(f"Recommendation: {rec}")
            else:  # ADR-017: no score for these; show what the action reported
                self._score_var.set(self._words["headline"])
                self._rec_var.set(result.get("message", ""))
            if output_files:
                self._files_var.set(
                    "Files written to opportunity folder:\n" +
                    "\n".join(f"  • {f.name}" for f in output_files)
                )
            else:
                self._files_var.set("No file was written.")
            self._results_card.pack(fill="x", pady=(16, 8))
            self._close_btn.pack(anchor="w", pady=(8, 0))
        self.after(0, _update)

    def _handle_error(self, message: str):
        def _update():
            self._done = True
            # The stage that was running did not finish.
            for stage_id, _, _ in self._stages:
                if self._stage_cards.get(stage_id, {}).get("state") == "active":
                    self._set_card_state(stage_id, "stopped")
            self._step_var.set(self._words["failed"])
            self._detail_var.set("")
            self._error_var.set(message)
            self._error_lbl.pack(anchor="w", pady=(14, 8))
            # No Retry when another action has to run first: retrying cannot succeed.
            if not fit_analysis_engine.needs_another_action(message):
                self._retry_btn.pack(anchor="w", pady=(8, 0))
            self._close_btn.pack(anchor="w", pady=(8, 0))
        self.after(0, _update)

    def _retry(self):
        self._retry_btn.pack_forget()
        self._close_btn.pack_forget()
        self._error_lbl.pack_forget()
        self._error_var.set("")
        self._step_var.set("Retrying...")
        self._done = False
        for stage_id, _, _ in self._stages:
            self._set_card_state(stage_id, "pending")
        self._start()

    def _on_close_attempt(self):
        if self._done:
            self._finish()
        else:
            messagebox.showwarning(self._words["busy_title"], self._words["busy"])

    def _finish(self):
        self.destroy()
        if hasattr(self.parent_window, "opp") and hasattr(self.parent_window, "_build"):
            self.parent_window.opp = database.get_opportunity(
                self.db_path, self.opp["folder_name"]
            )
            for w in self.parent_window.winfo_children():
                w.destroy()
            self.parent_window._build()


# ─────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────

if __name__ == "__main__":
    app = PipelinePilotApp()
    app.mainloop()
