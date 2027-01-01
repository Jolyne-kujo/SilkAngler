"""The fishing assistant's main window. All callbacks run on Tk's main thread."""

import math
import string
import tkinter as tk
from collections.abc import Callable
from functools import lru_cache
from tkinter import font, ttk

from PIL import Image, ImageDraw, ImageTk


DEFAULTS = {"modifier": "S", "cast": "H", "reel": "H", "distance": "近",
            "pickup": True, "left": "A", "right": "D", "collect": "W",
            "rate": 12, "minutes": 30}
DISTANCES = ("近", "中", "远")
PICKUP_KEYS = ("left", "right", "collect")
KEYS = (*string.ascii_uppercase, *string.digits, "Space", "Up", "Down", "Left",
        "Right", "Shift", "Ctrl")
BG, PANEL, FIELD, BORDER = "#0c1523", "#12283a", "#152438", "#32465c"
TEXT, MUTED, AQUA, RED = "#f0f6fa", "#a4bacb", "#60e0cb", "#ffa8a3"
WIDTH, HEIGHT, PAD = 528, 672, 24


def _read(values: dict) -> dict:
    result = {"distance": values["distance"], "pickup": values["pickup"]}
    if result["distance"] not in DISTANCES:
        raise ValueError("请选择抛竿距离。")
    for name in ("modifier", "cast", "reel", *PICKUP_KEYS):
        key = values[name]
        if name == "modifier" and key in ("无", ""):
            key = ""
        elif key not in KEYS:
            raise ValueError("请选择有效的键盘按键。")
        result[name] = key
    if result["modifier"] == result["cast"]:
        raise ValueError("组合键和抛竿键不能相同。单键抛竿时，组合键选“无”。")
    if result["pickup"] and len({result[key] for key in PICKUP_KEYS}) != 3:
        raise ValueError("左移、右移和拾取需要三个不同的按键。")
    try:
        minutes = float(str(values["minutes"]).strip().replace("。", "."))
        if not 0.1 <= minutes <= 1440:
            raise ValueError
    except ValueError:
        raise ValueError("时长可填 0.1 到 1440 分钟，支持小数。") from None
    try:
        rate = int(str(values["rate"]).strip())
        if not 5 <= rate <= 20:
            raise ValueError
    except ValueError:
        raise ValueError("连按速度请填 5 到 20 之间的整数。") from None
    return dict(result, minutes=minutes, rate=rate)


def _clock(seconds: float) -> str:
    hours, rest = divmod(math.ceil(max(0, seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    prefix = f"{hours:02}:" if hours else ""
    return f"{prefix}{minutes:02}:{seconds:02}"


def _float_icon(size: int) -> Image.Image:
    """A slanted float and two ripples, drawn at high resolution for the taskbar."""
    icon = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((0, 0, 255, 255), 70, "#17374a")
    draw.ellipse((34, 152, 218, 202), outline=AQUA, width=8)
    draw.line((128, 161, 170, 42), fill="#ffe6bf", width=12)
    draw.ellipse((158, 30, 182, 54), fill="#ff9670")
    draw.polygon(((110, 117), (136, 81), (157, 88), (157, 133),
                  (131, 169), (111, 162)), fill="#f6fcff")
    draw.polygon(((110, 117), (136, 81), (157, 88), (157, 133)), fill="#ff896e")
    draw.arc((63, 156, 192, 185), 10, 174, fill="#ecffff", width=7)
    draw.ellipse((63, 82, 75, 94), fill=AQUA)
    return icon.resize((size, size), Image.Resampling.LANCZOS)


class App(tk.Tk):
    """Display a controller snapshot with refresh(), or start through the F8 handler."""

    def __init__(self, settings: dict, on_start: Callable[[dict], str | None],
                 on_stop: Callable[[], None], on_close: Callable[[], None]):
        super().__init__()
        self.withdraw()
        self._begin, self._stop = on_start, on_stop
        self._running = False
        self._status = {}
        self._error = ""
        self._duration = 0.0
        dpi = self.winfo_fpixels("1i") / 96
        width, height = self.winfo_screenwidth(), self.winfo_screenheight()
        chrome = max(116, round(92 * dpi))
        self._scale = min(dpi, (height - chrome) / HEIGHT, (width - 40) / WIDTH)
        px = self._px
        self.title("丝之歌钓鱼助手")
        self.protocol("WM_DELETE_WINDOW", on_close)
        # A short press in the visible window can fall between polling ticks.
        self.bind("<F9>", lambda event: self._stop() if self._running else None)
        self.configure(bg=BG)
        self.resizable(False, False)
        left = (width - px(WIDTH)) // 2
        top = max(0, (height - px(HEIGHT) - round(80*dpi)) // 2)
        size = px(WIDTH), px(HEIGHT)
        self.minsize(*size)
        self.maxsize(*size)
        self.geometry(f"{size[0]}x{size[1]}+{left}+{top}")
        self._icon = ImageTk.PhotoImage(_float_icon(px(48)))
        self.iconphoto(True, self._icon)
        self._view = tk.Canvas(self, width=px(WIDTH), height=px(HEIGHT), bg=BG,
                               bd=0, highlightthickness=0)
        self._view.pack()
        self._values = {name: tk.BooleanVar(self) if name == "pickup" else tk.StringVar(self)
                        for name in DEFAULTS}
        self._inputs = {}
        self._items = {}
        self._draw_header()
        self._draw_settings()
        self._draw_action()
        self._fill({**DEFAULTS, **settings})
        for var in self._values.values():
            var.trace_add("write", self._edited)
        self.refresh({})
        self.deiconify()

    def _px(self, n):
        return round(n * self._scale)

    @lru_cache(maxsize=24)
    def _font(self, size, bold=False, mono=False):
        return font.Font(self, family="Consolas" if mono else "Microsoft YaHei UI",
                         size=-max(1, self._px(size)), weight="bold" if bold else "normal")

    def _text(self, x, y, value, size=14, color=MUTED, bold=False, *,
              name=None, anchor="w", mono=False, width=0):
        item = self._view.create_text(self._px(x), self._px(y), text=value,
                                      font=self._font(size, bold, mono), fill=color,
                                      anchor=anchor, width=self._px(width))
        if name:
            self._items[name] = item
        return item

    def _set(self, name, text, color=None):
        item = self._items[name]
        self._view.itemconfigure(item, text=text, **({"fill": color} if color else {}))
        if name not in ("stage", "detail") or not text:
            return
        limit = self._px(330 if name == "stage" else 201)
        axis = 2 if name == "stage" else 3
        if self._view.bbox(item)[axis] <= limit:
            return
        # Bound long diagnostic strings without covering the clock or the counters.
        lo, hi = 0, len(text)
        while hi - lo > 1:
            mid = (lo + hi) // 2
            self._view.itemconfigure(item, text=text[:mid] + "…")
            if self._view.bbox(item)[axis] <= limit:
                lo = mid
            else:
                hi = mid
        self._view.itemconfigure(item, text=text[:lo] + "…")

    def _line(self, x1, y1, x2, y2, color=BORDER, weight=1):
        return self._view.create_line(*map(self._px, (x1, y1, x2, y2)),
                                      fill=color, width=max(1, self._px(weight)))

    def _draw_header(self):
        px, view = self._px, self._view
        view.create_image(px(PAD), px(16), image=self._icon, anchor="nw")
        self._text(85, 29, "丝之歌钓鱼助手", 22, TEXT, True)
        self._text(85, 57, "站在钓点，面朝水面，先收竿。", 13)
        self._text(504, 30, "", 13, name="game", anchor="e")

        panel = Image.new("RGBA", (960, 370))
        draw = ImageDraw.Draw(panel)
        draw.rounded_rectangle((0, 0, 959, 369), 32, PANEL, outline="#254457", width=2)
        for i in range(5):
            draw.arc((500 + 35 * i, -210 - i * 22, 1120 + 32 * i, 108 + i * 13),
                     113, 169, fill="#1b3a4e", width=2)
        self._panel = ImageTk.PhotoImage(panel.resize((px(480), px(185)), Image.Resampling.LANCZOS))
        view.create_image(px(PAD), px(87), anchor="nw", image=self._panel)
        self._text(44, 109, "当前状态", 13)
        self._text(484, 109, "", 13, name="time_title", anchor="e")
        self._text(44, 137, "", 21, AQUA, True, name="stage")
        self._text(484, 137, "", 29, TEXT, True, name="clock", anchor="e", mono=True)
        self._text(44, 157, "", 13, name="detail", anchor="nw", width=440)
        self._line(44, 204, 484, 204, BORDER, 2)
        self._progress = self._line(44, 204, 44, 204, AQUA, 2)
        for i, (key, label) in enumerate((("casts", "抛竿"), ("bites", "咬钩"), ("catches", "拾取"))):
            self._text(53 + 154*i, 238, label)
            self._text(167 + 154*i, 238, "0", 22, TEXT, True, name=key, anchor="e", mono=True)
            if i < 2:
                self._line(187 + 154*i, 226, 187 + 154*i, 250)

        # A non-modal notice keeps the counters visible and leaves focus with the game.
        warn = "#ffcb7a"
        view.create_rectangle(px(34), px(96), px(494), px(209), fill=PANEL,
                              outline="", tags="notice")
        view.create_line(px(44), px(204), px(484), px(204), width=px(2),
                         fill=warn, tags="notice")
        view.create_text(px(44), px(124), text="请调整钓位", font=self._font(28, True),
                         anchor="w", fill=warn, tags="notice")
        view.create_text(px(484), px(124), text="站好后按 F8 开始", font=self._font(15, True),
                         anchor="e", fill=TEXT, tags="notice")
        view.create_text(px(44), px(151), font=self._font(16), anchor="nw", fill=TEXT,
                         width=px(440), tags=("notice", "reason"))
        view.itemconfigure("notice", state="hidden")

    def _draw_settings(self):
        px = self._px
        self._text(PAD, 302, "钓鱼设置", 16, TEXT, True)
        self._line(106, 302, 418, 302, "#233549")
        self._reset = tk.Button(self, text="恢复默认", bg=BG, fg=AQUA, activebackground=BG,
                                activeforeground=TEXT, disabledforeground=MUTED, bd=0,
                                highlightthickness=0, relief="flat", cursor="hand2",
                                font=self._font(13), command=lambda: self._fill(DEFAULTS))
        self._reset.place(x=px(426), y=px(288), width=px(78), height=px(28))
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Sea.TCombobox", fieldbackground=FIELD, background=FIELD,
                        foreground=TEXT, selectbackground=FIELD, selectforeground=TEXT,
                        bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD,
                        arrowcolor=AQUA, arrowsize=px(15), padding=(px(9), px(3)))
        style.map("Sea.TCombobox", fieldbackground=[("readonly", FIELD)],
                  background=[("active", "#20354b")], foreground=[("disabled", MUTED), ("readonly", TEXT)],
                  bordercolor=[("focus", AQUA), ("active", AQUA)], arrowcolor=[("disabled", MUTED)])
        for prop, value in (("background", FIELD), ("foreground", TEXT), ("selectBackground", AQUA),
                            ("selectForeground", BG), ("font", self._font(15))):
            self.option_add("*TCombobox*Listbox." + prop, value)
        for i, (name, label) in enumerate((
            ("modifier", "组合键"), ("cast", "抛竿键"), ("distance", "抛竿距离"), ("reel", "QTE 连按键"),
            ("pickup", "自动拾取并归位"), ("left", "左移键"), ("right", "右移键"), ("collect", "拾取键"),
        )):
            x = PAD + (i % 4) * 127
            y = 337 + (i // 4) * 76
            self._text(x, y, label)
            if name == "pickup":
                self._pickup = tk.Checkbutton(
                    self, variable=self._values[name], indicatoron=False, command=self._sync_pickup,
                    font=self._font(14, True), bg=FIELD, activebackground="#254659",
                    activeforeground=TEXT, disabledforeground=MUTED, selectcolor="#19444a",
                    cursor="hand2", relief="flat", offrelief="flat", bd=0, highlightthickness=0)
                self._pickup.place(x=px(x), y=px(y+16), width=px(99), height=px(38))
                continue
            keys = {"modifier": ("无", *KEYS), "distance": DISTANCES}.get(name, KEYS)
            combo = ttk.Combobox(self, textvariable=self._values[name], values=keys,
                                 font=self._font(16, True), style="Sea.TCombobox", cursor="hand2",
                                 state="readonly", height=8)
            combo.place(x=px(x), y=px(y+16), width=px(99), height=px(38))
            combo.bind("<MouseWheel>", lambda e: "break")
            if name != "distance":
                combo.bind("<KeyPress>", lambda e, box=combo: self._direct_key(e, box))
            self._inputs[name] = combo
        self._text(137, 372, "+", 19, AQUA, anchor="center")
        self._line(391, 361, 391, 383)
        for name, label, hint, x in (("minutes", "时长（分钟）", "0.1 – 1440", PAD),
                                      ("rate", "连按速度（次/秒）", "5 – 20", 276)):
            self._text(x, 493, label)
            self._text(x+228, 493, hint, 12, anchor="e")
            entry = tk.Entry(self, textvariable=self._values[name], font=self._font(16, True),
                             fg=TEXT, bg=FIELD, insertbackground=AQUA, selectbackground=AQUA,
                             selectforeground=BG, disabledbackground=FIELD, disabledforeground=MUTED,
                             relief="flat", bd=0, highlightthickness=px(1),
                             highlightbackground=BORDER, highlightcolor=AQUA, justify="center")
            entry.place(x=px(x), y=px(509), width=px(228), height=px(39))
            entry.bind("<Return>", lambda e: self.start())
            self._inputs[name] = entry

    def _direct_key(self, event, combo):
        key = event.keysym.upper()
        if len(key) == 1 and key in KEYS and not combo.instate(["disabled"]):
            combo.set(key)
            return "break"

    def _draw_action(self):
        px = self._px
        self._action = tk.Button(self, text="开始钓鱼    F8", bg=AQUA, fg=BG, relief="flat",
                                 activebackground="#99f1e2", activeforeground=BG, cursor="hand2",
                                 font=self._font(17, True), bd=0, highlightthickness=0,
                                 command=lambda: self._stop() if self._running else self.start())
        self._action.place(x=px(PAD), y=px(571), width=px(480), height=px(51))
        self._text(264, 646, "F9 急停     ·     按 Esc 或切出游戏也会停止", 13, anchor="center")

    def _fill(self, values):
        for key, var in self._values.items():
            value = values[key]
            if key == "modifier" and not value:
                value = "无"
            if key == "minutes" and isinstance(value, float) and value.is_integer():
                value = int(value)
            var.set(value)
        self._sync_pickup()

    def _sync_pickup(self):
        enabled = self._values["pickup"].get()
        self._pickup.configure(text="●  已开启" if enabled else "○  已关闭",
                               fg=AQUA if enabled else MUTED,
                               state="disabled" if self._running else "normal")
        for key in PICKUP_KEYS:
            self._inputs[key].configure(state="readonly" if enabled and not self._running else "disabled")

    def _edited(self, *_):
        self._error = ""
        self._render()

    def start(self):
        """Start from either the button or F8 without changing window state or focus."""
        if self._running:
            return
        try:
            settings = _read({name: field.get() for name, field in self._values.items()})
        except ValueError as error:
            self._error = str(error)
        else:
            self._error = self._begin(settings) or ""
            if not self._error:
                self._duration = settings["minutes"] * 60
                self._lock(True)
                return
        self._render()

    def _lock(self, running):
        if self._running == running:
            return
        self._running = running
        for widget in self._inputs.values():
            idle = "readonly" if isinstance(widget, ttk.Combobox) else "normal"
            widget.configure(state="disabled" if running else idle)
        self._sync_pickup()
        self._reset.configure(state="disabled" if running else "normal")
        self._action.configure(text="停止钓鱼    F8" if running else "开始钓鱼    F8",
                               bg=RED if running else AQUA,
                               activebackground="#ffcbc5" if running else "#99f1e2")

    def refresh(self, status: dict):
        """Render a fresh controller snapshot without activating the window."""
        self._lock(bool(status.get("running")))
        if self._status != status or not status:
            self._status = dict(status)
            self._render()

    def _render(self):
        info = self._status
        alert = info.get("attention") and not self._running and not self._error
        if alert:
            self._view.itemconfigure("reason", text=info["detail"])
        self._view.itemconfigure("notice", state="normal" if alert else "hidden")
        if info.get("focused"):
            self._set("game", "●  游戏在前台", AQUA)
        elif info.get("game"):
            self._set("game", "●  已找到游戏", "#ffcf90")
        else:
            self._set("game", "○  等待游戏", MUTED)
        stage = "无法启动" if self._error else (info.get("stage") or "准备就绪")
        detail = self._error or info.get("detail") or "切回游戏后按 F8，或点击下方按钮开始。"
        self._set("stage", stage, RED if self._error else AQUA)
        self._set("detail", detail, RED if self._error else MUTED)
        remaining = info.get("remaining", -1)
        active = self._running and remaining >= 0
        self._set("time_title", "剩余时间" if active else "设定时长")
        if active:
            clock = _clock(remaining)
        else:
            try:
                minutes = float(self._values["minutes"].get().replace("。", "."))
            except ValueError:
                minutes = 0
            clock = _clock(minutes * 60) if 0.1 <= minutes <= 1440 else "--:--"
        self._set("clock", clock)
        progress = min(1, max(0, 1-remaining/self._duration)) if active and self._duration else 0
        self._view.coords(self._progress, *map(self._px, (44, 204, 44 + 440*progress, 204)))
        for key in ("casts", "bites", "catches"):
            self._set(key, str(info.get(key, 0)))
