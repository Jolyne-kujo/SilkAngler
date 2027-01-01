"""Windows launcher. Tk is confined to the main thread."""
import ctypes as c
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import threading
import time

import cv2
from window import dpi, ui_dpi, game_window, active, Screen, kernel, api, w, close
from controls import Keys, Halt, F8, F9, ESC, down
from fishing import Reposition, Session
from ui import App, DEFAULTS, _read

ROOT = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SilkAngler"
PREFS = ROOT / "settings.json"


def load_settings():
    try:
        values = json.loads(PREFS.read_text(encoding="utf-8"))
        if not isinstance(values.get("pickup"), bool):
            return DEFAULTS.copy()
        return _read(values)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return DEFAULTS.copy()


def save_settings(settings):
    tmp = PREFS.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    tmp.replace(PREFS)


def trace(*items):
    logging.info(" ".join(map(str, items)))


class Controller:
    def __init__(self):
        self.state = {}
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.task = None
        self.closing = False
        self.keys_last = down(F8)
        self.ui = App(load_settings(),self.start,self.stop,self.close_app)
        self.next_status = 0.
        self.tick()

    def update(self, **kw):
        with self.lock:
            self.state.update(kw)

    def start(self, settings):
        if self.task and self.task.is_alive():
            return "上次操作正在结束，请稍后再试。"
        hwnd = game_window()
        if not hwnd:
            return "没有找到《丝之歌》游戏窗口，请先打开游戏。"
        try:
            save_settings(settings)
        except OSError:
            return "无法写入本地设置，请检查磁盘空间。"
        self.next_status = 0.
        self.cancel.clear()
        self.update(running=True,attention=False,stage="等待切入游戏",detail="请在 15 秒内切回游戏。",deadline=None,
                    casts=0,bites=0,catches=0)
        self.task = threading.Thread(target=self.worker, args=(hwnd,settings), daemon=False)
        self.task.start()
        return None

    def worker(self, hwnd, settings):
        key = Keys(hwnd, self.cancel)
        screen = None
        try:
            timeout = time.monotonic()+15
            while not active(hwnd):
                if self.cancel.wait(.03) or down(F9) or down(ESC):
                    raise Halt("已取消启动。")
                if time.monotonic() > timeout:
                    raise Halt("等待游戏超时。切回游戏后按 F8 开始。")
            screen = Screen()
            key.check()
            try:
                Session(settings, key, screen, self.update, trace).run()
            finally:
                key.release_all()
        except Reposition as reason:
            trace("请调整钓位", reason)
            self.update(stage="请调整钓位", detail=str(reason), attention=True)
        except Halt as reason:
            trace("停止", reason)
            self.update(stage="定时结束" if str(reason) == "设定时间已到。" else "已停止",detail=str(reason))
        except Exception:
            logging.exception("运行中断")
            self.update(stage="运行中断",detail="请查看 %LOCALAPPDATA%\\SilkAngler\\run.log。")
        finally:
            try:
                if screen:
                    screen.close()
            finally:
                self.update(running=False,deadline=None)

    def stop(self):
        self.cancel.set()

    def close_app(self):
        self.closing = True
        self.stop()

    def tick(self):
        running = self.task is not None and self.task.is_alive()
        if self.closing and not running:
            self.ui.destroy()
            return
        h = down(F8)
        if down(F9) or (running and down(ESC)):
            self.stop()
        elif h and not self.keys_last and not self.closing:
            if running:
                self.stop()
            elif active(game_window()) or self.ui.focus_displayof() is not None:
                self.ui.start()
        self.keys_last = h
        now = time.monotonic()
        if now >= self.next_status:
            hwnd = game_window()
            with self.lock:
                status = self.state.copy()
            end = status.pop("deadline",None)
            status.update(game=bool(hwnd), focused=active(hwnd), remaining=max(0, end-now) if end else -1)
            self.ui.refresh(status)
            self.next_status = now + (.2 if status.get("running") else .75)
        self.ui.after(15, self.tick)


def main():
    dpi()
    ui_dpi()
    cv2.setNumThreads(2)
    mutex = api(kernel, "CreateMutexW", w.HANDLE, w.LPVOID, w.BOOL, w.LPCWSTR)(
        None, False, "Local\\SilkAngler.UserSession.1")
    if not mutex or c.get_last_error()==183:
        if mutex:
            close(mutex)
        c.windll.user32.MessageBoxW(None, "助手已在运行，请从任务栏打开。", "丝之歌钓鱼助手", 64)
        return
    try:
        ROOT.mkdir(parents=True,exist_ok=True)
        logging.basicConfig(level=logging.INFO,format="%(asctime)s %(message)s",handlers=[
            RotatingFileHandler(ROOT/"run.log",maxBytes=192*1024,backupCount=1,encoding="utf-8")])
        app = Controller()
        try:
            app.ui.mainloop()
        finally:
            app.stop()
            if app.task:
                app.task.join()
    finally:
        close(mutex)


if __name__ == "__main__":
    main()
