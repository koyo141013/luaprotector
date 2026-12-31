# -*- coding: utf-8 -*-
"""
LuaProtector - 메인 GUI
--------------------------------
Tkinter 기반 깔끔한 보호기 프로그램.

탭 구성:
  1) 난독화    : .lua 파일을 열거나 붙여넣어 난독화
  2) 보호 로더 : 키 시스템과 연결되는 Lua 로더 생성

실행:  python protector_gui.py
(Tkinter 는 파이썬 기본 내장이라 따로 설치 필요 없음)
"""

import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import obfuscator
import antitamper
import vm_obfuscator
from vm_obfuscator import VMError
from keysystem import loader as loader_mod

# ------- 색상 테마 (초록 포인트) -------
BG = "#1e1e2e"
PANEL = "#272739"
ACCENT = "#3ddc84"      # 초록
ACCENT_DK = "#2bb56a"
TEXT = "#e6e6e6"
SUBTEXT = "#9aa0b5"
BOX = "#15151f"


class LuaProtectorApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("LuaProtector  v1.0")
        self.geometry("860x640")
        self.configure(bg=BG)
        self.minsize(760, 560)

        self._init_style()
        self._build_header()
        self._build_tabs()

    # ----------------------------------------------------------------- style
    def _init_style(self):
        st = ttk.Style()
        st.theme_use("clam")
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=PANEL, foreground=SUBTEXT,
                     padding=(18, 9), font=("Segoe UI", 10, "bold"))
        st.map("TNotebook.Tab",
               background=[("selected", BG)],
               foreground=[("selected", ACCENT)])
        st.configure("TFrame", background=BG)
        st.configure("Card.TFrame", background=PANEL)
        st.configure("TCheckbutton", background=PANEL, foreground=TEXT,
                     font=("Segoe UI", 10))
        st.map("TCheckbutton", background=[("active", PANEL)])
        st.configure("TLabel", background=BG, foreground=TEXT,
                     font=("Segoe UI", 10))
        st.configure("Sub.TLabel", background=PANEL, foreground=SUBTEXT)

    def _accent_button(self, parent, text, cmd):
        b = tk.Button(parent, text=text, command=cmd, bg=ACCENT, fg="#0c0c12",
                      activebackground=ACCENT_DK, activeforeground="#0c0c12",
                      relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
                      cursor="hand2", padx=16, pady=8)
        return b

    def _ghost_button(self, parent, text, cmd):
        b = tk.Button(parent, text=text, command=cmd, bg=PANEL, fg=TEXT,
                      activebackground=BOX, activeforeground=ACCENT,
                      relief="flat", bd=0, font=("Segoe UI", 10),
                      cursor="hand2", padx=14, pady=8)
        return b

    # ---------------------------------------------------------------- header
    def _build_header(self):
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=20, pady=(16, 4))
        tk.Label(bar, text="🛡  LuaProtector", bg=BG, fg=ACCENT,
                 font=("Segoe UI", 18, "bold")).pack(side="left")
        tk.Label(bar, text="Lua / Luau 스크립트 보호기", bg=BG, fg=SUBTEXT,
                 font=("Segoe UI", 10)).pack(side="left", padx=12, pady=(8, 0))

    # ------------------------------------------------------------------ tabs
    def _build_tabs(self):
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=16, pady=12)
        self._build_obf_tab(nb)
        self._build_loader_tab(nb)

    # ---- 탭 1: 난독화 -------------------------------------------------------
    def _build_obf_tab(self, nb):
        tab = ttk.Frame(nb)
        nb.add(tab, text="  난독화  ")

        # 옵션 카드
        card = ttk.Frame(tab, style="Card.TFrame")
        card.pack(fill="x", padx=12, pady=(12, 8))
        tk.Label(card, text="옵션", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 11, "bold")).grid(row=0, column=0,
                 sticky="w", padx=14, pady=(10, 4))

        self.opt_vars = {}
        labels = [
            ("enc_strings", "문자열 암호화", True),
            ("obf_numbers", "숫자 난독화", True),
            ("strip_comments", "주석 제거", True),
            ("minify", "미니파이(공백 최소화)", True),
            ("junk", "쓰레기 코드 삽입", True),
            ("antitamper", "안티 탬퍼(무결성 검사)", True),
            ("vm", "VM 난독화 (실험적·최강)", False),
        ]
        for i, (key, txt, default) in enumerate(labels):
            var = tk.BooleanVar(value=default)
            self.opt_vars[key] = var
            cb = ttk.Checkbutton(card, text=txt, variable=var)
            cb.grid(row=1 + i // 3, column=i % 3, sticky="w", padx=14, pady=4)
        card.grid_columnconfigure((0, 1, 2), weight=1, uniform="o")

        # 입력 / 출력
        split = tk.Frame(tab, bg=BG)
        split.pack(fill="both", expand=True, padx=12, pady=4)

        left = tk.Frame(split, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        tk.Label(left, text="원본 코드", bg=BG, fg=SUBTEXT).pack(anchor="w")
        self.input_box = tk.Text(left, bg=BOX, fg=TEXT, insertbackground=ACCENT,
                                 relief="flat", font=("Consolas", 10),
                                 wrap="none", undo=True)
        self.input_box.pack(fill="both", expand=True, pady=4)

        right = tk.Frame(split, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        tk.Label(right, text="난독화 결과", bg=BG, fg=SUBTEXT).pack(anchor="w")
        self.output_box = tk.Text(right, bg=BOX, fg=ACCENT, insertbackground=ACCENT,
                                  relief="flat", font=("Consolas", 10),
                                  wrap="none")
        self.output_box.pack(fill="both", expand=True, pady=4)

        # 버튼
        btns = tk.Frame(tab, bg=BG)
        btns.pack(fill="x", padx=12, pady=(4, 12))
        self._ghost_button(btns, "📂 파일 열기", self.open_file).pack(side="left")
        self._ghost_button(btns, "💾 결과 저장", self.save_file).pack(side="left", padx=6)
        self._ghost_button(btns, "📋 복사", self.copy_output).pack(side="left")
        self._accent_button(btns, "🔒 난독화 실행", self.run_obfuscate).pack(side="right")

    # ---- 탭 2: 보호 로더 ---------------------------------------------------
    def _build_loader_tab(self, nb):
        tab = ttk.Frame(nb)
        nb.add(tab, text="  보호 로더  ")

        card = ttk.Frame(tab, style="Card.TFrame")
        card.pack(fill="x", padx=12, pady=12)
        tk.Label(card, text="키 시스템 로더 생성", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 11, "bold")).grid(row=0, column=0,
                 columnspan=2, sticky="w", padx=14, pady=(10, 8))

        tk.Label(card, text="서버 주소", bg=PANEL, fg=TEXT).grid(
            row=1, column=0, sticky="w", padx=14, pady=6)
        self.server_entry = tk.Entry(card, bg=BOX, fg=TEXT, insertbackground=ACCENT,
                                     relief="flat", font=("Consolas", 10), width=48)
        self.server_entry.insert(0, "http://127.0.0.1:5000")
        self.server_entry.grid(row=1, column=1, sticky="w", padx=14, pady=6)

        tk.Label(card, text="스크립트 ID", bg=PANEL, fg=TEXT).grid(
            row=2, column=0, sticky="w", padx=14, pady=6)
        self.scriptid_entry = tk.Entry(card, bg=BOX, fg=TEXT, insertbackground=ACCENT,
                                       relief="flat", font=("Consolas", 10), width=48)
        self.scriptid_entry.insert(0, "my_script")
        self.scriptid_entry.grid(row=2, column=1, sticky="w", padx=14, pady=6)

        tk.Label(tab, text="생성된 로더 (유저에게 배포하는 코드)",
                 bg=BG, fg=SUBTEXT).pack(anchor="w", padx=12)
        self.loader_box = tk.Text(tab, bg=BOX, fg=ACCENT, insertbackground=ACCENT,
                                  relief="flat", font=("Consolas", 10), height=14)
        self.loader_box.pack(fill="both", expand=True, padx=12, pady=6)

        btns = tk.Frame(tab, bg=BG)
        btns.pack(fill="x", padx=12, pady=(4, 12))
        self._ghost_button(btns, "📋 복사", self.copy_loader).pack(side="left")
        self._accent_button(btns, "⚙ 로더 생성", self.make_loader).pack(side="right")

    # ----------------------------------------------------------- 동작 핸들러
    def _collect_opts(self):
        return {k: v.get() for k, v in self.opt_vars.items()}

    def run_obfuscate(self):
        src = self.input_box.get("1.0", "end-1c")
        if not src.strip():
            messagebox.showwarning("LuaProtector", "난독화할 코드를 입력하거나 파일을 열어줘!")
            return
        opts = self._collect_opts()
        try:
            if opts.get("vm"):
                try:
                    result = vm_obfuscator.vm_obfuscate(src)
                except VMError as ve:
                    messagebox.showwarning(
                        "LuaProtector - VM 난독화",
                        "이 스크립트는 VM 모드가 지원하지 않는 문법을 포함하고 있어:\n\n"
                        "%s\n\nVM 난독화를 끄고 일반 난독화로 돌려줘 ㄱㄱ" % ve)
                    return
            else:
                result = obfuscator.obfuscate(src, opts)
            if opts.get("antitamper"):
                result = antitamper.wrap(result)
        except Exception as e:
            messagebox.showerror("LuaProtector", "난독화 중 오류: %s" % e)
            return
        self.output_box.delete("1.0", "end")
        self.output_box.insert("1.0", result)

    def open_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("Lua 파일", "*.lua *.txt"), ("모든 파일", "*.*")])
        if not path:
            return
        with open(path, encoding="utf-8", errors="replace") as f:
            self.input_box.delete("1.0", "end")
            self.input_box.insert("1.0", f.read())

    def save_file(self):
        data = self.output_box.get("1.0", "end-1c")
        if not data.strip():
            messagebox.showwarning("LuaProtector", "저장할 결과가 없어! 먼저 난독화 실행 ㄱㄱ")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".lua",
            filetypes=[("Lua 파일", "*.lua"), ("모든 파일", "*.*")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(data)
            messagebox.showinfo("LuaProtector", "저장 완료!\n%s" % path)

    def copy_output(self):
        self._copy(self.output_box.get("1.0", "end-1c"))

    def copy_loader(self):
        self._copy(self.loader_box.get("1.0", "end-1c"))

    def _copy(self, text):
        if not text.strip():
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        messagebox.showinfo("LuaProtector", "클립보드에 복사했어 📋")

    def make_loader(self):
        server = self.server_entry.get().strip()
        sid = self.scriptid_entry.get().strip()
        if not server or not sid:
            messagebox.showwarning("LuaProtector", "서버 주소랑 스크립트 ID 둘 다 입력해줘!")
            return
        code = loader_mod.build_loader(server, sid)
        self.loader_box.delete("1.0", "end")
        self.loader_box.insert("1.0", code)


if __name__ == "__main__":
    LuaProtectorApp().mainloop()
