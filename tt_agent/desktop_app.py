from __future__ import annotations

import os
import queue
import sys
import threading
from datetime import datetime
from pathlib import Path
from tkinter import Menu, TclError, Tk, Toplevel, filedialog, messagebox
from tkinter import ttk
from typing import Callable

from .agent_models import AgentSession
from .desktop_controller import DesktopController
from .doctor import collect_doctor_report, format_doctor_report
from .editor_bridge import ActiveDocument
from .memory import LocalRuleMemory
from .template_catalog import TemplateCatalog


SOURCE_LABELS = {
    "requirements": "要求",
    "reference": "参考",
    "template": "模板",
    "rules": "规则包",
    "memory": "已确认规则",
}

PDF_PROVIDER_LABELS = {
    "auto": "自动",
    "word": "Word",
    "wps": "WPS",
}

class DesktopApp:
    def __init__(self, root: Tk, controller: DesktopController | None = None) -> None:
        self.root = root
        self.controller = controller or DesktopController()
        self.session: AgentSession | None = None
        self.busy = False
        self.task_queue: queue.Queue[tuple] = queue.Queue()

        self.document_var = self._string_var()
        self.source_kind_var = self._string_var("requirements")
        self.source_var = self._string_var()
        self.project_var = self._string_var()
        self.pdf_var = self._bool_var(True)
        self.pdf_provider_var = self._string_var("auto")
        self.state_var = self._string_var("尚未分析")
        self.next_step_var = self._string_var("选择论文与规范后分析")
        self.privacy_var = self._string_var("本地处理 | 未授权外发")
        self.issue_var = self._string_var("0")
        self.question_count_var = self._string_var("0")
        self.stage_progress_var = self._string_var("0 / 0")
        self.question_prompt_var = self._string_var("请选择待确认项")
        self.question_reason_var = self._string_var("")
        self.choice_var = self._string_var("")
        self.number_var = self._string_var("")
        self.review_note_var = self._string_var("")
        self.status_var = self._string_var("就绪")
        self._setup_visible = True

        self._configure_window()
        self._configure_style()
        self._build_ui()
        self._bind_shortcuts()
        self._set_busy(False)
        self.root.after(100, self._poll_tasks)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _string_var(self, value: str = ""):
        from tkinter import StringVar

        return StringVar(self.root, value=value)

    def _bool_var(self, value: bool = False):
        from tkinter import BooleanVar

        return BooleanVar(self.root, value=value)

    def _configure_window(self) -> None:
        self.root.title("T-T Agent 学术格式工作台")
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(1180, max(940, screen_width - 80))
        height = min(800, max(700, screen_height - 60))
        left = max(0, (screen_width - width) // 2)
        top = max(0, (screen_height - height) // 2)
        self.root.geometry(f"{width}x{height}+{left}+{top}")
        self.root.minsize(940, 700)
        self.root.configure(background="#eef2f5")

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TFrame", background="#eef2f5")
        style.configure("Surface.TFrame", background="#ffffff")
        style.configure("Header.TFrame", background="#18222d")
        style.configure(
            "Header.TLabel",
            background="#18222d",
            foreground="#ffffff",
            font=("Microsoft YaHei UI", 15, "bold"),
        )
        style.configure(
            "HeaderMeta.TLabel",
            background="#18222d",
            foreground="#b8c8d8",
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "Section.TLabel",
            background="#ffffff",
            foreground="#17212b",
            font=("Microsoft YaHei UI", 11, "bold"),
        )
        style.configure(
            "Metric.TLabel",
            background="#ffffff",
            foreground="#17212b",
            font=("Microsoft YaHei UI", 15, "bold"),
        )
        style.configure("Surface.TLabel", background="#ffffff", foreground="#344454")
        style.configure("Muted.TLabel", background="#ffffff", foreground="#667788")
        style.configure("Primary.TButton", font=("Microsoft YaHei UI", 10, "bold"), padding=(16, 8))
        style.configure("TButton", padding=(10, 6))
        style.configure("Treeview", rowheight=26, font=("Microsoft YaHei UI", 9))
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Status.Horizontal.TProgressbar", thickness=6)

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        header = ttk.Frame(self.root, style="Header.TFrame", padding=(18, 10))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="T-T Agent", style="Header.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, textvariable=self.next_step_var, style="HeaderMeta.TLabel").grid(
            row=0, column=1, sticky="w", padx=(18, 12)
        )
        self.toggle_setup_button = ttk.Button(
            header,
            text="隐藏设置",
            command=self._toggle_setup,
        )
        self.toggle_setup_button.grid(row=0, column=2, padx=(0, 10))
        ttk.Button(header, text="新建", command=self._new_project).grid(
            row=0, column=3, padx=(0, 14)
        )
        ttk.Label(header, textvariable=self.privacy_var, style="HeaderMeta.TLabel").grid(
            row=0, column=4, sticky="e"
        )

        self.panes = ttk.Panedwindow(self.root, orient="horizontal")
        self.panes.grid(row=1, column=0, sticky="nsew", padx=12, pady=12)
        self.setup_pane = ttk.Frame(
            self.panes, style="Surface.TFrame", padding=14, width=360
        )
        self.workspace_pane = ttk.Frame(self.panes, style="Surface.TFrame", padding=14)
        self.panes.add(self.setup_pane, weight=2)
        self.panes.add(self.workspace_pane, weight=5)
        self._build_setup(self.setup_pane)
        self._build_workspace(self.workspace_pane)

        status = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        status.grid(row=2, column=0, sticky="ew")
        status.columnconfigure(0, weight=1)
        ttk.Label(status, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self.busy_progress = ttk.Progressbar(
            status,
            mode="indeterminate",
            length=180,
            style="Status.Horizontal.TProgressbar",
        )
        self.busy_progress.grid(row=0, column=1, sticky="e")
        self.busy_progress.grid_remove()

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-n>", lambda _event: self._new_project())
        self.root.bind("<Control-o>", lambda _event: self._choose_existing_project())
        self.root.bind("<Control-r>", lambda _event: self._refresh())
        self.root.bind("<Control-Return>", lambda _event: self._run())

    def _build_setup(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        ttk.Label(parent, text="新建项目", style="Section.TLabel").grid(row=0, column=0, sticky="w")

        ttk.Label(parent, text="论文文档", style="Surface.TLabel").grid(row=1, column=0, sticky="w", pady=(10, 3))
        self._document_path_row(parent, 2)

        ttk.Label(parent, text="规范来源", style="Surface.TLabel").grid(row=3, column=0, sticky="w", pady=(10, 3))
        modes = ttk.Frame(parent, style="Surface.TFrame")
        modes.grid(row=4, column=0, sticky="ew")
        for index, (value, label) in enumerate(SOURCE_LABELS.items()):
            ttk.Radiobutton(
                modes,
                text=label,
                value=value,
                variable=self.source_kind_var,
            ).grid(
                row=index // 3,
                column=index % 3,
                sticky="w",
                padx=(0, 8),
                pady=(0, 3),
            )

        ttk.Label(parent, text="模板或规范", style="Surface.TLabel").grid(row=5, column=0, sticky="w", pady=(8, 3))
        self._path_row(parent, 6, self.source_var, self._choose_source)

        ttk.Label(parent, text="项目目录", style="Surface.TLabel").grid(row=7, column=0, sticky="w", pady=(10, 3))
        self._path_row(parent, 8, self.project_var, self._choose_project)

        options = ttk.Frame(parent, style="Surface.TFrame")
        options.grid(row=9, column=0, sticky="ew", pady=(9, 0))
        options.columnconfigure(2, weight=1)
        ttk.Checkbutton(options, text="完成后转换为 PDF", variable=self.pdf_var).grid(row=0, column=0, sticky="w")
        ttk.Label(options, text="使用", style="Surface.TLabel").grid(
            row=0, column=1, padx=(10, 5)
        )
        self.pdf_provider_box = ttk.Combobox(
            options,
            state="readonly",
            width=8,
            values=list(PDF_PROVIDER_LABELS.values()),
        )
        self.pdf_provider_box.grid(row=0, column=2, sticky="ew")
        self.pdf_provider_box.set(PDF_PROVIDER_LABELS["auto"])
        self.pdf_provider_box.bind(
            "<<ComboboxSelected>>", self._select_pdf_provider
        )

        self.analyze_button = ttk.Button(
            parent,
            text="分析格式问题",
            style="Primary.TButton",
            command=self._analyze,
        )
        self.analyze_button.grid(row=10, column=0, sticky="ew", pady=(12, 6))
        setup_actions = ttk.Frame(parent, style="Surface.TFrame")
        setup_actions.grid(row=11, column=0, sticky="ew")
        setup_actions.columnconfigure(0, weight=1)
        setup_actions.columnconfigure(1, weight=1)
        ttk.Button(
            setup_actions,
            text="打开已有项目",
            command=self._choose_existing_project,
        ).grid(row=0, column=0, sticky="ew")
        ttk.Button(
            setup_actions,
            text="环境检查",
            command=self._show_environment,
        ).grid(row=0, column=1, sticky="ew", padx=(6, 0))

    def _build_workspace(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(4, weight=1)
        parent.rowconfigure(7, weight=1)

        title = ttk.Frame(parent, style="Surface.TFrame")
        title.grid(row=0, column=0, sticky="ew")
        title.columnconfigure(0, weight=1)
        ttk.Label(title, text="执行状态", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(title, textvariable=self.state_var, style="Surface.TLabel").grid(row=0, column=1, sticky="e")

        metrics = ttk.Frame(parent, style="Surface.TFrame")
        metrics.grid(row=1, column=0, sticky="ew", pady=(8, 10))
        for column in range(3):
            metrics.columnconfigure(column, weight=1)
        self._metric(metrics, 0, "格式问题", self.issue_var)
        self._metric(metrics, 1, "待确认", self.question_count_var)
        self._metric(metrics, 2, "阶段进度", self.stage_progress_var)

        self.question_separator = ttk.Separator(parent)
        self.question_separator.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        self.question_heading = ttk.Label(
            parent, text="人工确认", style="Section.TLabel"
        )
        self.question_heading.grid(row=3, column=0, sticky="w")
        self.question_list_frame = ttk.Frame(parent, style="Surface.TFrame")
        self.question_list_frame.grid(row=4, column=0, sticky="nsew", pady=(8, 8))
        self.question_list_frame.columnconfigure(0, weight=1)
        self.question_list_frame.rowconfigure(0, weight=1)
        self.question_tree = ttk.Treeview(
            self.question_list_frame,
            columns=("status",),
            show="tree headings",
            height=3,
            selectmode="browse",
        )
        self.question_tree.heading("#0", text="确认项")
        self.question_tree.heading("status", text="状态")
        self.question_tree.column("#0", width=360, stretch=True)
        self.question_tree.column("status", width=72, stretch=False, anchor="center")
        self.question_tree.grid(row=0, column=0, sticky="nsew")
        question_scroll = ttk.Scrollbar(
            self.question_list_frame,
            orient="vertical",
            command=self.question_tree.yview,
        )
        question_scroll.grid(row=0, column=1, sticky="ns")
        self.question_tree.configure(yscrollcommand=question_scroll.set)
        self.question_tree.bind("<<TreeviewSelect>>", self._show_question)

        self.question_action_frame = ttk.Frame(parent, style="Surface.TFrame")
        self.question_action_frame.grid(row=5, column=0, sticky="ew")
        self.question_action_frame.columnconfigure(0, weight=1)
        details = ttk.Frame(self.question_action_frame, style="Surface.TFrame")
        details.grid(row=0, column=0, sticky="ew")
        details.columnconfigure(0, weight=1)
        self.question_prompt_label = ttk.Label(
            details,
            textvariable=self.question_prompt_var,
            style="Surface.TLabel",
            wraplength=640,
            justify="left",
        )
        self.question_prompt_label.grid(row=0, column=0, sticky="ew")
        self.question_reason_label = ttk.Label(
            details,
            textvariable=self.question_reason_var,
            style="Muted.TLabel",
            wraplength=640,
            justify="left",
        )
        self.question_reason_label.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.confirmation_buttons = ttk.Frame(
            self.question_action_frame, style="Surface.TFrame"
        )
        self.confirmation_buttons.grid(row=1, column=0, sticky="e", pady=(7, 0))
        self.reject_button = ttk.Button(
            self.confirmation_buttons,
            text="不允许",
            command=lambda: self._answer(False),
        )
        self.reject_button.grid(row=0, column=0, padx=(0, 6))
        self.allow_button = ttk.Button(
            self.confirmation_buttons,
            text="允许",
            command=lambda: self._answer(True),
        )
        self.allow_button.grid(row=0, column=1)
        self.choice_frame = ttk.Frame(
            self.question_action_frame, style="Surface.TFrame"
        )
        self.choice_frame.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        self.choice_frame.columnconfigure(0, weight=1)
        self.choice_box = ttk.Combobox(
            self.choice_frame,
            textvariable=self.choice_var,
            state="readonly",
        )
        self.choice_box.grid(row=0, column=0, sticky="ew")
        self.choice_button = ttk.Button(
            self.choice_frame,
            text="确认选择",
            command=self._answer_choice,
        )
        self.choice_button.grid(row=0, column=1, padx=(8, 0))
        self.choice_frame.grid_remove()
        self.number_frame = ttk.Frame(
            self.question_action_frame, style="Surface.TFrame"
        )
        self.number_frame.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        self.number_frame.columnconfigure(0, weight=1)
        self.number_entry = ttk.Entry(self.number_frame, textvariable=self.number_var)
        self.number_entry.grid(row=0, column=0, sticky="ew")
        self.number_button = ttk.Button(
            self.number_frame,
            text="确认数值",
            command=self._answer_number,
        )
        self.number_button.grid(row=0, column=1, padx=(8, 0))
        self.number_frame.grid_remove()

        ttk.Separator(parent).grid(row=6, column=0, sticky="ew", pady=8)
        stage_area = ttk.Frame(parent, style="Surface.TFrame")
        stage_area.grid(row=7, column=0, sticky="nsew")
        stage_area.columnconfigure(0, weight=1)
        stage_area.rowconfigure(1, weight=1)
        ttk.Label(stage_area, text="处理阶段", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        stage_list = ttk.Frame(stage_area, style="Surface.TFrame")
        stage_list.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        stage_list.columnconfigure(0, weight=1)
        stage_list.rowconfigure(0, weight=1)
        self.stage_tree = ttk.Treeview(
            stage_list,
            columns=("stage", "issues", "status", "remaining"),
            show="headings",
            height=4,
        )
        for key, label, width in (
            ("stage", "阶段", 260),
            ("issues", "问题", 70),
            ("status", "状态", 100),
            ("remaining", "剩余", 70),
        ):
            self.stage_tree.heading(key, text=label)
            self.stage_tree.column(key, width=width, stretch=key == "stage", anchor="center")
        self.stage_tree.grid(row=0, column=0, sticky="nsew")
        stage_scroll = ttk.Scrollbar(
            stage_list,
            orient="vertical",
            command=self.stage_tree.yview,
        )
        stage_scroll.grid(row=0, column=1, sticky="ns")
        self.stage_tree.configure(yscrollcommand=stage_scroll.set)
        self.stage_tree.bind("<<TreeviewSelect>>", self._show_stage)

        stage_tools = ttk.Frame(stage_area, style="Surface.TFrame")
        stage_tools.grid(row=2, column=0, sticky="ew", pady=(7, 0))
        stage_tools.columnconfigure(2, weight=1)
        self.open_stage_button = ttk.Button(
            stage_tools,
            text="打开阶段文档",
            command=self._open_stage_output,
        )
        self.open_stage_button.grid(row=0, column=0)
        self.open_stage_audit_button = ttk.Button(
            stage_tools,
            text="阶段审计",
            command=self._open_stage_audit,
        )
        self.open_stage_audit_button.grid(row=0, column=1, padx=(7, 0))

        self.stage_review_frame = ttk.Frame(stage_area, style="Surface.TFrame")
        self.stage_review_frame.grid(row=3, column=0, sticky="ew", pady=(7, 0))
        self.stage_review_frame.columnconfigure(1, weight=1)
        ttk.Label(
            self.stage_review_frame,
            text="复核备注",
            style="Surface.TLabel",
        ).grid(row=0, column=0, sticky="w", padx=(0, 7))
        self.review_note_entry = ttk.Entry(
            self.stage_review_frame,
            textvariable=self.review_note_var,
        )
        self.review_note_entry.grid(row=0, column=1, sticky="ew")
        self.reject_stage_button = ttk.Button(
            self.stage_review_frame,
            text="退回本阶段",
            command=lambda: self._review_stage(False),
        )
        self.reject_stage_button.grid(row=0, column=2, padx=(7, 0))
        self.accept_stage_button = ttk.Button(
            self.stage_review_frame,
            text="接受本阶段",
            command=lambda: self._review_stage(True),
        )
        self.accept_stage_button.grid(row=0, column=3, padx=(7, 0))
        self.stage_review_frame.grid_remove()

        actions = ttk.Frame(parent, style="Surface.TFrame")
        actions.grid(row=8, column=0, sticky="ew", pady=(9, 0))
        actions.columnconfigure(1, weight=1)
        self.run_button = ttk.Button(
            actions,
            text="执行下一阶段",
            style="Primary.TButton",
            width=14,
            command=self._run,
        )
        self.run_button.grid(row=0, column=0, sticky="w")
        self.open_menu_button = ttk.Menubutton(actions, text="打开")
        self.open_menu = Menu(self.open_menu_button, tearoff=False)
        self.open_menu.add_command(label="规则模板预览", command=self._open_preview)
        self.open_menu.add_command(label="最终 DOCX", command=self._open_result)
        self.editor_open_menu = Menu(self.open_menu, tearoff=False)
        self.editor_open_menu.add_command(
            label="Microsoft Word",
            command=lambda: self._open_result_in_editor("word"),
        )
        self.editor_open_menu.add_command(
            label="WPS Writer",
            command=lambda: self._open_result_in_editor("wps"),
        )
        self.open_menu.add_cascade(
            label="在指定编辑器打开最终 DOCX",
            menu=self.editor_open_menu,
        )
        self.open_menu.add_command(label="最终 PDF", command=self._open_pdf)
        self.open_menu.add_command(label="重新导出 PDF", command=self._retry_pdf)
        self.open_menu.add_command(label="最终审计报告", command=self._open_report)
        self.open_menu.add_separator()
        self.open_menu.add_command(label="项目目录", command=self._open_project_folder)
        self.open_menu_button.configure(menu=self.open_menu)
        self.open_menu_button.grid(row=0, column=2, padx=(8, 0))
        self.refresh_button = ttk.Button(actions, text="刷新项目", command=self._refresh)
        self.refresh_button.grid(row=0, column=3, padx=(8, 0))
        parent.bind("<Configure>", self._on_workspace_resize)

    def _path_row(self, parent, row: int, variable, command: Callable[[], None]) -> None:
        frame = ttk.Frame(parent, style="Surface.TFrame")
        frame.grid(row=row, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)
        ttk.Entry(frame, textvariable=variable).grid(row=0, column=0, sticky="ew")
        ttk.Button(frame, text="选择", width=7, command=command).grid(row=0, column=1, padx=(7, 0))

    def _document_path_row(self, parent, row: int) -> None:
        frame = ttk.Frame(parent, style="Surface.TFrame")
        frame.grid(row=row, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)
        ttk.Entry(frame, textvariable=self.document_var).grid(row=0, column=0, sticky="ew")
        ttk.Button(frame, text="选择", width=6, command=self._choose_document).grid(
            row=0, column=1, padx=(7, 0)
        )
        self.editor_import_button = ttk.Menubutton(frame, text="活动文档", width=8)
        editor_menu = Menu(self.editor_import_button, tearoff=False)
        editor_menu.add_command(
            label="Microsoft Word",
            command=lambda: self._import_active_document("word"),
        )
        editor_menu.add_command(
            label="WPS Writer",
            command=lambda: self._import_active_document("wps"),
        )
        self.editor_import_button.configure(menu=editor_menu)
        self.editor_import_button.grid(row=0, column=2, padx=(7, 0))

    @staticmethod
    def _metric(parent, column: int, label: str, variable) -> None:
        cell = ttk.Frame(parent, style="Surface.TFrame")
        cell.grid(row=0, column=column, sticky="w")
        ttk.Label(cell, textvariable=variable, style="Metric.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(cell, text=label, style="Muted.TLabel").grid(row=1, column=0, sticky="w")

    def _choose_document(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Word 文档", "*.docx")])
        if not path:
            return
        self._set_document_path(path)

    def _import_active_document(self, editor: str) -> None:
        label = "Word" if editor == "word" else "WPS"
        self._run_async(
            f"正在读取 {label} 活动文档路径...",
            lambda: self.controller.active_document(editor),
            self._set_active_document,
        )

    def _set_active_document(self, document: ActiveDocument) -> None:
        self._set_document_path(document.path)
        mode = "只读文档" if document.read_only else "已保存文档"
        self.status_var.set(
            f"已从 {document.editor_label} 接入{mode}；未修改打开的原文"
        )
        self._set_busy(False)

    def _set_document_path(self, path: str) -> None:
        self.document_var.set(path)
        if not self.project_var.get().strip():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            self.project_var.set(str(Path.cwd() / "output" / "desktop" / f"{Path(path).stem}-{stamp}"))

    def _choose_source(self) -> None:
        kind = self.source_kind_var.get()
        if kind == "template":
            self._choose_template()
            return
        if kind == "memory":
            self._choose_memory_rule()
            return
        filetypes = {
            "requirements": [("规范文件", "*.txt *.md *.docx *.pdf")],
            "reference": [("Word 文档", "*.docx")],
            "rules": [("JSON 规则包", "*.json")],
        }[kind]
        path = filedialog.askopenfilename(filetypes=filetypes)
        if path:
            self.source_var.set(path)

    def _select_pdf_provider(self, _event=None) -> None:
        selected = self.pdf_provider_box.get()
        provider = next(
            (
                key
                for key, label in PDF_PROVIDER_LABELS.items()
                if label == selected
            ),
            "auto",
        )
        self.pdf_provider_var.set(provider)

    def _choose_template(self, *, wait: bool = True):
        catalog = TemplateCatalog()
        dialog = Toplevel(self.root)
        dialog.title("选择期刊模板")
        dialog.geometry("760x500")
        dialog.minsize(680, 440)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(background="#eef2f5")

        from tkinter import StringVar

        query_var = StringVar(dialog)
        detail_var = StringVar(dialog, value="选择一个模板以查看覆盖范围")
        entries_by_id = {entry.id: entry for entry in catalog.list()}

        search = ttk.Frame(dialog, padding=(14, 14, 14, 8))
        search.pack(fill="x")
        search.columnconfigure(0, weight=1)
        query = ttk.Entry(search, textvariable=query_var)
        query.grid(row=0, column=0, sticky="ew")
        ttk.Button(search, text="搜索", command=lambda: refresh()).grid(
            row=0, column=1, padx=(8, 0)
        )

        table_frame = ttk.Frame(dialog, padding=(14, 0, 14, 8))
        table_frame.pack(fill="both", expand=True)
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(
            table_frame,
            columns=("publisher", "coverage", "version"),
            show="tree headings",
            selectmode="browse",
            height=8,
        )
        tree.heading("#0", text="刊物模板")
        tree.heading("publisher", text="出版方")
        tree.heading("coverage", text="覆盖")
        tree.heading("version", text="版本")
        tree.column("#0", width=390, stretch=True)
        tree.column("publisher", width=80, stretch=False, anchor="center")
        tree.column("coverage", width=80, stretch=False, anchor="center")
        tree.column("version", width=70, stretch=False, anchor="center")
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scrollbar.set)

        detail = ttk.Label(
            dialog,
            textvariable=detail_var,
            padding=(14, 8),
            wraplength=710,
            justify="left",
        )
        detail.pack(fill="x")

        actions = ttk.Frame(dialog, padding=(14, 8, 14, 14))
        actions.pack(fill="x")
        actions.columnconfigure(0, weight=1)
        ttk.Button(actions, text="取消", command=dialog.destroy).grid(row=0, column=1)
        select_button = ttk.Button(actions, text="使用此模板", state="disabled")
        select_button.grid(row=0, column=2, padx=(8, 0))

        def selected_entry():
            selected = tree.selection()
            return entries_by_id.get(selected[0]) if selected else None

        def show_detail(_event=None) -> None:
            entry = selected_entry()
            if entry is None:
                detail_var.set("选择一个模板以查看覆盖范围")
                select_button.configure(state="disabled")
                return
            coverage = "完整" if entry.coverage == "full" else "部分"
            detail_var.set(
                f"{coverage}覆盖 | 已支持 {len(entry.supported_scope)} 项 | "
                f"待人工核对 {len(entry.unsupported_scope)} 项\n{entry.warning}"
            )
            select_button.configure(state="normal")

        def choose(_event=None) -> None:
            entry = selected_entry()
            if entry is None:
                return
            self.source_kind_var.set("template")
            self.source_var.set(entry.id)
            self.status_var.set(f"已选择模板：{entry.name}（{entry.coverage} 覆盖）")
            dialog.destroy()

        def refresh(_event=None) -> None:
            for item in tree.get_children():
                tree.delete(item)
            matches = catalog.search(query_var.get())
            for entry in matches:
                coverage = "完整" if entry.coverage == "full" else "部分"
                tree.insert(
                    "",
                    "end",
                    iid=entry.id,
                    text=entry.name,
                    values=(entry.publisher, coverage, entry.version),
                )
            if matches:
                tree.selection_set(matches[0].id)
                tree.focus(matches[0].id)
            show_detail()

        select_button.configure(command=choose)
        tree.bind("<<TreeviewSelect>>", show_detail)
        tree.bind("<Double-1>", choose)
        query.bind("<Return>", refresh)
        refresh()
        query.focus_set()
        if wait:
            dialog.wait_window()
        return dialog

    def _choose_memory_rule(self, *, wait: bool = True):
        memory = LocalRuleMemory(Path.cwd() / "local-data" / "rule-packs")
        entries = memory.list()
        if not entries:
            messagebox.showinfo(
                "T-T Agent",
                "本地尚无已确认规则。完成一个格式项目后，规则会自动沉淀到私有目录。",
            )
            return None

        dialog = Toplevel(self.root)
        dialog.title("选择已确认规则")
        dialog.geometry("760x460")
        dialog.minsize(680, 420)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(background="#eef2f5")

        from tkinter import StringVar

        query_var = StringVar(dialog)
        detail_var = StringVar(dialog, value="选择一条本地规则以查看完整标识")
        entries_by_key = {entry.key: entry for entry in entries}

        search = ttk.Frame(dialog, padding=(14, 14, 14, 8))
        search.pack(fill="x")
        search.columnconfigure(0, weight=1)
        query = ttk.Entry(search, textvariable=query_var)
        query.grid(row=0, column=0, sticky="ew")

        table_frame = ttk.Frame(dialog, padding=(14, 0, 14, 8))
        table_frame.pack(fill="both", expand=True)
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(
            table_frame,
            columns=("version", "source", "confirmed"),
            show="tree headings",
            selectmode="browse",
            height=8,
        )
        tree.heading("#0", text="规则名称")
        tree.heading("version", text="版本")
        tree.heading("source", text="来源")
        tree.heading("confirmed", text="确认时间")
        tree.column("#0", width=330, stretch=True)
        tree.column("version", width=90, stretch=False, anchor="center")
        tree.column("source", width=120, stretch=False, anchor="center")
        tree.column("confirmed", width=140, stretch=False, anchor="center")
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scrollbar.set)

        ttk.Label(
            dialog,
            textvariable=detail_var,
            padding=(14, 8),
            wraplength=710,
            justify="left",
        ).pack(fill="x")

        actions = ttk.Frame(dialog, padding=(14, 8, 14, 14))
        actions.pack(fill="x")
        actions.columnconfigure(0, weight=1)
        ttk.Button(actions, text="取消", command=dialog.destroy).grid(row=0, column=1)
        select_button = ttk.Button(actions, text="使用此规则", state="disabled")
        select_button.grid(row=0, column=2, padx=(8, 0))

        def selected_entry():
            selected = tree.selection()
            return entries_by_key.get(selected[0]) if selected else None

        def show_detail(_event=None) -> None:
            entry = selected_entry()
            if entry is None:
                detail_var.set("选择一条本地规则以查看完整标识")
                select_button.configure(state="disabled")
                return
            detail_var.set(
                f"{entry.key}\nSHA-256：{entry.sha256} | 私有本地规则，不含论文正文"
            )
            select_button.configure(state="normal")

        def choose(_event=None) -> None:
            entry = selected_entry()
            if entry is None:
                return
            memory.rule_pack_path(entry.key)
            self.source_kind_var.set("memory")
            self.source_var.set(entry.key)
            self.status_var.set(f"已选择本地规则：{entry.name} {entry.version}")
            dialog.destroy()

        def refresh(_event=None) -> None:
            for item in tree.get_children():
                tree.delete(item)
            matches = memory.search(query_var.get())
            for entry in matches:
                confirmed = entry.confirmed_at.replace("T", " ")[:16]
                tree.insert(
                    "",
                    "end",
                    iid=entry.key,
                    text=entry.name,
                    values=(entry.version, entry.source_type, confirmed),
                )
            if matches:
                tree.selection_set(matches[0].key)
                tree.focus(matches[0].key)
            show_detail()

        ttk.Button(search, text="搜索", command=refresh).grid(
            row=0, column=1, padx=(8, 0)
        )
        select_button.configure(command=choose)
        tree.bind("<<TreeviewSelect>>", show_detail)
        tree.bind("<Double-1>", choose)
        query.bind("<Return>", refresh)
        refresh()
        query.focus_set()
        if wait:
            dialog.wait_window()
        return dialog

    def _choose_project(self) -> None:
        path = filedialog.askdirectory(mustexist=False)
        if path:
            self.project_var.set(path)

    def _choose_existing_project(self) -> None:
        path = filedialog.askdirectory(mustexist=True)
        if path:
            self.project_var.set(path)
            self._run_async("正在读取项目...", lambda: self.controller.load_project(path), self._set_session)

    def _show_environment(self) -> None:
        report = collect_doctor_report(Path.cwd())
        messagebox.showinfo("T-T Agent", format_doctor_report(report))

    def _toggle_setup(self) -> None:
        if self._setup_visible:
            self.panes.forget(self.setup_pane)
            self._setup_visible = False
            self.toggle_setup_button.configure(text="项目设置")
        else:
            self.panes.insert(0, self.setup_pane, weight=2)
            self._setup_visible = True
            self.toggle_setup_button.configure(text="隐藏设置")

    def _new_project(self) -> None:
        if self.busy:
            return
        self.session = None
        self.document_var.set("")
        self.source_kind_var.set("requirements")
        self.source_var.set("")
        self.project_var.set("")
        self.pdf_var.set(True)
        self.pdf_provider_var.set("auto")
        self.pdf_provider_box.set(PDF_PROVIDER_LABELS["auto"])
        self.state_var.set("尚未分析")
        self.next_step_var.set("选择论文与规范后分析")
        self.issue_var.set("0")
        self.question_count_var.set("0")
        self.stage_progress_var.set("0 / 0")
        self.question_prompt_var.set("请选择待确认项")
        self.question_reason_var.set("")
        self.review_note_var.set("")
        for tree in (self.question_tree, self.stage_tree):
            for item in tree.get_children():
                tree.delete(item)
        self._set_question_section_visible(True)
        if not self._setup_visible:
            self._toggle_setup()
        self.status_var.set("已切换到新项目；现有项目文件未被删除")
        self._set_busy(False)

    def _on_workspace_resize(self, event) -> None:
        wrap = max(300, event.width - 28)
        self.question_prompt_label.configure(wraplength=wrap)
        self.question_reason_label.configure(wraplength=wrap)

    def _analyze(self) -> None:
        document = self.document_var.get().strip()
        project = self.project_var.get().strip()
        source_kind = self.source_kind_var.get()
        source = self.source_var.get().strip()
        export_pdf = self.pdf_var.get()
        pdf_provider = self.pdf_provider_var.get()
        self._run_async(
            "正在分析文档和规范...",
            lambda: self.controller.create_project(
                document,
                project,
                source_kind=source_kind,
                source_path=source,
                export_pdf=export_pdf,
                pdf_provider=pdf_provider,
            ),
            self._set_session,
        )

    def _answer(self, allowed: bool) -> None:
        if not self.session:
            return
        selected = self.question_tree.selection()
        if not selected:
            messagebox.showinfo("T-T Agent", "请先选择一个待确认项。")
            return
        question_id = selected[0]
        question = next(item for item in self.session.questions if item.id == question_id)
        if question.answer is not None:
            return
        project = self.session.project_dir
        self._run_async(
            "正在记录确认结果...",
            lambda: self.controller.answer_question(project, question_id, allowed),
            self._set_session,
        )

    def _answer_choice(self) -> None:
        if not self.session:
            return
        selected = self.question_tree.selection()
        if not selected or not self.choice_var.get():
            return
        question_id = selected[0]
        project = self.session.project_dir
        value = self.choice_var.get()
        self._run_async(
            "正在回写所选规则...",
            lambda: self.controller.answer_value(project, question_id, value),
            self._set_session,
        )

    def _answer_number(self) -> None:
        if not self.session:
            return
        selected = self.question_tree.selection()
        if not selected or not self.number_var.get().strip():
            return
        question_id = selected[0]
        project = self.session.project_dir
        value = self.number_var.get().strip()
        self._run_async(
            "正在校验并回写精确数值...",
            lambda: self.controller.answer_value(project, question_id, value),
            self._set_session,
        )

    def _run(self) -> None:
        if not self.session:
            return
        if self.session.pending_questions:
            messagebox.showwarning("T-T Agent", "仍有待确认项，全部回答后才能执行。")
            return
        project = self.session.project_dir
        self._run_async(
            "正在执行下一阶段并复检...",
            lambda: self.controller.run_next_stage(project),
            self._set_session,
        )

    def _selected_stage(self):
        if not self.session:
            return None
        selected = self.stage_tree.selection()
        if not selected:
            return None
        return next(
            (stage for stage in self.session.stages if stage.id == selected[0]),
            None,
        )

    def _show_stage(self, _event=None) -> None:
        self._update_stage_controls()

    def _open_stage_output(self) -> None:
        stage = self._selected_stage()
        if stage and stage.output_document:
            self._open_local_path(stage.output_document, f"{stage.label}阶段文档")

    def _open_stage_audit(self) -> None:
        stage = self._selected_stage()
        if stage and stage.audit_report:
            self._open_local_path(stage.audit_report, f"{stage.label}阶段审计")

    def _review_stage(self, accepted: bool) -> None:
        if not self.session or self.session.state != "stage_review":
            return
        stage = self._selected_stage()
        if not stage or stage.status != "awaiting_review":
            messagebox.showinfo("T-T Agent", "请先选择等待复核的阶段。")
            return
        project = self.session.project_dir
        note = self.review_note_var.get().strip() or None
        status = "正在复检并接受本阶段..." if accepted else "正在退回本阶段..."
        self._run_async(
            status,
            lambda: self.controller.review_stage(
                project,
                accepted,
                note=note,
            ),
            self._set_session,
        )

    def _refresh(self) -> None:
        if self.session:
            project = self.session.project_dir
        else:
            project = self.project_var.get().strip()
        if project:
            self._run_async("正在刷新...", lambda: self.controller.load_project(project), self._set_session)

    def _set_session(self, session: AgentSession) -> None:
        self.session = session
        snapshot = self.controller.snapshot(session)
        self.project_var.set(session.project_dir)
        self.document_var.set(session.original_document)
        source_kind, source_path = self.controller.source_descriptor(session)
        self.source_kind_var.set(source_kind)
        self.source_var.set(source_path)
        self.pdf_var.set(session.export_pdf)
        self.pdf_provider_var.set(session.pdf_provider)
        self.pdf_provider_box.set(
            PDF_PROVIDER_LABELS.get(session.pdf_provider, session.pdf_provider)
        )
        self.state_var.set(snapshot.state_label)
        self.next_step_var.set(_next_step_text(session))
        self.privacy_var.set("本地处理 | 未授权外发")
        self.issue_var.set(str(snapshot.initial_issue_count))
        self.question_count_var.set(str(snapshot.pending_question_count))
        self.stage_progress_var.set(f"{snapshot.completed_stage_count} / {snapshot.stage_count}")

        for item in self.question_tree.get_children():
            self.question_tree.delete(item)
        for question in session.questions:
            if question.answer is None:
                status = "待回答"
            elif question.kind in {"choice", "number"}:
                status = "已选择"
            else:
                status = "已允许" if question.answer == "yes" else "已拒绝"
            self.question_tree.insert("", "end", iid=question.id, text=question.prompt, values=(status,))

        for item in self.stage_tree.get_children():
            self.stage_tree.delete(item)
        stage_status = {
            "pending": "待执行",
            "running": "执行中",
            "awaiting_review": "待复核",
            "completed": "已完成",
            "skipped": "已跳过",
            "failed": "未通过",
        }
        for stage in session.stages:
            remaining = "-" if stage.remaining_issue_count is None else str(stage.remaining_issue_count)
            self.stage_tree.insert(
                "",
                "end",
                iid=stage.id,
                values=(stage.label, stage.issue_count, stage_status.get(stage.status, stage.status), remaining),
            )
        review_stage = next(
            (stage for stage in session.stages if stage.status == "awaiting_review"),
            None,
        )
        selected_stage = review_stage or next(
            (stage for stage in session.stages if stage.status in {"pending", "failed"}),
            session.stages[-1] if session.stages else None,
        )
        if selected_stage:
            self.stage_tree.selection_set(selected_stage.id)
            self.stage_tree.focus(selected_stage.id)
        self.review_note_var.set(review_stage.review_note or "" if review_stage else "")
        pending = session.pending_questions
        self._set_question_section_visible(bool(pending))
        if pending:
            self.question_tree.selection_set(pending[0].id)
            self.question_tree.focus(pending[0].id)
            self._show_question()
        else:
            self.question_prompt_var.set("所有确认项均已处理")
            self.question_reason_var.set(_next_step_text(session))
        if self._setup_visible:
            self._toggle_setup()
        self._set_busy(False)
        self.status_var.set(f"项目已更新：{Path(session.project_dir).name}")

    def _set_question_section_visible(self, visible: bool) -> None:
        widgets = (
            self.question_separator,
            self.question_heading,
            self.question_list_frame,
            self.question_action_frame,
        )
        if visible:
            for widget in widgets:
                widget.grid()
            self.workspace_pane.rowconfigure(4, weight=1)
        else:
            for widget in widgets:
                widget.grid_remove()
            self.workspace_pane.rowconfigure(4, weight=0)

    def _show_question(self, _event=None) -> None:
        if not self.session:
            return
        selected = self.question_tree.selection()
        if not selected:
            return
        question = next(item for item in self.session.questions if item.id == selected[0])
        self.question_prompt_var.set(question.prompt)
        self.question_reason_var.set(question.reason)
        enabled = question.answer is None and not self.busy
        if question.kind == "choice":
            self.confirmation_buttons.grid_remove()
            self.number_frame.grid_remove()
            self.choice_frame.grid()
            labels = [option["label"] for option in question.options]
            self.choice_box.configure(values=labels)
            selected_label = next(
                (
                    option["label"]
                    for option in question.options
                    if option["value"] == question.answer
                ),
                labels[0] if labels else "",
            )
            self.choice_var.set(selected_label)
            self.choice_box.configure(state="readonly" if enabled else "disabled")
            self.choice_button.configure(state="normal" if enabled else "disabled")
            if enabled:
                self.choice_box.focus_set()
        elif question.kind == "number":
            self.confirmation_buttons.grid_remove()
            self.choice_frame.grid_remove()
            self.number_frame.grid()
            suffix = f" {question.unit}" if question.unit else ""
            self.number_var.set(
                f"{question.answer:g}{suffix}" if question.answer is not None else ""
            )
            self.number_entry.configure(state="normal" if enabled else "disabled")
            self.number_button.configure(state="normal" if enabled else "disabled")
            if enabled:
                self.number_entry.focus_set()
        else:
            self.choice_frame.grid_remove()
            self.number_frame.grid_remove()
            self.confirmation_buttons.grid()
            state = "normal" if enabled else "disabled"
            self.allow_button.configure(state=state)
            self.reject_button.configure(state=state)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        session = self.session
        can_run = bool(
            session
            and not session.pending_questions
            and session.state in {"ready", "needs_attention"}
            and not busy
        )
        self.analyze_button.configure(state="disabled" if busy else "normal")
        self.editor_import_button.configure(state="disabled" if busy else "normal")
        self.pdf_provider_box.configure(state="disabled" if busy else "readonly")
        self.toggle_setup_button.configure(state="disabled" if busy else "normal")
        if session and session.state == "needs_attention":
            self.run_button.configure(text="重新执行本阶段")
        else:
            self.run_button.configure(text="执行下一阶段")
        self.run_button.configure(state="normal" if can_run else "disabled")
        self.refresh_button.configure(state="disabled" if busy or not session else "normal")
        self.open_menu_button.configure(
            state="normal" if session and not busy else "disabled"
        )
        menu_states = (
            _artifact_exists(session.template_preview if session else None),
            _artifact_exists(session.final_document if session else None),
            _artifact_exists(session.final_document if session else None),
            _artifact_exists(session.final_pdf if session else None),
            bool(
                session
                and session.state.startswith("completed")
                and _artifact_exists(session.final_document)
            ),
            _artifact_exists(session.final_report if session else None),
            _artifact_exists(session.project_dir if session else None, directory=True),
        )
        for index, enabled in zip((0, 1, 2, 3, 4, 5, 7), menu_states):
            self.open_menu.entryconfigure(
                index, state="normal" if enabled and not busy else "disabled"
            )
        self.allow_button.configure(state="disabled")
        self.reject_button.configure(state="disabled")
        self.choice_box.configure(state="disabled")
        self.choice_button.configure(state="disabled")
        self.number_entry.configure(state="disabled")
        self.number_button.configure(state="disabled")
        self._update_stage_controls()
        if busy:
            self.busy_progress.grid()
            self.busy_progress.start(12)
        else:
            self.busy_progress.stop()
            self.busy_progress.configure(value=0)
            self.busy_progress.grid_remove()
        if not busy:
            self._show_question()

    def _update_stage_controls(self) -> None:
        stage = self._selected_stage()
        enabled = not self.busy
        can_open_output = bool(
            stage and stage.output_document and _artifact_exists(stage.output_document)
        )
        can_open_audit = bool(
            stage and stage.audit_report and _artifact_exists(stage.audit_report)
        )
        self.open_stage_button.configure(
            state="normal" if enabled and can_open_output else "disabled"
        )
        self.open_stage_audit_button.configure(
            state="normal" if enabled and can_open_audit else "disabled"
        )
        reviewing = bool(
            self.session
            and self.session.state == "stage_review"
            and stage
            and stage.status == "awaiting_review"
        )
        if reviewing:
            self.stage_review_frame.grid()
        else:
            self.stage_review_frame.grid_remove()
        review_state = "normal" if enabled and reviewing else "disabled"
        self.review_note_entry.configure(state=review_state)
        self.reject_stage_button.configure(state=review_state)
        self.accept_stage_button.configure(state=review_state)

    def _run_async(self, status: str, action: Callable[[], object], on_success) -> None:
        if self.busy:
            return
        self.status_var.set(status)
        self._set_busy(True)

        def worker() -> None:
            try:
                result = action()
                self.task_queue.put(("success", result, on_success))
            except Exception as exc:
                self.task_queue.put(("error", exc, None))

        threading.Thread(target=worker, name="tt-agent-desktop-worker", daemon=False).start()

    def _poll_tasks(self) -> None:
        try:
            while True:
                kind, payload, callback = self.task_queue.get_nowait()
                if kind == "success":
                    callback(payload)
                else:
                    self._set_busy(False)
                    self.status_var.set("操作未完成")
                    messagebox.showerror("T-T Agent", str(payload))
        except queue.Empty:
            pass
        self.root.after(100, self._poll_tasks)

    def _open_result(self) -> None:
        if self.session and self.session.final_document:
            self._open_local_path(self.session.final_document, "最终 DOCX")

    def _open_result_in_editor(self, editor: str) -> None:
        if not self.session or not self.session.final_document:
            return
        label = "Word" if editor == "word" else "WPS"
        document = self.session.final_document
        self._run_async(
            f"正在通过 {label} 打开最终 DOCX...",
            lambda: self.controller.open_document_in_editor(document, editor),
            lambda _path: self._editor_opened(label),
        )

    def _editor_opened(self, label: str) -> None:
        self._set_busy(False)
        self.status_var.set(f"已请求在 {label} 中打开最终 DOCX")

    def _open_pdf(self) -> None:
        if self.session and self.session.final_pdf:
            self._open_local_path(self.session.final_pdf, "最终 PDF")

    def _retry_pdf(self) -> None:
        if not self.session:
            return
        project = self.session.project_dir
        provider = self.pdf_provider_var.get()
        label = PDF_PROVIDER_LABELS.get(provider, provider)
        self._run_async(
            f"正在通过{label}重新导出 PDF...",
            lambda: self.controller.retry_pdf_export(project, provider=provider),
            self._set_session,
        )

    def _open_report(self) -> None:
        if self.session and self.session.final_report:
            self._open_local_path(self.session.final_report, "最终审计报告")

    def _open_preview(self) -> None:
        if self.session and self.session.template_preview:
            self._open_local_path(self.session.template_preview, "规则模板预览")

    def _open_project_folder(self) -> None:
        if self.session:
            self._open_local_path(self.session.project_dir, "项目目录", directory=True)

    def _open_local_path(self, value: str, label: str, *, directory: bool = False) -> None:
        if not _artifact_exists(value, directory=directory):
            self._set_busy(False)
            messagebox.showwarning(
                "T-T Agent",
                f"{label}已被移动或删除。请刷新项目；必要时重新执行或导出。",
            )
            return
        try:
            os.startfile(value)
        except OSError as exc:
            messagebox.showerror("T-T Agent", f"无法打开{label}：{exc}")

    def _on_close(self) -> None:
        if self.busy:
            messagebox.showwarning("T-T Agent", "文档正在处理，请等待当前阶段完成后再关闭。")
            return
        self.root.destroy()


def main(initial_project: str | Path | None = None) -> int:
    _enable_windows_dpi_awareness()
    try:
        root = Tk()
    except TclError as exc:
        print(
            "无法启动桌面界面：当前 Python 缺少可用的 Tcl/Tk。"
            "请使用带 Tk 的标准 Python，并执行 `python -m pip install -e .`。"
            f"\n原始错误：{exc}",
            file=sys.stderr,
        )
        return 2
    app = DesktopApp(root)
    if initial_project:
        project = str(Path(initial_project).resolve())
        app.project_var.set(project)
        app._run_async("正在读取项目...", lambda: app.controller.load_project(project), app._set_session)
    root.mainloop()
    return 0


def _enable_windows_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def _next_step_text(session: AgentSession) -> str:
    pending = len(session.pending_questions)
    if session.state == "awaiting_input":
        return f"还需确认 {pending} 项"
    if session.state == "ready":
        return "可以执行下一阶段"
    if session.state == "running":
        return "正在分阶段修改并复检文档"
    if session.state == "stage_review":
        return "请复核本阶段文档"
    if session.state == "completed":
        return "处理完成，可以打开结果"
    if session.state == "completed_with_pending_items":
        remaining = sum(stage.remaining_issue_count or 0 for stage in session.stages)
        return f"处理完成，{remaining} 项待人工检查"
    if session.state == "completed_with_warnings":
        return "处理完成，PDF 导出或其他附加步骤存在警告"
    if session.state == "needs_attention":
        return "阶段复检未通过，请查看剩余问题"
    if session.state == "cancelled":
        return "本次项目已取消，原文档未修改"
    return "查看当前状态后继续"


def _artifact_exists(value: str | None, *, directory: bool = False) -> bool:
    if not value:
        return False
    path = Path(value)
    return path.is_dir() if directory else path.is_file()
