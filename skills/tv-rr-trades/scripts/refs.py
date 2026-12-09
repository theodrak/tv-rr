"""Reference drawings (boxes, trendlines, fibs, horizontal lines...) copied from TradingView together with trades, kept
on the workbook's Chart Refs sheet and drawn on those trades' gallery charts.

Copy the trades' Long/Short Positions together with the drawings that go with them, then run this. Each position is
matched to its workbook row by the "id X" in its name (the name to_tradingview.py gives it), else by its own drawing
id, else by symbol, direction and fill (or entry) time. Every other drawing on the clipboard is stored on EVERY trade
copied with it (the same box or fib usually applies to a few trades). Copying a trade again replaces the drawings
stored for it (so to remove one, re-copy the trade without it); --add adds them to the stored ones instead (an
identical one isn't stored twice); --clear removes a trade's drawings.

  refs.py [--workbook PATH] [--dry-run] [--add | --clear]

The rebuild (extract.py) keeps the sheet. Galleries call load() for {Drawing id: [drawing, ...]} and draw() to put
them on a chart.
"""
import argparse, datetime as dt, html, json, re, sys
from pathlib import Path
import config

SHEET = "Chart Refs"
HEAD = ["Trade id", "Trade", "Kind", "Point 1", "Price 1", "Point 2", "Price 2", "Drawing"]
KINDS = {"LineToolRectangle": "Box", "LineToolTrendLine": "Trendline", "LineToolFibRetracement": "Fib",
         "LineToolHorzLine": "Horizontal line", "LineToolHorzRay": "Horizontal ray", "LineToolRay": "Ray",
         "LineToolExtended": "Extended line"}


def clipboard_sources(clip_file=None):
    """The drawings on the clipboard, or in a saved copy of it (clip_file: a queued change waiting for Excel to close)."""
    from extract import read_clipboard
    m = re.search(r'data-tradingview-clip="([^"]*)"', Path(clip_file).read_text() if clip_file else read_clipboard())
    if not m: sys.exit("No TradingView drawings on the clipboard.")
    return [s["source"] for s in json.loads(html.unescape(m.group(1)))["sources"]]


def load(path):
    """{trade id: [drawing source, ...]} from the Chart Refs sheet (empty without one)."""
    from openpyxl import load_workbook
    try: wb = load_workbook(path, read_only=True)
    except Exception: return {}
    out = {}
    if SHEET in wb.sheetnames:
        for r in list(wb[SHEET].iter_rows(values_only=True))[1:]:
            if r and len(r) > 7 and r[0] and r[7]:
                try: out.setdefault(str(r[0]), []).append(json.loads(r[7]))
                except ValueError: pass
    wb.close()
    return out


def clip_sources(path, trade_ids, by_trade=False):
    """The drawings stored for these trades, ready to paste with them: each as a TradingView clipboard drawing with a new
    id; one stored on several of the trades is pasted once. by_trade=True returns {trade id: its drawings} instead, a
    shared one copied into each of its trades (so each trade's folder can be shown on its own)."""
    import random, string, uuid
    stored = load(path); seen = set(); out = []; per = {}
    for k in trade_ids:
        if by_trade: out = per.setdefault(k, []); seen = set()
        for s in stored.get(str(k), []):
            key = json.dumps({x: v for x, v in s.items() if x not in ("id", "zorder", "linkKey")}, sort_keys=True)
            if key in seen: continue
            seen.add(key)
            src = json.loads(json.dumps(s)); src.pop("linkKey", None)
            src["id"] = "".join(random.choices(string.ascii_letters + string.digits, k=6))
            out.append({"type": "drawing", "geometry": [{"x": 0.5, "y": 0.5} for _ in src.get("points") or [0]],
                        "source": src, "modelId": str(uuid.uuid4())})
    return per if by_trade else out


def local(t): return dt.datetime.fromtimestamp(t, config.tz()).replace(tzinfo=None)


def match(p, rows):
    by_id = {str(r["Drawing id"]): r for r in rows if r.get("Drawing id")}
    m = re.search(r"id (\w+)\s*$", p["state"].get("title") or "")
    if m and m.group(1) in by_id: return by_id[m.group(1)]
    if str(p.get("id")) in by_id: return by_id[str(p["id"])]
    t0 = local(p["points"][0]["time_t"]); long_ = "Long" in p["type"]; sym = p["state"].get("symbol")
    try: span = 60 * int(p["state"].get("interval") or 1)
    except ValueError: span = 60
    hits = [r for r in rows if (r.get("Direction") == "Long") == long_ and (not sym or r.get("Symbol") == sym)
            and any(isinstance(r.get(c), dt.datetime) and abs((r[c] - t0).total_seconds()) < span for c in ("Fill time", "Entry time"))]
    return hits[0] if len(hits) == 1 else None


def name(r): return f'{r.get("Symbol")} {r["Direction"]} {(r.get("Fill time") or r.get("Entry candle") or r.get("Entry time")):%-d %b %y %H:%M}'


def main(default_workbook=None):
    ap = argparse.ArgumentParser(); ap.add_argument("--workbook", default=default_workbook)
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--clear", action="store_true")
    ap.add_argument("--add", action="store_true", help="add the copied drawings to the ones stored, instead of replacing them")
    ap.add_argument("--clip-file", help="read the drawings from this saved clipboard instead of the clipboard")
    a = ap.parse_args(); path = config.workbook(a.workbook)
    if (path.parent / f"~${path.name}").exists() and not a.dry_run:
        sys.exit("The workbook is open in Excel: save and close it first (or queue this change).")
    from openpyxl import load_workbook
    wb = load_workbook(path); ws = wb["Trades"]
    head = [c.value for c in ws[1]]
    rows = [dict(zip(head, r)) for r in ws.iter_rows(min_row=2, values_only=True)]
    src = clipboard_sources(a.clip_file)
    from extract import MARK_TITLE  # the trades' own labels (to_tradingview.py --mark, vwap_to_tv.py): not reference drawings
    pos = [s for s in src if "RiskReward" in s["type"]]
    drawn = [s for s in src if "RiskReward" not in s["type"] and not MARK_TITLE.match(s["state"].get("title") or "")]
    if not pos: sys.exit("No Long/Short Position on the clipboard: copy the trades' positions with their drawings.")
    trades = []
    for p in pos:
        r = match(p, rows)
        if r is None: sys.exit(f"NO UNIQUE MATCH for {p['state'].get('title') or p['type']}")
        if r not in trades: trades.append(r)
    stored = load(path)
    for r in trades:
        k = str(r["Drawing id"]); old = stored.get(k, []); was = len(old)
        same = lambda s: json.dumps({x: v for x, v in s.items() if x not in ("id", "zorder", "linkKey")}, sort_keys=True)
        new = [s for s in drawn if same(s) not in {same(o) for o in old}] if a.add else drawn
        print(f"{name(r)} (id {k}): " + ("cleared" if a.clear else ", ".join(KINDS.get(s["type"], s["type"]) for s in new) or "no drawings")
              + ((f"  (added to {was} stored)" if a.add else f"  (replaces {was} stored)") if was and not a.clear else ""))
        stored[k] = [] if a.clear else old + new if a.add else list(drawn)
    if a.dry_run: print("dry run, nothing written"); return
    if SHEET in wb.sheetnames: del wb[SHEET]
    sh = wb.create_sheet(SHEET); sh.append(HEAD)
    from openpyxl.styles import Font
    for c in sh[1]: c.font = Font(bold=True)
    sh.cell(1, 4).value = f"Point 1 ({config.tz_name()})"; sh.cell(1, 6).value = f"Point 2 ({config.tz_name()})"
    by_id = {str(r["Drawing id"]): r for r in rows if r.get("Drawing id")}
    for k, g in stored.items():
        r = by_id.get(k)
        for s in g:
            p = s.get("points") or []
            pt = lambda n: (local(p[n]["time_t"]), round(p[n]["price"], 5)) if len(p) > n else (None, None)
            (t1, p1), (t2, p2) = pt(0), pt(1)
            sh.append([k, name(r) if r else "", KINDS.get(s["type"], s["type"]), t1, p1, t2, p2, json.dumps(s, separators=(",", ":"))])
    for i in range(2, sh.max_row + 1):
        for c in (4, 6): sh.cell(i, c).number_format = "ddd dd mmm yyyy hh:mm"
    for L, w in zip("ABCDEFGH", (10, 26, 14, 22, 12, 22, 12, 40)): sh.column_dimensions[L].width = w
    sh.freeze_panes = "A2"
    wb.save(path)
    print(f"{sum(map(len, stored.values()))} drawings for {sum(1 for g in stored.values() if g)} trades on the {SHEET} sheet")


# --- drawing them on a chart -------------------------------------------------------------------------------------------

def _rgba(c, default=(0.13, 0.13, 0.13, 1.0)):
    """A TradingView colour ("rgba(r, g, b, a)" or "#rrggbb") as a matplotlib RGBA tuple."""
    if not c: return default
    m = re.match(r"rgba?\(([^)]*)\)", c)
    if m:
        v = [float(x) for x in m.group(1).split(",")]
        return (v[0] / 255, v[1] / 255, v[2] / 255, v[3] if len(v) > 3 else 1.0)
    from matplotlib.colors import to_rgba
    try: return to_rgba(c)
    except ValueError: return default


DASH = {0: "-", 1: (0, (1, 2)), 2: (0, (4, 3)), 3: (0, (6, 4))}


def _line_text(ax, st, a, b, lo, hi):
    """A line's text as TradingView shows it: along the line (turned to its angle), at its left end, middle or right
    end (horzLabelsAlign), above, on or below it (vertLabelsAlign), in the text colour and size."""
    txt = (st.get("text") or "").strip()
    if not txt or st.get("showLabel") is False: return
    (xa, ya), (xb, yb) = sorted([a, b])
    h = st.get("horzLabelsAlign", "center")
    if h == "left": xt, ha = max(xa, lo), "left"
    elif h == "right": xt, ha = min(xb, hi), "right"
    else: xt, ha = (max(xa, lo) + min(xb, hi)) / 2, "center"
    yt = ya + (yb - ya) * ((xt - xa) / (xb - xa) if xb != xa else 0)
    # TradingView names the side of the text that sits on the line: "bottom" (its default) puts the text above the
    # line, "top" below it, "middle" across it
    v = st.get("vertLabelsAlign", "bottom")
    va = {"bottom": "bottom", "top": "top"}.get(v, "center")
    dx = {"left": 4, "right": -4}.get(ha, 0); dy = {"bottom": 3, "top": -3}.get(va, 0)
    from matplotlib.transforms import offset_copy  # a few points off the line, turned with the data (so with the line)
    ax.text(xt, yt, txt, transform=offset_copy(ax.transData, fig=ax.figure, x=dx, y=dy, units="points"), fontsize=max(8, st.get("fontsize", 14) * 0.72), color=_rgba(st.get("textcolor") or st.get("linecolor")),
            fontweight="bold" if st.get("bold") else "normal", fontstyle="italic" if st.get("italic") else "normal",
            ha=ha, va=va, rotation=__import__("math").degrees(__import__("math").atan2(yb - ya, xb - xa)),
            rotation_mode="anchor", transform_rotates_text=True, zorder=12, clip_on=True,
            # across the line ("middle"): TradingView breaks the line behind the text
            bbox=dict(boxstyle="square,pad=0.15", fc=ax.get_facecolor(), ec="none") if va == "center" else None)


def draw(ax, ts, first, n, refs, ymin, ymax, sec, right=0.0):
    """Draw a trade's stored drawings on a chart whose candle k (x = k) is bar first + k of the bar times ts (epoch
    seconds, each bar sec long), n candles shown. Placed by their candle times and clipped to the candles shown (plus
    `right` candles of the empty space after the last one: on a chart that stops at the entry, a drawing that runs on
    past it ends a little after the entry candle instead of on it), in their TradingView colours, line styles and label
    positions."""
    import bisect
    from matplotlib.patches import Rectangle
    if not refs: return
    lo, hi = -0.5, n - 0.5 + right

    def x(t):
        k = bisect.bisect_right(ts, t) - 1
        if k < 0: return lo
        return min(max((k - first) + min(t - ts[k], sec) / sec, lo), hi)

    for s in refs:
        st, pts, kind = s.get("state", {}), s.get("points") or [], s.get("type", "")
        if not pts or st.get("visible") is False: continue
        xs = [x(p["time_t"]) for p in pts]; ys = [p["price"] for p in pts]
        lw = max(0.8, st.get("linewidth", 1) * 0.6)  # TradingView px → pt on the 26-inch chart (width 3 → 1.8 pt)
        if kind == "LineToolRectangle" and len(pts) > 1:
            x0, x1 = (lo if st.get("extendLeft") else min(xs)), (hi if st.get("extendRight") else max(xs))
            if x1 <= x0: continue
            fc = _rgba(st.get("backgroundColor"), (0, 0.74, 0.83, 0.15)) if st.get("fillBackground", True) else (0, 0, 0, 0)
            if fc[3]: fc = (*fc[:3], max(fc[3], 0.15))
            ax.add_patch(Rectangle((x0, min(ys[:2])), x1 - x0, abs(ys[1] - ys[0]), fc=fc, ec=_rgba(st.get("color"), (0, 0, 0, 0)),
                                   lw=st.get("linewidth", 1), zorder=1.2))
            if st.get("text"):
                ax.text(x0 if st.get("horzLabelsAlign") == "left" else x1 if st.get("horzLabelsAlign") == "right" else (x0 + x1) / 2,
                        (ys[0] + ys[1]) / 2, st["text"], fontsize=10, color=_rgba(st.get("textColor")),
                        ha={"left": "left", "right": "right"}.get(st.get("horzLabelsAlign"), "center"), va="center", zorder=12)
        elif kind in ("LineToolTrendLine", "LineToolRay", "LineToolExtended") and len(pts) > 1:
            (xa, xb), (ya, yb) = xs[:2], ys[:2]
            if pts[0]["time_t"] == pts[1]["time_t"] or xa == xb: continue
            slope = (yb - ya) / (xb - xa)
            if st.get("extendRight") or kind != "LineToolTrendLine": yb, xb = ya + slope * (hi - xa), hi
            if st.get("extendLeft") or kind == "LineToolExtended": ya, xa = ya - slope * (xa - lo), lo
            ax.plot([xa, xb], [ya, yb], color=_rgba(st.get("linecolor")), lw=lw, ls=DASH.get(st.get("linestyle", 0), "-"),
                    zorder=6, solid_capstyle="butt")
            _line_text(ax, st, (xs[0], ys[0]), (xs[1], ys[1]), lo, hi)
            for end, (pe, pf), extended in (("rightEnd", (1, 0), st.get("extendRight") or kind != "LineToolTrendLine"),
                                            ("leftEnd", (0, 1), st.get("extendLeft") or kind == "LineToolExtended")):
                if st.get(end) == 1 and not extended and lo <= xs[pe] <= hi:  # 1 = arrow head at that end
                    bx, by = xs[pe] - (xs[pe] - xs[pf]) * 1e-3, ys[pe] - (ys[pe] - ys[pf]) * 1e-3
                    ax.annotate("", (xs[pe], ys[pe]), xytext=(bx, by), zorder=6,
                                arrowprops=dict(arrowstyle="-|>,head_length=0.9,head_width=0.35", color=_rgba(st.get("linecolor")),
                                                lw=0.6, shrinkA=0, shrinkB=0, mutation_scale=4 + 2 * lw))
        elif kind == "LineToolFibRetracement" and len(pts) > 1:
            (xa, xb), (pa, pb) = xs[:2], ys[:2]
            x0, x1 = (lo if st.get("extendLinesLeft") else min(xa, xb)), (hi if st.get("extendLines") else max(xa, xb))
            tl = st.get("trendline") or {}
            if tl.get("visible", True):
                ax.plot([xa, xb], [pa, pb], color=_rgba(tl.get("color"), (0.47, 0.48, 0.53, 0.5)), lw=1,
                        ls=DASH.get(tl.get("linestyle", 2)), zorder=5)
            levels = sorted((v for k, v in st.items() if k.startswith("level") and isinstance(v, list) and len(v) > 2 and v[2]),
                            key=lambda v: v[0])
            h = st.get("horzLabelsAlign", "left")  # TradingView: labels left of, right of or over the middle of the levels
            tx, ha = (x1 + 0.2, "left") if h == "right" else ((x0 + x1) / 2, "center") if h == "center" else (x0 - 0.2, "right")
            va = {"top": "bottom", "bottom": "top"}.get(st.get("vertLabelsAlign"), "center")
            for coeff, col, *_ in levels:
                y = pa + (pb - pa) * coeff if st.get("reverse") else pb + (pa - pb) * coeff
                if not (ymin <= y <= ymax): continue
                c = _rgba(col)
                ax.plot([x0, x1], [y, y], color=c, lw=1.1, zorder=5)
                txt = " ".join(filter(None, [f"{coeff:g}" if st.get("showCoeffs", True) else "",
                                             f"({y:,.1f})" if st.get("showPrices") else ""]))
                if txt: ax.text(tx, y, txt, fontsize=9, color=c, ha=ha, va=va, zorder=12)
        elif kind == "LineToolCallout" and len(pts) > 1 and st.get("text"):  # points: [what it points at, the box]
            (xa, xb), (ya, yb) = xs[:2], ys[:2]
            yb = min(max(yb, ymin), ymax)
            ha = "right" if xb >= hi - 1 else "left"
            ax.plot([xa, xb], [ya, yb], color=_rgba(st.get("bordercolor"), (0.39, 0.39, 0.39, 1)), lw=0.8, zorder=11)
            txt = st["text"].strip()
            for emoji, mark in (("✅", "✓"), ("✔️", "✓"), ("✔", "✓"), ("☑️", "✓"), ("❌", "✗"), ("✖️", "✗"), ("✖", "✗"), ("⛔", "✗")):
                txt = txt.replace(emoji, mark)  # the chart font has no colour emoji
            ax.text(xb, yb, txt, fontsize=10, color=(0.15, 0.15, 0.15, 1), multialignment="left",
                    ha=ha, va="top" if yb >= (ymin + ymax) / 2 else "bottom", zorder=13, linespacing=1.4,
                    bbox=dict(boxstyle="round,pad=0.4", fc=_rgba(st.get("backgroundColor"), (1, 1, 1, 1)),
                              ec=_rgba(st.get("bordercolor"), (0.39, 0.39, 0.39, 1)), lw=0.8))
        elif kind in ("LineToolHorzLine", "LineToolHorzRay"):
            x0 = lo if kind == "LineToolHorzLine" else xs[0]
            ax.plot([x0, hi], [ys[0], ys[0]], color=_rgba(st.get("linecolor")), lw=lw, ls=DASH.get(st.get("linestyle", 0), "-"), zorder=6)
            _line_text(ax, st, (x0, ys[0]), (hi, ys[0]), lo, hi)


if __name__ == "__main__":
    main()
