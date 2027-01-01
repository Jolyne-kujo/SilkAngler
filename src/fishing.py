"""Run one timed fishing session. Each transition requires its own on-screen cue."""
from time import monotonic
import cv2
import numpy as np

from anchor import Anchor
from controls import Halt
from vision import pose, prompt, flash, visible, strike, glow_distance

WAIT_INTERVAL = 1 / 22  # Limit screen grabs only while waiting for a bite.
CHARGE = {"近": .30, "中": 1.02, "远": 2.20}


def deck(frame, x, y, direction, distance):
    """Check that the area behind the player continues as textured ground."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    for offset in range(17, distance + 18, 18):
        col = int(x + direction * offset)
        if not 15 < col < 945 or y > 510:
            return False
        area = gray[y-4:y+26, col-13:col+13]
        if np.mean(cv2.absdiff(area[:, :-2], area[:, 2:])) < 3.6:
            return False
    return True


class Session:
    def __init__(self, settings, keys, screen, update, trace=lambda *a: None):
        self.cfg, self.keys, self.screen = settings, keys, screen
        self.update = update
        self.trace = trace
        self.casts = self.bites = self.catches = 0
        self.stage = ""
        self.misses = 0

    def show(self, stage, detail):
        self.stage = stage
        self.update(stage=stage, detail=detail, casts=self.casts, bites=self.bites, catches=self.catches)
        self.trace(stage, detail)

    def frame(self):
        self.keys.check()
        frame = self.screen.read(self.keys.hwnd)
        self.keys.check()
        if frame is None:
            raise Halt("游戏画面不可用，请将游戏放在前台。")
        if not visible(frame):
            raise Halt("游戏界面已变化，请确认没有暂停或打开菜单。")
        return frame

    def next_frame(self, start, interval):
        self.keys.pause(max(0, interval - (monotonic()-start)))

    def stand(self, initial=False, timeout=3.0):
        until = monotonic() + timeout
        previous = None
        while monotonic() < until:
            frame = self.frame()
            p = pose(frame, ("stand","wait","tug"))
            if p.name == "stand" and p.score >= (.835 if initial else .77):
                if previous and p.facing == previous.facing and abs(p.x-previous.x) <= 4 and abs(p.foot-previous.foot) <= 4:
                    return p, frame
                previous = p
            else:
                previous = None
            self.keys.pause(.075)
        raise Halt("没有确认站立姿势。请收竿，避开遮挡，面向水面后按 F8。")

    def run(self):
        self.show("确认钓位", "检查站姿、朝向和脚下的地面。")
        self.keys.pause(.35)
        self.home, first = self.stand(initial=True)
        self.side = self.home.facing
        self.anchor = Anchor(first, self.home.x, self.home.foot)
        self.trace("起点", self.home)
        if self.cfg["pickup"]:
            if self.anchor.shift(first) is None or not deck(first, self.home.x, self.home.foot, -self.side, 92):
                raise Halt("身后没有足够的平地或纹理不清。换个位置或关闭自动拾取。")
        self.keys.deadline = monotonic() + self.cfg["minutes"] * 60
        self.update(deadline=self.keys.deadline)
        while True:
            p, f = self.stand(initial=True)
            if p.facing != self.side or abs(p.foot-self.home.foot) > 15:
                raise Halt("朝向或站位改变，请重新站好。")
            if self.cfg["pickup"] and abs(self.offset(f, p.x)) > 19:
                raise Halt("当前位置偏离起点，已停止以免走偏。")
            self.cast()
            bite = self.wait_bite()
            if not bite:
                self.misses += 1
                if self.misses >= 2:
                    raise Halt("连续两竿未能完成。请检查丝量、位置与抛竿距离。")
                self.keys.pause(.70)
                continue
            landed = self.reel(bite)
            self.show("等待落地", "等待收线结束，重新确认角色位置。")
            p, frame = self.stand(timeout=4)
            self.misses = 0
            if self.cfg["pickup"]:
                self.keys.pause(.14 if landed else .29)
                self.collect(f, p)
            else:
                self.keys.pause(.68)
            self.keys.pause(.23)

    def cast(self):
        cfg = self.cfg
        self.show("蓄力抛竿", f"第 {self.casts+1} 竿，{cfg['distance']}距离。")
        if cfg["modifier"]:
            self.keys.press(cfg["modifier"])
        try:
            if cfg["modifier"]:
                self.keys.pause(.067)
            self.keys.tap(cfg["cast"], CHARGE[cfg["distance"]])
        finally:
            if cfg["modifier"]:
                self.keys.release(cfg["modifier"])

    def wait_bite(self):
        entered = False
        started = last_seen = monotonic()
        where = (self.home.x, self.home.foot)
        quiet = 0
        while True:
            t = monotonic()
            frame = self.frame()
            p = pose(frame, ("wait", "stand"), self.side, near=where)
            if p.name == "wait" and p.score > .79:
                where = (p.x, p.foot)
                last_seen = t
                if not entered:
                    entered = True
                    self.casts += 1
                    self.show("等待咬钩", "浮漂轻动时继续等待，出现咬钩特效后提竿。")
                spike = strike(frame, p)
                if not spike:
                    quiet += 1
                elif quiet >= 3 and t-started > .65:
                    self.bites += 1
                    self.trace("咬钩特效", spike, p)
                    return p
            elif p.name == "stand" and p.score > .84 and t-started > 1.4:
                if not entered:
                    raise Halt("没有成功抛竿。请检查钓具、丝量、组合键和抛竿距离。")
                return None
            if not entered and t-started > 3.5:
                raise Halt("未识别到持竿姿势，请确认按键和身旁的水面。")
            if entered and t-last_seen > 1.6:
                raise Halt("持竿画面消失，已停止。")
            if t-started > 65:
                raise Halt("超过 65 秒未见咬钩，请检查鱼群、钓位或遮挡。")
            self.next_frame(t, WAIT_INTERVAL)

    def reel(self, start):
        self.show("提竿连按", f"检测到咬钩，正在连按 {self.cfg['reel']}。")
        k = self.keys
        t0 = next_press = monotonic()
        period = 1.0/self.cfg["rate"]
        count = 0
        near = (start.x, start.foot)
        while monotonic() - t0 < 4.4:
            t = monotonic()
            if count:
                f = self.frame()
                p = pose(f, ("land","tug","stand","wait"), self.side, near=near)
                if p.name == "land" and p.score > .74:
                    self.trace("拉起动作", count, p)
                    return True
                if p.name == "stand" and p.score > .83:
                    self.trace("已站立", count)
                    return False
                if t-t0 > .45 and (p.score < .59 or abs(p.x - start.x) > 32):
                    self.trace("收线位移", count, p)
                    return p.score >= .59 and abs(p.x - start.x) > 32
            if monotonic() >= next_press:
                next_press = monotonic() + period
                k.tap(self.cfg["reel"], min(.040,period*.44))
                count += 1
            else:
                self.next_frame(t, min(.025, max(.001,next_press-t)))
        raise Halt("连按后未识别到收线，已停止。请检查 QTE 键。")

    def offset(self, frame, x):
        shift = self.anchor.shift(frame)
        if shift is None:
            raise Halt("看不清原来的地面，已停止移动。")
        return x - self.home.x - shift

    def move(self, direction, seconds):
        self.trace("移动", direction, round(seconds,3))
        self.keys.tap(self.cfg["left" if direction < 0 else "right"], seconds)

    def collect(self, before, player):
        self.show("寻找掉落物", "跟踪地上的光，靠近后等“拾取”提示。")
        x, y = player.x, player.foot
        start_shift = self.anchor.shift(before)
        if start_shift is None or abs(self.offset(self.frame(), x)) > 27:
            raise Halt("镜头位置发生变化，无法安全拾取。")
        moved = False
        confirmed = False
        target = None
        attempts = 0
        # Foreground scenery can hide the glow for a few frames. Keep the last
        # world position until either the label appears or the area is checked.
        for step in range(9):
            stop_at = monotonic() + (.39 if not moved else .48)
            seen = 0
            label = False
            while True:
                f = self.frame()
                score, px = prompt(f, x, y)
                if score > .63:
                    label = True
                    break
                shift = self.anchor.shift(f)
                if shift is not None:
                    spot = glow_distance(before, f, player, shift - start_shift)
                    if spot is not None:
                        seen += 1
                        if seen >= 2:
                            target = spot
                if monotonic() >= stop_at:
                    break
                self.keys.pause(.019)
            if label:
                self.trace("拾取提示", round(score,2), px)
                if attempts >= 3:
                    raise Halt("拾取提示持续存在，已停止。请检查拾取键。")
                attempts += 1
                if self.pick(px, y):
                    self.catches += 1
                    confirmed = True
                    self.update(catches=self.catches)
                    self.show("检查地面", "确认拾取后，检查附近有没有剩余的发光物。")
                    target = None
                continue
            if target is None:
                self.trace("地面已清空" if confirmed else "无拾取提示或发光物，跳过")
                break
            if shift is None:
                raise Halt("看不清原来的地面，已停止移动。")
            current = pose(f, ("stand",), near=(x, y))
            if current.score >= .70 and abs(current.foot - y) < 10:
                x = current.x
            travel = (player.x + shift - start_shift - x) * self.side
            remaining = target - travel
            self.trace("发光位置",target,"已移动",round(travel,1),"命中帧",seen)
            if abs(travel) > 272 or travel < -26:
                raise Halt("已走出拾取范围，请手动回到钓点。")
            if abs(remaining) <= 22:
                if seen >= 2:
                    # Allow a jumping fish to land before deciding no prompt exists.
                    if step < 7:
                        continue
                    raise Halt("附近仍有发光物，但未出现拾取提示。请检查游戏画面。")
                if not confirmed and attempts and step < 7:
                    target = None
                    continue
                self.trace("附近没有发光物或拾取提示")
                break
            direction = -self.side if remaining > 0 else self.side
            allowed = 251-travel if remaining > 0 else travel
            distance = min(abs(remaining)-7, allowed, 103)
            if distance < 12 or (direction == -self.side and not deck(f,x,y,direction,round(distance+3))):
                if seen >= 2:
                    raise Halt("发光物在可安全行走的范围以外，已停止。")
                break
            self.move(direction, distance / 280)
            moved = True
        else:
            raise Halt("仍未确认拾取完成，已停止。")
        if moved:
            self.return_home()

    def pick(self, px, y):
        self.show("拾取", "已看到拾取提示，等待拾取闪光。")
        for attempt in range(2):
            score, px = prompt(self.frame(),px,y)
            if score < .63:
                self.trace("拾取提示已消失，未按键")
                return False
            self.keys.tap(self.cfg["collect"], .084)
            end = monotonic() + 1.52
            while monotonic() < end:
                f = self.frame()
                if flash(f,px,y) > 1630:
                    self.trace("拾取闪光")
                    self.keys.pause(.96)
                    return True
                self.keys.pause(.023)
        return False

    def return_home(self):
        self.show("返回钓位", "对照起点的地面纹理，恢复位置和朝向。")
        k = self.keys
        k.pause(.23)
        for attempt in range(5):
            frame = self.frame()
            p = pose(frame, ("stand",), near=(self.home.x, self.home.foot))
            clear = p.score >= .69 and abs(p.foot-self.home.foot) < 12
            offset = self.offset(frame, p.x if clear else self.home.x)
            if not clear:
                # The character may be behind a foreground column. Retrace only
                # the verified ground on the way back, leaving room to reassess.
                if 55 < -offset*self.side < 273:
                    self.move(self.side, min(.30, (-offset*self.side-35)/282))
                else:
                    k.pause(.105)
                continue
            self.trace("回位偏移", round(offset,1), p)
            if abs(offset) > 272:
                raise Halt("偏离原位过远，请手动返回。")
            # Approach the mark facing the water. Allow a small sub-step error.
            behind = -offset*self.side
            if abs(offset) <= 13:
                if p.score <= .81:
                    k.pause(.105)
                    continue
                if p.facing == self.side:
                    return
            if behind < -12 or (behind < 4 and p.facing != self.side):
                direction = -self.side
                duration = min(.13, (abs(offset)+17)/297)
            else:
                direction = self.side
                duration = min(.59, max(.033, behind/278))
            self.move(direction, duration)
            k.pause(.32)
        raise Halt("未能精确回位，已停止。请面向水面重新开始。")
