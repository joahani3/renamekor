"""Main application window."""
import threading
import json
import os
from pathlib import Path
from datetime import datetime
import customtkinter as ctk
from tkinter import filedialog, messagebox
import tkinter as tk

import database as db
from engine import AnonymizationEngine
from readers import SUPPORTED_EXTENSIONS


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

FONT_NORMAL = ("Malgun Gothic", 12)
FONT_BOLD = ("Malgun Gothic", 12, "bold")
FONT_TITLE = ("Malgun Gothic", 14, "bold")
FONT_SMALL = ("Malgun Gothic", 10)
FONT_MONO = ("Consolas", 11)


class RenamekorApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        db.init_db()

        self.title("개인정보 익명화 도구 v1.0")
        self.geometry("1100x720")
        self.minsize(900, 600)

        # State
        self._running = False
        self._current_run_id = None
        self._last_results = None  # from last run

        self._build_ui()

    # ------------------------------------------------------------------
    # UI Builder
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.tabview = ctk.CTkTabview(self, anchor="nw")
        self.tabview.pack(fill="both", expand=True, padx=8, pady=8)

        self.tabview.add("처리")
        self.tabview.add("결과")
        self.tabview.add("이력")

        self._build_tab_process(self.tabview.tab("처리"))
        self._build_tab_results(self.tabview.tab("결과"))
        self._build_tab_history(self.tabview.tab("이력"))

    # ==================== 처리 탭 ====================
    def _build_tab_process(self, parent):
        # --- Folder row ---
        folder_frame = ctk.CTkFrame(parent, fg_color="transparent")
        folder_frame.pack(fill="x", padx=10, pady=(10, 4))

        ctk.CTkLabel(folder_frame, text="입력 폴더:", font=FONT_BOLD, width=80).pack(side="left")
        self._in_folder_var = ctk.StringVar(value="")
        ctk.CTkEntry(folder_frame, textvariable=self._in_folder_var, font=FONT_NORMAL,
                     width=500).pack(side="left", padx=4, fill="x", expand=True)
        ctk.CTkButton(folder_frame, text="찾아보기", width=80, font=FONT_NORMAL,
                      command=self._browse_input).pack(side="left", padx=4)

        out_frame = ctk.CTkFrame(parent, fg_color="transparent")
        out_frame.pack(fill="x", padx=10, pady=4)

        ctk.CTkLabel(out_frame, text="출력 폴더:", font=FONT_BOLD, width=80).pack(side="left")
        self._out_folder_var = ctk.StringVar(value="")
        ctk.CTkEntry(out_frame, textvariable=self._out_folder_var, font=FONT_NORMAL,
                     width=500).pack(side="left", padx=4, fill="x", expand=True)
        ctk.CTkButton(out_frame, text="찾아보기", width=80, font=FONT_NORMAL,
                      command=self._browse_output).pack(side="left", padx=4)

        # --- Options row ---
        opt_frame = ctk.CTkFrame(parent, fg_color="transparent")
        opt_frame.pack(fill="x", padx=10, pady=6)

        ctk.CTkLabel(opt_frame, text="익명화 대상:", font=FONT_BOLD).pack(side="left", padx=(0, 8))
        self._opt_name = ctk.BooleanVar(value=True)
        self._opt_rrn = ctk.BooleanVar(value=True)
        self._opt_address = ctk.BooleanVar(value=True)
        self._opt_company = ctk.BooleanVar(value=True)

        ctk.CTkCheckBox(opt_frame, text="이름", variable=self._opt_name, font=FONT_NORMAL).pack(side="left", padx=8)
        ctk.CTkCheckBox(opt_frame, text="주민등록번호", variable=self._opt_rrn, font=FONT_NORMAL).pack(side="left", padx=8)
        ctk.CTkCheckBox(opt_frame, text="주소", variable=self._opt_address, font=FONT_NORMAL).pack(side="left", padx=8)
        ctk.CTkCheckBox(opt_frame, text="법인/업체명", variable=self._opt_company, font=FONT_NORMAL).pack(side="left", padx=8)

        # --- File list ---
        list_label_frame = ctk.CTkFrame(parent, fg_color="transparent")
        list_label_frame.pack(fill="x", padx=10, pady=(6, 2))
        ctk.CTkLabel(list_label_frame, text="처리 대상 파일:", font=FONT_BOLD).pack(side="left")
        ctk.CTkButton(list_label_frame, text="새로고침", width=80, font=FONT_SMALL,
                      command=self._refresh_file_list).pack(side="right")

        list_frame = ctk.CTkFrame(parent)
        list_frame.pack(fill="both", expand=True, padx=10, pady=(0, 4))

        self._file_listbox = tk.Listbox(list_frame, bg="#2b2b2b", fg="#eeeeee",
                                         selectbackground="#1f6aa5", font=FONT_MONO,
                                         borderwidth=0, highlightthickness=0)
        sb = ctk.CTkScrollbar(list_frame, command=self._file_listbox.yview)
        self._file_listbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._file_listbox.pack(side="left", fill="both", expand=True)

        # --- Progress ---
        prog_frame = ctk.CTkFrame(parent, fg_color="transparent")
        prog_frame.pack(fill="x", padx=10, pady=(4, 2))

        self._progress_bar = ctk.CTkProgressBar(prog_frame, height=14)
        self._progress_bar.pack(fill="x", padx=0, pady=(0, 4))
        self._progress_bar.set(0)

        self._status_label = ctk.CTkLabel(prog_frame, text="대기 중", font=FONT_SMALL,
                                           text_color="#aaaaaa", anchor="w")
        self._status_label.pack(fill="x")

        # --- Log ---
        self._log = ctk.CTkTextbox(parent, height=120, font=FONT_MONO, state="disabled")
        self._log.pack(fill="x", padx=10, pady=(2, 4))

        # --- Start/Stop button ---
        btn_frame = ctk.CTkFrame(parent, fg_color="transparent")
        btn_frame.pack(fill="x", padx=10, pady=(0, 8))

        self._start_btn = ctk.CTkButton(btn_frame, text="▶ 익명화 시작", font=FONT_TITLE,
                                         height=40, command=self._start_processing)
        self._start_btn.pack(side="right", padx=4)

        self._stop_btn = ctk.CTkButton(btn_frame, text="■ 중지", font=FONT_BOLD,
                                        height=40, fg_color="#c0392b", hover_color="#922b21",
                                        command=self._stop_processing, state="disabled")
        self._stop_btn.pack(side="right", padx=4)

    # ==================== 결과 탭 ====================
    def _build_tab_results(self, parent):
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(10, 4))

        ctk.CTkLabel(top, text="실행 선택:", font=FONT_BOLD).pack(side="left")
        self._result_run_var = ctk.StringVar()
        self._result_run_menu = ctk.CTkOptionMenu(top, variable=self._result_run_var,
                                                   values=["(최근 실행 없음)"],
                                                   command=self._on_result_run_select,
                                                   font=FONT_NORMAL, width=350)
        self._result_run_menu.pack(side="left", padx=8)

        ctk.CTkButton(top, text="새로고침", width=80, font=FONT_SMALL,
                      command=self._refresh_result_runs).pack(side="left")

        # Mapping table (canvas-based scrollable)
        self._results_frame = ctk.CTkScrollableFrame(parent, label_text="익명화 매핑 목록")
        self._results_frame.pack(fill="both", expand=True, padx=10, pady=4)

        # Header
        self._build_result_table_header()

        # File detail area
        ctk.CTkLabel(parent, text="파일별 처리 결과", font=FONT_BOLD).pack(anchor="w", padx=12, pady=(4, 2))
        self._file_results_frame = ctk.CTkScrollableFrame(parent, height=200)
        self._file_results_frame.pack(fill="x", padx=10, pady=(0, 8))

    def _build_result_table_header(self):
        hdr = ctk.CTkFrame(self._results_frame, fg_color="#1a3a5c")
        hdr.pack(fill="x", pady=(0, 2))
        for text, w in [("유형", 80), ("원본", 200), ("익명화", 150), ("파일수", 60)]:
            ctk.CTkLabel(hdr, text=text, font=FONT_BOLD, width=w,
                         anchor="center").pack(side="left", padx=4, pady=4)

    # ==================== 이력 탭 ====================
    def _build_tab_history(self, parent):
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(10, 4))

        ctk.CTkLabel(top, text="실행 이력", font=FONT_TITLE).pack(side="left")
        ctk.CTkButton(top, text="새로고침", width=80, font=FONT_SMALL,
                      command=self._refresh_history).pack(side="right")

        # Split: left = run list, right = run detail
        split = ctk.CTkFrame(parent, fg_color="transparent")
        split.pack(fill="both", expand=True, padx=10, pady=4)

        # Left
        left = ctk.CTkFrame(split, width=350)
        left.pack(side="left", fill="y", padx=(0, 6))
        left.pack_propagate(False)

        ctk.CTkLabel(left, text="실행 목록", font=FONT_BOLD).pack(pady=(6, 2))
        self._hist_listbox = tk.Listbox(left, bg="#2b2b2b", fg="#eeeeee",
                                         selectbackground="#1f6aa5", font=FONT_SMALL,
                                         borderwidth=0, highlightthickness=0)
        self._hist_listbox.pack(fill="both", expand=True, padx=4, pady=4)
        self._hist_listbox.bind("<<ListboxSelect>>", self._on_hist_select)

        # Right
        right = ctk.CTkFrame(split)
        right.pack(side="left", fill="both", expand=True)

        ctk.CTkLabel(right, text="실행 상세", font=FONT_BOLD).pack(pady=(6, 2))
        self._hist_detail = ctk.CTkTextbox(right, font=FONT_MONO, state="disabled")
        self._hist_detail.pack(fill="both", expand=True, padx=4, pady=4)

        self._hist_run_ids = []
        self._refresh_history()

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------
    def _browse_input(self):
        folder = filedialog.askdirectory(title="입력 폴더 선택")
        if folder:
            self._in_folder_var.set(folder)
            # auto-set output
            if not self._out_folder_var.get():
                self._out_folder_var.set(str(Path(folder).parent / (Path(folder).name + "_익명화")))
            self._refresh_file_list()

    def _browse_output(self):
        folder = filedialog.askdirectory(title="출력 폴더 선택")
        if folder:
            self._out_folder_var.set(folder)

    def _refresh_file_list(self):
        folder = self._in_folder_var.get()
        self._file_listbox.delete(0, "end")
        if not folder or not Path(folder).exists():
            return
        files = []
        for ext in SUPPORTED_EXTENSIONS:
            files.extend(Path(folder).rglob(f'*{ext}'))
        files = sorted(files)
        for f in files:
            rel = f.relative_to(folder)
            self._file_listbox.insert("end", str(rel))
        self._log_msg(f"파일 {len(files)}개 발견 ({', '.join(SUPPORTED_EXTENSIONS)})")

    def _start_processing(self):
        in_folder = self._in_folder_var.get().strip()
        out_folder = self._out_folder_var.get().strip()

        if not in_folder or not Path(in_folder).exists():
            messagebox.showerror("오류", "입력 폴더를 선택해주세요.")
            return
        if not out_folder:
            messagebox.showerror("오류", "출력 폴더를 선택해주세요.")
            return

        options = {
            'name': self._opt_name.get(),
            'rrn': self._opt_rrn.get(),
            'address': self._opt_address.get(),
            'company': self._opt_company.get(),
        }

        if not any(options.values()):
            messagebox.showerror("오류", "익명화 대상을 하나 이상 선택해주세요.")
            return

        self._running = True
        self._start_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        self._progress_bar.set(0)
        self._log_clear()

        run_id = db.create_run(in_folder, out_folder, options)
        self._current_run_id = run_id

        t = threading.Thread(
            target=self._run_worker,
            args=(in_folder, out_folder, options, run_id),
            daemon=True
        )
        t.start()

    def _stop_processing(self):
        self._running = False
        self._log_msg("⚠ 중지 요청 (현재 파일 완료 후 중단)")

    def _run_worker(self, in_folder, out_folder, options, run_id):
        engine = AnonymizationEngine(options)
        file_results = []

        def progress(current, total, name, phase):
            if not self._running and phase != 'done':
                return
            pct = current / total if total > 0 else 0
            self.after(0, lambda: self._progress_bar.set(pct))
            self.after(0, lambda: self._status_label.configure(text=name))

        def file_done(result):
            file_results.append(result)
            icon = "✓" if result['status'] == 'ok' else "✗"
            msg = f"{icon} {result['filename']} — {result['count']}건 처리"
            if result['status'] == 'error':
                msg += f" [{result.get('error', '')}]"
            self.after(0, lambda m=msg: self._log_msg(m))
            self.after(0, lambda r=result: db.save_file_result(
                run_id, r['filename'], r['path'], r['status'],
                r.get('error'), r.get('replacements')
            ))

        try:
            summary = engine.run(in_folder, out_folder,
                                  progress_cb=progress,
                                  file_done_cb=file_done)

            # Save mapping to DB
            for original, anonymized in summary['mapping'].items():
                etype = summary['type_map'].get(original, '?')
                db.save_mapping(run_id, etype, original, anonymized)

            total_files = len(summary['files'])
            processed = sum(1 for f in summary['files'] if f['status'] == 'ok')
            db.finish_run(run_id, total_files, processed, summary['total_replacements'])

            self._last_results = summary
            msg = f"✅ 완료: {processed}/{total_files}개 파일, 총 {summary['total_replacements']}건 대체"
            self.after(0, lambda m=msg: self._log_msg(m))
            self.after(0, self._on_run_done)
        except Exception as e:
            self.after(0, lambda: self._log_msg(f"❌ 오류: {e}"))
            self.after(0, self._on_run_done)

    def _on_run_done(self):
        self._running = False
        self._start_btn.configure(state="normal")
        self._stop_btn.configure(state="disabled")
        self._progress_bar.set(1)
        self._refresh_result_runs()
        self._refresh_history()
        # Switch to results tab
        if self._last_results:
            self.tabview.set("결과")
            self._show_last_results()

    # ------------------------------------------------------------------
    # Results tab
    # ------------------------------------------------------------------
    def _refresh_result_runs(self):
        runs = db.get_runs(limit=30)
        if not runs:
            self._result_run_menu.configure(values=["(실행 없음)"])
            return
        values = []
        self._result_run_ids = []
        for r in runs:
            dt = r['started_at'][:16].replace('T', ' ')
            label = f"[{r['id']}] {dt} — {r['processed_files']}/{r['total_files']}파일 {r['total_replacements']}건"
            values.append(label)
            self._result_run_ids.append(r['id'])
        self._result_run_menu.configure(values=values)
        self._result_run_var.set(values[0])
        self._on_result_run_select(values[0])

    def _on_result_run_select(self, choice):
        # Find run_id from choice
        idx = None
        for i, v in enumerate(self._result_run_menu.cget("values")):
            if v == choice:
                idx = i
                break
        if idx is None or not hasattr(self, '_result_run_ids'):
            return
        run_id = self._result_run_ids[idx]
        self._load_result_view(run_id)

    def _show_last_results(self):
        if self._current_run_id:
            self._load_result_view(self._current_run_id)

    def _load_result_view(self, run_id):
        run, files, mapping = db.get_run_detail(run_id)

        # Clear mapping table (keep header)
        for w in self._results_frame.winfo_children():
            w.destroy()
        self._build_result_table_header()

        # Group: type color
        type_colors = {'name': '#2ecc71', 'rrn': '#e74c3c', 'address': '#3498db', 'company': '#f39c12', '?': '#95a5a6'}

        for row in mapping:
            fg = type_colors.get(row['entity_type'], '#eeeeee')
            r = ctk.CTkFrame(self._results_frame, fg_color="#1e1e2e")
            r.pack(fill="x", pady=1)
            type_label = {'name': '이름', 'rrn': '주민번호', 'address': '주소', 'company': '법인/업체'}.get(row['entity_type'], row['entity_type'])
            ctk.CTkLabel(r, text=type_label, width=80, font=FONT_NORMAL,
                         text_color=fg, anchor="center").pack(side="left", padx=4, pady=3)
            ctk.CTkLabel(r, text=row['original'], width=200, font=FONT_MONO,
                         anchor="w", text_color="#eeeeee").pack(side="left", padx=4, pady=3)
            ctk.CTkLabel(r, text=row['anonymized'], width=150, font=FONT_MONO,
                         anchor="w", text_color=fg).pack(side="left", padx=4, pady=3)

        # File detail
        for w in self._file_results_frame.winfo_children():
            w.destroy()

        hdr = ctk.CTkFrame(self._file_results_frame, fg_color="#1a3a5c")
        hdr.pack(fill="x", pady=(0, 2))
        for text, w in [("파일명", 300), ("상태", 60), ("대체건수", 80), ("비고", 300)]:
            ctk.CTkLabel(hdr, text=text, font=FONT_BOLD, width=w,
                         anchor="center").pack(side="left", padx=4, pady=3)

        for f in files:
            import json as _json
            reps = []
            if f['replacements']:
                try:
                    reps = _json.loads(f['replacements'])
                except Exception:
                    pass
            count = sum(r.get('count', 0) for r in reps)
            status_color = '#2ecc71' if f['status'] == 'ok' else '#e74c3c'
            row = ctk.CTkFrame(self._file_results_frame, fg_color="#1e1e2e")
            row.pack(fill="x", pady=1)
            ctk.CTkLabel(row, text=f['filename'], width=300, font=FONT_SMALL,
                         anchor="w").pack(side="left", padx=4, pady=2)
            ctk.CTkLabel(row, text=f['status'], width=60, font=FONT_SMALL,
                         text_color=status_color, anchor="center").pack(side="left", padx=4)
            ctk.CTkLabel(row, text=str(count), width=80, font=FONT_MONO,
                         anchor="center").pack(side="left", padx=4)
            note = f['error_msg'] or ''
            ctk.CTkLabel(row, text=note, width=300, font=FONT_SMALL,
                         anchor="w", text_color="#aaaaaa").pack(side="left", padx=4)

    # ------------------------------------------------------------------
    # History tab
    # ------------------------------------------------------------------
    def _refresh_history(self):
        runs = db.get_runs(limit=100)
        self._hist_listbox.delete(0, "end")
        self._hist_run_ids = []
        for r in runs:
            dt = r['started_at'][:16].replace('T', ' ')
            status_icon = "✓" if r['status'] == 'done' else "⏳"
            label = f"{status_icon} [{r['id']}] {dt} {r['processed_files']}파일 {r['total_replacements']}건"
            self._hist_listbox.insert("end", label)
            self._hist_run_ids.append(r['id'])

    def _on_hist_select(self, event):
        sel = self._hist_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self._hist_run_ids):
            return
        run_id = self._hist_run_ids[idx]
        run, files, mapping = db.get_run_detail(run_id)

        lines = []
        lines.append(f"=== 실행 #{run['id']} ===")
        lines.append(f"시작: {run['started_at']}")
        lines.append(f"완료: {run['finished_at'] or '미완료'}")
        lines.append(f"입력: {run['input_folder']}")
        lines.append(f"출력: {run['output_folder']}")
        lines.append(f"파일: {run['processed_files']}/{run['total_files']}")
        lines.append(f"총 대체: {run['total_replacements']}건")
        try:
            opts = json.loads(run['options'] or '{}')
            lines.append(f"옵션: {opts}")
        except Exception:
            pass
        lines.append("")
        lines.append("--- 익명화 매핑 ---")
        for m in mapping:
            type_label = {'name': '이름', 'rrn': '주민번호', 'address': '주소', 'company': '법인/업체'}.get(m['entity_type'], m['entity_type'])
            lines.append(f"  [{type_label}] {m['original']} → {m['anonymized']}")
        lines.append("")
        lines.append("--- 파일별 결과 ---")
        for f in files:
            import json as _json
            reps = []
            try:
                reps = _json.loads(f['replacements'] or '[]')
            except Exception:
                pass
            count = sum(r.get('count', 0) for r in reps)
            lines.append(f"  {'✓' if f['status']=='ok' else '✗'} {f['filename']} ({count}건)")
            if f['error_msg']:
                lines.append(f"      오류: {f['error_msg']}")

        text = "\n".join(lines)
        self._hist_detail.configure(state="normal")
        self._hist_detail.delete("1.0", "end")
        self._hist_detail.insert("end", text)
        self._hist_detail.configure(state="disabled")

    # ------------------------------------------------------------------
    # Log helpers
    # ------------------------------------------------------------------
    def _log_msg(self, msg: str):
        self._log.configure(state="normal")
        self._log.insert("end", f"{msg}\n")
        self._log.see("end")
        self._log.configure(state="disabled")

    def _log_clear(self):
        self._log.configure(state="normal")
        self._log.delete("1.0", "end")
        self._log.configure(state="disabled")
