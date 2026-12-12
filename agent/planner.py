"""A different posting plan every day, so the grid never looks pre-planned.

Each day draws how many Reels, single posts, spotlights and history posts to make, shuffles
their order and spreads them over the day at uneven times. The draw is seeded by the date,
so redrafting a day gives the same plan.
"""
import random

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _draw(rng, weights: dict) -> int:
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def _hm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _mins(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _times(rng, k: int, start: int, end: int, gap: int, blocked: list[tuple[int, int]]) -> list[int]:
    for g in (gap, gap - 15, gap - 30, 40):
        for _ in range(3000):
            ts = sorted(rng.randint(start, end) for _ in range(k))
            if all(g <= b - a <= 270 for a, b in zip(ts, ts[1:])) and \
               not any(lo <= x <= hi for x in ts for lo, hi in blocked):
                return ts
    step = (end - start) // max(k, 1)
    return [start + i * step + rng.randint(0, step // 3) for i in range(k)]


def plan_day(cfg: dict, t) -> list[dict]:
    v = cfg["schedule"]["varied"]
    rng = random.Random(t.strftime("%Y-%m-%d"))
    dow = DAYS[t.weekday()]
    as_int = lambda d: {int(k): w for k, w in d.items()}

    stocks = cfg.get("stocks", {})
    stocks_today = stocks.get("enabled") and dow in stocks.get("days", DAYS[:5])
    weekly = dow == "fri"
    # Fewer, stronger posts (person, 2026-12-12): 3 to 5 feed posts a day in total, ~60% Reels
    total = _draw(rng, as_int(v["feed_total"]))
    room = max(2, total - bool(stocks_today) - weekly)
    reels = min(room, max(1, round(total * v.get("reel_share", 0.6))))
    others = ["spotlight", "news-single"] + (["history"] if rng.random() < v.get("history_chance", 0.3) else [])
    rng.shuffle(others)
    feed = ["news-reel"] * reels + others[: room - reels]
    # shuffle, avoiding three of the same kind in a row
    for _ in range(200):
        rng.shuffle(feed)
        if not any(feed[i] == feed[i + 1] == feed[i + 2] for i in range(len(feed) - 2)):
            break

    blocked = []
    if stocks_today:  # keep room around the after-close stocks post
        s = _mins(stocks.get("time", "16:30"))
        blocked.append((s - 45, s + 90))
    start, end = _mins(v.get("first", "07:20")), _mins(v.get("last", "22:10"))
    times = _times(rng, len(feed) + weekly, start, end, v.get("min_gap_minutes", 75), blocked)

    slots = []
    kinds = {"news-reel": ("news", "reel"), "news-single": ("news", "single"),
             "spotlight": ("spotlight", "carousel"), "history": ("history", "carousel")}
    if weekly:  # Week in Canada: one of the late-morning/midday times
        mid = min(range(len(times)), key=lambda i: abs(times[i] - rng.randint(660, 780)))
        slots.append({"time": _hm(times.pop(mid)), "kind": "weekly", "format": "carousel"})
    for item, m in zip(feed, times):
        kind, fmt = kinds[item]
        slots.append({"time": _hm(m), "kind": kind, "format": fmt})
    slots.append({"time": _hm(rng.randint(_mins("06:50"), _mins("07:25"))), "kind": "brief", "format": "story"})
    last_feed = max(_mins(x["time"]) for x in slots if x["kind"] != "brief")
    recap = min(max(last_feed + 20, rng.randint(_mins("20:40"), _mins("21:50"))), _mins("22:40"))
    slots.append({"time": _hm(recap), "kind": "recap", "format": "story"})
    return sorted(slots, key=lambda s: _mins(s["time"]))
