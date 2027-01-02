"""
Chart patterns from the user's Notion page "Technical analysis", used as EXTRA CONFIRMATION only.
They never add or remove a stock: the Reversal / Breakout / Pullback rules decide the setup.

Detected on finished daily bars of the last year:
  Double / Triple Top, Head and Shoulders          bearish, confirmed by a close below the neckline
  Double / Triple Bottom, Inverse Head and Shoulders   bullish, confirmed by a close above the neckline
  Ascending Triangle   flat resistance + rising lows; a close above resistance = uptrend continues
  Descending Triangle  flat support + falling highs; a close below support = downtrend continues
  Rectangle            flat top and bottom, each touched 2+ times; the break gives the direction

How: swing points are joined into a zigzag (small moves ignored, sized by the stock's own ATR), then
compared with each shape. Tops and bottoms share one piece of code: a bottom is a top on a chart
turned upside down. Status is "forming" or "confirmed" (broke within the last 10 bars).
It is an approximation of what the eye sees: always look at the chart.

    python patterns.py NVDA
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

WINDOW = 252                 # 1 year of daily bars
PIVOT_K = 4                  # a swing point is the extreme of 4 bars on each side
BREAK = 0.005                # broken = a close 0.5% beyond the line (same as the scanner)
RECENT = 10                  # a break counts for 10 bars
MAX_AGE = 40                 # a forming pattern's last swing point is at most 40 bars old
MIN_BOX_BARS = 20            # rectangle / triangle: at least 20 bars wide
MIN_GAP = 8                  # two tops are at least 8 bars apart


class _View:
    """Log prices, normal or upside down (mirror), so that one detector finds tops and bottoms."""

    def __init__(self, df, flip):
        h, l, c = (np.log(df[k].to_numpy(float)) for k in ("High", "Low", "Close"))
        self.flip = flip
        self.h, self.l, self.c = (-l, -h, -c) if flip else (h, l, c)
        self.n = len(c)
        prev = np.r_[c[0], c[:-1]]
        tr = np.maximum(h - l, np.maximum(abs(h - prev), abs(l - prev)))
        self.atr = float(np.mean(tr[-60:]))                       # about the ATR in %
        self.tol = float(np.clip(0.6 * self.atr, 0.010, 0.025))   # "the same price"
        self.piv = self._zigzag()

    def price(self, v):
        return round(float(np.exp(-v if self.flip else v)), 2)

    def _zigzag(self):
        k, n = PIVOT_K, self.n
        raw = []
        for i in range(k, n - k):
            if self.h[i] == self.h[i - k:i + k + 1].max():
                raw.append((i, float(self.h[i]), 1))
            if self.l[i] == self.l[i - k:i + k + 1].min():
                raw.append((i, float(self.l[i]), -1))
        leg = max(0.02, 1.5 * self.atr)
        out = []
        for p in raw:
            if out and p[2] == out[-1][2]:
                if p[2] * (p[1] - out[-1][1]) > 0:
                    out[-1] = p
            elif not out or abs(p[1] - out[-1][1]) >= leg:
                out.append(p)
        return out


def _outcome(v: _View, start: int, lower, upper, stop: int | None = None):
    """First close beyond the lower or upper line after bar `start`: ('down'|'up'|None, bar)."""
    for b in range(start + 1, v.n if stop is None else min(stop + 1, v.n)):
        if v.c[b] < lower(b) - BREAK:
            return "down", b
        if v.c[b] > upper(b) + BREAK:
            return "up", b
    return None, None


def _came_from_below(v, first, neck, height):
    """The pattern needs a move to reverse: price was clearly below the neckline before it."""
    before = v.l[max(0, first - 60):first]
    return len(before) >= 10 and before.min() <= neck - 0.5 * height


def _reversal_tops(v: _View) -> list[dict]:
    """Double / Triple Top and Head and Shoulders (on the mirrored view: the bottoms)."""
    P, out = v.piv, []
    ends = [i for i, p in enumerate(P) if p[2] == 1 and v.n - 1 - p[0] <= MAX_AGE]
    for e in ends:
        found = None
        if e >= 4:
            s1, l1, hd, l2, s2 = P[e - 4:e + 1]
            tops, lows = [s1, hd, s2], [l1, l2]
            neck = min(l1[1], l2[1])
            height = min(t[1] for t in tops) - neck
            gaps = (hd[0] - s1[0], s2[0] - hd[0])
            # Triple Top: three equal highs
            if (max(t[1] for t in tops) - min(t[1] for t in tops) <= 1.5 * v.tol
                    and height >= max(0.04, 2.5 * v.atr) and min(gaps) >= MIN_GAP
                    and _came_from_below(v, s1[0], neck, height)):
                found = ("Triple", tops, lambda b, x=neck: x, neck)
            # Head and Shoulders: the head clearly higher than two similar shoulders
            slope = (l2[1] - l1[1]) / (l2[0] - l1[0])
            line = lambda b, a=l1, m=slope: a[1] + m * (b - a[0])  # noqa: E731
            hh = hd[1] - line(hd[0])
            if (found is None and hd[1] - max(s1[1], s2[1]) >= max(0.03, 1.5 * v.atr)
                    and abs(s1[1] - s2[1]) <= 0.35 * hh and abs(l1[1] - l2[1]) <= 0.35 * hh
                    and min(s1[1] - line(s1[0]), s2[1] - line(s2[0])) >= 0.25 * hh
                    and min(gaps) >= 6 and max(gaps) <= 3 * min(gaps)
                    and _came_from_below(v, s1[0], l1[1], hh)):
                found = ("HS", tops, line, None)
        if found is None and e >= 2:
            a, lo, b2 = P[e - 2:e + 1]
            height = min(a[1], b2[1]) - lo[1]
            if (abs(a[1] - b2[1]) <= v.tol and height >= max(0.05, 3 * v.atr)
                    and b2[0] - a[0] >= MIN_GAP and _came_from_below(v, a[0], lo[1], height)):
                found = ("Double", [a, b2], lambda b, x=lo[1]: x, lo[1])
        if found is None:
            continue
        name, tops, line, _ = found
        last = tops[-1]
        ceiling = last[1] if name == "HS" else max(t[1] for t in tops)
        way, bar = _outcome(v, last[0], line, lambda b, x=ceiling: x)
        if way == "up":
            continue                                       # went above the tops: pattern failed
        if way == "down" and (v.n - 1 - bar > RECENT or v.c[-1] >= line(v.n - 1)):
            continue                                       # too old, or price came back
        out.append({"shape": name, "first": tops[0][0], "last": last[0], "bar": bar,
                    "level": v.price(line(bar if bar is not None else v.n - 1)), "touches": len(tops),
                    "confirmed": way == "down"})
    return out


def _boxes(v: _View) -> list[dict]:
    """Rectangle and Ascending Triangle (on the mirrored view: Descending Triangle)."""
    P = v.piv
    for e in range(len(P) - 1, max(len(P) - 4, 2), -1):     # the breakout swing may already be a pivot
        for j in range(0, e - 2):                           # the widest pattern first
            seg = P[j:e + 1]
            H, L = [p for p in seg if p[2] == 1], [p for p in seg if p[2] == -1]
            if len(H) < 2 or len(L) < 2 or seg[-1][0] - seg[0][0] < MIN_BOX_BARS:
                continue
            hv, lv = [p[1] for p in H], [p[1] for p in L]
            if max(hv) - min(hv) > 1.5 * v.tol:
                continue
            top, bottom = max(hv), min(lv)
            if np.mean(hv) - bottom < max(0.04, 2 * v.atr):
                continue
            if max(lv) - min(lv) <= 1.5 * v.tol:
                shape, lower = "Rectangle", (lambda b, x=bottom: x)
            elif (seg[0][2] == 1        # starts at the flat line, so the move before it isn't a "touch"
                  and all(y > x for x, y in zip(lv, lv[1:])) and lv[-1] - lv[0] >= 0.25 * (top - lv[0])
                  and top - lv[-1] >= v.tol):
                shape = "Triangle"
                m = (lv[-1] - lv[0]) / (L[-1][0] - L[0][0])
                # rising support line, no higher than the last low (a flatter line avoids false breaks)
                lower = (lambda b, a=L[0], m=m, cap=lv[-1]: min(a[1] + m * (b - a[0]), cap))
            else:
                continue
            start = seg[-1][0]
            way, bar = _outcome(v, start, lower, lambda b, x=top: x)
            if way is None and (e != len(P) - 1 or v.n - 1 - start > MAX_AGE):
                continue
            if way is not None:
                if e != len(P) - 1 and bar > P[e + 1][0]:
                    continue
                back = v.c[-1] <= top if way == "up" else v.c[-1] >= lower(bar)
                if v.n - 1 - bar > RECENT or back:
                    continue
            return [{"shape": shape, "first": seg[0][0], "last": start, "bar": bar, "way": way,
                     "top": v.price(top), "bottom": v.price(lower(bar if bar is not None else v.n - 1)),
                     "t_top": len(H), "t_low": len(L)}]
    return []


def find(df: pd.DataFrame) -> list[dict]:
    """Patterns on the chart now: confirmed first, then the most recent."""
    df = df.dropna(subset=["High", "Low", "Close"]).iloc[-WINDOW:]
    if len(df) < 60:
        return []
    n = len(df)
    day = lambda i: str(df.index[i].date())  # noqa: E731
    out = []

    def add(name, kind, confirmed, r, level, text):
        out.append({"pattern": name, "kind": kind, "status": "confirmed" if confirmed else "forming",
                    "level": level, "from": day(r["first"]), "to": day(r["last"]),
                    "broke": day(r["bar"]) if r["bar"] is not None else None,
                    "text": text, "_a": r["first"], "_z": r["last"]})

    def ago(r):
        k = n - 1 - r["bar"]
        return "on the last day" if k == 0 else f"{k} day{'s' if k > 1 else ''} ago"

    views = {False: _View(df, False), True: _View(df, True)}
    tops = {flip: _reversal_tops(v) for flip, v in views.items()}

    def inside(a, z, r):                                    # r covers about the same swings as a..z
        return a - 10 <= r["first"] and r["last"] <= z + 10

    boxes = []
    for flip, v in views.items():
        for r in _boxes(v):
            way = r["way"]
            if way and flip:
                way = "down" if way == "up" else "up"
            top, bottom = (r["bottom"], r["top"]) if flip else (r["top"], r["bottom"])
            tt, tl = (r["t_low"], r["t_top"]) if flip else (r["t_top"], r["t_low"])
            if r["shape"] == "Rectangle":
                if flip:
                    continue                                # already found on the normal view
                name, lean = "Rectangle", "neutral"
            else:
                name, lean = ("Descending Triangle", "bearish") if flip else ("Ascending Triangle", "bullish")
            # one shape, one name: Head and Shoulders, or a confirmed Double / Triple, is more exact
            if any(t["shape"] == "HS" and (inside(t["first"], t["last"], r) or inside(r["first"], r["last"], t))
                   for ts in tops.values() for t in ts):
                continue
            if name == "Rectangle" and way and any(
                    t["confirmed"] and way == ("up" if f else "down") and inside(r["first"], r["last"], t)
                    and len([1 for p in v.piv if r["first"] <= p[0] <= r["last"]]) <= 2 * t["touches"]
                    for f, ts in tops.items() for t in ts):
                continue
            touch = f"{tt} touches on top, {tl} at the bottom"
            if way is None:
                text = f"{name} forming, ${bottom:.2f} to ${top:.2f} ({touch}): wait for the break"
                level = bottom if lean == "bearish" else top
            elif way == "up":
                text, level, lean = f"{name} broke up above ${top:.2f} {ago(r)} ({touch})", top, "bullish"
            else:
                text, level, lean = f"{name} broke down below ${bottom:.2f} {ago(r)} ({touch})", bottom, "bearish"
            add(name, lean, way is not None, r, level, text)
            boxes.append((r["first"], r["last"]))
    for flip in views:
        for r in tops[flip]:
            if r["shape"] == "Double" and any(t["shape"] != "Double" and inside(t["first"], t["last"], r)
                                              for t in tops[flip]):
                continue                                    # part of a Triple or Head and Shoulders
            if r["shape"] != "HS" and any(a - 10 <= r["first"] and r["last"] <= z + 10 for a, z in boxes):
                continue                                    # the same swings are already a rectangle / triangle
            side = "Bottom" if flip else "Top"
            name = (("Inverse " if flip else "") + "Head and Shoulders" if r["shape"] == "HS"
                    else f"{r['shape']} {side}")
            word = "above" if flip else "below"
            text = (f"{name} confirmed: closed {word} the neckline ${r['level']:.2f} {ago(r)}" if r["confirmed"]
                    else f"{name} forming: {'buy' if flip else 'sell'} signal only on a close {word} ${r['level']:.2f}")
            add(name, "bullish" if flip else "bearish", r["confirmed"], r, r["level"], text)
    out.sort(key=lambda p: (p["status"] != "confirmed", -p["_z"], p["_a"]))
    seen, res = set(), []
    for p in out:                                           # one entry per pattern name: the latest
        if p["pattern"] not in seen:
            seen.add(p["pattern"])
            res.append({k: x for k, x in p.items() if not k.startswith("_")})
    return res


if __name__ == "__main__":
    import json
    import scanner
    tk = (sys.argv[1] if len(sys.argv) > 1 else "NVDA").upper()
    data = scanner.download([tk], "2y", "1d").get(tk)
    print(json.dumps(find(data), indent=1, ensure_ascii=False) if data is not None else f"no data for {tk}")
