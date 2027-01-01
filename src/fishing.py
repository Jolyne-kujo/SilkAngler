"""Run one timed fishing session. Each transition requires its own on-screen cue."""
from time import monotonic

from anchor import Anchor
from bite import transient
from terrain import deck
from controls import Halt
from vision import pose, prompt, flash, visible, strike, glow_distance

WAIT_INTERVAL = 1 / 22  # Limit screen grabs only while waiting for a bite.
CHARGE = {"近": .30, "中": 1.02, "远": 2.20}
# Conservative observed horizontal spans from the settled pose to the float
# in the 960-pixel analysis view. The cast can run farther on a lower bank.
CAST_SPAN = {"近": 200, "中": 310, "远": 470}


class Reposition(Halt):
    """Stop inputs and leave a prominent, non-modal message on the dashboard."""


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
        raise Reposition("请收竿，避开遮挡，在岸边站稳并面向水面。")

    def run(self):
        self.show("确认钓位", "检查站姿、朝向和脚下的地面。")
        self.keys.pause(.35)
        self.home, first = self.stand(initial=True)
        self.side = self.home.facing
        self.anchor = Anchor(first, self.home.x, self.home.foot)
        self.trace("起点", self.home)
        self.keys.deadline = monotonic() + self.cfg["minutes"] * 60
        self.update(deadline=self.keys.deadline)
        while True:
            p, f = self.stand(initial=True)
            if p.facing != self.side or abs(p.foot-self.home.foot) > 15:
                raise Reposition("朝向或站位改变，请重新站好。")
            if self.cfg["pickup"]:
                shift = self.anchor.shift(f)
                if shift is not None and abs(p.x - self.home.x - shift) > 19:
                    raise Reposition("已经偏离起点。请站回钓位，面向水面。")
            self.cast()
            bite = self.wait_bite()
            if not bite:
                self.misses += 1
                if self.misses >= 2:
                    raise Reposition("连续两竿未能完成。请检查丝量、位置与抛竿距离。")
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
        prev = None
        span = CAST_SPAN[self.cfg["distance"]]
        clipped = 0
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
                room = 959 - p.x if self.side == 1 else p.x
                clipped = clipped + 1 if room < span and t - started > 1.4 else 0
                if clipped >= 3 or (room < span + 90 and t - started > 35):
                    raise Reposition("浮漂可能在屏外或被遮挡。请收竿，缩短抛竿距离或换个位置。")
                # A missed fish can cause a second splash as the player jerks forward.
                if p.score > .87:
                    spike = strike(frame, p) or transient(frame, prev, p)
                    if not spike:
                        quiet += 1
                    elif quiet >= 3 and t-started > .65:
                        self.bites += 1
                        self.trace("咬钩特效", spike, p)
                        return p
                    prev = frame
                else:
                    prev = None
            else:
                clipped = 0
                prev = None
            if p.name == "stand" and p.score > .84 and t-started > 1.4:
                if not entered:
                    raise Reposition("未能抛竿。请靠近水面，检查钓具、丝量和组合键。")
                return None
            if not entered and t-started > 3.5:
                raise Reposition("未识别到持竿姿势，请确认按键和身旁的水面。")
            if entered and t-last_seen > 1.6:
                raise Reposition("持竿画面消失。请收竿，换到人物和浮漂都看得清的位置。")
            if t-started > 65:
                raise Reposition("65 秒未看到咬钩。请收竿，检查鱼群或换到无遮挡的钓位。")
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
            raise Reposition("看不清原来的地面，已停止移动。")
        return x - self.home.x - shift

    def move(self, direction, seconds):
        self.trace("移动", direction, round(seconds,3))
        self.keys.tap(self.cfg["left" if direction < 0 else "right"], seconds)

    def collect(self, before, player):
        self.show("寻找掉落物", "跟踪地上的光，靠近后等“拾取”提示。")
        x, y = player.x, player.foot
        start_shift = self.anchor.shift(before)
        moved = False
        confirmed = False
        target = None
        attempts = 0
        # Foreground scenery can hide the glow for a few frames. Keep the last
        # world position until either the label appears or the area is checked.
        for step in range(11):
            stop_at = monotonic() + .55
            seen = 0
            aligned = 0
            label = False
            while True:
                f = self.frame()
                score, px = prompt(f, x, y)
                if score > .63:
                    label = True
                    break
                shift = self.anchor.shift(f) if start_shift is not None else None
                if shift is not None:
                    if not moved and abs(x - self.home.x - shift) > 27:
                        raise Reposition("镜头偏移过大。请回到平地，面向水面。")
                    aligned += 1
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
                if aligned < 2 and not confirmed:
                    raise Reposition("看不清掉落位置。请手动检查，换到地面清楚的钓位。")
                self.trace("地面已清空" if confirmed else "无拾取提示或发光物，跳过")
                break
            if shift is None:
                # A bouncing drop can land beside us while the camera settles.
                if step < 4:
                    continue
                raise Reposition("地面被遮挡。请检查身旁的掉落物，手动回到钓位。")
            current = pose(f, ("stand",), near=(x, y))
            if current.score < .70 or abs(current.foot - y) >= 13:
                raise Reposition("人物被遮挡或地面有坡度。请手动拾取，回到钓位。")
            x = current.x
            travel = (player.x + shift - start_shift - x) * self.side
            remaining = target - travel
            self.trace("发光位置",target,"已移动",round(travel,1),"命中帧",seen)
            if abs(travel) > 272 or travel < -26:
                raise Reposition("已走出拾取范围，请手动回到钓点。")
            if abs(remaining) <= 22:
                if seen >= 2:
                    # Allow a jumping fish to land before deciding no prompt exists.
                    if step < 7:
                        continue
                    raise Reposition("附近仍有发光物，但未出现拾取提示。请检查游戏画面。")
                if not confirmed and attempts and step < 7:
                    target = None
                    continue
                self.trace("附近没有发光物或拾取提示")
                break
            direction = -self.side if remaining > 0 else self.side
            allowed = 251-travel if remaining > 0 else travel
            distance = min(abs(remaining)-7, allowed, 82)
            if direction == -self.side and not deck(f, x, y, direction, distance):
                distance = 36 if distance > 36 and deck(f, x, y, direction, 36) else 0
            if distance < 12:
                if seen >= 2:
                    if not moved and step < 2:
                        continue
                    raise Reposition("通往掉落物的地面不清。请手动拾取后回到钓位。")
                break
            self.move(direction, distance / 280)
            moved = True
        else:
            raise Reposition("仍未确认拾取完成，已停止。")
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
                raise Reposition("偏离原位过远，请手动返回。")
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
        raise Reposition("未能精确回位，已停止。请面向水面重新开始。")
