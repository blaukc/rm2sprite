"""Standalone Tkinter desktop GUI for rm2sprite.

Run:
    uv run gui
"""

from __future__ import annotations

import argparse
import math
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from PIL import Image, ImageTk

from .core import (
    CACHE_DIR,
    DEFAULT_FOLDER,
    DEFAULT_HOST,
    DEFAULT_LAYOUT,
    DEFAULT_RENDER_SCALE,
    animation_sequence,
    build_export,
    compute_frames,
    extract_frame,
    list_documents,
    load_document_pages,
    page_file_for,
)
from .preview import (
    composite_on_checker,
    frame_thumbnail,
    load_label_font,
    render_page_preview,
)

WINDOW_GEOMETRY = "1480x920"
MIN_WINDOW_WIDTH = 1080
MIN_WINDOW_HEIGHT = 680
SIDEBAR_WIDTH = 380
MIN_ZOOM = 0.05
MAX_ZOOM = 1.5
INITIAL_ZOOM = 0.3
MAX_RENDER_SCALE = 8.0
MAX_FPS = 60.0
MIN_FPS = 0.5
PAGE_CANVAS_PADDING = 16
ZOOM_DEBOUNCE_MS = 50
TASK_POLL_MS = 50
INITIAL_REFRESH_DELAY_MS = 250

CUTOUT_MAX_WIDTH = 130
CUTOUT_MAX_HEIGHT = 105
ANIMATION_CANVAS_WIDTH = 360
ANIMATION_CANVAS_HEIGHT = 240
ANIMATION_FRAME_WIDTH = 352
ANIMATION_FRAME_HEIGHT = 232
ANIMATION_MAX_UPSCALE = 4.0
ANIMATION_MIN_SCALE = 0.25
ANIMATION_MAX_SCALE = 4.0

TEXT_COLOR = "#4b5563"
ERROR_COLOR = "#dc2626"
FRAME_BACKGROUND = "#ffffff"
FRAME_SELECTED_BACKGROUND = "#dbeafe"
PAGE_BACKGROUND = "#f8fafc"
PANEL_BACKGROUND = "#fbfcfe"

EXPORT_FORMATS = [
    ("Sprite sheet PNG", "sheet"),
    ("Sprite sheet + JSON (.zip)", "sheet_json"),
    ("Individual frames (.zip)", "frames"),
    ("Aseprite package (.zip)", "package"),
]

ANIMATION_DIRECTION_OPTIONS = [
    ("Forward", "forward"),
    ("Reverse", "reverse"),
    ("Ping-pong", "pingpong"),
    ("Ping-pong reverse", "pingpong_reverse"),
]

FIELD_GROUPS = [
    (
        "Grid cell size (px)",
        [("grid_w", "Cell width"), ("grid_h", "Cell height")],
    ),
    (
        "Page margins (px)",
        [
            ("margin_left", "Left"),
            ("margin_top", "Top"),
            ("margin_right", "Right"),
            ("margin_bottom", "Bottom"),
        ],
    ),
    (
        "Start point (grid cells) — click the page",
        [("start_col", "Column"), ("start_row", "Row")],
    ),
    (
        "Sprite size (grid cells)",
        [("sprite_cols", "Width"), ("sprite_rows", "Height")],
    ),
    (
        "Frame layout",
        [
            ("frames", "Frames"),
            ("columns", "Columns (0=auto)"),
            ("gap_x", "Gap X (cells)"),
            ("gap_y", "Gap Y (cells)"),
        ],
    ),
    (
        "Animation & download",
        [("fps", "FPS"), ("sheet_columns", "Sheet cols (0=1 row)")],
    ),
]


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


class Rm2SpriteDesktopApp:
    def __init__(self, root: tk.Tk, host: str, folder: str, scale: float):
        self.root = root
        self.root.title("rm2sprite")
        self.root.geometry(WINDOW_GEOMETRY)
        self.root.minsize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)

        self.host_var = tk.StringVar(value=host)
        self.folder_var = tk.StringVar(value=folder)
        self.scale_var = tk.StringVar(value=str(scale))
        self.search_var = tk.StringVar()
        self.vars = {
            key: tk.StringVar(value=str(value))
            for key, value in DEFAULT_LAYOUT.items()
        }
        self.zoom_var = tk.DoubleVar(value=INITIAL_ZOOM)
        self.zoom_value_var = tk.StringVar(value="30%")
        self.anim_scale_var = tk.DoubleVar(value=1.0)
        self.anim_scale_value_var = tk.StringVar(value="100%")
        self.anim_direction_var = tk.StringVar(
            value=ANIMATION_DIRECTION_OPTIONS[0][0]
        )
        self.export_format_var = tk.StringVar(value=EXPORT_FORMATS[0][0])

        self.documents: list[dict] = []
        self.filtered_docs: list[dict] = []
        self.current_doc: dict | None = None
        self.pages: list[dict] = []
        self.current_page: dict | None = None
        self.page_image: Image.Image | None = None
        self.layout_frames: list[dict] = []
        self.preview_frame = 0
        self.anim_step = 0
        self.frame_photos: list[ImageTk.PhotoImage] = []
        self.frame_widgets: list[tk.Label] = []
        self.page_photo: ImageTk.PhotoImage | None = None
        self.anim_photo: ImageTk.PhotoImage | None = None
        self.anim_playing = False
        self.anim_job: str | None = None
        self.auto_fit = True
        self.fit_job: str | None = None
        self._setting_updating = False
        self._suppress_doc_select = False
        self._busy = False
        self._callback_queue: queue.Queue = queue.Queue()
        self.font_label = load_label_font(12)

        self._build_ui()
        self._bind_events()
        self._update_placeholder()
        self.root.after(TASK_POLL_MS, self._poll_callbacks)
        self.root.after(INITIAL_REFRESH_DELAY_MS, self.refresh_documents)

    # ---------- UI construction ----------

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        self._build_top_bar()

        paned = ttk.PanedWindow(self.root, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self._build_sidebar(paned)
        self._build_workspace(paned)

    def _build_top_bar(self) -> None:
        top = ttk.Frame(self.root, padding=(10, 8))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(10, weight=1)

        ttk.Label(top, text="rm2sprite", font=("TkDefaultFont", 14, "bold")).grid(
            row=0, column=0, padx=(0, 14)
        )
        self._add_top_field(top, column=1, label="Tablet URL", variable=self.host_var, width=20)
        self._add_top_field(top, column=3, label="Folder", variable=self.folder_var, width=12)
        self._add_top_field(
            top,
            column=5,
            label="Render scale",
            variable=self.scale_var,
            width=18,
        )

        self.refresh_docs_btn = ttk.Button(
            top, text="Load files", command=self.refresh_documents
        )
        self.refresh_docs_btn.grid(row=0, column=7, padx=(0, 6))
        self.refresh_page_btn = ttk.Button(
            top, text="↻ Refresh page (R)", command=self.refresh_current_document
        )
        self.refresh_page_btn.grid(row=0, column=8, padx=(0, 12))

        self.status_label = tk.Label(top, text="Ready", anchor="w", fg=TEXT_COLOR)
        self.status_label.grid(row=0, column=10, sticky="ew")

    @staticmethod
    def _add_top_field(
        parent: ttk.Frame,
        column: int,
        label: str,
        variable: tk.StringVar,
        width: int,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=0, column=column, sticky="w")
        ttk.Entry(parent, textvariable=variable, width=width).grid(
            row=0, column=column + 1, padx=(4, 10)
        )

    def _build_sidebar(self, paned: ttk.PanedWindow) -> None:
        sidebar_outer = ttk.Frame(paned, width=SIDEBAR_WIDTH + 10)
        paned.add(sidebar_outer, weight=0)
        sidebar_outer.rowconfigure(0, weight=1)
        sidebar_outer.columnconfigure(0, weight=1)

        self.sidebar_canvas = tk.Canvas(
            sidebar_outer, highlightthickness=0, width=SIDEBAR_WIDTH
        )
        sidebar_scroll = ttk.Scrollbar(
            sidebar_outer, orient="vertical", command=self.sidebar_canvas.yview
        )
        self.sidebar_canvas.configure(yscrollcommand=sidebar_scroll.set)
        self.sidebar_canvas.grid(row=0, column=0, sticky="nsew")
        sidebar_scroll.grid(row=0, column=1, sticky="ns")

        sidebar_inner = ttk.Frame(self.sidebar_canvas, padding=(2, 2, 10, 2))
        sidebar_window = self.sidebar_canvas.create_window(
            (0, 0), window=sidebar_inner, anchor="nw"
        )
        sidebar_inner.bind(
            "<Configure>",
            lambda _event: self.sidebar_canvas.configure(
                scrollregion=self.sidebar_canvas.bbox("all")
            ),
        )
        self.sidebar_canvas.bind(
            "<Configure>",
            lambda event: self.sidebar_canvas.itemconfigure(
                sidebar_window, width=event.width
            ),
        )
        self.sidebar_canvas.bind("<Enter>", self._bind_sidebar_wheel)
        self.sidebar_canvas.bind("<Leave>", self._unbind_sidebar_wheel)

        sidebar_inner.columnconfigure(0, weight=1)
        self._build_notebooks_panel(sidebar_inner)
        self._build_pages_panel(sidebar_inner)
        self._build_settings_panel(sidebar_inner)

    def _build_notebooks_panel(self, parent: ttk.Frame) -> None:
        group = ttk.LabelFrame(parent, text="Notebooks", padding=6)
        group.grid(row=0, column=0, sticky="ew")
        group.columnconfigure(0, weight=1)

        ttk.Entry(group, textvariable=self.search_var).grid(
            row=0, column=0, sticky="ew", pady=(0, 5)
        )
        self.doc_listbox = tk.Listbox(
            group, height=8, exportselection=False, activestyle="none"
        )
        scroll = ttk.Scrollbar(
            group, orient="vertical", command=self.doc_listbox.yview
        )
        self.doc_listbox.configure(yscrollcommand=scroll.set)
        self.doc_listbox.grid(row=1, column=0, sticky="ew")
        scroll.grid(row=1, column=1, sticky="ns")

    def _build_pages_panel(self, parent: ttk.Frame) -> None:
        group = ttk.LabelFrame(parent, text="Pages", padding=6)
        group.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        group.columnconfigure(0, weight=1)
        self.page_listbox = tk.Listbox(
            group, height=4, exportselection=False, activestyle="none"
        )
        self.page_listbox.grid(row=0, column=0, sticky="ew")

    def _build_settings_panel(self, parent: ttk.Frame) -> None:
        group = ttk.LabelFrame(parent, text="Grid & layout", padding=6)
        group.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        group.columnconfigure(0, weight=1)

        for row, (title, fields) in enumerate(FIELD_GROUPS):
            self._build_field_group(group, row, title, fields)
        self._build_download_controls(group, len(FIELD_GROUPS))

    def _build_field_group(
        self,
        parent: ttk.Frame,
        group_row: int,
        title: str,
        fields: list[tuple[str, str]],
    ) -> None:
        group = ttk.Frame(parent)
        group.grid(row=group_row, column=0, sticky="ew", pady=(6 if group_row else 0, 0))
        group.columnconfigure(0, weight=1)
        ttk.Label(group, text=title, font=("TkDefaultFont", 9, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 3)
        )
        for index, (key, label) in enumerate(fields):
            col = (index % 2) * 2
            field_row = 1 + index // 2
            ttk.Label(group, text=label).grid(
                row=field_row, column=col, sticky="w", padx=(0, 4), pady=2
            )
            ttk.Entry(group, textvariable=self.vars[key], width=8).grid(
                row=field_row,
                column=col + 1,
                sticky="ew",
                padx=(0, 10),
                pady=2,
            )
            group.columnconfigure(col + 1, weight=1)

    def _build_download_controls(self, parent: ttk.Frame, row: int) -> None:
        controls = ttk.Frame(parent)
        controls.grid(row=row, column=0, sticky="ew", pady=(10, 0))
        controls.columnconfigure(0, weight=1)
        ttk.Label(controls, text="Download format").grid(
            row=0, column=0, sticky="w", pady=(0, 3)
        )
        combo = ttk.Combobox(
            controls,
            textvariable=self.export_format_var,
            values=[label for label, _ in EXPORT_FORMATS],
            state="readonly",
        )
        combo.grid(row=1, column=0, sticky="ew")
        ttk.Button(controls, text="Download", command=self.download_export).grid(
            row=2, column=0, sticky="ew", pady=(6, 0)
        )
        ttk.Button(
            controls, text="Reset settings", command=self.reset_settings
        ).grid(row=3, column=0, sticky="ew", pady=(4, 0))

    def _build_workspace(self, paned: ttk.PanedWindow) -> None:
        workspace = ttk.PanedWindow(paned, orient="vertical")
        paned.add(workspace, weight=1)
        page_frame = self._build_page_panel(workspace)
        workspace.add(page_frame, weight=1)
        bottom = self._build_bottom_panels(workspace)
        workspace.add(bottom, weight=0)

    def _build_page_panel(self, parent: ttk.PanedWindow) -> ttk.LabelFrame:
        page_frame = ttk.LabelFrame(parent, text="Page preview", padding=6)
        page_frame.rowconfigure(1, weight=1)
        page_frame.columnconfigure(0, weight=1)

        toolbar = ttk.Frame(page_frame)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.page_info_label = ttk.Label(toolbar, text="")
        self.page_info_label.pack(side="left")
        ttk.Button(toolbar, text="Fit", command=self.fit_page).pack(side="right")
        ttk.Label(toolbar, textvariable=self.zoom_value_var, width=5).pack(
            side="right", padx=(4, 0)
        )
        ttk.Scale(
            toolbar,
            from_=MIN_ZOOM,
            to=MAX_ZOOM,
            variable=self.zoom_var,
            command=self._on_zoom_change,
            length=140,
        ).pack(side="right", padx=(8, 4))
        ttk.Label(toolbar, text="Zoom").pack(side="right")

        self.page_canvas = tk.Canvas(
            page_frame, background=PAGE_BACKGROUND, highlightthickness=0
        )
        vertical_scroll = ttk.Scrollbar(
            page_frame, orient="vertical", command=self.page_canvas.yview
        )
        horizontal_scroll = ttk.Scrollbar(
            page_frame, orient="horizontal", command=self.page_canvas.xview
        )
        self.page_canvas.configure(
            yscrollcommand=vertical_scroll.set,
            xscrollcommand=horizontal_scroll.set,
        )
        self.page_canvas.grid(row=1, column=0, sticky="nsew")
        vertical_scroll.grid(row=1, column=1, sticky="ns")
        horizontal_scroll.grid(row=2, column=0, sticky="ew")
        return page_frame

    def _build_bottom_panels(self, parent: ttk.PanedWindow) -> ttk.PanedWindow:
        bottom = ttk.PanedWindow(parent, orient="horizontal")
        cutouts = self._build_cutouts_panel(bottom)
        animation = self._build_animation_panel(bottom)
        bottom.add(cutouts, weight=3)
        bottom.add(animation, weight=2)
        return bottom

    def _build_cutouts_panel(self, parent: ttk.PanedWindow) -> ttk.LabelFrame:
        panel = ttk.LabelFrame(parent, text="Cutouts", padding=6)
        panel.rowconfigure(1, weight=1)
        panel.columnconfigure(0, weight=1)

        self.frame_info_label = ttk.Label(panel, text="")
        self.frame_info_label.grid(row=0, column=0, sticky="w", pady=(0, 4))

        self.frame_canvas = tk.Canvas(
            panel, height=165, highlightthickness=0, background=PANEL_BACKGROUND
        )
        scroll = ttk.Scrollbar(
            panel, orient="horizontal", command=self.frame_canvas.xview
        )
        self.frame_canvas.configure(xscrollcommand=scroll.set)
        self.frame_canvas.grid(row=1, column=0, sticky="ew")
        scroll.grid(row=2, column=0, sticky="ew")

        self.frame_inner = ttk.Frame(self.frame_canvas)
        self.frame_canvas.create_window((0, 0), window=self.frame_inner, anchor="nw")
        self.frame_inner.bind(
            "<Configure>",
            lambda _event: self.frame_canvas.configure(
                scrollregion=self.frame_canvas.bbox("all")
            ),
        )
        return panel

    def _build_animation_panel(self, parent: ttk.PanedWindow) -> ttk.LabelFrame:
        panel = ttk.LabelFrame(parent, text="Animation preview", padding=6)
        panel.columnconfigure(0, weight=1)

        controls = ttk.Frame(panel)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.play_btn = ttk.Button(controls, text="Play", command=self.toggle_animation)
        self.play_btn.pack(side="left")
        ttk.Button(
            controls, text="◀", width=3, command=lambda: self.step_frame(-1)
        ).pack(side="left", padx=(6, 0))
        ttk.Button(
            controls, text="▶", width=3, command=lambda: self.step_frame(1)
        ).pack(side="left", padx=(3, 8))
        self.frame_counter_label = ttk.Label(controls, text="0 / 0")
        self.frame_counter_label.pack(side="left")
        self.anim_info_label = ttk.Label(controls, text="")
        self.anim_info_label.pack(side="right")

        direction_controls = ttk.Frame(panel)
        direction_controls.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(direction_controls, text="Direction").pack(side="left")
        self.anim_direction_combo = ttk.Combobox(
            direction_controls,
            textvariable=self.anim_direction_var,
            values=[label for label, _ in ANIMATION_DIRECTION_OPTIONS],
            state="readonly",
            width=18,
        )
        self.anim_direction_combo.pack(side="left", padx=(6, 0))
        self.anim_direction_combo.bind(
            "<<ComboboxSelected>>",
            lambda _event: self._on_animation_direction_change(),
        )

        scale_controls = ttk.Frame(panel)
        scale_controls.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(scale_controls, text="Scale").pack(side="left")
        ttk.Scale(
            scale_controls,
            from_=ANIMATION_MIN_SCALE,
            to=ANIMATION_MAX_SCALE,
            variable=self.anim_scale_var,
            command=self._on_animation_scale_change,
            length=160,
        ).pack(side="left", padx=(6, 6))
        ttk.Label(scale_controls, textvariable=self.anim_scale_value_var, width=5).pack(
            side="left"
        )

        canvas_holder = ttk.Frame(panel)
        canvas_holder.grid(row=3, column=0)
        canvas_holder.columnconfigure(0, weight=1)
        canvas_holder.rowconfigure(0, weight=1)
        self.anim_canvas = tk.Canvas(
            canvas_holder,
            width=ANIMATION_CANVAS_WIDTH,
            height=ANIMATION_CANVAS_HEIGHT,
            background=PANEL_BACKGROUND,
            highlightthickness=0,
        )
        vertical_scroll = ttk.Scrollbar(
            canvas_holder, orient="vertical", command=self.anim_canvas.yview
        )
        horizontal_scroll = ttk.Scrollbar(
            canvas_holder, orient="horizontal", command=self.anim_canvas.xview
        )
        self.anim_canvas.configure(
            yscrollcommand=vertical_scroll.set,
            xscrollcommand=horizontal_scroll.set,
        )
        self.anim_canvas.grid(row=0, column=0, sticky="nsew")
        vertical_scroll.grid(row=0, column=1, sticky="ns")
        horizontal_scroll.grid(row=1, column=0, sticky="ew")
        return panel

    # ---------- Events and helper state ----------

    def _bind_events(self) -> None:
        self.search_var.trace_add("write", lambda *_args: self._render_doc_list())
        for key, var in self.vars.items():
            var.trace_add("write", lambda *_args, k=key: self._on_setting_change(k))

        self.doc_listbox.bind("<<ListboxSelect>>", self._on_doc_selected)
        self.page_listbox.bind("<<ListboxSelect>>", self._on_page_selected)
        self.page_canvas.bind("<Button-1>", self._on_page_click)
        self.page_canvas.bind("<Configure>", self._on_page_canvas_configure)
        self.root.bind("<KeyPress>", self._on_key_press)

    def _bind_sidebar_wheel(self, _event=None) -> None:
        self.root.bind_all("<MouseWheel>", self._on_sidebar_wheel)
        self.root.bind_all("<Button-4>", self._on_sidebar_wheel)
        self.root.bind_all("<Button-5>", self._on_sidebar_wheel)

    def _unbind_sidebar_wheel(self, _event=None) -> None:
        self.root.unbind_all("<MouseWheel>")
        self.root.unbind_all("<Button-4>")
        self.root.unbind_all("<Button-5>")

    def _on_sidebar_wheel(self, event) -> None:
        if event.num == 4:
            delta = -1
        elif event.num == 5:
            delta = 1
        else:
            delta = -1 if event.delta > 0 else 1
        self.sidebar_canvas.yview_scroll(delta, "units")

    def _on_key_press(self, event) -> str | None:
        if event.keysym.lower() != "r":
            return None
        if event.state & 0x4:  # Ctrl held
            return None
        focus = self.root.focus_get()
        if isinstance(focus, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox)):
            return None
        self.refresh_current_document()
        return "break"

    def set_status(self, message: str, is_error: bool = False) -> None:
        self.status_label.configure(
            text=message, fg=ERROR_COLOR if is_error else TEXT_COLOR
        )

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        button_state = ["disabled"] if busy else ["!disabled"]
        self.refresh_docs_btn.state(button_state)
        self.refresh_page_btn.state(button_state)

    def _run_async(self, worker, on_success, on_error) -> None:
        def run() -> None:
            try:
                result = worker()
            except Exception as error:  # noqa: BLE001
                self._callback_queue.put((on_error, error))
            else:
                self._callback_queue.put((on_success, result))

        threading.Thread(target=run, daemon=True).start()

    def _poll_callbacks(self) -> None:
        while True:
            try:
                callback, value = self._callback_queue.get_nowait()
            except queue.Empty:
                break
            callback(value)
        self.root.after(TASK_POLL_MS, self._poll_callbacks)

    # ---------- Settings ----------

    def setting_float(self, key: str) -> float:
        raw = self.vars[key].get().strip()
        try:
            value = float(raw)
            return value if math.isfinite(value) else float(DEFAULT_LAYOUT[key])
        except ValueError:
            return float(DEFAULT_LAYOUT[key])

    def get_config(self) -> dict:
        config = {key: self.setting_float(key) for key in DEFAULT_LAYOUT}
        config["fps"] = _clamp(config["fps"], MIN_FPS, MAX_FPS)
        config["frames"] = max(1, round(config["frames"]))
        config["columns"] = max(0, round(config["columns"]))
        config["sheet_columns"] = max(0, round(config["sheet_columns"]))
        config["direction"] = self._selected_animation_direction()
        return config

    def reset_settings(self) -> None:
        self._setting_updating = True
        for key, value in DEFAULT_LAYOUT.items():
            self.vars[key].set(str(value))
        self._setting_updating = False
        self._layout_changed()

    def _on_setting_change(self, _key: str) -> None:
        if self._setting_updating:
            return
        self._layout_changed()

    def _layout_changed(self) -> None:
        self._recompute_layout()
        self.render_preview()
        self.render_cutouts()
        self.draw_animation()
        self.update_info()

    def _recompute_layout(self) -> None:
        if self.page_image is None:
            self.layout_frames = []
            self.preview_frame = 0
            self.anim_step = 0
            return

        config = self.get_config()
        self.layout_frames = compute_frames(
            self.page_image.width, self.page_image.height, config
        )
        if not self.layout_frames:
            self.preview_frame = 0
            self.anim_step = 0
            self.stop_animation()
        else:
            self.preview_frame = max(
                0, min(self.preview_frame, len(self.layout_frames) - 1)
            )
            self._sync_animation_step_to_frame()

    # ---------- Documents and pages ----------

    def _render_doc_list(self) -> None:
        query = self.search_var.get().strip().lower()
        self.filtered_docs = [
            doc
            for doc in self.documents
            if not query
            or query in doc["path"].lower()
            or query in doc["name"].lower()
        ]
        self._suppress_doc_select = True
        self.doc_listbox.delete(0, "end")
        for doc in self.filtered_docs:
            self.doc_listbox.insert("end", doc["path"])
        if self.current_doc:
            for index, doc in enumerate(self.filtered_docs):
                if doc["id"] == self.current_doc["id"]:
                    self.doc_listbox.selection_set(index)
                    break
        self._suppress_doc_select = False

    def refresh_documents(self) -> None:
        if self._busy:
            return
        host = self.host_var.get().strip() or DEFAULT_HOST
        folder = self.folder_var.get().strip().strip("/")
        self._set_busy(True)
        self.set_status("Connecting to tablet…")
        self._run_async(
            lambda: list_documents(host, folder),
            lambda docs: self._finish_refresh_documents(docs, folder),
            self._fail_refresh_documents,
        )

    def _finish_refresh_documents(self, docs: list[dict], folder: str) -> None:
        self._set_busy(False)
        self.documents = docs
        self._render_doc_list()
        where = f" in “{folder}/”" if folder else ""
        suffix = "" if len(docs) == 1 else "s"
        self.set_status(f"Found {len(docs)} notebook{suffix}{where}.")

    def _fail_refresh_documents(self, error: Exception) -> None:
        self._set_busy(False)
        self.set_status(str(error), True)

    def _on_doc_selected(self, _event=None) -> None:
        if self._suppress_doc_select:
            return
        selection = self.doc_listbox.curselection()
        if not selection:
            return
        index = selection[0]
        if index >= len(self.filtered_docs):
            return
        doc = self.filtered_docs[index]
        if self.current_doc and doc["id"] == self.current_doc["id"]:
            return
        self.load_document(doc)

    def _selected_render_scale(self) -> float:
        try:
            scale = float(self.scale_var.get())
        except ValueError:
            return DEFAULT_RENDER_SCALE
        if not math.isfinite(scale) or scale <= 0 or scale > MAX_RENDER_SCALE:
            return DEFAULT_RENDER_SCALE
        return scale

    def load_document(
        self,
        doc: dict,
        force: bool = False,
        keep_page_index: int | None = None,
    ) -> None:
        if self._busy:
            return
        self.current_doc = doc
        self.stop_animation()
        if keep_page_index is None:
            self.current_page = None
            self.page_image = None
            self.pages = []
            self.page_listbox.delete(0, "end")
            self._update_placeholder()

        host = self.host_var.get().strip() or DEFAULT_HOST
        scale = self._selected_render_scale()
        self._set_busy(True)
        self.set_status(
            f"{'Refreshing' if force else 'Loading'} “{doc['path']}” "
            "and rendering pages…"
        )
        self._run_async(
            lambda: load_document_pages(
                host=host,
                document_id=doc["id"],
                name=doc["path"],
                scale=scale,
                force=force,
            ),
            lambda manifest: self._finish_load_document(
                manifest, force, keep_page_index
            ),
            self._fail_load_document,
        )

    def _finish_load_document(
        self,
        manifest: dict,
        force: bool,
        keep_page_index: int | None,
    ) -> None:
        self._set_busy(False)
        self.pages = manifest.get("pages", [])
        self.page_listbox.delete(0, "end")
        for page in self.pages:
            self.page_listbox.insert(
                "end",
                f"Page {page['index']}  ({page['width']} × {page['height']} px)",
            )
        suffix = "" if len(self.pages) == 1 else "s"
        self.set_status(
            f"{'Refreshed' if force else 'Loaded'} {len(self.pages)} page{suffix}."
        )
        if not self.pages:
            return

        target_index = 1
        if keep_page_index is not None and any(
            page["index"] == keep_page_index for page in self.pages
        ):
            target_index = keep_page_index
        self.select_page(target_index - 1)

    def _fail_load_document(self, error: Exception) -> None:
        self._set_busy(False)
        self.set_status(str(error), True)

    def refresh_current_document(self) -> None:
        if not self.current_doc:
            self.set_status("Select a notebook first.", True)
            return
        page_index = self.current_page["index"] if self.current_page else 1
        self.load_document(self.current_doc, force=True, keep_page_index=page_index)

    def _on_page_selected(self, _event=None) -> None:
        selection = self.page_listbox.curselection()
        if selection:
            self.select_page(selection[0])

    def select_page(self, page_list_index: int) -> None:
        if page_list_index < 0 or page_list_index >= len(self.pages):
            return
        page = self.pages[page_list_index]
        self.current_page = page
        self.stop_animation()
        self.preview_frame = 0
        self.anim_step = 0
        self.page_listbox.selection_clear(0, "end")
        self.page_listbox.selection_set(page_list_index)

        if not self.current_doc:
            return
        try:
            page_file = page_file_for(self.current_doc["id"], page["index"])
            with Image.open(page_file) as image:
                self.page_image = image.convert("RGBA")
        except Exception as error:  # noqa: BLE001
            self.page_image = None
            self.set_status(f"Could not load page image: {error}", True)
            return

        self.auto_fit = True
        self.fit_page()
        self._recompute_layout()
        self.render_preview()
        self.render_cutouts()
        self.draw_animation()
        self.update_info()
        self.set_status(
            f"Page {page['index']}: "
            f"{self.page_image.width} × {self.page_image.height} px."
        )

    # ---------- Page preview ----------

    def _update_placeholder(self) -> None:
        self.page_canvas.delete("all")
        self.page_canvas.create_text(
            200,
            120,
            text="Select a notebook and page to start.",
            fill="#677589",
            font=("TkDefaultFont", 12),
        )
        self.page_info_label.configure(text="")
        self.frame_info_label.configure(text="")
        self.frame_counter_label.configure(text="0 / 0")
        self.anim_info_label.configure(text="")
        self.anim_step = 0

    def _current_zoom(self) -> float:
        try:
            zoom = float(self.zoom_var.get() or INITIAL_ZOOM)
        except (tk.TclError, ValueError):
            zoom = INITIAL_ZOOM
        return _clamp(zoom, MIN_ZOOM, MAX_ZOOM)

    def fit_page(self) -> None:
        if self.page_image is None:
            return
        self.auto_fit = True
        self.root.update_idletasks()
        width = max(100, self.page_canvas.winfo_width() - PAGE_CANVAS_PADDING)
        height = max(100, self.page_canvas.winfo_height() - PAGE_CANVAS_PADDING)
        zoom = min(
            width / self.page_image.width,
            height / self.page_image.height,
            1.0,
        )
        zoom = _clamp(zoom, MIN_ZOOM, MAX_ZOOM)
        self.zoom_var.set(zoom)
        self.zoom_value_var.set(f"{round(zoom * 100)}%")
        self.render_preview()

    def _on_zoom_change(self, value: str) -> None:
        if self.page_image is None:
            return
        try:
            zoom = float(value)
        except ValueError:
            return
        self.auto_fit = False
        self.zoom_value_var.set(f"{round(zoom * 100)}%")
        self.render_preview()

    def _on_page_canvas_configure(self, _event=None) -> None:
        if not self.auto_fit or self.page_image is None:
            return
        if self.fit_job is not None:
            self.root.after_cancel(self.fit_job)
        self.fit_job = self.root.after(ZOOM_DEBOUNCE_MS, self._fit_after_resize)

    def _fit_after_resize(self) -> None:
        self.fit_job = None
        if self.auto_fit and self.page_image is not None:
            self.fit_page()

    def render_preview(self) -> None:
        if self.page_image is None:
            return
        zoom = self._current_zoom()
        preview = render_page_preview(
            page_image=self.page_image,
            config=self.get_config(),
            frames=self.layout_frames,
            preview_frame=self.preview_frame,
            zoom=zoom,
            font=self.font_label,
        )
        self.page_photo = ImageTk.PhotoImage(preview)
        self.page_canvas.delete("all")
        self.page_canvas.create_image(0, 0, anchor="nw", image=self.page_photo)
        self.page_canvas.configure(scrollregion=(0, 0, preview.width, preview.height))

    def _on_page_click(self, event) -> None:
        if self.page_image is None:
            return
        zoom = self._current_zoom()
        page_x = self.page_canvas.canvasx(event.x) / zoom
        page_y = self.page_canvas.canvasy(event.y) / zoom
        grid_w = max(1.0, self.setting_float("grid_w"))
        grid_h = max(1.0, self.setting_float("grid_h"))
        col = math.floor((page_x - self.setting_float("margin_left")) / grid_w)
        row = math.floor((page_y - self.setting_float("margin_top")) / grid_h)

        self._setting_updating = True
        self.vars["start_col"].set(str(col))
        self.vars["start_row"].set(str(row))
        self._setting_updating = False
        self._layout_changed()

    # ---------- Cutouts ----------

    def render_cutouts(self) -> None:
        for child in self.frame_inner.winfo_children():
            child.destroy()
        self.frame_widgets = []
        self.frame_photos = []
        if self.page_image is None or not self.layout_frames:
            ttk.Label(self.frame_inner, text="Cutouts appear here.").pack(
                padx=8, pady=8
            )
            return

        for index, frame in enumerate(self.layout_frames):
            thumbnail = frame_thumbnail(
                self.page_image,
                frame,
                CUTOUT_MAX_WIDTH,
                CUTOUT_MAX_HEIGHT,
                checker_size=10,
            )
            photo = ImageTk.PhotoImage(thumbnail)
            self.frame_photos.append(photo)

            selected = index == self.preview_frame
            widget = tk.Label(
                self.frame_inner,
                image=photo,
                text=str(index + 1),
                compound="top",
                bg=FRAME_SELECTED_BACKGROUND if selected else FRAME_BACKGROUND,
                relief="solid",
                bd=2 if selected else 1,
                padx=3,
                pady=2,
                cursor="hand2",
            )
            widget.pack(side="left", padx=3, pady=3)
            widget.bind(
                "<Button-1>", lambda _event, i=index: self.select_preview_frame(i)
            )
            self.frame_widgets.append(widget)

    def select_preview_frame(self, index: int) -> None:
        if not self.layout_frames:
            return
        self.stop_animation()
        self.preview_frame = max(0, min(index, len(self.layout_frames) - 1))
        sequence = self._animation_sequence()
        try:
            self.anim_step = sequence.index(self.preview_frame)
        except ValueError:
            self.anim_step = 0
        self.render_preview()
        self.draw_animation()
        self.update_frame_selection()
        self.update_info()

    def update_frame_selection(self) -> None:
        for index, widget in enumerate(self.frame_widgets):
            selected = index == self.preview_frame
            widget.configure(
                bg=FRAME_SELECTED_BACKGROUND if selected else FRAME_BACKGROUND,
                bd=2 if selected else 1,
            )

    # ---------- Animation ----------

    def _selected_animation_direction(self) -> str:
        label = self.anim_direction_var.get()
        return next(
            (
                key
                for name, key in ANIMATION_DIRECTION_OPTIONS
                if name == label
            ),
            "forward",
        )

    def _animation_sequence(self) -> list[int]:
        return animation_sequence(
            len(self.layout_frames), self._selected_animation_direction()
        )

    def _sync_animation_step_to_frame(self) -> list[int]:
        sequence = self._animation_sequence()
        if not sequence:
            self.anim_step = 0
            return sequence
        if (
            0 <= self.anim_step < len(sequence)
            and sequence[self.anim_step] == self.preview_frame
        ):
            return sequence
        try:
            self.anim_step = sequence.index(self.preview_frame)
        except ValueError:
            self.anim_step = 0
            self.preview_frame = sequence[0]
        return sequence

    def _on_animation_direction_change(self) -> None:
        self.stop_animation()
        sequence = self._animation_sequence()
        if sequence:
            self.anim_step = 0
            self.preview_frame = sequence[0]
        else:
            self.anim_step = 0
        self.render_preview()
        self.draw_animation()
        self.update_frame_selection()
        self.update_info()

    def toggle_animation(self) -> None:
        if self.anim_playing:
            self.stop_animation()
        else:
            self.start_animation()

    def start_animation(self) -> None:
        if self.anim_playing or self.page_image is None or not self.layout_frames:
            return
        if not self._sync_animation_step_to_frame():
            return
        self.anim_playing = True
        self.play_btn.configure(text="Pause")
        self._schedule_next_frame()

    def stop_animation(self) -> None:
        self.anim_playing = False
        if hasattr(self, "play_btn"):
            self.play_btn.configure(text="Play")
        if self.anim_job is not None:
            try:
                self.root.after_cancel(self.anim_job)
            except tk.TclError:
                pass
            self.anim_job = None

    def _schedule_next_frame(self) -> None:
        if not self.anim_playing:
            return
        fps = _clamp(self.setting_float("fps"), MIN_FPS, MAX_FPS)
        delay = max(1, round(1000 / fps))
        self.anim_job = self.root.after(delay, self._animation_tick)

    def _animation_tick(self) -> None:
        self.anim_job = None
        if not self.anim_playing:
            return
        sequence = self._animation_sequence()
        if not sequence:
            self.stop_animation()
            return
        self.anim_step = (self.anim_step + 1) % len(sequence)
        self.preview_frame = sequence[self.anim_step]
        self.draw_animation()
        self.update_frame_selection()
        self.update_info()
        self._schedule_next_frame()

    def step_frame(self, direction: int) -> None:
        if not self.layout_frames:
            return
        self.stop_animation()
        sequence = self._sync_animation_step_to_frame()
        if not sequence:
            return
        self.anim_step = (self.anim_step + direction) % len(sequence)
        self.preview_frame = sequence[self.anim_step]
        self.render_preview()
        self.draw_animation()
        self.update_frame_selection()
        self.update_info()

    def _current_animation_scale(self) -> float:
        try:
            value = float(self.anim_scale_var.get() or 1.0)
        except (tk.TclError, ValueError):
            value = 1.0
        return _clamp(value, ANIMATION_MIN_SCALE, ANIMATION_MAX_SCALE)

    def _on_animation_scale_change(self, value: str) -> None:
        try:
            scale = float(value)
        except ValueError:
            return
        scale = _clamp(scale, ANIMATION_MIN_SCALE, ANIMATION_MAX_SCALE)
        self.anim_scale_value_var.set(f"{round(scale * 100)}%")
        self.draw_animation()

    def draw_animation(self) -> None:
        canvas = self.anim_canvas
        canvas.delete("all")
        if self.page_image is None or not self.layout_frames:
            self.anim_photo = None
            canvas.configure(
                scrollregion=(0, 0, ANIMATION_CANVAS_WIDTH, ANIMATION_CANVAS_HEIGHT)
            )
            return
        frame = self.layout_frames[self.preview_frame]
        frame_image = extract_frame(self.page_image, frame)
        fit_scale = min(
            ANIMATION_FRAME_WIDTH / frame["w"],
            ANIMATION_FRAME_HEIGHT / frame["h"],
            ANIMATION_MAX_UPSCALE,
        )
        scale = fit_scale * self._current_animation_scale()
        width = max(1, round(frame["w"] * scale))
        height = max(1, round(frame["h"] * scale))
        preview = composite_on_checker(frame_image, width, height, 12)
        self.anim_photo = ImageTk.PhotoImage(preview)

        scroll_width = max(ANIMATION_CANVAS_WIDTH, width)
        scroll_height = max(ANIMATION_CANVAS_HEIGHT, height)
        if width <= ANIMATION_CANVAS_WIDTH and height <= ANIMATION_CANVAS_HEIGHT:
            canvas.create_image(
                ANIMATION_CANVAS_WIDTH // 2,
                ANIMATION_CANVAS_HEIGHT // 2,
                anchor="center",
                image=self.anim_photo,
            )
        else:
            canvas.create_image(0, 0, anchor="nw", image=self.anim_photo)
        canvas.configure(scrollregion=(0, 0, scroll_width, scroll_height))

    def update_info(self) -> None:
        if self.current_page and self.page_image is not None:
            self.page_info_label.configure(
                text=f"Page {self.current_page['index']} • "
                f"{self.page_image.width} × {self.page_image.height} px"
            )
        else:
            self.page_info_label.configure(text="")

        count = len(self.layout_frames)
        if self.page_image is None or count == 0:
            self.frame_info_label.configure(text="")
            self.frame_counter_label.configure(text="0 / 0")
            self.anim_info_label.configure(text="")
            return

        config = self.get_config()
        first = self.layout_frames[0]
        columns = int(config["columns"]) or max(1, count)
        suffix = "" if count == 1 else "s"
        col_suffix = "" if columns == 1 else "s"
        self.frame_info_label.configure(
            text=f"{count} frame{suffix} • {first['w']} × {first['h']} px • "
            f"{columns} col{col_suffix}"
        )
        self.frame_counter_label.configure(text=f"{self.preview_frame + 1} / {count}")
        self.anim_info_label.configure(
            text=f"{config['fps']:g} fps • "
            f"{max(1, round(1000 / config['fps']))} ms/frame"
        )

    # ---------- Download ----------

    def _selected_export_format(self) -> str:
        label = self.export_format_var.get()
        return next(
            (key for name, key in EXPORT_FORMATS if name == label), "sheet"
        )

    def download_export(self) -> None:
        if not self.current_doc or not self.current_page or self.page_image is None:
            self.set_status("Select a page first.", True)
            return
        if not self.layout_frames:
            self.set_status("Set at least one frame before export.", True)
            return

        try:
            data, default_name, _mimetype, frame_count = build_export(
                image=self.page_image,
                config=self.get_config(),
                base_name=self.current_doc["path"],
                export_format=self._selected_export_format(),
            )
        except Exception as error:  # noqa: BLE001
            self.set_status(str(error), True)
            return

        doc_cache = CACHE_DIR / self.current_doc["id"]
        initial_dir = str(doc_cache) if doc_cache.exists() else None
        selected_path = filedialog.asksaveasfilename(
            title="Save export",
            initialfile=default_name,
            initialdir=initial_dir,
            defaultextension=Path(default_name).suffix,
        )
        if not selected_path:
            self.set_status("Download cancelled.")
            return
        try:
            Path(selected_path).write_bytes(data)
        except OSError as error:
            self.set_status(f"Could not save file: {error}", True)
            return
        self.set_status(f"Saved {Path(selected_path).name} ({frame_count} frames).")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the rm2sprite desktop GUI.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Tablet USB web URL.")
    parser.add_argument("--folder", default=DEFAULT_FOLDER, help="Notebook folder.")
    parser.add_argument(
        "--scale",
        type=float,
        default=DEFAULT_RENDER_SCALE,
        help="Page render scale.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    root = tk.Tk()
    Rm2SpriteDesktopApp(root, host=args.host, folder=args.folder, scale=args.scale)
    root.mainloop()


if __name__ == "__main__":
    main()
