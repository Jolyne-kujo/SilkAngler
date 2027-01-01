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
        self.show("确认钓位", "确认大黄蜂已站稳，记录朝向和脚底位置。")
        self.keys.pause(.35)
        self.home, first = self.stand(initial=True)
        self.side = self.home.facing
        self.anchor = Anchor(first, self.home.x, self.home.foot) if self.cfg["pickup"] else None
        self.trace("起点", self.home)
        self.keys.deadline = monotonic() + self.cfg["minutes"] * 60
        self.update(deadline=self.keys.deadline)
        while True:
            p, f = self.stand(initial=True)
            if p.facing != self.side or abs(p.foot-self.home.foot) > 15:
                raise Reposition("朝向或站位改变，请重新站好。")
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
            landed_pose, _ = self.stand(timeout=4)
            self.misses = 0
            if self.cfg["pickup"]:
                self.keys.pause(.14 if landed else .29)
                self.collect(f, p, landed_pose)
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
                    spike = prev is not None and (strike(frame, p, prev) or transient(frame, prev, p))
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

    def move(self, direction, seconds):
        self.trace("移动", direction, round(seconds,3))
        self.keys.tap(self.cfg["left" if direction < 0 else "right"], seconds)

    def collect(self, before, origin, player):
        self.show("寻找掉落物", "寻找新掉落物，靠近后等“拾取”提示。")
        x, y = player.x, player.foot
        if player.facing != self.side or abs(y - origin.foot) > 15 or abs(x - origin.x) > 24:
            raise Reposition("收竿后站位有变化。请检查人物位置和朝向。")
        # Until a movement key is pressed, Hornet's settled pose gives the
        # alignment directly. Waves below the feet cannot veto another cast.
        shift = x - origin.x
        travel = 0
        route = focus = None
        confirmed = False
        attempts = 0
        blocked = 0
        for step in range(11):
            stop_at = monotonic() + .55
            seen = 0
            candidate = target = None
            while True:
                f = self.frame()
                score, px = prompt(f, x, y)
                if score > .63:
                    break
                if shift is None:
                    # Let the prompt take priority even during camera motion.
                    dx = route.shift(f)
                    if dx is None:
                        # Compare both views to the first shoreline, subtracting
                        # any drift that already existed before this cast.
                        start = self.anchor.shift(before)
                        if start is not None:
                            current = self.anchor.shift(f)
                            if current is not None:
                                dx = current - start
                    if dx is not None:
                        measured = (origin.x + dx - x) * self.side
                        if -20 <= measured <= 272 and abs(measured - travel) <= 32:
                            shift, travel = dx, measured
                            self.trace("走后站位", x, y, "距钓位", round(travel, 1))
                            stop_at = monotonic() + .55
                    if shift is None:
                        if monotonic() >= stop_at:
                            raise Reposition("走动后无法确认离钓位多远。请手动检查位置。")
                        self.keys.pause(.06)
                        continue
                spot = glow_distance(before, f, origin, shift, y, focus)
                if spot is not None:
                    now = monotonic()
                    if candidate is None or abs(spot - candidate) > 20:
                        candidate, since, seen = spot, now, 1
                    else:
                        seen += 1
                        if now - since >= .09:
                            target = spot
                if monotonic() >= stop_at:
                    break
                self.keys.pause(.026)
            if score > .63:
                self.trace("拾取提示", round(score,2), px)
                if attempts >= 3:
                    raise Halt("拾取提示持续存在，已停止。请检查拾取键。")
                attempts += 1
                if self.pick(px, y):
                    self.catches += 1
                    confirmed = True
                    self.update(catches=self.catches)
                    self.show("检查地面", "确认拾取后，检查附近有没有剩余的发光物。")
                continue
            # Do not let the search drift across the shore as the camera pans.
            if focus is not None and not confirmed and focus - travel > 45:
                target = focus
            if target is None:
                self.trace("地面已清空" if confirmed else "无拾取提示或发光物，跳过")
                break
            remaining = target - travel
            self.trace("掉落位置", target, "已移动", round(travel,1), "命中帧", seen)
            if abs(remaining) <= 22:
                if step < 7:
                    continue
                raise Reposition("附近仍有发光物，但未出现拾取提示。请检查游戏画面。")
            direction = -self.side if remaining > 0 else self.side
            allowed = 251-travel if remaining > 0 else travel
            distance = min(abs(remaining)-7, allowed, 82)
            if direction == -self.side:
                # On a slope the camera can still pan vertically after a step.
                # Check the route at the feet in the same frame we are testing.
                current = pose(f, ("stand",), near=(x, y))
                if current.score < .77 or abs(current.foot - y) > 12 or abs(current.x - x) > 12:
                    self.keys.pause(.10)
                    continue
                x, y = current.x, current.foot
                for step_length in (distance, 36, 20):
                    if step_length <= distance and deck(f, x, y, direction, step_length):
                        distance = step_length
                        break
                else:
                    distance = 0
            if distance < 12:
                if not seen:
                    self.trace("落点已无光，停止靠近")
                    break
                # Count failed checks at this spot, not earlier successful steps.
                blocked += 1
                if blocked < 3:
                    continue
                self.trace("路线未确认", x, y, "目标距离", round(remaining, 1))
                raise Reposition("无法确认下一步有落脚点。请手动检查身后的掉落物。")
            blocked = 0
            if route is None:
                route = Anchor(before, origin.x, origin.foot)
            if focus is None or confirmed:
                focus = target
            self.move(direction, distance / 280)
            self.keys.pause(.16)
            current, _ = self.stand(timeout=2)
            if abs(current.foot - y) > 24:
                raise Reposition("这一步高度变化过大。请检查脚下位置。")
            x, y = current.x, current.foot
            travel -= direction * self.side * distance
            shift = None
        else:
            raise Reposition("仍未确认拾取完成，已停止。")
        if route is not None:
            self.return_home(travel, route, origin)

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

    def return_home(self, travel, route, origin):
        self.show("返回钓位", "根据脚底位置和岸边参照，恢复原来的位置和朝向。")
        k = self.keys
        k.pause(.23)
        for attempt in range(8):
            frame = self.frame()
            p = pose(frame, ("stand",), near=(self.home.x, self.home.foot))
            if p.score < .77:
                k.pause(.105)
                continue
            # The original landmark prevents cumulative drift. A later cast can
            # reveal a better view of the bank when far from the fishing spot.
            for reference, start in ((self.anchor, self.home), (route, origin)):
                shift = reference.shift(frame)
                if shift is not None:
                    offset = p.x - start.x - shift
                    if abs(-offset * self.side - travel) <= 36:
                        break
            else:
                k.pause(.105)
                continue
            self.trace("回位偏移", round(offset,1), p)
            if abs(offset) > 272:
                raise Reposition("偏离原位过远，请手动返回。")
            # Approach the mark facing the water. Allow a small sub-step error.
            behind = -offset*self.side
            if abs(offset) <= 13:
                if p.score <= .81 or abs(p.foot - self.home.foot) > 15:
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
            travel = behind - direction * self.side * duration * 280
            k.pause(.32)
        raise Reposition("未能精确回位，已停止。请面向水面重新开始。")
