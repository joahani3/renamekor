"""검토 창: 탐지 결과를 확인·선택·추가한 뒤 실행한다."""
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk

ON, OFF = "✔", "☐"


class ReviewDialog(ctk.CTkToplevel):
    def __init__(self, master, items, describe, type_labels, on_confirm, on_cancel):
        """items: engine.scan() 결과, describe(word, type, checked): 직접 추가한 단어 설명."""
        super().__init__(master)
        self.title("검토 — 치환할 항목 선택")
        self.geometry("1050x640")
        self.items = [dict(i) for i in items]
        self._describe = describe
        self._labels = type_labels
        self._on_confirm, self._on_cancel = on_confirm, on_cancel

        ctk.CTkLabel(self, anchor="w", justify="left", font=("Malgun Gothic", 12), text=(
            "체크된 항목만 치환합니다. 위쪽의 체크 안 된 '후보'는 확실하지 않은 항목이니 꼭 확인하세요.\n"
            "행을 클릭하거나 Space 키로 선택/해제합니다. 목록에 없는 단어는 아래에서 직접 추가하세요."
        )).pack(fill="x", padx=12, pady=(10, 4))

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Review.Treeview", background="#2b2b2b", fieldbackground="#2b2b2b",
                        foreground="#eeeeee", rowheight=26, font=("Malgun Gothic", 10))
        style.configure("Review.Treeview.Heading", font=("Malgun Gothic", 10, "bold"))

        box = ctk.CTkFrame(self)
        box.pack(fill="both", expand=True, padx=12, pady=4)
        cols = [("sel", "선택", 50), ("kind", "구분", 60), ("type", "유형", 90), ("word", "단어", 210),
                ("count", "건수", 50), ("context", "문맥", 380), ("file", "처음 나온 파일", 160)]
        self.tree = ttk.Treeview(box, style="Review.Treeview", show="headings",
                                 columns=[c[0] for c in cols])
        for key, title, width in cols:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, stretch=key == "context",
                             anchor="center" if key in ("sel", "kind", "count") else "w")
        self.tree.tag_configure("cand", foreground="#f5b041")
        sb = ctk.CTkScrollbar(box, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<ButtonRelease-1>", self._click)
        self.tree.bind("<space>", lambda _e: self._toggle(self.tree.selection()))

        add = ctk.CTkFrame(self, fg_color="transparent")
        add.pack(fill="x", padx=12, pady=4)
        self.word_entry = ctk.CTkEntry(add, width=260, placeholder_text="빠진 단어 직접 추가")
        self.word_entry.pack(side="left")
        self.word_entry.bind("<Return>", lambda _e: self.add_word())
        self.type_var = ctk.StringVar(value=type_labels["name"])
        ctk.CTkOptionMenu(add, variable=self.type_var, values=list(type_labels.values()),
                          width=120).pack(side="left", padx=4)
        ctk.CTkButton(add, text="추가", width=60, command=self.add_word).pack(side="left")
        self.status = ctk.CTkLabel(add, text="", font=("Malgun Gothic", 11))
        self.status.pack(side="left", padx=10)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=12, pady=(4, 12))
        ctk.CTkButton(btns, text="후보 모두 선택", width=120, fg_color="#555",
                      command=lambda: self._set_candidates(True)).pack(side="left")
        ctk.CTkButton(btns, text="후보 모두 해제", width=120, fg_color="#555",
                      command=lambda: self._set_candidates(False)).pack(side="left", padx=4)
        ctk.CTkButton(btns, text="▶ 선택 항목 치환", height=36, command=self.confirm).pack(side="right")
        ctk.CTkButton(btns, text="취소", width=80, height=36, fg_color="#c0392b",
                      command=self.cancel).pack(side="right", padx=8)

        for i in range(len(self.items)):
            self._insert(i)
        self._summary()
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.transient(master)
        self.after(100, self._grab)

    def _grab(self):
        if self.winfo_exists():
            try:
                self.grab_set()
                self.focus_force()
            except tk.TclError:
                self.after(100, self._grab)

    def _values(self, it):
        return (ON if it["checked"] else OFF, it.get("kind") or "후보",
                self._labels.get(it["type"], it["type"]), it["word"], it["count"],
                it["context"], it["file"])

    def _insert(self, i, at="end"):
        it = self.items[i]
        it.setdefault("kind", "확정" if it["checked"] else "후보")
        self.tree.insert("", at, iid=str(i), values=self._values(it),
                         tags=("cand",) if it["kind"] == "후보" else ())

    def _click(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            self._toggle([row])

    def _toggle(self, rows):
        for row in rows:
            it = self.items[int(row)]
            it["checked"] = not it["checked"]
            self.tree.item(row, values=self._values(it))
        self._summary()

    def _set_candidates(self, value):
        for i, it in enumerate(self.items):
            if it["kind"] == "후보":
                it["checked"] = value
                self.tree.item(str(i), values=self._values(it))
        self._summary()

    def _summary(self):
        chosen = sum(1 for i in self.items if i["checked"])
        left = sum(1 for i in self.items if i["kind"] == "후보" and not i["checked"])
        self.status.configure(text=f"선택 {chosen}개 · 선택 안 한 후보 {left}개")

    def add_word(self):
        word = self.word_entry.get().strip()
        if not word:
            return
        etype = next(k for k, v in self._labels.items() if v == self.type_var.get())
        for i, it in enumerate(self.items):
            if it["word"] == word:
                it.update(checked=True, type=etype)
                self.tree.item(str(i), values=self._values(it))
                break
        else:
            it = self._describe(word, etype, True)
            it["kind"] = "추가"
            self.items.append(it)
            i = len(self.items) - 1
            self._insert(i, at=0)
        self.tree.see(str(i))
        self.word_entry.delete(0, "end")
        self._summary()
        if not self.items[i]["count"]:
            self.status.configure(text=f"'{word}'은(는) 본문에서 찾지 못했습니다.")

    def chosen(self):
        return [(i["word"], i["type"]) for i in self.items if i["checked"]]

    def confirm(self):
        chosen = self.chosen()
        self.grab_release()
        self.destroy()
        self._on_confirm(chosen)

    def cancel(self):
        self.grab_release()
        self.destroy()
        self._on_cancel()
