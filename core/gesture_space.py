"""core/gesture_space.py — HOLO-style hand interaction for S.A.N.T.O.

This module is deliberately free of Qt, cv2 and MediaPipe imports.  It is the
worker-thread state machine behind the desktop gesture stage: it takes hand
features (21-point landmarks when available, or a contour-derived fallback),
tracks two stable hand slots, and owns a small scene of folder orbs, note cards
and procedural 3D props.

The thresholds and state transitions follow the HOLO reference by
zubair-trabzada/holo-gestures (MIT, see THIRD_PARTY_NOTICES.md): pinch enters
below .30 and releases above .42 after two earning frames, a quick pinch is
under 450 ms with less than 60 px of drift, a flick uses peak trail velocity,
two hands need at least 140 px separation for world zoom/rotate, peace needs
eight held frames, and the tidy sweep needs two open palms moving down together.

Nothing in here opens a file, sends a message, places a call or writes a
setting.  Gestures select objects inside this scene and emit plain events that
the desktop controller may turn into allow-listed actions.
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field

# ── HOLO-compatible constants ────────────────────────────────────────────────
AMP = 1.45
PINCH_IN = 0.30
PINCH_OUT = 0.42
PINCH_EARN = 2
SPAN_MIN = 0.025

Point = tuple[float, float]


def clamp(value, low, high) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return low
    if not math.isfinite(v):
        return low
    return max(low, min(high, v))


def dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _mid(a: Point, b: Point) -> Point:
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)


def map_point(point: Point, width: int, height: int,
              video_size: tuple[int, int] | None = None,
              amp: float = AMP) -> Point:
    """Mirror a normalised landmark into screen pixels with cover-crop.

    The default identity map keeps the reference probe deterministic: a
    normalised (x, y) lands at ((1-x)*W, y*H).  A real camera supplies
    video_size, which adds the same reach amplification HOLO uses so a
    comfortable central hand zone reaches the whole window.
    """
    w, h = max(1, int(width)), max(1, int(height))
    x, y = float(point[0]), float(point[1])
    if video_size:
        vw, vh = max(1, int(video_size[0])), max(1, int(video_size[1]))
        scale = max(w / vw, h / vh)
        sx, sy = vw * scale, vh * scale
        ox, oy = (w - sx) / 2.0, (h - sy) / 2.0
        x = 0.5 + (x - 0.5) * amp
        y = 0.5 + (y - 0.5) * amp
    else:
        sx, sy, ox, oy = float(w), float(h), 0.0, 0.0
    return (w - (x * sx + ox), y * sy + oy)


@dataclass
class HandFeatures:
    """Everything the gesture engine needs for one hand."""

    palm: Point
    tip: Point
    span: float
    span_px: float
    pinch: float
    tips: tuple[float, float, float, float]
    open: bool = False
    openish: bool = False
    fist: bool = False
    point: bool = False
    peace: bool = False

    @property
    def pose(self) -> str:
        if self.pinch < PINCH_IN:
            return "pinch"
        if self.peace:
            return "peace"
        if self.fist:
            return "fist"
        if self.point:
            return "point"
        if self.open:
            return "open"
        if self.openish:
            return "openish"
        return "hand"


def metrics_from_landmarks(landmarks, width: int, height: int,
                           video_size: tuple[int, int] | None = None,
                           amp: float = AMP) -> HandFeatures | None:
    """Convert 21 normalised MediaPipe-style landmarks to hand features."""
    try:
        raw = [(float(p[0]), float(p[1])) for p in landmarks]
    except (TypeError, ValueError, IndexError):
        return None
    if len(raw) < 21:
        return None
    span = max(1e-4, dist(raw[0], raw[9]))
    curl = lambda i: dist(raw[i], raw[0]) / span
    tips = (curl(8), curl(12), curl(16), curl(20))
    pinch = dist(raw[4], raw[8]) / span
    mapped = [map_point(p, width, height, video_size, amp) for p in raw]
    return HandFeatures(
        palm=_mid(mapped[0], mapped[9]),
        tip=mapped[8],
        span=span,
        span_px=max(1.0, dist(mapped[0], mapped[9])),
        pinch=pinch,
        tips=tips,
        open=all(t > 1.45 for t in tips),
        openish=all(t > 1.32 for t in tips),
        fist=all(t < 1.05 for t in tips),
        point=tips[0] > 1.45 and all(t < 1.15 for t in tips[1:]),
        peace=tips[0] > 1.45 and tips[1] > 1.45 and tips[2] < 1.15 and tips[3] < 1.15,
    )


def synthetic_hand(x: float, y: float, pose: str = "open",
                   scale: float = 0.09) -> list[Point]:
    """A deterministic 21-point hand, ported from HOLO's probe/sim harness."""
    s = float(scale or 0.09)
    spread = 1.0 if pose == "open" else 0.38 if pose == "fist" else 0.78
    lm: list[Point] = [(0.0, 0.0)] * 21
    lm[0] = (x, y + s * 0.9)
    lm[9] = (x, y - s * 0.1)
    lm[1] = (x - s * 0.35, y + s * 0.55)
    lm[2] = (x - s * 0.5, y + s * 0.3)
    lm[3] = (x - s * 0.55, y + s * 0.1)
    lm[5] = (x - s * 0.3, y - s * 0.15)
    lm[13] = (x + s * 0.15, y - s * 0.15)
    lm[17] = (x + s * 0.32, y - s * 0.1)
    tip_y = y - s * (0.35 if pose == "fist" else 1.05) * spread
    if pose == "pinch":
        lm[8] = (x - s * 0.18, y - s * 0.5)
    elif pose == "point":
        lm[8] = (x - s * 0.28, y - s * 1.05)
    else:
        lm[8] = (x - s * 0.28 * spread, tip_y)
    lm[4] = ((x - s * 0.16, y - s * 0.48) if pose == "pinch"
             else (x - s * 0.62 * spread, y + s * 0.05))
    curl_y = y - s * 0.133
    lm[12] = (x - s * 0.05, curl_y if pose == "point" else tip_y)
    low = pose in ("point", "peace")
    lm[16] = (x + s * 0.16,
              (curl_y if low else tip_y) + s * 0.06)
    lm[20] = (x + s * 0.3,
              (curl_y if low else tip_y) + s * 0.14)
    for a, b, i in ((5, 8, 6), (5, 8, 7), (9, 12, 10), (9, 12, 11),
                    (13, 16, 14), (13, 16, 15), (17, 20, 18), (17, 20, 19)):
        pa, pb = lm[a], lm[b]
        k = 0.66 if i % 2 else 0.33
        lm[i] = (pa[0] + (pb[0] - pa[0]) * k, pa[1] + (pb[1] - pa[1]) * k)
    return lm


class OneEuro:
    """Speed-adaptive cursor filter; still hands settle, fast hands track."""

    def __init__(self, x: float, y: float, t: float):
        self.t = t
        self.x = x
        self.y = y
        self.dx = 0.0
        self.dy = 0.0

    def update(self, raw: Point, now_ms: float) -> Point:
        dt = (now_ms - self.t) / 1000.0
        if not (dt > 1.0 / 240.0):
            dt = 1.0 / 60.0
        if dt > 0.2:
            dt = 0.2
        self.t = now_ms

        def alpha(cutoff: float) -> float:
            r = 2.0 * math.pi * cutoff * dt
            return r / (r + 1.0)

        ad = alpha(2.5)
        self.dx += ((raw[0] - self.x) / dt - self.dx) * ad
        self.dy += ((raw[1] - self.y) / dt - self.dy) * ad
        a = alpha(1.3 + 0.009 * math.hypot(self.dx, self.dy))
        self.x += (raw[0] - self.x) * a
        self.y += (raw[1] - self.y) * a
        return (self.x, self.y)


@dataclass
class HandState:
    present: bool = False
    seen: int = 0
    up_t: float = 0.0
    pinch: bool = False
    pinch_n: int = 0
    pinch_t: float = 0.0
    start_palm: Point | None = None
    smooth: Point | None = None
    oe: OneEuro | None = None
    trail: deque = field(default_factory=lambda: deque(maxlen=10))
    spans: deque = field(default_factory=lambda: deque(maxlen=8))
    open: bool = False
    open_t: float = 0.0
    fist: bool = False
    peace_n: int = 0
    twist: float | None = None
    hover: int | None = None
    features: HandFeatures | None = None
    last_tap_t: float = -1e9
    last_tap_id: str = ""

    def reset(self) -> None:
        self.__init__()


@dataclass
class Card:
    id: str
    kind: str
    title: str
    body: str = ""
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    s: float = 1.0
    s_t: float = 1.0
    docked: bool = False
    open: bool = False
    parent: str = ""
    items: list[dict] = field(default_factory=list)
    tx: float | None = None
    ty: float | None = None
    ry: float = 0.0
    rx: float = 0.0
    spin_y: float = 0.0
    explode: float = 0.0
    parts: list[tuple[float, float, float]] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "body": self.body[:300],
            "x": self.x,
            "y": self.y,
            "s": self.s,
            "docked": self.docked,
            "open": self.open,
            "parent": self.parent,
            "ry": self.ry,
            "rx": self.rx,
            "explode": self.explode,
            "parts": len(self.parts),
        }


_SAMPLE_NOTES = [
    {"title": "Welcome", "text": "Pinch to grab. Two quick pinches open a card.", "tags": ["NOTES"]},
    {"title": "Shortcuts", "text": "Peace resets. Two open palms swept down tidy the board.", "tags": ["NOTES"]},
]

_PROP_DIRECTIONS = (
    (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
    (0.0, -1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, -1.0),
)


class GestureSpace:
    """A worker-thread-only scene driven by hand features."""

    def __init__(self, width: int = 1280, height: int = 720,
                 notes: list[dict] | None = None,
                 props: list[str] | None = None,
                 clock=None):
        self.w = max(320, int(width))
        self.h = max(240, int(height))
        self._clock = clock or (lambda: time.time() * 1000.0)
        self._notes = notes if isinstance(notes, list) else list(_SAMPLE_NOTES)
        self._props = props if isinstance(props, list) else [
            "AETHER CUBE", "ORBIT CORE", "REACTOR NODE"]
        self.hands = [HandState(), HandState()]
        self.drag = {"card": None, "hand": -1, "dx": 0.0, "dy": 0.0}
        self.world: dict | None = None
        self.reader: dict | None = None
        self.summary: dict | None = None
        self.events: deque = deque(maxlen=60)
        self.cards: list[Card] = []
        self.counts: dict[str, int] = {}
        self.last_restore = -1e9
        self.last_tidy = -1e9
        self._seq = 0
        self.reset(emit=False)

    # ── scene lifecycle ───────────────────────────────────────────────────────
    def _new_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}{self._seq}"

    def reset(self, emit: bool = True, now: float | None = None) -> None:
        """Return the whole board to its original layout (peace/clap reset).

        ``now`` is the same frame clock the gesture path uses. Passing it keeps
        the peace cooldown on one clock instead of mixing a synthetic test clock
        with the wall clock; callers without a frame time keep the default.
        """
        self.cards = []
        self.drag = {"card": None, "hand": -1, "dx": 0.0, "dy": 0.0}
        self.world = None
        self.reader = None
        self.summary = None
        for hand in self.hands:
            hand.reset()
        groups: dict[str, list[dict]] = {}
        for note in self._notes:
            if not isinstance(note, dict):
                continue
            tags = note.get("tags") or ["NOTES"]
            tag = str(tags[0] if isinstance(tags, (list, tuple)) and tags else "NOTES")
            groups.setdefault(tag.upper()[:22], []).append(note)
        if not groups:
            groups["NOTES"] = list(_SAMPLE_NOTES)
        items = sorted(groups.items())
        total = len(items)
        for i, (title, notes) in enumerate(items):
            t = (i + 0.5) / max(1, total)
            self.cards.append(Card(
                id=self._new_id("f"), kind="folder", title=title,
                x=self.w * (0.2 + 0.6 * t),
                y=self.h * (0.3 + 0.12 * math.sin(i * 2.2)),
                items=notes,
            ))
        for slot, title in enumerate(self._props[:6]):
            self.cards.append(Card(
                id=self._new_id("o"), kind="obj", title=title[:22],
                x=self.w * 0.82 - slot * 170, y=self.h * 0.78,
                spin_y=0.006, parts=list(_PROP_DIRECTIONS),
                rx=0.15 if slot % 2 == 0 else 0.0,
                ry=-0.4 if slot % 2 else 0.0,
            ))
        if emit:
            self.last_restore = float(self._clock() if now is None else now)
            self.event("reset", "all")

    def set_notes(self, notes: list[dict]) -> None:
        self._notes = [n for n in (notes or []) if isinstance(n, dict)]
        self.reset(emit=False)

    def event(self, name: str, detail: str = "", text: str = "") -> dict:
        record = {"event": name, "detail": str(detail)[:120],
                  "text": str(text)[:600], "at": self._clock()}
        self.events.append(record)
        self.counts[name] = int(self.counts.get(name, 0)) + 1
        return record

    def drain_events(self, limit: int = 32) -> list[dict]:
        """Take pending events for the assistant/console (worker-thread only)."""
        out: list[dict] = []
        while self.events and len(out) < max(1, int(limit)):
            out.append(self.events.popleft())
        return out

    def _card(self, card_id: str | None) -> Card | None:
        if not card_id:
            return None
        return next((c for c in self.cards if c.id == card_id), None)

    def card_at(self, x: float, y: float) -> Card | None:
        """Topmost card under a point, matching the visible z order."""
        for card in reversed(self.cards):
            if card.kind == "note":
                if abs(x - card.x) < 120 * card.s and abs(y - card.y) < 78 * card.s:
                    return card
            elif dist((x, y), (card.x, card.y)) < (92 if card.kind == "obj" else 82) * card.s:
                return card
        return None

    def target_at(self, point: Point) -> Card | None:
        exact = self.card_at(point[0], point[1])
        if exact is not None:
            return exact
        best, best_d = None, 1e9
        for card in self.cards:
            radius = (110 if card.kind != "obj" else max(55, 110 * card.s * 1.15))
            d = dist(point, (card.x, card.y))
            if d < radius and d < best_d:
                best, best_d = card, d
        return best

    def open_card(self, card: Card | None) -> bool:
        if card is None:
            return False
        if card.kind == "folder":
            if card.open:
                for child in [c for c in self.cards if c.parent == card.id]:
                    self.cards.remove(child)
                card.open = False
                self.event("close_folder", card.title)
                return True
            count = len(card.items)
            for i, note in enumerate(card.items):
                ang = -math.pi * 0.78 + (i / max(1, count - 1)) * math.pi * 0.95
                radius = 235 + (i % 2) * 60
                body = str(note.get("text") or note.get("body") or "")[:4000]
                self.cards.append(Card(
                    id=self._new_id("n"), kind="note",
                    title=str(note.get("title") or "Untitled note")[:120],
                    body=body, parent=card.id,
                    x=card.x + math.cos(ang) * 40,
                    y=card.y + math.sin(ang) * 40,
                    tx=card.x + math.cos(ang) * radius,
                    ty=card.y + math.sin(ang) * radius,
                    s=0.25,
                ))
            card.open = True
            self.event("open_folder", card.title, f"{count} notes")
            return True
        if card.kind == "note":
            self.reader = {"title": card.title, "body": card.body}
            self.event("open_note", card.title, card.body[:300])
            return True
        card.spin_y += 0.12
        self.event("spin", card.title)
        return True

    def summarize(self, card: Card | None) -> None:
        if card is None:
            return
        text = " ".join(str(card.body or "").replace("\n", " ").split())
        gist = text[:220]
        self.summary = {"title": card.title, "text": gist}
        self.event("summarize", card.title, gist)

    # ── hand tracking ─────────────────────────────────────────────────────────
    def _assign(self, incoming: list[HandFeatures | None]) -> list[HandFeatures | None]:
        out: list[HandFeatures | None] = [None, None]
        candidates = [h for h in incoming[:2] if h is not None]
        claimed = [False] * len(candidates)
        order = [i for i in (0, 1) if self.hands[i].present and self.hands[i].smooth]
        order.sort(key=lambda i: self.hands[i].seen, reverse=True)
        for i in order:
            last = self.hands[i].smooth
            best, best_d = -1, 1e9
            for k, hand in enumerate(candidates):
                if claimed[k]:
                    continue
                d = dist(hand.palm, last)
                if d < best_d:
                    best, best_d = k, d
            if best >= 0 and best_d < 260:
                out[i] = candidates[best]
                claimed[best] = True
        for k, hand in enumerate(candidates):
            if claimed[k]:
                continue
            slot = next((i for i in (0, 1) if out[i] is None
                         and not self.hands[i].present), None)
            if slot is None:
                slot = next((i for i in (0, 1) if out[i] is None), None)
            if slot is not None:
                out[slot] = hand
                claimed[k] = True
        return out

    def _drop_hand(self, index: int) -> None:
        state = self.hands[index]
        if state.present and state.pinch:
            self._release_pinch(index, self._clock())
        state.reset()

    def _begin_pinch(self, index: int, cursor: Point, now: float) -> None:
        if self.reader is not None:
            self.reader = None
        target = self.hands[index].hover
        card = self._card(target) or self.target_at(cursor)
        if card is None or self.drag["card"] is not None:
            return
        self.drag.update(card=card.id, hand=index,
                         dx=card.x - cursor[0], dy=card.y - cursor[1])
        card.docked = False
        card.tx = card.ty = None
        self.event("grab", card.title)

    def _move_pinch(self, index: int, cursor: Point, now: float) -> None:
        card = self._card(self.drag["card"])
        state = self.hands[index]
        if card is None or self.drag["hand"] != index:
            return
        card.x += (cursor[0] + self.drag["dx"] - card.x) * 0.62
        card.y += (cursor[1] + self.drag["dy"] - card.y) * 0.62
        if card.kind == "obj" and state.features is not None:
            # The wrist-to-thumb/index axis is available from the synthetic and
            # MediaPipe landmark paths; the fallback supplies a stable proxy.
            angle = math.atan2(state.features.tip[1] - state.features.palm[1],
                               state.features.tip[0] - state.features.palm[0])
            if state.twist is not None:
                delta = angle - state.twist
                if delta > math.pi:
                    delta -= 2 * math.pi
                if delta < -math.pi:
                    delta += 2 * math.pi
                card.ry += delta * 1.6
                card.spin_y = delta * 1.1
            state.twist = angle

    @staticmethod
    def _peak_velocity(trail) -> dict:
        best = {"vx": 0.0, "vy": 0.0, "sp": 0.0}
        points = list(trail)
        for previous, current in zip(points, points[1:]):
            dt = max(8.0, current["t"] - previous["t"])
            vx = (current["x"] - previous["x"]) / dt * 16.0
            vy = (current["y"] - previous["y"]) / dt * 16.0
            speed = math.hypot(vx, vy)
            if speed > best["sp"]:
                best = {"vx": vx, "vy": vy, "sp": speed}
        return best

    def _release_pinch(self, index: int, now: float) -> None:
        state = self.hands[index]
        state.pinch = False
        state.twist = None
        card = self._card(self.drag["card"])
        if card is None or self.drag["hand"] != index:
            self.drag = {"card": None, "hand": -1, "dx": 0.0, "dy": 0.0}
            return
        velocity = self._peak_velocity(state.trail)
        if velocity["sp"] > 4:
            card.vx = velocity["vx"] * 1.35
            card.vy = velocity["vy"] * 1.35
        palm = state.features.palm if state.features else state.start_palm
        quick = (now - state.pinch_t < 450 and state.start_palm is not None
                 and palm is not None and dist(state.start_palm, palm) < 60)
        if card.x > self.w - 154:
            card.docked = True
            self.event("dock", card.title)
        elif quick:
            doubled = (now - state.last_tap_t < 650
                       and state.last_tap_id == card.id)
            if doubled and card.kind in ("folder", "note"):
                self.open_card(card)
                self.event("double_pinch", card.title)
                state.last_tap_t = -1e9
                state.last_tap_id = ""
            else:
                state.last_tap_t = now
                state.last_tap_id = card.id
                self.event("tap", card.title)
                if card.kind == "obj":
                    card.spin_y += 0.12
        elif math.hypot(card.vx, card.vy) > 6:
            self.event("fling", card.title)
        self.drag = {"card": None, "hand": -1, "dx": 0.0, "dy": 0.0}

    def ingest(self, hands: list[HandFeatures | None], now_ms: float | None = None) -> None:
        """Feed one tracked frame.  Times are milliseconds, as in HOLO."""
        now = float(self._clock() if now_ms is None else now_ms)
        assigned = self._assign(list(hands or []))
        for i, features in enumerate(assigned):
            state = self.hands[i]
            if features is None or features.span < SPAN_MIN:
                if state.present:
                    self._drop_hand(i)
                continue
            state.present = True
            state.seen += 1
            state.up_t = now
            state.features = features
            cursor = features.tip
            state.smooth = state.oe.update(cursor, now) if state.oe else (
                setattr(state, "oe", OneEuro(cursor[0], cursor[1], now)) or cursor)
            state.trail.append({"x": state.smooth[0], "y": state.smooth[1], "t": now})
            state.spans.append(features.span)
            if state.seen >= 3 and not state.pinch and self.drag["card"] is None:
                target = self.target_at(state.smooth)
                state.hover = target.id if target else None
            if features.open:
                state.open = True
                state.open_t = now
            elif state.open and features.fist and now - state.open_t < 320 and not state.pinch:
                state.open = False
                self.event("pull", "force")
            elif not features.open and now - state.open_t > 500:
                state.open = False
            state.fist = features.fist

            if (not state.pinch and state.seen >= 3
                    and features.pinch < PINCH_IN and not features.fist):
                state.pinch_n += 1
                if state.pinch_n >= PINCH_EARN:
                    state.pinch = True
                    state.pinch_t = now
                    state.start_palm = features.palm
                    self._begin_pinch(i, state.smooth, now)
            elif not state.pinch and features.pinch >= PINCH_IN:
                state.pinch_n = 0
            elif state.pinch and features.pinch > PINCH_OUT:
                self._release_pinch(i, now)
            elif state.pinch:
                self._move_pinch(i, state.smooth, now)

            if features.peace and not state.pinch and self.reader is None:
                state.peace_n += 1
                if state.peace_n >= 8:
                    if now - self.last_restore > 2500:
                        self.reset(emit=True, now=now)
                    # Re-arm after the required hold, even when the cooldown
                    # refused it; otherwise the counter sticks at 8 forever.
                    state.peace_n = 0
            else:
                state.peace_n = 0
        self._two_hand(now)
        self._tidy_check(now)

    def _two_hand(self, now: float) -> None:
        a, b = self.hands
        if not (a.present and b.present and a.pinch and b.pinch):
            self.world = None
            return
        if not a.smooth or not b.smooth:
            return
        separation = dist(a.smooth, b.smooth)
        angle = math.atan2(b.smooth[1] - a.smooth[1], b.smooth[0] - a.smooth[0])
        mid = _mid(a.smooth, b.smooth)
        card = self._card(self.drag["card"])
        if card is not None:
            other = b.smooth if self.drag["hand"] == 0 else a.smooth
            near = dist(other, (card.x, card.y)) < 240 * max(1.0, card.s)
            if not self.world or self.world.get("mode") != "card":
                if near:
                    self.world = {"mode": "card", "d0": max(40.0, separation)}
                return
            factor = clamp(separation / max(40.0, self.world["d0"]), 0.94, 1.06)
            card.s_t = clamp((card.s_t or 1.0) * factor, 0.5, 2.3)
            card.s = card.s_t
            self.world["d0"] = max(40.0, separation)
            if card.kind == "note" and card.s_t > 1.7:
                self._finish_two_hand()
                self.open_card(card)
            elif card.kind == "note" and card.s_t < 0.58:
                self._finish_two_hand()
                self.summarize(card)
            elif card.kind == "obj" and card.s_t > 1.9 and card.explode < 0.45:
                self.event("explode", card.title)
            return
        if separation < 140:
            self.world = None
            return
        if not self.world or self.world.get("mode") != "world":
            self.world = {"mode": "world", "d0": separation, "a0": angle}
            return
        factor = clamp(separation / max(40.0, self.world["d0"]), 0.94, 1.06)
        rotation = angle - self.world["a0"]
        cos_r, sin_r = math.cos(rotation), math.sin(rotation)
        for item in self.cards:
            if item.docked:
                continue
            dx, dy = item.x - mid[0], item.y - mid[1]
            item.x = mid[0] + (dx * cos_r - dy * sin_r) * factor
            item.y = mid[1] + (dx * sin_r + dy * cos_r) * factor
            item.s_t = clamp((item.s_t or 1.0) * factor, 0.6, 1.5)
        self.world["d0"] = separation
        self.world["a0"] = angle
        if abs(factor - 1.0) > 0.001:
            self.event("zoom", f"{factor:.3f}")
        if abs(rotation) > 0.01:
            self.event("rotate", f"{rotation:.3f}")

    def _finish_two_hand(self) -> None:
        for hand in self.hands:
            hand.pinch = False
            hand.twist = None
        self.drag = {"card": None, "hand": -1, "dx": 0.0, "dy": 0.0}
        self.world = None

    def _tidy_check(self, now: float) -> None:
        a, b = self.hands
        if not (a.present and b.present) or now - self.last_tidy < 1400 or self.reader is not None:
            return
        if not (a.features and b.features and a.features.open and b.features.open):
            return
        if len(a.trail) < 3 or len(b.trail) < 3:
            return

        def motion(state: HandState) -> tuple[float, float]:
            points = list(state.trail)
            dy = points[-1]["y"] - points[-3]["y"]
            dx = abs(points[-1]["x"] - points[-3]["x"])
            return dy, dx

        dy_a, dx_a = motion(a)
        dy_b, dx_b = motion(b)
        if (dy_a > 26 and dy_b > 26 and dx_a < dy_a and dx_b < dy_b
                and abs(a.smooth[1] - b.smooth[1]) < self.h * 0.3):
            self.last_tidy = now
            self.tidy()

    def tidy(self) -> None:
        loose = [c for c in self.cards if not c.docked]
        if not loose:
            return
        count = len(loose)
        columns = max(1, min(count, round(math.sqrt(count * (self.w - 140) / max(1, self.h - 200)))))
        rows = math.ceil(count / columns)
        cell_w = min(280, (self.w - 200) / columns)
        cell_h = min(200, (self.h - 240) / rows)
        x0 = self.w / 2 - (columns - 1) * cell_w / 2
        y0 = max(160, self.h / 2 - (rows - 1) * cell_h / 2)
        loose.sort(key=lambda c: c.kind + c.title)
        for i, card in enumerate(loose):
            card.vx = card.vy = 0.0
            card.s_t = 1.0
            card.tx = x0 + (i % columns) * cell_w
            card.ty = y0 + (i // columns) * cell_h
        self.event("tidy", str(count))

    # ── physics ───────────────────────────────────────────────────────────────
    def step(self, dt: float = 1.0 / 60.0) -> None:
        try:
            seconds = clamp(dt, 0.0, 0.1)
        except Exception:
            seconds = 0.0
        frames = seconds * 60.0
        friction = 0.93 ** frames
        gone: list[Card] = []
        for card in self.cards:
            if not math.isfinite(card.s) or card.s <= 0:
                card.s = card.s_t = 1.0
            if not math.isfinite(card.s_t):
                card.s_t = 1.0
            if not math.isfinite(card.vx) or not math.isfinite(card.vy):
                card.vx = card.vy = 0.0
            if not math.isfinite(card.x) or not math.isfinite(card.y):
                card.x, card.y = self.w / 2.0, self.h / 2.0
            card.s += (card.s_t - card.s) * min(1.0, 0.16 * max(1.0, frames))
            if card.tx is not None and card.ty is not None:
                card.x += (card.tx - card.x) * min(1.0, 0.14 * max(1.0, frames))
                card.y += (card.ty - card.y) * min(1.0, 0.14 * max(1.0, frames))
                if abs(card.tx - card.x) + abs(card.ty - card.y) < 3:
                    card.tx = card.ty = None
            elif self._card(self.drag["card"]) is not card:
                card.x += card.vx * max(1.0, frames)
                card.y += card.vy * max(1.0, frames)
                card.vx *= friction
                card.vy *= friction
                if card.docked:
                    slot = self._card(self.drag["card"])
                    index = [c for c in self.cards if c.docked].index(card)
                    target_x = self.w - 68
                    target_y = self.h * 0.14 + index * 84
                    card.vx += (target_x - card.x) * 0.14
                    card.vy += (target_y - card.y) * 0.14
                    del slot
                escaping = (card.kind == "note" and not card.docked
                            and math.hypot(card.vx, card.vy) > 8)
                if escaping:
                    if (card.x < -80 or card.x > self.w + 80
                            or card.y < -80 or card.y > self.h + 80):
                        gone.append(card)
                        self.event("dismiss", card.title)
                        continue
                else:
                    if card.x < 40:
                        card.x, card.vx = 40, abs(card.vx) * 0.55
                    if card.x > self.w - 40:
                        card.x, card.vx = self.w - 40, -abs(card.vx) * 0.55
                    if card.y < 60:
                        card.y, card.vy = 60, abs(card.vy) * 0.55
                    if card.y > self.h - 40:
                        card.y, card.vy = self.h - 40, -abs(card.vy) * 0.55
            if card.kind == "obj":
                if self._card(self.drag["card"]) is not card:
                    card.ry += card.spin_y * max(1.0, frames)
                    card.spin_y *= 0.986 ** max(1.0, frames)
                    if abs(card.spin_y) < 0.006:
                        card.spin_y = 0.006
                if card.parts:
                    target = clamp((card.s - 1.2) / 0.8, 0.0, 1.0)
                    before = card.explode
                    card.explode += (target - card.explode) * min(1.0, 0.12 * max(1.0, frames))
                    if before <= 0.45 < card.explode:
                        self.event("explode_open", card.title)
                    elif before >= 0.3 > card.explode:
                        self.event("assemble", card.title)
        for card in gone:
            if card in self.cards:
                self.cards.remove(card)
            if card.parent and not any(c.parent == card.parent for c in self.cards):
                parent = self._card(card.parent)
                if parent is not None:
                    parent.open = False

    # ── demo / snapshot ───────────────────────────────────────────────────────
    def demo(self) -> dict:
        """Run a short synthetic script so the stage can be tested without a camera."""
        self.reset(emit=False)
        start = self._clock()
        now = start

        def feed(pose_a, x_a=0.5, y_a=0.5, pose_b=None, x_b=0.5, y_b=0.5):
            nonlocal now
            now += 33
            a = metrics_from_landmarks(synthetic_hand(x_a, y_a, pose_a), self.w, self.h)
            b = (metrics_from_landmarks(synthetic_hand(x_b, y_b, pose_b), self.w, self.h)
                 if pose_b else None)
            self.ingest([a, b], now)

        # Two-hand world zoom/rotate in clear space above the board.
        for _ in range(3):
            feed("pinch", 0.40, 0.12, "pinch", 0.60, 0.12)
        for k in range(8):
            spread = 0.10 + k * 0.008
            feed("pinch", 0.5 - spread, 0.12 - k * 0.004,
                 "pinch", 0.5 + spread, 0.12 + k * 0.004)
        for _ in range(2):
            feed("open", 0.40, 0.12, "open", 0.60, 0.12)

        folder = next((c for c in self.cards if c.kind == "folder"), None)
        if folder:
            aim_x = 1.0 - folder.x / self.w
            aim_y = folder.y / self.h
            for _ in range(3):
                feed("open", aim_x, aim_y)
            for _ in range(2):
                feed("pinch", aim_x, aim_y)
            feed("open", aim_x, aim_y)
            feed("open", aim_x, aim_y)
            for _ in range(3):
                feed("pinch", aim_x, aim_y)
            feed("open", aim_x, aim_y)
            feed("open", aim_x, aim_y)
        for _ in range(24):
            feed("pinch", 0.86, 0.84, "pinch", 0.14, 0.84)
            self.step(1.0 / 60.0)
        for _ in range(10):
            feed("peace", 0.5, 0.45)
        for _ in range(8):
            now += 33
            self.step(1.0 / 60.0)
        for k in range(6):
            feed("open", 0.35, 0.3 + k * 0.05, "open", 0.65, 0.3 + k * 0.05)
        for _ in range(60):
            now += 16
            self.step(1.0 / 60.0)
        return self.summary_snapshot()

    def summary_snapshot(self) -> dict:
        return {
            "events": [dict(e) for e in list(self.events)[-30:]],
            "counts": dict(self.counts),
            "cards": len(self.cards),
        }

    def scene_action(self, action: str) -> str:
        """A small, allow-listed set of scene controls for voice/console use."""
        action = str(action or "scene").strip().lower()
        if action in ("scene", "status", "snapshot"):
            return f"Gesture scene ready with {len(self.cards)} objects."
        if action in ("reset", "restore"):
            self.reset(emit=True)
            return "Gesture board reset."
        if action in ("tidy", "grid", "organise", "organize"):
            self.tidy()
            return "Gesture board arranged into a grid."
        if action in ("open", "open_folder"):
            card = next((c for c in self.cards if c.kind == "folder" and not c.open),
                        next((c for c in self.cards if c.kind == "note"), None))
            if card is None:
                return "There is nothing to open in the gesture scene."
            self.open_card(card)
            return f"Opened {card.title} in the gesture scene."
        if action in ("close", "close_folder"):
            card = next((c for c in self.cards if c.kind == "folder" and c.open), None)
            if card is None:
                return "There is no open folder in the gesture scene."
            self.open_card(card)
            return f"Closed {card.title} in the gesture scene."
        if action in ("summary", "summarise", "summarize", "gist"):
            card = next((c for c in self.cards if c.kind == "note"), None)
            if card is None:
                return "There is no note to summarise in the gesture scene."
            self.summarize(card)
            return f"Summarised {card.title}."
        if action in ("explode", "assemble"):
            card = next((c for c in self.cards if c.kind == "obj"), None)
            if card is None:
                return "There is no 3D prop in the gesture scene."
            card.s = card.s_t = 1.9 if action == "explode" else 1.0
            return f"{action.title()}d {card.title}."
        if action == "demo":
            result = self.demo()
            counts = result.get("counts") or {}
            return ("Gesture demo finished: " +
                    ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        return f"Unknown gesture scene action: {action}"

    def snapshot(self) -> dict:
        return {
            "width": self.w,
            "height": self.h,
            "cards": [c.as_dict() for c in self.cards],
            "hands": [{
                "present": h.present,
                "pinch": h.pinch,
                "seen": h.seen,
                "pose": h.features.pose if h.features else "none",
                "x": h.smooth[0] if h.smooth else 0.0,
                "y": h.smooth[1] if h.smooth else 0.0,
            } for h in self.hands],
            "drag": self.drag["card"] or "",
            "world": dict(self.world) if self.world else None,
            "reader": dict(self.reader) if self.reader else None,
            "summary": dict(self.summary) if self.summary else None,
            "events": [dict(e) for e in list(self.events)[-20:]],
            "counts": dict(self.counts),
        }
