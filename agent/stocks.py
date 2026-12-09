"""Daily TSX stocks feature: top movers, a stock in focus, and big swings.

Prices come from Yahoo Finance's public chart endpoint (no key). The post is written after the
market closes, so it always uses that day's closing numbers. General market news only: no advice.
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import anthropic
import requests
from pydantic import BaseModel, Field

from .config import ROOT

UA = {"User-Agent": "Mozilla/5.0 (compatible; CanadaNewsAgent/1.0)"}
USED_FILE = ROOT / "state" / "stocks_focus_used.json"

# Large, well-known TSX names followers recognise.
WATCHLIST = {
    "RY.TO": "Royal Bank", "TD.TO": "TD Bank", "BNS.TO": "Scotiabank", "BMO.TO": "BMO", "CM.TO": "CIBC",
    "NA.TO": "National Bank", "MFC.TO": "Manulife", "SLF.TO": "Sun Life", "BN.TO": "Brookfield",
    "SHOP.TO": "Shopify", "CSU.TO": "Constellation Software", "OTEX.TO": "OpenText", "CLS.TO": "Celestica",
    "ENB.TO": "Enbridge", "TRP.TO": "TC Energy", "CNQ.TO": "Canadian Natural", "SU.TO": "Suncor",
    "CVE.TO": "Cenovus", "IMO.TO": "Imperial Oil", "TOU.TO": "Tourmaline", "CCO.TO": "Cameco",
    "NTR.TO": "Nutrien", "ABX.TO": "Barrick", "AEM.TO": "Agnico Eagle", "WPM.TO": "Wheaton Precious Metals",
    "FNV.TO": "Franco-Nevada", "TECK-B.TO": "Teck", "FM.TO": "First Quantum", "CNR.TO": "CN Rail",
    "CP.TO": "CPKC", "AC.TO": "Air Canada", "WSP.TO": "WSP Global", "TFII.TO": "TFI International",
    "ATD.TO": "Couche-Tard", "L.TO": "Loblaw", "DOL.TO": "Dollarama", "MRU.TO": "Metro",
    "QSR.TO": "Restaurant Brands", "GIL.TO": "Gildan", "CTC-A.TO": "Canadian Tire", "BCE.TO": "BCE",
    "T.TO": "Telus", "RCI-B.TO": "Rogers", "FTS.TO": "Fortis", "EMA.TO": "Emera", "H.TO": "Hydro One",
    "WCN.TO": "Waste Connections", "IFC.TO": "Intact", "POW.TO": "Power Corp", "GSY.TO": "goeasy",
    "LSPD.TO": "Lightspeed", "BB.TO": "BlackBerry", "WEED.TO": "Canopy Growth", "DOO.TO": "BRP",
    "MG.TO": "Magna", "LUN.TO": "Lundin Mining", "K.TO": "Kinross", "IVN.TO": "Ivanhoe Mines",
}
INDEX = ("^GSPTSE", "S&P/TSX Composite")


def _chart(symbol: str) -> dict | None:
    try:
        r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                         params={"range": "3mo", "interval": "1d"}, headers=UA, timeout=20)
        r.raise_for_status()
        res = r.json()["chart"]["result"][0]
        closes = [c for c in res["indicators"]["quote"][0]["close"]]
        stamps = res["timestamp"]
        pts = [(t, c) for t, c in zip(stamps, closes) if c is not None]
        if len(pts) < 22:
            return None
        last_t, last = pts[-1]
        prev = pts[-2][1]
        return {
            "symbol": symbol.replace(".TO", ""),
            "date": datetime.fromtimestamp(last_t, ZoneInfo("America/Toronto")).strftime("%Y-%m-%d"),
            "close": round(last, 2),
            "day_pct": round((last / prev - 1) * 100, 2),
            "week_pct": round((last / pts[-6][1] - 1) * 100, 2),
            "month_pct": round((last / pts[-22][1] - 1) * 100, 2),
            "three_month_pct": round((last / pts[0][1] - 1) * 100, 2),
            "three_month_high": round(max(c for _, c in pts), 2),
            "three_month_low": round(min(c for _, c in pts), 2),
        }
    except Exception as exc:
        print(f"[stocks] {symbol} failed: {exc}")
        return None


def snapshot() -> dict:
    stocks = []
    for sym, name in WATCHLIST.items():
        q = _chart(sym)
        if q:
            stocks.append(dict(q, name=name))
    return {"index": dict(_chart(INDEX[0]) or {}, name=INDEX[1]), "stocks": stocks}


class Slide(BaseModel):
    title: str = Field(description="Slide title, max 40 characters, e.g. 'Shopify +6.2%'")
    body: str = Field(description="1 to 3 sentences, max 220 characters, using only the numbers and headlines given")


class StockPost(BaseModel):
    hook: str = Field(description="Curiosity hook, max 8 words, e.g. 'One bank stock fell harder than the rest'")
    headline: str = Field(description="Cover headline, max 60 characters")
    stat_value: str = Field(description="The cover's key number, e.g. '+8.4%' or '-6.1%'")
    stat_label: str = Field(description="What that number is, max 8 words, e.g. 'Shopify today, TSX's top gainer'")
    slides: list[Slide] = Field(description="3 to 5 slides")
    caption: str = Field(description="Caption body without hashtags; ends with an open question")
    hashtags: list[str] = Field(description="4 hashtags, each starting with #")


SYSTEM = """You write the daily TSX stocks post for @{handle}, an Instagram page about Canada for \
professionals and entrepreneurs. Tone: {tone}

Rules:
- Use only the numbers and headlines provided. Never invent prices, reasons, targets or forecasts.
- If no headline explains a move, say so plainly ("no company news explained the move") rather than guessing.
- This is market news, not advice: never say buy, sell, hold, undervalued, a good investment, or predict \
prices. Don't single out a stock as an opportunity.
- Percentages with one decimal and a sign (+3.4%, -2.1%). Prices in dollars.
- Caption: hook line, 2 to 3 short sentences, an open question (e.g. which move surprised you), then the \
line "Market data, not financial advice." No hashtags in the caption."""

MODES = {
    "movers": "Today's TSX top movers: the S&P/TSX Composite's day, then the biggest gainers and decliners on the list.",
    "focus": "Stock in focus: one well-known Canadian stock ({name}) with a big move over the past month or three. "
             "Explain the move with its numbers (day, week, month, 3-month, 3-month high/low) and any headlines.",
    "swing": "Big swing: a well-known Canadian stock moved sharply today ({name}). Lead with it, then the wider market.",
}


def pick(snap: dict, weekday: int) -> tuple[str, dict | None]:
    """Big daily swing (>=7%) wins; otherwise focus on Tue/Thu and movers on other days."""
    stocks = snap["stocks"]
    swing = max(stocks, key=lambda s: abs(s["day_pct"]), default=None)
    if swing and abs(swing["day_pct"]) >= 7:
        return "swing", swing
    if weekday in (1, 3):
        used = json.loads(USED_FILE.read_text()) if USED_FILE.exists() else []
        fresh = [s for s in stocks if s["symbol"] not in used[-20:]]
        if fresh:
            return "focus", max(fresh, key=lambda s: abs(s["month_pct"]))
    return "movers", None


def write_stock_post(cfg: dict, headlines: list[str], weekday: int) -> dict | None:
    snap = snapshot()
    today = datetime.now(ZoneInfo(cfg["timezone"])).strftime("%Y-%m-%d")
    if not snap["stocks"] or snap["index"].get("date") != today:
        print("[stocks] no data for today (market closed or feed down)")
        return None
    mode, subject = pick(snap, weekday)
    ranked = sorted(snap["stocks"], key=lambda s: s["day_pct"])
    data = {"index": snap["index"], "top_gainers": ranked[::-1][:5], "top_decliners": ranked[:5]}
    if subject:
        data["subject"] = subject
    names = [s["name"].split()[0].lower() for s in data["top_gainers"] + data["top_decliners"] + ([subject] if subject else [])]
    related = [h for h in headlines if any(n in h.lower() for n in names)][:25]
    client = anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=cfg["claude"]["model"], max_tokens=8000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": cfg["claude"].get("effort", "medium")},
        system=SYSTEM.format(handle=cfg["handle"], tone=cfg["brand"]["tone"].strip()),
        messages=[{"role": "user", "content":
                   f"Post type: {MODES[mode].format(name=subject['name'] if subject else '')}\n\n"
                   f"Market data for {today} (closing prices):\n{json.dumps(data, indent=1)}\n\n"
                   f"Recent headlines that may explain moves:\n" + ("\n".join(f"- {h}" for h in related) or "none")}],
        output_format=StockPost,
    )
    sp = response.parsed_output
    if response.stop_reason == "refusal" or sp is None:
        return None
    if mode == "focus":
        used = json.loads(USED_FILE.read_text()) if USED_FILE.exists() else []
        USED_FILE.parent.mkdir(parents=True, exist_ok=True)
        USED_FILE.write_text(json.dumps(used + [subject["symbol"]], indent=1) + "\n")
    tags = list(dict.fromkeys(["#TSX"] + [t if t.startswith("#") else f"#{t}" for t in sp.hashtags]))
    tags = tags[:cfg["content"].get("hashtags_max", 5)]
    return {
        "category": "MARKETS", "stock_mode": mode,
        "headline": sp.headline.strip(), "hook": sp.hook.strip(), "subline": "",
        "stat_value": sp.stat_value.strip(), "stat_label": sp.stat_label.strip(), "layout": "stat",
        "slides": [s.model_dump() for s in sp.slides[:5]],
        "caption": f"{sp.caption.strip()}\n\n{' '.join(tags)}"[:2200],
        "photo_queries": [], "photo_file": "", "source": "", "link": "", "story_title": f"stocks-{today}",
        "name": subject["name"] if subject else "TSX movers",
    }
