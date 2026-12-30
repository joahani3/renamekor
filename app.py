"""Main application window."""
import threading
import filecmp
import json
import os
from pathlib import Path
from datetime import datetime
import customtkinter as ctk
from tkinter import filedialog, messagebox
import tkinter as tk

import database as db
import ner
import theme
import userdict
from theme import FONT_NORMAL, FONT_BOLD, FONT_TITLE, FONT_SMALL
from writers import write_file, text_output_path
from engine import AnonymizationEngine, folder_problem
from readers import SUPPORTED_EXTENSIONS


# [화면 구성] 탭 4개: 처리 · 결과 · 이력 · 사용자 사전
# [찾는 법] 화면 만들기 _build_* / 실행 _start_processing → _run_worker / 결과 _load_result_view /
#           원복 _apply_reverts / 로그 _build_log_text
# 색·글꼴은 theme.py
theme.apply()

# [수정] 유형 코드 → 화면 이름. 새 항목을 추가하면 여기에 넣는다.
TYPE_LABELS = {
    'name': '이름', 'rrn': '주민번호', 'address': '주소', 'company': '법인/업체',
    'phone': '전화번호', 'email': '이메일', 'account': '계좌번호', 'bizno': '사업자번호', 'car': '차량번호', 'birth': '생년월일', 'idno': '여권·면허번호', 'stamp': '출력자 ID',
}
OPTION_LABELS = {**TYPE_LABELS, 'rrn': '주민등록번호', 'company': '법인/업체명', 'bare_name': '라벨 없는 이름 추정', 'ner': 'AI 이름 인식'}


# 결과 카드의 경고 판단용
def output_state(run, rel_path):
    """(텍스트로만 저장됐는지, 출력 폴더에 원본과 똑같은 복사본이 남아 있는지)"""
    src = Path(run['input_folder']) / rel_path
    out = Path(run['output_folder']) / rel_path
    text_only = text_output_path(out).exists() and (out.suffix.lower() == '.hwp' or not out.exists())
    try:
        leftover = src.resolve() != out.resolve() and filecmp.cmp(src, out, shallow=False)
    except OSError:
        leftover = False
    return text_only, leftover


# 주 창
class RenamekorApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        db.init_db()

        # [수정] 창 제목의 버전 표시 (지금은 v1.3 으로 남아 있다)
        self.title("개인정보 익명화 도구 v1.3")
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
    # 탭 만들기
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
        self._refresh_result_runs()

    # ==================== 처리 탭 ====================
    # 처리 탭: 폴더 선택, 가릴 항목 체크, 파일 목록, 진행 막대, 시작 버튼
    def _build_tab_process(self, parent):
        # --- Folder row ---
        folder_frame = ctk.CTkFrame(parent, fg_color="transparent")
        folder_frame.pack(fill="x", padx=10, pady=(10, 4))

        ctk.CTkLabel(folder_frame, text="입력 폴더:", font=FONT_BOLD, width=80).pack(side="left")
        self._in_folder_var = ctk.StringVar(value="")
        ctk.CTkEntry(folder_frame, textvariable=self._in_folder_var, font=FONT_NORMAL,
                     width=500).pack(side="left", padx=4, fill="x", expand=True)
        ctk.CTkButton(folder_frame, text="찾아보기", width=80, font=FONT_NORMAL,
                      command=self._browse_input, **theme.SECONDARY).pack(side="left", padx=4)

        out_frame = ctk.CTkFrame(parent, fg_color="transparent")
        out_frame.pack(fill="x", padx=10, pady=4)

        ctk.CTkLabel(out_frame, text="출력 폴더:", font=FONT_BOLD, width=80).pack(side="left")
        self._out_folder_var = ctk.StringVar(value="")
        ctk.CTkEntry(out_frame, textvariable=self._out_folder_var, font=FONT_NORMAL,
                     width=500).pack(side="left", padx=4, fill="x", expand=True)
        ctk.CTkButton(out_frame, text="찾아보기", width=80, font=FONT_NORMAL,
                      command=self._browse_output, **theme.SECONDARY).pack(side="left", padx=4)

        # --- Options ---
        opt = ctk.CTkFrame(parent, fg_color="transparent")
        opt.pack(fill="x", padx=10, pady=6)
        ctk.CTkLabel(opt, text="가릴 항목:", font=FONT_BOLD, width=80).grid(row=0, column=0, sticky="n")
        self._opt_name = ctk.BooleanVar(value=True)
        self._opt_rrn = ctk.BooleanVar(value=True)
        self._opt_address = ctk.BooleanVar(value=True)
        self._opt_company = ctk.BooleanVar(value=True)
        self._opt_extra = {k: ctk.BooleanVar(value=True)
                           for k in ('phone', 'email', 'account', 'bizno', 'car')}
        # [수정] 체크박스는 이 목록에 있는 항목만 나온다. 생년월일(birth)·여권면허(idno)는
        # 체크박스가 없어 항상 켜져 있다. 추가하려면 위 self._opt_extra 의 키 목록에 넣는다(한 줄 5개).
        boxes = {'name': self._opt_name, 'rrn': self._opt_rrn, 'address': self._opt_address,
                 'company': self._opt_company, **self._opt_extra}
        for i, (key, var) in enumerate(boxes.items()):
            ctk.CTkCheckBox(opt, text=OPTION_LABELS[key], variable=var, font=FONT_NORMAL, width=130,
                            checkbox_width=18, checkbox_height=18
                            ).grid(row=i // 5, column=i % 5 + 1, sticky="w", padx=4, pady=3)
        self._opt_bare_name = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opt, text="라벨 없는 이름도 추정 (잘못 가릴 수 있음)", variable=self._opt_bare_name,
                        font=FONT_NORMAL, checkbox_width=18, checkbox_height=18
                        ).grid(row=2, column=1, columnspan=3, sticky="w", padx=4, pady=3)
        self._opt_ner = ctk.BooleanVar(value=ner.available())
        ctk.CTkCheckBox(opt, text="AI로 이름 더 찾기 (내 PC에서 실행)" if ner.available() else "AI 이름 인식 (모델 없음)",
                        variable=self._opt_ner, state="normal" if ner.available() else "disabled",
                        font=FONT_NORMAL, checkbox_width=18, checkbox_height=18
                        ).grid(row=2, column=4, columnspan=2, sticky="w", padx=4, pady=3)

        # 아래쪽 영역을 먼저 배치해 창이 작아져도 시작 버튼이 밀려나지 않게 한다
        # --- Start/Stop button ---
        btn_frame = ctk.CTkFrame(parent, fg_color="transparent")
        btn_frame.pack(side="bottom", fill="x", padx=10, pady=(0, 8))

        self._start_btn = ctk.CTkButton(btn_frame, text="익명화 시작", font=FONT_TITLE, width=160,
                                        height=38, command=self._start_processing)
        self._start_btn.pack(side="right", padx=(8, 0))
        self._stop_btn = ctk.CTkButton(btn_frame, text="중지", font=FONT_BOLD, width=90, height=38,
                                       command=self._stop_processing, state="disabled", **theme.DANGER)
        self._stop_btn.pack(side="right")
        self._status_label = ctk.CTkLabel(btn_frame, text="대기 중", font=FONT_SMALL,
                                          text_color=theme.MUTED, anchor="w")
        self._status_label.pack(side="left", fill="x", expand=True)

        # --- Log ---
        self._log = ctk.CTkTextbox(parent, height=80, font=FONT_SMALL, state="disabled", border_width=1)
        self._log.pack(side="bottom", fill="x", padx=10, pady=(2, 6))

        # --- Progress ---
        self._progress_bar = ctk.CTkProgressBar(parent, height=8)
        self._progress_bar.pack(side="bottom", fill="x", padx=10, pady=4)
        self._progress_bar.set(0)

        # --- File list ---
        list_label_frame = ctk.CTkFrame(parent, fg_color="transparent")
        list_label_frame.pack(fill="x", padx=10, pady=(2, 2))
        ctk.CTkLabel(list_label_frame, text="처리 대상 파일:", font=FONT_BOLD).pack(side="left")
        ctk.CTkButton(list_label_frame, text="새로고침", width=80, font=FONT_SMALL,
                      command=self._refresh_file_list, **theme.SECONDARY).pack(side="right")

        list_frame = ctk.CTkFrame(parent, fg_color="transparent")
        list_frame.pack(fill="both", expand=True, padx=10, pady=(0, 2))

        self._file_listbox = tk.Listbox(list_frame, font=FONT_NORMAL, height=1, **theme.LISTBOX)
        sb = ctk.CTkScrollbar(list_frame, command=self._file_listbox.yview, height=1)
        self._file_listbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._file_listbox.pack(side="left", fill="both", expand=True)
        self._file_hint = tk.Label(self._file_listbox, bg=theme.SHEET, fg=theme.MUTED, font=FONT_NORMAL,
                                   text="입력 폴더를 선택하면 PDF·HWP·HWPX 파일이 여기에 표시됩니다.")
        self._file_hint.place(relx=0.5, rely=0.5, anchor="center")

    # ==================== 결과 탭 ====================
    # 결과 탭: 실행 선택, 로그, 원복, 파일별 결과 카드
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
                      command=self._refresh_result_runs, **theme.SECONDARY).pack(side="left")
        ctk.CTkButton(top, text="로그 파일 저장", width=110, font=FONT_SMALL,
                      command=self._save_log_dialog, **theme.SECONDARY).pack(side="right", padx=(4, 0))
        ctk.CTkButton(top, text="로그 복사", width=80, font=FONT_SMALL,
                      command=self._copy_log, **theme.SECONDARY).pack(side="right", padx=4)

        apply_row = ctk.CTkFrame(parent, fg_color="transparent")
        apply_row.pack(fill="x", padx=10, pady=(2, 0))
        ctk.CTkButton(apply_row, text="변경 적용 (출력 파일 다시 만들기)", width=230, font=FONT_BOLD,
                      command=self._apply_reverts).pack(side="left")
        ctk.CTkButton(apply_row, text="모두 접기", width=80, font=FONT_SMALL, **theme.SECONDARY,
                      command=lambda: self._set_all_groups(False)).pack(side="right", padx=(4, 0))
        ctk.CTkButton(apply_row, text="모두 펼치기", width=90, font=FONT_SMALL, **theme.SECONDARY,
                      command=lambda: self._set_all_groups(True)).pack(side="right", padx=4)

        ctk.CTkLabel(parent, text="체크를 해제하면 그 파일에서 해당 단어를 가리지 않습니다. 파일명을 누르면 접거나 펼칩니다.",
                     font=FONT_SMALL, text_color=theme.MUTED, anchor="w").pack(fill="x", padx=12)
        self._result_summary = ctk.CTkLabel(parent, text="아직 실행한 결과가 없습니다. 처리 탭에서 익명화를 시작하세요.",
                                            font=FONT_SMALL, text_color=theme.MUTED, anchor="w")
        self._result_summary.pack(fill="x", padx=12)

        # 확인이 필요한 일이 있을 때만 나타나는 경고
        self._result_alert = ctk.CTkLabel(parent, text="", font=FONT_BOLD, anchor="w", justify="left",
                                          corner_radius=4)

        # 파일명 단위로 그루핑된 결과 (스크롤)
        self._results_frame = ctk.CTkScrollableFrame(parent, border_width=1, border_color=theme.LINE)
        self._results_frame.pack(fill="both", expand=True, padx=10, pady=(4, 8))
        self._groups = []   # [(body_frame, arrow_label, header_text)]

    # 모두 펼치기/접기
    def _set_all_groups(self, expand: bool):
        for body, arrow, _ in self._groups:
            body.pack_forget()
            if expand:
                body.pack(fill="x", padx=(24, 4), pady=(0, 4))
            arrow.configure(text="▼" if expand else "▶")

    # 카드 하나 펼치기/접기
    def _toggle_group(self, body, arrow):
        if body.winfo_manager():
            body.pack_forget()
            arrow.configure(text="▶")
        else:
            body.pack(fill="x", padx=(24, 4), pady=(0, 4))
            arrow.configure(text="▼")

    # ==================== 이력 탭 ====================
    # 이력 탭: 왼쪽 실행 목록, 오른쪽 상세
    def _build_tab_history(self, parent):
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(10, 4))

        ctk.CTkLabel(top, text="실행 이력", font=FONT_TITLE).pack(side="left")
        ctk.CTkButton(top, text="새로고침", width=80, font=FONT_SMALL,
                      command=self._refresh_history, **theme.SECONDARY).pack(side="right")

        # Split: left = run list, right = run detail
        split = ctk.CTkFrame(parent, fg_color="transparent")
        split.pack(fill="both", expand=True, padx=10, pady=4)

        # Left
        left = ctk.CTkFrame(split, width=350)
        left.pack(side="left", fill="y", padx=(0, 6))
        left.pack_propagate(False)

        ctk.CTkLabel(left, text="실행 목록", font=FONT_BOLD).pack(pady=(6, 2))
        self._hist_listbox = tk.Listbox(left, font=FONT_SMALL, **theme.LISTBOX)
        self._hist_listbox.pack(fill="both", expand=True, padx=4, pady=4)
        self._hist_listbox.bind("<<ListboxSelect>>", self._on_hist_select)

        # Right
        right = ctk.CTkFrame(split)
        right.pack(side="left", fill="both", expand=True)

        ctk.CTkLabel(right, text="실행 상세", font=FONT_BOLD).pack(pady=(6, 2))
        self._hist_detail = ctk.CTkTextbox(right, font=FONT_NORMAL, state="disabled", border_width=1)
        self._hist_detail.pack(fill="both", expand=True, padx=4, pady=4)

        self._hist_run_ids = []
        self._refresh_history()

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------
    # ==================== 사용자 사전 탭 ====================
    # 사용자 사전 탭: 항상 치환 / 제외
    def _build_tab_userdict(self, parent):
        self._ud = userdict.load()
        ctk.CTkLabel(parent, text="사전은 저장 즉시 반영되며 다음 실행부터 적용됩니다.",
                     font=FONT_SMALL, text_color=theme.MUTED).pack(anchor="w", padx=12, pady=(10, 0))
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
        self._ud_inc_list = tk.Listbox(left, font=FONT_NORMAL, height=1, **theme.LISTBOX)
        self._ud_inc_list.pack(fill="both", expand=True, padx=10, pady=6)
        self._ud_inc_hint = tk.Label(self._ud_inc_list, text="항상 가릴 단어가 없습니다.", bg=theme.SHEET,
                                     fg=theme.MUTED, font=FONT_NORMAL)
        ctk.CTkButton(left, text="선택 삭제", width=90, font=FONT_NORMAL, command=self._ud_del_include, **theme.DANGER).pack(anchor="e", padx=10, pady=(0, 8))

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
        self._ud_exc_list = tk.Listbox(right, font=FONT_NORMAL, height=1, **theme.LISTBOX)
        self._ud_exc_list.pack(fill="both", expand=True, padx=10, pady=6)
        self._ud_exc_hint = tk.Label(self._ud_exc_list, text="제외할 단어가 없습니다.", bg=theme.SHEET,
                                     fg=theme.MUTED, font=FONT_NORMAL)
        ctk.CTkButton(right, text="선택 삭제", width=90, font=FONT_NORMAL, command=self._ud_del_exclude, **theme.DANGER).pack(anchor="e", padx=10, pady=(0, 8))
        self._ud_refresh()

    # 사전 목록 다시 그리기
    def _ud_refresh(self):
        self._ud_inc_list.delete(0, "end")
        for it in self._ud['include']:
            self._ud_inc_list.insert("end", f"[{TYPE_LABELS.get(it['type'], it['type'])}] {it['word']}")
        self._ud_exc_list.delete(0, "end")
        for w in self._ud['exclude']:
            self._ud_exc_list.insert("end", w)
        for hint, items in ((self._ud_inc_hint, self._ud['include']), (self._ud_exc_hint, self._ud['exclude'])):
            if items:
                hint.place_forget()
            else:
                hint.place(relx=0.5, rely=0.5, anchor="center")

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

    # 입력 폴더를 고르면 출력 폴더를 "<입력>_익명화"로 제안한다.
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

    # 하위 폴더까지 지원 형식 파일 나열
    def _refresh_file_list(self):
        folder = self._in_folder_var.get()
        self._file_listbox.delete(0, "end")
        self._file_hint.place(relx=0.5, rely=0.5, anchor="center")
        if not folder or not Path(folder).exists():
            return
        files = []
        for ext in SUPPORTED_EXTENSIONS:
            files.extend(Path(folder).rglob(f'*{ext}'))
        files = sorted(files)
        for f in files:
            rel = f.relative_to(folder)
            self._file_listbox.insert("end", str(rel))
        if files:
            self._file_hint.place_forget()
        self._log_msg(f"파일 {len(files)}개 발견 ({', '.join(SUPPORTED_EXTENSIONS)})")

    # 입력 검사 → 옵션 수집 → 실행기록 생성 → 작업 스레드 시작
    def _start_processing(self):
        in_folder = self._in_folder_var.get().strip()
        out_folder = self._out_folder_var.get().strip()

        if not in_folder or not Path(in_folder).exists():
            messagebox.showerror("오류", "입력 폴더를 선택해주세요.")
            return
        if not out_folder:
            messagebox.showerror("오류", "출력 폴더를 선택해주세요.")
            return

        problem = folder_problem(in_folder, out_folder)
        if problem:
            messagebox.showerror("오류", problem)
            return

        options = {
            'name': self._opt_name.get(),
            'rrn': self._opt_rrn.get(),
            'address': self._opt_address.get(),
            'company': self._opt_company.get(),
            **{k: v.get() for k, v in self._opt_extra.items()},
            'bare_name': self._opt_bare_name.get(),
        }
        use_ner = self._opt_ner.get()

        if not any(options.values()):
            messagebox.showerror("오류", "익명화 대상을 하나 이상 선택해주세요.")
            return

        self._running = True
        self._start_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        self._progress_bar.set(0)
        self._log_clear()

        options['ner'] = use_ner
        run_id = db.create_run(in_folder, out_folder, options)
        self._current_run_id = run_id

        t = threading.Thread(
            target=self._run_worker,
            args=(in_folder, out_folder, options, run_id),
            daemon=True
        )
        t.start()

    # 표시(_running)만 바꾸면 engine.run 이 파일 경계에서 이를 확인해 멈춘다.
    def _stop_processing(self):
        self._running = False
        self._log_msg("⚠ 중지 요청 (현재 파일 완료 후 중단)")

    # 별도 스레드에서 실행된다. [주의] 화면 조작은 반드시 self.after(0, …) 로 한다.
    # [주의] except 의 e 는 블록이 끝나면 사라진다. after 의 lambda 에는 값을 미리 담아 넘긴다.
    def _run_worker(self, in_folder, out_folder, options, run_id):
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
            msg = f"{icon} {result['filename']} — {result['count']}건 치환"
            if result['status'] == 'error':
                msg = f"{icon} {result['filename']} — 익명화 실패: {result.get('error', '')}"
            self.after(0, lambda m=msg: self._log_msg(m))
            self.after(0, lambda r=result: db.save_file_result(
                run_id, r['filename'], r['path'], r['status'],
                r.get('error'), r.get('replacements')
            ))

        try:
            ud = userdict.load()
            engine = AnonymizationEngine({**options,
                                          'user_include': ud['include'],
                                          'user_exclude': ud['exclude']})
            summary = engine.run(in_folder, out_folder,
                                  progress_cb=progress,
                                  file_done_cb=file_done,
                                  should_stop=lambda: not self._running)

            # Save mapping to DB
            for original, anonymized in summary['mapping'].items():
                etype = summary['type_map'].get(original, '?')
                db.save_mapping(run_id, etype, original, anonymized)

            total_files = len(summary['files'])
            processed = sum(1 for f in summary['files'] if f['status'] == 'ok')
            db.finish_run(run_id, total_files, processed, summary['total_replacements'])

            self._last_results = summary
            msg = f"{'중지' if summary.get('stopped') else '완료'}: {processed}/{total_files}개 파일, 총 {summary['total_replacements']}건 치환"
            if processed < total_files:
                msg += f" — {total_files - processed}개 파일은 익명화되지 않았습니다"
            self.after(0, lambda m=msg: self._log_msg(m))
            self.after(0, self._on_run_done)
        except Exception as e:
            self.after(0, lambda m=f"❌ 오류: {e}": self._log_msg(m))
            self.after(0, self._on_run_done)

    # 버튼 복구, 목록 갱신, 로그 자동 저장, 결과 탭 이동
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
    # 최근 30회 실행을 선택 목록에 채운다.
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

    # 로그 본문(탭 구분). [보안] 원문 개인정보가 들어간다.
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

    # 실행마다 사용자폴더/.renamekor/logs 에 저장
    def _auto_save_log(self, run_id):
        try:
            name = f"renamekor_run{run_id}_{datetime.now():%Y%m%d_%H%M%S}.log"
            p = self._write_log_file(run_id, self.LOG_DIR / name)
            self._log_msg(f"로그 저장 (원본 개인정보 포함): {p}")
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
        if not messagebox.askyesno("로그 복사", "로그에는 가리기 전의 원본 개인정보가 그대로 들어 있습니다.\n"
                                   "클립보드에 복사할까요?", icon="warning"):
            return
        self.clipboard_clear()
        self.clipboard_append(self._build_log_text(run_id))
        self.update()
        messagebox.showinfo("로그", "클립보드에 복사했습니다.")

    # ------------------------------------------------------------------
    # 치환 취소(원복)
    # ------------------------------------------------------------------
    # "전체" 버튼: 같은 단어를 모든 파일에서 같은 상태로
    def _toggle_word_everywhere(self, original, var):
        """한 줄의 상태를 기준으로, 같은 단어를 모든 파일에서 같은 상태로 맞춘다."""
        for (path, o), v in self._chk.items():
            if o == original:
                v.set(var.get())

    # 체크를 해제한 항목을 뺀 대응표로 해당 파일의 출력본만 다시 만든다.
    # [주의] 원본 폴더의 파일이 그대로 있어야 한다.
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
        new_saved = set(saved)
        errors, done = [], 0
        self.configure(cursor="watch"); self.update_idletasks()
        try:
            for f in files:
                p = f['file_path']
                if p not in changed_files or f['status'] != 'ok':
                    continue
                src = Path(run['input_folder']) / p
                out = Path(run['output_folder']) / p
                file_map = {o: an for o, an in full_map.items() if (p, o) not in desired}
                try:
                    write_file(str(src), str(out), file_map,
                               {m['original'] for m in mapping if m['entity_type'] in ('address', 'rrn')})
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

    # 결과 카드 그리기. 실패 파일이 맨 위.
    # [수정] 배지 문구·색은 badge, color, bg 분기. 안내 문구는 notes.append.
    def _load_result_view(self, run_id):
        self._viewed_run_id = run_id
        run, files, mapping = db.get_run_detail(run_id)
        type_of = {m['original']: m['entity_type'] for m in mapping}
        self._saved_cancel = db.get_cancellations(run_id)
        self._chk = {}          # (file_path, original) -> BooleanVar (True = 치환 적용)

        for w in self._results_frame.winfo_children():
            w.destroy()
        self._groups = []

        states = {f['file_path']: output_state(run, f['file_path']) for f in files}
        n_fail = sum(1 for f in files if f['status'] != 'ok')
        n_text = sum(1 for f in files if f['status'] == 'ok' and states[f['file_path']][0])
        n_left = sum(1 for f in files if states[f['file_path']][1])
        total = 0

        # 실패한 파일을 맨 위에
        for f in sorted(files, key=lambda f: f['status'] == 'ok'):
            try:
                reps = json.loads(f['replacements'] or '[]')
            except Exception:
                reps = []
            reps = sorted(reps, key=lambda r: (r.get('type', '?'), r.get('original', '')))
            count = sum(r.get('count', 0) for r in reps if (f['file_path'], r.get('original')) not in self._saved_cancel)
            failed = f['status'] != 'ok'
            text_only, leftover = states[f['file_path']]
            total += 0 if failed else count

            card = ctk.CTkFrame(self._results_frame, fg_color=theme.SHEET, border_width=1)
            card.pack(fill="x", pady=3)

            if failed:
                badge, color, bg = "익명화 실패", theme.FAIL, theme.FAIL_BG
            elif leftover:
                badge, color, bg = "원본 복사본이 남아 있음", theme.FAIL, theme.FAIL_BG
            elif not reps:
                badge, color, bg = "탐지 없음 · 직접 확인하세요", theme.WARN, theme.WARN_BG
            else:
                badge, color, bg = f"{len(reps)}종 · {count}건", theme.MUTED, theme.HEAD
                if text_only:
                    badge, color, bg = f"텍스트로만 저장 · {badge}", theme.WARN, theme.WARN_BG

            notes = []
            if failed:
                notes.append((f['error_msg'] or '', theme.FAIL))
            if leftover:
                notes.append(("출력 폴더의 이 파일은 원본과 똑같습니다(이전 버전이 복사한 것). 전달하지 말고 삭제하세요.",
                              theme.FAIL))
            if not failed and text_only:
                notes.append((f"익명화한 결과: {text_output_path(f['file_path'])}", theme.MUTED))
            if not failed and f['file_path'].lower().endswith('.pdf') and not text_only and not leftover:
                notes.append(("그림 PDF로 저장했습니다. 전달하기 전에 열어서 빠진 곳이 없는지 확인하세요.", theme.MUTED))
            expandable = bool(reps or notes)

            head = ctk.CTkFrame(card, fg_color=bg, cursor="hand2" if expandable else "")
            head.pack(fill="x", padx=1, pady=1)
            arrow = ctk.CTkLabel(head, text="▼" if expandable else "", width=20, font=FONT_SMALL)
            arrow.pack(side="left", padx=(6, 2), pady=4)
            ctk.CTkLabel(head, text=badge, font=FONT_SMALL, text_color=color).pack(side="right", padx=10)
            name = ctk.CTkLabel(head, text=f['filename'], font=FONT_BOLD, anchor="w")
            name.pack(side="left", padx=4, fill="x", expand=True)

            body = ctk.CTkFrame(card, fg_color="transparent")
            for text, note_color in notes:
                ctk.CTkLabel(body, text=text, font=FONT_SMALL, text_color=note_color,
                             anchor="w", wraplength=760, justify="left").pack(fill="x", padx=8, pady=2)
            for r in reps:
                etype = r.get('type') or type_of.get(r.get('original'), '?')
                line = ctk.CTkFrame(body, fg_color="transparent")
                line.pack(fill="x", pady=1)
                key = (f['file_path'], r.get('original', ''))
                applied = key not in self._saved_cancel
                var = ctk.BooleanVar(value=applied)
                self._chk[key] = var
                ctk.CTkCheckBox(line, text="", variable=var, width=24, checkbox_width=18,
                                checkbox_height=18).pack(side="left", padx=(4, 0))
                ctk.CTkButton(line, text="전체", width=40, height=20, font=FONT_SMALL, **theme.SECONDARY,
                              command=lambda o=key[1], v=var: self._toggle_word_everywhere(o, v)
                              ).pack(side="left", padx=2)
                ctk.CTkLabel(line, text=TYPE_LABELS.get(etype, etype), width=72, font=FONT_SMALL,
                             text_color=theme.MUTED, anchor="w").pack(side="left", padx=4)
                ctk.CTkLabel(line, text=r.get('original', ''), width=240, font=FONT_NORMAL,
                             anchor="w").pack(side="left", padx=4)
                ctk.CTkLabel(line, text="→", width=20, text_color=theme.MUTED).pack(side="left")
                # 가림 막대: 실제로 치환된 값만 검게 표시
                ctk.CTkLabel(line, text=(r.get('anonymized') or "삭제") if applied else "가리지 않음",
                             font=FONT_BOLD if applied else FONT_SMALL, height=20, corner_radius=2,
                             fg_color=theme.INK if applied else "transparent",
                             text_color=theme.SHEET if applied else theme.WARN).pack(side="left", padx=4)
                ctk.CTkLabel(line, text=f"{r.get('count', 0)}건", width=50, font=FONT_SMALL,
                             text_color=theme.MUTED, anchor="e").pack(side="right", padx=10)

            if expandable:
                body.pack(fill="x", padx=(24, 4), pady=(0, 4))
                self._groups.append((body, arrow, f['filename']))
                for wdg in (head, arrow, name):
                    wdg.bind("<Button-1>", lambda _e, b=body, ar=arrow: self._toggle_group(b, ar))

        self._result_summary.configure(
            text=f"실행 #{run_id} — 파일 {len(files)}개 중 성공 {len(files) - n_fail}개, "
                 f"총 {total}건 치환 · 고유 항목 {len(mapping)}개")

        alerts = []
        if n_fail:
            alerts.append(f"파일 {n_fail}개는 익명화되지 않았습니다.")
        if n_left:
            alerts.append(f"출력 폴더에 원본과 똑같은 파일이 {n_left}개 있습니다. 전달하지 마세요.")
        if n_text:
            alerts.append(f"파일 {n_text}개는 원본 형식이 아닌 .anonymized.txt로만 저장했습니다.")
        if alerts:
            severe = n_fail or n_left
            self._result_alert.configure(text="\n".join(alerts),
                                         text_color=theme.FAIL if severe else theme.WARN,
                                         fg_color=theme.FAIL_BG if severe else theme.WARN_BG)
            self._result_alert.pack(fill="x", padx=10, pady=(2, 0), ipady=4, before=self._results_frame._parent_frame)
        else:
            self._result_alert.pack_forget()

    # ------------------------------------------------------------------
    # History tab
    # ------------------------------------------------------------------
    # 최근 100회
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

    # 선택한 실행의 상세 글 만들기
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
            lines.append("가린 항목: " + ", ".join(OPTION_LABELS.get(k, k) for k, v in opts.items() if v))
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
    # 처리 탭 아래 로그창에 한 줄 추가
    def _log_msg(self, msg: str):
        self._log.configure(state="normal")
        self._log.insert("end", f"{msg}\n")
        self._log.see("end")
        self._log.configure(state="disabled")

    def _log_clear(self):
        self._log.configure(state="normal")
        self._log.delete("1.0", "end")
        self._log.configure(state="disabled")
