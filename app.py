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
import userdict
from writers import write_file, plan_outputs
from engine import AnonymizationEngine, folder_conflict
from review import ReviewDialog
from readers import SUPPORTED_EXTENSIONS


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

FONT_NORMAL = ("Malgun Gothic", 12)
FONT_BOLD = ("Malgun Gothic", 12, "bold")
FONT_TITLE = ("Malgun Gothic", 14, "bold")
FONT_SMALL = ("Malgun Gothic", 10)
FONT_MONO = ("Consolas", 11)

TYPE_LABELS = {
    'name': '이름', 'rrn': '주민번호', 'address': '주소', 'company': '법인/업체',
    'phone': '전화번호', 'email': '이메일', 'account': '계좌번호', 'bizno': '사업자번호', 'car': '차량번호',
    'court': '법원명', 'agency': '수사기관', 'caseno': '사건번호',
    'birth': '생년월일', 'idno': '여권·면허',
}
TYPE_COLORS = {
    'name': '#2ecc71', 'rrn': '#e74c3c', 'address': '#3498db', 'company': '#f39c12',
    'phone': '#1abc9c', 'email': '#9b59b6', 'account': '#e67e22', 'bizno': '#f1c40f', 'car': '#7f8c8d',
    'court': '#5dade2', 'agency': '#48c9b0', 'caseno': '#d98880',
    'birth': '#af7ac5', 'idno': '#cd6155',
    '?': '#95a5a6',
}


class RenamekorApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        db.init_db()

        self.title("개인정보 익명화 도구 v1.4")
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
        self.tabview.add("사용자 사전")

        self._build_tab_process(self.tabview.tab("처리"))
        self._build_tab_results(self.tabview.tab("결과"))
        self._build_tab_history(self.tabview.tab("이력"))
        self._build_tab_userdict(self.tabview.tab("사용자 사전"))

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

        opt2 = ctk.CTkFrame(parent, fg_color="transparent")
        opt2.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(opt2, text="추가 항목:", font=FONT_BOLD).pack(side="left", padx=(0, 8))
        self._opt_extra = {}
        opt3 = ctk.CTkFrame(parent, fg_color="transparent")
        opt3.pack(fill="x", padx=10, pady=(0, 6))
        for row, key, label in [(opt2, 'phone', '전화번호'), (opt2, 'email', '이메일'), (opt2, 'account', '계좌번호'),
                                (opt2, 'bizno', '사업자번호'), (opt2, 'car', '차량번호'),
                                (opt3, 'court', '법원명'), (opt3, 'agency', '수사기관'), (opt3, 'caseno', '사건번호'),
                                (opt3, 'birth', '생년월일'), (opt3, 'idno', '여권·면허')]:
            var = ctk.BooleanVar(value=True)
            self._opt_extra[key] = var
            ctk.CTkCheckBox(row, text=label, variable=var, font=FONT_NORMAL).pack(side="left", padx=8)
        self._opt_bare_name = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opt3, text="반복되는 이름 후보는 미리 선택", variable=self._opt_bare_name,
                        font=FONT_NORMAL).pack(side="left", padx=(20, 8))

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

        self._start_btn = ctk.CTkButton(btn_frame, text="▶ 스캔 후 검토", font=FONT_TITLE,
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
        ctk.CTkButton(top, text="로그 파일 저장", width=110, font=FONT_SMALL,
                      command=self._save_log_dialog).pack(side="right", padx=(4, 0))
        ctk.CTkButton(top, text="로그 클립보드 복사", width=130, font=FONT_SMALL,
                      command=self._copy_log).pack(side="right", padx=4)

        ctk.CTkButton(top, text="모두 접기", width=80, font=FONT_SMALL,
                      command=lambda: self._set_all_groups(False)).pack(side="right", padx=(4, 0))
        ctk.CTkButton(top, text="모두 펼치기", width=80, font=FONT_SMALL,
                      command=lambda: self._set_all_groups(True)).pack(side="right", padx=4)

        apply_row = ctk.CTkFrame(parent, fg_color="transparent")
        apply_row.pack(fill="x", padx=10, pady=(2, 0))
        ctk.CTkButton(apply_row, text="✔ 변경 적용 (출력 파일 재생성)", width=210, font=FONT_BOLD,
                      fg_color="#27ae60", hover_color="#1e8449",
                      command=self._apply_reverts).pack(side="left")
        ctk.CTkLabel(apply_row, text="체크 해제 = 해당 파일에서 그 단어 치환을 취소(원복). 다시 체크하면 재적용됩니다.",
                     font=FONT_SMALL, text_color="#aaaaaa").pack(side="left", padx=10)

        self._result_summary = ctk.CTkLabel(parent, text="", font=FONT_SMALL, text_color="#aaaaaa", anchor="w")
        self._result_summary.pack(fill="x", padx=12)

        # 파일명 단위로 그루핑된 결과 (스크롤)
        self._results_frame = ctk.CTkScrollableFrame(parent, label_text="파일별 익명화 결과 (파일명을 클릭하면 접기/펼치기)")
        self._results_frame.pack(fill="both", expand=True, padx=10, pady=(4, 8))
        self._groups = []   # [(body_frame, arrow_label, header_text)]

    def _set_all_groups(self, expand: bool):
        for body, arrow, _ in self._groups:
            body.pack_forget()
            if expand:
                body.pack(fill="x", padx=(24, 4), pady=(0, 4))
            arrow.configure(text="▼" if expand else "▶")

    def _toggle_group(self, body, arrow):
        if body.winfo_manager():
            body.pack_forget()
            arrow.configure(text="▶")
        else:
            body.pack(fill="x", padx=(24, 4), pady=(0, 4))
            arrow.configure(text="▼")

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
    # ==================== 사용자 사전 탭 ====================
    def _build_tab_userdict(self, parent):
        self._ud = userdict.load()
        ctk.CTkLabel(parent, text="사전은 저장 즉시 반영되며 다음 실행부터 적용됩니다.",
                     font=FONT_SMALL, text_color="#aaaaaa").pack(anchor="w", padx=12, pady=(10, 0))
        cols = ctk.CTkFrame(parent, fg_color="transparent")
        cols.pack(fill="both", expand=True, padx=8, pady=8)

        # --- 항상 치환 ---
        left = ctk.CTkFrame(cols)
        left.pack(side="left", fill="both", expand=True, padx=(0, 4))
        ctk.CTkLabel(left, text="항상 치환할 단어", font=FONT_BOLD).pack(anchor="w", padx=10, pady=(8, 4))
        row = ctk.CTkFrame(left, fg_color="transparent")
        row.pack(fill="x", padx=10)
        self._ud_inc_entry = ctk.CTkEntry(row, font=FONT_NORMAL, placeholder_text="단어 입력")
        self._ud_inc_entry.pack(side="left", fill="x", expand=True)
        self._ud_type_var = ctk.StringVar(value=TYPE_LABELS['name'])
        ctk.CTkOptionMenu(row, variable=self._ud_type_var, values=list(TYPE_LABELS.values()),
                          width=110, font=FONT_NORMAL).pack(side="left", padx=4)
        ctk.CTkButton(row, text="추가", width=60, font=FONT_NORMAL,
                      command=self._ud_add_include).pack(side="left")
        self._ud_inc_list = tk.Listbox(left, bg="#2b2b2b", fg="#eeeeee", selectbackground="#1f6aa5",
                                       font=FONT_MONO, borderwidth=0, highlightthickness=0)
        self._ud_inc_list.pack(fill="both", expand=True, padx=10, pady=6)
        ctk.CTkButton(left, text="선택 삭제", width=90, font=FONT_NORMAL, fg_color="#c0392b",
                      hover_color="#922b21", command=self._ud_del_include).pack(anchor="e", padx=10, pady=(0, 8))

        # --- 제외 ---
        right = ctk.CTkFrame(cols)
        right.pack(side="left", fill="both", expand=True, padx=(4, 0))
        ctk.CTkLabel(right, text="치환에서 제외할 단어 (오탐 방지)", font=FONT_BOLD).pack(anchor="w", padx=10, pady=(8, 4))
        row2 = ctk.CTkFrame(right, fg_color="transparent")
        row2.pack(fill="x", padx=10)
        self._ud_exc_entry = ctk.CTkEntry(row2, font=FONT_NORMAL, placeholder_text="단어 입력")
        self._ud_exc_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(row2, text="추가", width=60, font=FONT_NORMAL,
                      command=self._ud_add_exclude).pack(side="left", padx=(4, 0))
        self._ud_exc_list = tk.Listbox(right, bg="#2b2b2b", fg="#eeeeee", selectbackground="#1f6aa5",
                                       font=FONT_MONO, borderwidth=0, highlightthickness=0)
        self._ud_exc_list.pack(fill="both", expand=True, padx=10, pady=6)
        ctk.CTkButton(right, text="선택 삭제", width=90, font=FONT_NORMAL, fg_color="#c0392b",
                      hover_color="#922b21", command=self._ud_del_exclude).pack(anchor="e", padx=10, pady=(0, 8))
        self._ud_refresh()

    def _ud_refresh(self):
        self._ud_inc_list.delete(0, "end")
        for it in self._ud['include']:
            self._ud_inc_list.insert("end", f"[{TYPE_LABELS.get(it['type'], it['type'])}] {it['word']}")
        self._ud_exc_list.delete(0, "end")
        for w in self._ud['exclude']:
            self._ud_exc_list.insert("end", w)

    def _ud_add_include(self):
        word = self._ud_inc_entry.get().strip()
        if not word:
            return
        etype = next((k for k, v in TYPE_LABELS.items() if v == self._ud_type_var.get()), 'name')
        if not any(i['word'] == word for i in self._ud['include']):
            self._ud['include'].append({'word': word, 'type': etype})
            userdict.save(self._ud)
        self._ud_inc_entry.delete(0, "end")
        self._ud_refresh()

    def _ud_del_include(self):
        for idx in sorted(self._ud_inc_list.curselection(), reverse=True):
            del self._ud['include'][idx]
        userdict.save(self._ud)
        self._ud_refresh()

    def _ud_add_exclude(self):
        word = self._ud_exc_entry.get().strip()
        if word and word not in self._ud['exclude']:
            self._ud['exclude'].append(word)
            userdict.save(self._ud)
        self._ud_exc_entry.delete(0, "end")
        self._ud_refresh()

    def _ud_del_exclude(self):
        for idx in sorted(self._ud_exc_list.curselection(), reverse=True):
            del self._ud['exclude'][idx]
        userdict.save(self._ud)
        self._ud_refresh()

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
        if folder_conflict(in_folder, out_folder):
            messagebox.showerror("오류", "입력 폴더와 출력 폴더는 서로 같거나 포함 관계일 수 없습니다.")
            return

        options = {
            'name': self._opt_name.get(),
            'rrn': self._opt_rrn.get(),
            'address': self._opt_address.get(),
            'company': self._opt_company.get(),
            **{k: v.get() for k, v in self._opt_extra.items()},
            'bare_name': self._opt_bare_name.get(),
        }

        if not any(options.values()):
            messagebox.showerror("오류", "익명화 대상을 하나 이상 선택해주세요.")
            return

        self._running = True
        self._start_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        self._progress_bar.set(0)
        self._log_clear()

        ud = userdict.load()
        engine = AnonymizationEngine({**options,
                                      'user_include': ud['include'],
                                      'user_exclude': ud['exclude']})
        threading.Thread(target=self._scan_worker,
                         args=(engine, in_folder, out_folder, options), daemon=True).start()

    def _stop_processing(self):
        self._running = False
        self._log_msg("⚠ 중지 요청 (현재 파일 완료 후 중단)")

    def _progress(self, current, total, name, phase):
        if not self._running and phase != 'done':
            return
        pct = current / total if total > 0 else 0
        self.after(0, lambda: self._progress_bar.set(pct))
        self.after(0, lambda: self._status_label.configure(text=name))

    # 1단계: 스캔
    def _scan_worker(self, engine, in_folder, out_folder, options):
        try:
            items = engine.scan(in_folder, out_folder, progress_cb=self._progress)
            self.after(0, lambda: self._open_review(engine, items, in_folder, out_folder, options))
        except Exception as e:
            self.after(0, lambda m=f"❌ 오류: {e}": self._abort(m))

    def _open_review(self, engine, items, in_folder, out_folder, options):
        if not engine._files:
            self._abort("처리할 파일이 없습니다.")
            return
        for path, err in engine._scan_errors.items():
            self._log_msg(f"✗ 읽기 실패: {Path(path).name} [{err}]")
        self._status_label.configure(text="검토 대기 중")
        self._review = ReviewDialog(
            self, items, engine.describe, TYPE_LABELS,
            on_confirm=lambda chosen: self._start_write(engine, chosen, in_folder, out_folder, options),
            on_cancel=lambda: self._abort("취소했습니다. 출력 파일은 만들지 않았습니다."))

    def _abort(self, msg):
        self._running = False
        self._start_btn.configure(state="normal")
        self._stop_btn.configure(state="disabled")
        self._progress_bar.set(0)
        self._status_label.configure(text="대기 중")
        self._log_msg(msg)

    # 2단계: 검토에서 고른 항목으로 처리
    def _start_write(self, engine, chosen, in_folder, out_folder, options):
        engine.select(chosen)
        self._running = True
        run_id = db.create_run(in_folder, out_folder, options)
        self._current_run_id = run_id
        threading.Thread(target=self._write_worker,
                         args=(engine, out_folder, run_id), daemon=True).start()

    def _write_worker(self, engine, out_folder, run_id):
        def file_done(result):
            icon = "✓" if result['status'] == 'ok' else "✗"
            msg = f"{icon} {result['filename']} — {result['count']}건 처리"
            if result['status'] == 'error':
                msg += f" [{result.get('error', '')}]"
            elif result['output'].endswith('.txt'):
                msg += " (텍스트본만 생성)"
            self.after(0, lambda m=msg: self._log_msg(m))
            self.after(0, lambda r=result: db.save_file_result(
                run_id, r['filename'], r['path'], r['status'],
                r.get('error'), r.get('replacements')
            ))

        try:
            summary = engine.process(out_folder, progress_cb=self._progress, file_done_cb=file_done)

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
            self.after(0, lambda m=f"❌ 오류: {e}": self._log_msg(m))
            self.after(0, self._on_run_done)

    def _on_run_done(self):
        self._running = False
        self._start_btn.configure(state="normal")
        self._stop_btn.configure(state="disabled")
        self._progress_bar.set(1)
        self._refresh_result_runs()
        self._refresh_history()
        if self._current_run_id:
            self._auto_save_log(self._current_run_id)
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

    # ------------------------------------------------------------------
    # 로그 (추출단어 → 변경단어 쌍)
    # ------------------------------------------------------------------
    LOG_DIR = Path.home() / ".renamekor" / "logs"

    def _build_log_text(self, run_id) -> str:
        run, files, mapping = db.get_run_detail(run_id)
        cancelled = db.get_cancellations(run_id)
        counts, where, reverted = {}, {}, {}
        for f in files:
            try:
                reps = json.loads(f['replacements'] or '[]')
            except Exception:
                reps = []
            for r in reps:
                o = r.get('original')
                if (f['file_path'], o) in cancelled:
                    reverted.setdefault(o, []).append(f['filename'])
                    continue
                counts[o] = counts.get(o, 0) + r.get('count', 0)
                where.setdefault(o, []).append(f['filename'])

        lines = [
            "# renamekor 익명화 로그",
            f"# 실행번호: {run['id']}",
            f"# 시작: {run['started_at']}",
            f"# 입력 폴더: {run['input_folder']}",
            f"# 출력 폴더: {run['output_folder']}",
            f"# 파일: {run['processed_files']}/{run['total_files']}  총 치환: {run['total_replacements']}건",
            "# ※ 이 로그에는 원본 개인정보(추출단어)가 그대로 들어 있습니다. 전달·보관에 주의하세요.",
            "#",
            "유형\t추출단어\t변경단어\t건수\t파일\t원복된 파일",
        ]
        for m in mapping:
            o = m['original']
            files_txt = "; ".join(dict.fromkeys(where.get(o, [])))
            lines.append("\t".join([
                TYPE_LABELS.get(m['entity_type'], m['entity_type']),
                o, m['anonymized'], str(counts.get(o, 0)), files_txt,
                "; ".join(dict.fromkeys(reverted.get(o, []))),
            ]))
        errs = [f for f in files if f['status'] != 'ok']
        if errs:
            lines += ["", "# 오류 파일"]
            lines += [f"{f['filename']}\t{f['error_msg'] or ''}" for f in errs]
        return "\n".join(lines) + "\n"

    def _write_log_file(self, run_id, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self._build_log_text(run_id), encoding="utf-8-sig")
        return path

    def _auto_save_log(self, run_id):
        try:
            name = f"renamekor_run{run_id}_{datetime.now():%Y%m%d_%H%M%S}.log"
            p = self._write_log_file(run_id, self.LOG_DIR / name)
            self._log_msg(f"📝 로그 저장: {p}")
        except Exception as e:
            self._log_msg(f"⚠ 로그 저장 실패: {e}")

    def _save_log_dialog(self):
        run_id = getattr(self, '_viewed_run_id', None)
        if not run_id:
            messagebox.showinfo("로그", "저장할 실행 결과가 없습니다.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".log", initialdir=str(self.LOG_DIR) if self.LOG_DIR.exists() else None,
            initialfile=f"renamekor_run{run_id}.log",
            filetypes=[("로그 파일", "*.log"), ("텍스트", "*.txt"), ("모든 파일", "*.*")])
        if path:
            self._write_log_file(run_id, Path(path))
            messagebox.showinfo("로그", f"저장했습니다.\n{path}")

    def _copy_log(self):
        run_id = getattr(self, '_viewed_run_id', None)
        if not run_id:
            messagebox.showinfo("로그", "복사할 실행 결과가 없습니다.")
            return
        self.clipboard_clear()
        self.clipboard_append(self._build_log_text(run_id))
        self.update()
        messagebox.showinfo("로그", "클립보드에 복사했습니다.")

    # ------------------------------------------------------------------
    # 치환 취소(원복)
    # ------------------------------------------------------------------
    def _toggle_word_everywhere(self, original, var):
        """한 줄의 상태를 기준으로, 같은 단어를 모든 파일에서 같은 상태로 맞춘다."""
        for (path, o), v in self._chk.items():
            if o == original:
                v.set(var.get())

    def _apply_reverts(self):
        run_id = getattr(self, '_viewed_run_id', None)
        if not run_id or not getattr(self, '_chk', None):
            return
        desired = {k for k, v in self._chk.items() if not v.get()}
        saved = self._saved_cancel
        if desired == saved:
            messagebox.showinfo("변경 적용", "변경된 항목이 없습니다.")
            return
        changed_files = {p for p, _ in (desired ^ saved)}
        if not messagebox.askyesno(
                "변경 적용",
                f"{len(changed_files)}개 파일의 출력본을 다시 생성합니다.\n"
                "(원본은 건드리지 않고, 출력 폴더의 해당 파일만 덮어씁니다.)\n계속할까요?"):
            return

        run, files, mapping = db.get_run_detail(run_id)
        full_map = {m['original']: m['anonymized'] for m in mapping}
        plan = plan_outputs([f['file_path'] for f in files], full_map)
        new_saved = set(saved)
        errors, done = [], 0
        self.configure(cursor="watch"); self.update_idletasks()
        try:
            for f in files:
                p = f['file_path']
                if p not in changed_files or f['status'] != 'ok':
                    continue
                src = Path(run['input_folder']) / p
                out = Path(run['output_folder']) / plan[p]
                file_map = {o: an for o, an in full_map.items() if (p, o) not in desired}
                try:
                    write_file(str(src), str(out), file_map)
                    # 이 파일의 취소 상태를 확정
                    new_saved = {k for k in new_saved if k[0] != p} | {k for k in desired if k[0] == p}
                    done += 1
                except Exception as e:
                    errors.append(f"{f['filename']}: {e}")
        finally:
            self.configure(cursor="")
        db.set_cancellations(run_id, new_saved)

        newly = {o for (_, o) in (new_saved - saved)}
        self._load_result_view(run_id)
        msg = f"{done}개 파일을 다시 생성했습니다."
        if errors:
            msg += "\n\n[실패]\n" + "\n".join(errors[:5])
        messagebox.showinfo("변경 적용", msg)

        if newly:
            ud = userdict.load()
            add = [w for w in sorted(newly) if w not in ud['exclude']]
            if add and messagebox.askyesno(
                    "사용자 사전",
                    f"원복한 단어 {len(add)}개를 '치환 제외' 사전에 추가할까요?\n"
                    "추가하면 다음 실행부터 이 단어는 치환되지 않습니다.\n\n"
                    + ", ".join(add[:10]) + (" ..." if len(add) > 10 else "")):
                ud['exclude'].extend(add)
                userdict.save(ud)
                self._ud = ud
                self._ud_refresh()

    def _load_result_view(self, run_id):
        self._viewed_run_id = run_id
        run, files, mapping = db.get_run_detail(run_id)
        type_of = {m['original']: m['entity_type'] for m in mapping}
        self._saved_cancel = db.get_cancellations(run_id)
        self._chk = {}          # (file_path, original) -> BooleanVar (True = 치환 적용)

        for w in self._results_frame.winfo_children():
            w.destroy()
        self._groups = []

        n_ok = sum(1 for f in files if f['status'] == 'ok')
        n_hit = 0
        total = 0

        for f in files:
            try:
                reps = json.loads(f['replacements'] or '[]')
            except Exception:
                reps = []
            reps = sorted(reps, key=lambda r: (r.get('type', '?'), r.get('original', '')))
            count = sum(r.get('count', 0) for r in reps if (f['file_path'], r.get('original')) not in self._saved_cancel)
            total += count
            n_hit += 1 if reps else 0
            failed = f['status'] != 'ok'

            card = ctk.CTkFrame(self._results_frame, fg_color="#1e1e2e")
            card.pack(fill="x", pady=3)

            head = ctk.CTkFrame(card, fg_color="#1a3a5c", cursor="hand2")
            head.pack(fill="x")
            arrow = ctk.CTkLabel(head, text="▼" if reps else "·", width=20, font=FONT_BOLD)
            arrow.pack(side="left", padx=(6, 2), pady=4)
            name = ctk.CTkLabel(head, text=f['filename'], font=FONT_BOLD, anchor="w")
            name.pack(side="left", padx=4, fill="x", expand=True)
            if failed:
                badge, color = "오류", "#e74c3c"
            elif reps:
                badge, color = f"{len(reps)}종 · {count}건", "#2ecc71"
            else:
                badge, color = "탐지 없음", "#95a5a6"
            ctk.CTkLabel(head, text=badge, font=FONT_SMALL, text_color=color).pack(side="right", padx=10)

            body = ctk.CTkFrame(card, fg_color="transparent")
            if failed:
                ctk.CTkLabel(body, text=f['error_msg'] or '', font=FONT_SMALL, text_color="#e74c3c",
                             anchor="w", wraplength=800, justify="left").pack(fill="x", padx=8, pady=4)
            for r in reps:
                etype = r.get('type') or type_of.get(r.get('original'), '?')
                fg = TYPE_COLORS.get(etype, '#eeeeee')
                line = ctk.CTkFrame(body, fg_color="transparent")
                line.pack(fill="x")
                key = (f['file_path'], r.get('original', ''))
                var = ctk.BooleanVar(value=key not in self._saved_cancel)
                self._chk[key] = var
                ctk.CTkCheckBox(line, text="", variable=var, width=24, checkbox_width=18,
                                checkbox_height=18).pack(side="left", padx=(4, 0))
                ctk.CTkButton(line, text="전체", width=40, height=20, font=FONT_SMALL, fg_color="#444",
                              hover_color="#666",
                              command=lambda o=key[1], v=var: self._toggle_word_everywhere(o, v)
                              ).pack(side="left", padx=2)
                ctk.CTkLabel(line, text=TYPE_LABELS.get(etype, etype), width=80, font=FONT_SMALL,
                             text_color=fg, anchor="w").pack(side="left", padx=4)
                ctk.CTkLabel(line, text=r.get('original', ''), width=260, font=FONT_MONO,
                             anchor="w", text_color="#eeeeee").pack(side="left", padx=4)
                ctk.CTkLabel(line, text="→", width=20, font=FONT_MONO).pack(side="left")
                ctk.CTkLabel(line, text=r.get('anonymized', ''), width=140, font=FONT_MONO,
                             anchor="w", text_color=fg).pack(side="left", padx=4)
                ctk.CTkLabel(line, text=f"{r.get('count', 0)}건", width=60, font=FONT_SMALL,
                             text_color="#aaaaaa", anchor="e").pack(side="left", padx=4)
                if key in self._saved_cancel:
                    ctk.CTkLabel(line, text="원복됨", font=FONT_SMALL, text_color="#e67e22").pack(side="left", padx=4)

            if reps or failed:
                body.pack(fill="x", padx=(24, 4), pady=(0, 4))
                self._groups.append((body, arrow, f['filename']))
                for wdg in (head, arrow, name):
                    wdg.bind("<Button-1>", lambda _e, b=body, ar=arrow: self._toggle_group(b, ar))

        self._result_summary.configure(
            text=f"실행 #{run_id} — 파일 {len(files)}개 (성공 {n_ok}, 탐지 {n_hit}개 파일), 총 {total}건 치환"
                 f" · 고유 항목 {len(mapping)}개")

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
            type_label = TYPE_LABELS.get(m['entity_type'], m['entity_type'])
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
