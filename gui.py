#!/usr/bin/env python3
"""영상 메이커 GUI — 버튼으로 대본 → 음성·AI 이미지·움직임이 들어간 영상 만들기.

실행: python gui.py   (Windows는 '실행.bat' 더블클릭)
실제 영상 제작은 같은 폴더의 video_maker.py 를 호출해서 처리합니다.
"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

FROZEN = getattr(sys, "frozen", False)  # PyInstaller로 만든 exe에서 실행 중인지
# exe일 때는 exe가 있는 폴더, 아니면 이 파일이 있는 폴더
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent


def _add_ffmpeg_to_path():
    """exe 옆(또는 ffmpeg 하위 폴더, exe 내부)에 둔 ffmpeg를 찾을 수 있게 PATH에 추가."""
    dirs = [APP_DIR, APP_DIR / "ffmpeg", APP_DIR / "ffmpeg" / "bin"]
    if FROZEN and hasattr(sys, "_MEIPASS"):
        dirs.append(Path(sys._MEIPASS))  # type: ignore[attr-defined]
    extra = os.pathsep.join(str(d) for d in dirs if d.exists())
    os.environ["PATH"] = extra + os.pathsep + os.environ.get("PATH", "")


_add_ffmpeg_to_path()
SETTINGS_FILE = Path.home() / ".video_maker_gui.json"

FORMATS = {"쇼츠 세로 (9:16)": "shorts", "유튜브 가로 (16:9)": "landscape", "정사각형 (1:1)": "square"}
VOICES = {
    "선희 (여성)": "ko-KR-SunHiNeural",
    "인준 (남성)": "ko-KR-InJoonNeural",
    "현수 (남성)": "ko-KR-HyunsuNeural",
}
ENGINES = {"Edge 음성 (자연스러움)": "edge", "Google 음성": "gtts"}
IMAGE_ENGINES = {"Pollinations (무료)": "pollinations", "OpenAI (유료, 키 필요)": "openai"}
STYLES = {
    "실사 사진": "cinematic photo, soft natural lighting, high detail",
    "수채화": "soft watercolor illustration, pastel colors",
    "애니메이션": "anime style illustration, vibrant colors, clean lines",
    "3D 캐릭터": "3d animated movie style, cute, soft lighting",
    "동화책 그림": "children's storybook illustration, warm colors",
    "유화": "oil painting, rich textures, impressionist",
}
MOTIONS = {
    "자동 (번갈아)": "auto", "확대·축소": "zoom", "좌우 이동": "pan",
    "확대만": "zoom_in", "움직임 없음": "none",
}

SAMPLE = """# 영상 제목을 여기에

첫 번째 장면입니다. 문장마다 자막과 음성이 나옵니다.

두 번째 장면입니다. 빈 줄로 장면을 나눕니다.
"""


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("영상 메이커 — 대본으로 음성·이미지 영상 만들기")
        self.geometry("1180x780")
        self.minsize(980, 640)
        self.script_path: Path | None = None
        self.proc: subprocess.Popen | None = None
        self.log_q: queue.Queue = queue.Queue()
        self.n_images = self.n_voice = 0

        self._style()
        self._vars()
        self._build()
        self._load_settings()
        self.after(100, self._poll_log)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------ 모양
    def _style(self):
        s = ttk.Style(self)
        if "clam" in s.theme_names():
            s.theme_use("clam")
        base = ("맑은 고딕", 10) if sys.platform == "win32" else ("TkDefaultFont", 10)
        self.option_add("*Font", base)
        s.configure("Big.TButton", font=(base[0], 13, "bold"), padding=(10, 10))
        s.configure("Head.TLabel", font=(base[0], 11, "bold"))
        s.configure("TLabelframe.Label", font=(base[0], 10, "bold"))
        s.configure("Green.Horizontal.TProgressbar", background="#2e9d4f",
                    troughcolor="#e6e6e6", bordercolor="#bbbbbb", lightcolor="#3fbf66",
                    darkcolor="#24803f", thickness=18)

    def _vars(self):
        self.v_format = tk.StringVar(value=list(FORMATS)[0])
        self.v_engine = tk.StringVar(value=list(ENGINES)[0])
        self.v_voice = tk.StringVar(value=list(VOICES)[0])
        self.v_speed = tk.DoubleVar(value=1.0)
        self.v_auto_img = tk.BooleanVar(value=True)
        self.v_img_engine = tk.StringVar(value=list(IMAGE_ENGINES)[0])
        self.v_style = tk.StringVar(value=list(STYLES)[0])
        self.v_regen = tk.BooleanVar(value=False)
        self.v_motion = tk.StringVar(value=list(MOTIONS)[0])
        self.v_strength = tk.DoubleVar(value=0.15)
        self.v_transition = tk.DoubleVar(value=0.6)
        self.v_bgm = tk.StringVar()
        self.v_bgm_vol = tk.DoubleVar(value=0.12)
        self.v_output = tk.StringVar(value=str(Path.home() / "Videos" / "내영상.mp4"))
        self.v_status = tk.StringVar(value="대본을 쓰고 [영상 만들기]를 누르세요.")

    # ------------------------------------------------------------ 화면 구성
    def _build(self):
        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=3)
        root.columnconfigure(1, weight=2)
        root.rowconfigure(0, weight=1)

        # 왼쪽: 대본
        left = ttk.Frame(root)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.rowconfigure(2, weight=1)
        left.columnconfigure(0, weight=1)

        top = ttk.Frame(left)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="대본", style="Head.TLabel").pack(side="left")
        ttk.Button(top, text="저장", command=self.save_script).pack(side="right")
        ttk.Button(top, text="열기", command=self.open_script).pack(side="right", padx=4)
        ttk.Button(top, text="새로", command=self.new_script).pack(side="right")

        tools = ttk.Frame(left)
        tools.grid(row=1, column=0, sticky="ew", pady=6)
        for text, cmd in [
            ("＋ 제목", self.ins_title), ("＋ 새 장면", self.ins_scene),
            ("내 이미지", self.ins_image), ("AI 그림", self.ins_ai),
            ("배경색", self.ins_color),
        ]:
            ttk.Button(tools, text=text, command=cmd).pack(side="left", padx=(0, 4))

        txt_frame = ttk.Frame(left)
        txt_frame.grid(row=2, column=0, sticky="nsew")
        txt_frame.rowconfigure(0, weight=1)
        txt_frame.columnconfigure(0, weight=1)
        self.text = tk.Text(txt_frame, wrap="word", undo=True, font=self._mono(12),
                            padx=10, pady=10, relief="solid", borderwidth=1)
        self.text.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(txt_frame, command=self.text.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=sb.set)
        self.text.tag_configure("dir", foreground="#2a6fdb")
        self.text.tag_configure("title", foreground="#b3261e")
        self.text.bind("<<Modified>>", self._on_text_change)
        self.text.insert("1.0", SAMPLE)

        self.info = ttk.Label(left, text="", foreground="#666")
        self.info.grid(row=3, column=0, sticky="w", pady=(4, 0))

        # 오른쪽: 설정
        right = self._scrollable(root)

        f = self._group(right, "영상", 0)
        self._combo(f, "화면 비율", self.v_format, FORMATS, 0)
        ttk.Label(f, text="저장 위치").grid(row=1, column=0, sticky="w", pady=3)
        row = ttk.Frame(f)
        row.grid(row=1, column=1, sticky="ew")
        row.columnconfigure(0, weight=1)
        ttk.Entry(row, textvariable=self.v_output).grid(row=0, column=0, sticky="ew")
        ttk.Button(row, text="…", width=3, command=self.pick_output).grid(row=0, column=1, padx=(4, 0))

        f = self._group(right, "음성", 1)
        self._combo(f, "음성 엔진", self.v_engine, ENGINES, 0)
        self._combo(f, "목소리", self.v_voice, VOICES, 1)
        self._scale(f, "말 속도", self.v_speed, 0.7, 1.5, 2, "{:.2f}배")

        f = self._group(right, "AI 이미지", 2)
        ttk.Checkbutton(f, text="배경이 없는 장면에 AI 그림 자동 생성",
                        variable=self.v_auto_img).grid(row=0, column=0, columnspan=2, sticky="w")
        self._combo(f, "그림체", self.v_style, STYLES, 1)
        self._combo(f, "이미지 엔진", self.v_img_engine, IMAGE_ENGINES, 2)
        ttk.Checkbutton(f, text="이전에 만든 그림 무시하고 새로 그리기",
                        variable=self.v_regen).grid(row=3, column=0, columnspan=2, sticky="w")

        f = self._group(right, "움직임", 3)
        self._combo(f, "배경 움직임", self.v_motion, MOTIONS, 0)
        self._scale(f, "움직임 크기", self.v_strength, 0.05, 0.3, 1, "{:.0%}", )
        self._scale(f, "장면 전환", self.v_transition, 0.0, 1.5, 2, "{:.1f}초")

        f = self._group(right, "배경음악 (선택)", 4)
        row = ttk.Frame(f)
        row.grid(row=0, column=0, columnspan=2, sticky="ew")
        row.columnconfigure(0, weight=1)
        ttk.Entry(row, textvariable=self.v_bgm).grid(row=0, column=0, sticky="ew")
        ttk.Button(row, text="찾기", command=self.pick_bgm, width=5).grid(row=0, column=1, padx=(4, 0))
        ttk.Button(row, text="빼기", command=lambda: self.v_bgm.set(""), width=5).grid(row=0, column=2, padx=(4, 0))
        self._scale(f, "음악 볼륨", self.v_bgm_vol, 0.0, 0.5, 1, "{:.0%}")

        # 아래: 실행
        bottom = ttk.Frame(root)
        bottom.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(10, 0))
        bottom.columnconfigure(1, weight=1)
        root.rowconfigure(1, weight=0)

        self.btn_make = ttk.Button(bottom, text="▶  영상 만들기", style="Big.TButton",
                                   command=self.start)
        self.btn_make.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(0, 10))
        self.progress = ttk.Progressbar(bottom, maximum=100,
                                        style="Green.Horizontal.TProgressbar")
        self.progress.grid(row=0, column=1, sticky="ew")
        ttk.Label(bottom, textvariable=self.v_status).grid(row=1, column=1, sticky="w")
        btns = ttk.Frame(bottom)
        btns.grid(row=0, column=2, rowspan=2, padx=(10, 0))
        self.btn_stop = ttk.Button(btns, text="■ 중지", command=self.stop, state="disabled")
        self.btn_stop.pack(fill="x")
        self.btn_play = ttk.Button(btns, text="▶ 결과 영상 열기", command=self.open_result,
                                   state="disabled")
        self.btn_play.pack(fill="x", pady=2)
        ttk.Button(btns, text="폴더 열기", command=self.open_folder).pack(fill="x")

        self.log = tk.Text(bottom, height=7, state="disabled", font=self._mono(9),
                           background="#1e1e1e", foreground="#d4d4d4", relief="flat")
        self.log.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 0))

    def _scrollable(self, parent) -> ttk.Frame:
        """창이 작아도 설정이 잘리지 않도록 스크롤되는 오른쪽 패널."""
        outer = ttk.Frame(parent)
        outer.grid(row=0, column=1, sticky="nsew")
        outer.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0,
                           background=ttk.Style(self).lookup("TFrame", "background"))
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.columnconfigure(0, weight=1)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.grid(row=0, column=0, sticky="nsew")

        def refresh(_=None):
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(win, width=canvas.winfo_width())
            need = inner.winfo_reqheight() > canvas.winfo_height()
            bar.grid(row=0, column=1, sticky="ns") if need else bar.grid_remove()

        inner.bind("<Configure>", refresh)
        canvas.bind("<Configure>", refresh)

        def wheel(e):
            if inner.winfo_reqheight() <= canvas.winfo_height():
                return
            step = -1 if (e.num == 4 or e.delta > 0) else 1
            canvas.yview_scroll(step * (1 if abs(e.delta) < 120 else abs(e.delta) // 120), "units")

        def bind_wheel(_):
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.bind_all(ev, wheel)

        def unbind_wheel(_):
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.unbind_all(ev)

        outer.bind("<Enter>", bind_wheel)
        outer.bind("<Leave>", unbind_wheel)
        return inner

    def _mono(self, size):
        if sys.platform == "win32":
            return ("맑은 고딕", size)
        if sys.platform == "darwin":
            return ("Apple SD Gothic Neo", size + 1)
        return ("NanumGothic", size)

    def _group(self, parent, title, row):
        f = ttk.LabelFrame(parent, text=title, padding=8)
        f.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        f.columnconfigure(1, weight=1)
        return f

    def _combo(self, parent, label, var, options, row):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
        ttk.Combobox(parent, textvariable=var, values=list(options), state="readonly") \
            .grid(row=row, column=1, sticky="ew")

    def _scale(self, parent, label, var, lo, hi, row, fmt):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
        box = ttk.Frame(parent)
        box.grid(row=row, column=1, sticky="ew")
        box.columnconfigure(0, weight=1)
        val = ttk.Label(box, width=7, anchor="e")
        val.grid(row=0, column=1)
        upd = lambda *_: val.configure(text=fmt.format(var.get()))  # noqa: E731
        ttk.Scale(box, from_=lo, to=hi, variable=var, command=upd).grid(row=0, column=0, sticky="ew")
        var.trace_add("write", upd)
        upd()

    # ------------------------------------------------------------ 대본 편집
    def _on_text_change(self, _=None):
        self.text.edit_modified(False)
        self._highlight()

    def _highlight(self):
        body = self.text.get("1.0", "end-1c")
        for tag in ("dir", "title"):
            self.text.tag_remove(tag, "1.0", "end")
        for i, line in enumerate(body.split("\n"), 1):
            s = line.strip()
            if re.match(r"^\[.*\]$", s):
                self.text.tag_add("dir", f"{i}.0", f"{i}.end")
            elif s.startswith("#"):
                self.text.tag_add("title", f"{i}.0", f"{i}.end")
        scenes = [b for b in re.split(r"\n\s*\n", body.strip()) if b.strip()]
        sents = len(re.findall(r"[.!?…]", body))
        spoken = re.sub(r"^\s*\[.*\]\s*$", "", body, flags=re.M)  # 지시문 줄 제외
        chars = len(re.sub(r"[\s#]", "", spoken))
        self.info.configure(text=f"장면 {len(scenes)}개 · 문장 약 {sents}개 · "
                                 f"예상 길이 약 {chars / 4.5 + sents * 0.5:.0f}초")

    def _insert_block(self, line: str, body: str = "여기에 장면 내용을 쓰세요."):
        """커서 위치에 새 장면 블록 삽입 (앞뒤로 빈 줄 확보)."""
        idx = self.text.index("insert lineend")
        before = self.text.get("1.0", idx)
        trailing = len(before) - len(before.rstrip("\n"))
        prefix = "" if not before.strip() else "\n" * max(0, 2 - trailing)
        block = f"{prefix}{line}\n{body}\n" if line else f"{prefix}{body}\n"
        self.text.insert(idx, block)
        # 본문 부분 선택해서 바로 고쳐 쓸 수 있게
        end = self.text.index(f"{idx}+{len(block) - 1}c")
        start = self.text.index(f"{end}-{len(body)}c")
        self.text.tag_remove("sel", "1.0", "end")
        self.text.tag_add("sel", start, end)
        self.text.mark_set("insert", end)
        self.text.see(end)
        self.text.focus_set()

    def ins_title(self):
        self.text.insert("1.0", "# 영상 제목\n\n")
        self.text.tag_add("sel", "1.2", "1.7")
        self.text.focus_set()

    def ins_scene(self):
        self._insert_block("")

    def ins_image(self):
        p = filedialog.askopenfilename(
            title="장면 배경 이미지 선택",
            filetypes=[("이미지", "*.jpg *.jpeg *.png *.webp *.bmp"), ("모든 파일", "*.*")])
        if p:
            self._insert_block(f"[이미지: {p}]")

    def ins_ai(self):
        win = tk.Toplevel(self)
        win.title("AI 그림 설명")
        win.transient(self)
        ttk.Label(win, text="어떤 그림을 그릴까요? (비워 두면 장면 내용을 보고 자동으로 그립니다)",
                  padding=10).pack()
        e = ttk.Entry(win, width=60)
        e.pack(padx=10)
        e.focus_set()

        def ok(_=None):
            desc = e.get().strip()
            win.destroy()
            self._insert_block(f"[그림: {desc}]" if desc else "[그림]")

        ttk.Button(win, text="넣기", command=ok).pack(pady=10)
        e.bind("<Return>", ok)

    def ins_color(self):
        c = colorchooser.askcolor(title="장면 배경색")[1]
        if c:
            self._insert_block(f"[배경: {c}]")

    def new_script(self):
        if messagebox.askyesno("새 대본", "지금 대본을 지우고 새로 시작할까요?"):
            self.text.delete("1.0", "end")
            self.text.insert("1.0", SAMPLE)
            self.script_path = None

    def open_script(self):
        p = filedialog.askopenfilename(title="대본 열기",
                                       filetypes=[("텍스트", "*.txt"), ("모든 파일", "*.*")])
        if p:
            self.script_path = Path(p)
            self.text.delete("1.0", "end")
            self.text.insert("1.0", self.script_path.read_text(encoding="utf-8"))
            self.v_output.set(str(self.script_path.with_suffix(".mp4")))

    def save_script(self) -> bool:
        if not self.script_path:
            p = filedialog.asksaveasfilename(title="대본 저장", defaultextension=".txt",
                                             filetypes=[("텍스트", "*.txt")])
            if not p:
                return False
            self.script_path = Path(p)
        self.script_path.write_text(self.text.get("1.0", "end-1c"), encoding="utf-8")
        self.v_status.set(f"대본 저장됨: {self.script_path.name}")
        return True

    # ------------------------------------------------------------ 파일 선택
    def pick_output(self):
        p = filedialog.asksaveasfilename(title="영상 저장 위치", defaultextension=".mp4",
                                         initialfile=Path(self.v_output.get()).name,
                                         filetypes=[("MP4 영상", "*.mp4")])
        if p:
            self.v_output.set(p)

    def pick_bgm(self):
        p = filedialog.askopenfilename(title="배경음악",
                                       filetypes=[("오디오", "*.mp3 *.wav *.m4a *.ogg"), ("모든 파일", "*.*")])
        if p:
            self.v_bgm.set(p)

    # ------------------------------------------------------------ 실행
    def _command(self, script_file: Path) -> list[str]:
        # exe면 자기 자신을 '--worker' 모드로, 아니면 파이썬으로 video_maker.py 실행
        runner = ([sys.executable, "--worker"] if FROZEN
                  else [sys.executable, "-u", str(APP_DIR / "video_maker.py")])
        cmd = [*runner, str(script_file),
               "-o", self.v_output.get(),
               "--format", FORMATS[self.v_format.get()],
               "--engine", ENGINES[self.v_engine.get()],
               "--voice", VOICES[self.v_voice.get()],
               "--speed", f"{self.v_speed.get():.2f}",
               "--motion", MOTIONS[self.v_motion.get()],
               "--motion-strength", f"{self.v_strength.get():.3f}",
               "--transition", f"{self.v_transition.get():.2f}",
               "--image-engine", IMAGE_ENGINES[self.v_img_engine.get()],
               "--image-style", STYLES[self.v_style.get()]]
        if self.v_auto_img.get():
            cmd.append("--auto-images")
        if self.v_regen.get():
            cmd.append("--regen-images")
        if self.v_bgm.get().strip():
            cmd += ["--bgm", self.v_bgm.get().strip(), "--bgm-volume", f"{self.v_bgm_vol.get():.3f}"]
        return cmd

    def start(self):
        body = self.text.get("1.0", "end-1c").strip()
        if not body:
            messagebox.showwarning("대본 없음", "대본을 먼저 써 주세요.")
            return
        out = Path(self.v_output.get()).expanduser()
        if out.suffix.lower() != ".mp4":
            out = out.with_suffix(".mp4")
            self.v_output.set(str(out))
        out.parent.mkdir(parents=True, exist_ok=True)
        bgm = self.v_bgm.get().strip()
        if bgm and not Path(bgm).exists():
            messagebox.showerror("배경음악", f"배경음악 파일이 없습니다:\n{bgm}")
            return

        # 대본 파일 준비: 열어 둔 파일이 있으면 그 자리에 저장 (상대 경로 이미지 유지)
        if self.script_path:
            self.script_path.write_text(body + "\n", encoding="utf-8")
            script_file = self.script_path
        else:
            script_file = out.with_name(out.stem + "_대본.txt")
            script_file.write_text(body + "\n", encoding="utf-8")

        self._save_settings()
        self._clear_log()
        self.progress["value"] = 0
        self.n_images = self.n_voice = 0
        self.btn_make.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.btn_play.configure(state="disabled")
        self.v_status.set("시작합니다…")

        cmd = self._command(script_file)
        self._log("$ 영상 만들기 시작\n")

        def worker():
            env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            try:
                self.proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    encoding="utf-8", errors="replace", cwd=str(APP_DIR), env=env,
                    creationflags=flags)
                for line in self.proc.stdout:  # 텍스트 모드라 '\r'도 줄바꿈으로 처리됨
                    self.log_q.put(("line", line.rstrip("\n")))
                code = self.proc.wait()
            except Exception as e:  # noqa: BLE001
                self.log_q.put(("line", f"실행 오류: {e}"))
                code = -1
            self.log_q.put(("done", code))

        threading.Thread(target=worker, daemon=True).start()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.v_status.set("중지했습니다.")

    # 진행률: 이미지 0~35%, 음성 35~55%, 렌더링 55~100%
    def _progress_from(self, line: str):
        m = re.search(r"AI 이미지 (\d+)장", line)
        if m:
            self.n_images = int(m.group(1))
        m = re.search(r"\[이미지 (\d+)/(\d+)\]", line)
        if m:
            k, n = map(int, m.groups())
            self.progress["value"] = 35 * (k - 1) / n
            self.v_status.set(f"AI 그림 그리는 중… ({k}/{n})  무료 엔진은 장당 최대 45초 걸려요")
        m = re.search(r"\[음성 (\d+)/(\d+)\]", line)
        if m:
            k, n = map(int, m.groups())
            base = 35 if self.n_images else 0
            span = 20 if self.n_images else 40
            self.progress["value"] = base + span * k / n
            self.v_status.set(f"음성 만드는 중… ({k}/{n})")
        m = re.search(r"영상 렌더링\s+([\d.]+)%", line)
        if m:
            base = 55 if self.n_images else 40
            self.progress["value"] = base + (100 - base) * float(m.group(1)) / 100
            self.v_status.set(f"영상 만드는 중… {float(m.group(1)):.0f}%")
        if "기다립니다" in line:
            self.v_status.set("무료 이미지 사용 제한으로 잠시 기다리는 중…")

    def _poll_log(self):
        try:
            while True:
                kind, val = self.log_q.get_nowait()
                if kind == "line":
                    if val.strip():
                        self._log(val + "\n")
                        self._progress_from(val)
                else:
                    self._finish(val)
        except queue.Empty:
            pass
        self.after(100, self._poll_log)

    def _finish(self, code: int):
        self.btn_make.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.proc = None
        if code == 0:
            self.progress["value"] = 100
            self.v_status.set(f"완성! {self.v_output.get()}")
            self.btn_play.configure(state="normal")
            if messagebox.askyesno("완성", "영상이 만들어졌습니다.\n지금 열어 볼까요?"):
                self.open_result()
        elif self.v_status.get() != "중지했습니다.":
            self.v_status.set("실패했습니다. 아래 기록을 확인하세요.")
            messagebox.showerror("실패", "영상 만들기에 실패했습니다.\n아래 기록의 마지막 부분을 확인하세요.")

    def _log(self, s: str):
        self.log.configure(state="normal")
        self.log.insert("end", s)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    # ------------------------------------------------------------ 열기
    @staticmethod
    def _open(path: Path):
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])

    def open_result(self):
        p = Path(self.v_output.get())
        if p.exists():
            self._open(p)

    def open_folder(self):
        p = Path(self.v_output.get()).parent
        p.mkdir(parents=True, exist_ok=True)
        self._open(p)

    # ------------------------------------------------------------ 설정 저장
    def _setting_vars(self):
        return {k: v for k, v in vars(self).items() if k.startswith("v_") and k != "v_status"}

    def _save_settings(self):
        data = {k: v.get() for k, v in self._setting_vars().items()}
        data["script"] = self.text.get("1.0", "end-1c")
        data["script_path"] = str(self.script_path) if self.script_path else ""
        try:
            SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _load_settings(self):
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._highlight()
            return
        choices = {"v_format": FORMATS, "v_engine": ENGINES, "v_voice": VOICES,
                   "v_img_engine": IMAGE_ENGINES, "v_style": STYLES, "v_motion": MOTIONS}
        for k, v in self._setting_vars().items():
            if k in choices and data.get(k) not in choices[k]:
                continue  # 목록에 없는 옛 값은 무시
            if k in data:
                try:
                    v.set(data[k])
                except tk.TclError:
                    pass
        if data.get("script"):
            self.text.delete("1.0", "end")
            self.text.insert("1.0", data["script"])
        if data.get("script_path") and Path(data["script_path"]).exists():
            self.script_path = Path(data["script_path"])
        self._highlight()

    def _on_close(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno("종료", "영상을 만드는 중입니다. 중지하고 닫을까요?"):
                return
            self.proc.terminate()
        self._save_settings()
        self.destroy()


def _ensure_stream(name: str, fd: int, std_handle: int):
    """창 없는 exe에서는 sys.stdout이 None일 수 있어, GUI가 넘겨준 파이프에 직접 연결."""
    stream = getattr(sys, name)
    if stream is not None:
        stream.reconfigure(encoding="utf-8", line_buffering=True)
        return
    try:
        stream = open(fd, "w", encoding="utf-8", buffering=1, closefd=False)
    except OSError:
        if sys.platform != "win32":
            return
        import ctypes
        import msvcrt

        handle = ctypes.windll.kernel32.GetStdHandle(std_handle)
        stream = open(msvcrt.open_osfhandle(handle, os.O_WRONLY), "w",
                      encoding="utf-8", buffering=1)
    setattr(sys, name, stream)


def run_worker():
    """exe 내부에서 영상 제작 엔진(video_maker)을 실행."""
    _ensure_stream("stdout", 1, -11)
    _ensure_stream("stderr", 2, -12)
    import video_maker

    sys.argv = [sys.argv[0], *sys.argv[2:]]
    video_maker.main()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        run_worker()
    else:
        App().mainloop()
