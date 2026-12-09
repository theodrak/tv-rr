"""Put logged trades back on the clipboard as TradingView Long/Short Position drawings, ready to paste into a chart.

usage: to_tradingview.py [--workbook PATH] [--id ID ...] [--date YYYY-MM-DD[..YYYY-MM-DD]] [--direction long|short]
                         [--outcome TP|Stop|…] [--last N] [--min-minutes 40] [--label TEXT]
                         [--mark COLUMN ...] [--mark-gap 5] [--mark-height 12] [--refs] [--no-folders]
                         [--out FILE.html] [--dry-run]

At least one selector (--id, --date, --direction, --outcome, --last) is required. Filters combine. TradingView gives
pasted drawings new ids, so each drawing carries the trade's id in its name; extract.py finds the row from it when the
drawing is copied back out, and updates it even if the entry was moved. Each is
named "<label> <fill date and time (else entry)> <direction> <outcome> <result R> <decision> · id <id>" (label defaults to the workbook's name, less
"Back/Forward/Replay Testing"). Entry, stop and TP are rebuilt from the row; a closed trade gets its close point at
the exit TradingView drew (else the logged exit). Each box is at least --min-minutes wide (default 40) so
short trades stay visible; the close point stays at the real exit. The style comes from position_template.json.

--mark COLUMN adds a text drawing per trade with that column's value (the first of several columns that has one, e.g.
--mark "Touch #" "Touch # (auto)"): below the stop for a long, above it for a short, on the bar before the entry
candle, named "<date time> <first word of the first COLUMN> <value>" (e.g. "1 Jun 26 18:15 Touch 2") and placed next to its
position, so the object tree lists each position with its text under it. TradingView anchors text at its top, so a long's text sits --mark-gap pts under the stop and a short's
--mark-gap + --mark-height pts over it. The style comes from text_template.json; trades with no value get no text.

Folders: each trade's drawings (its position, its --mark text, its --refs drawings) paste into a folder of their own in
the object tree, named "<fill date and time> <direction> <outcome> <result R> <decision>", all inside one folder named
after the label (else "Trades"). --no-folders pastes them loose, as before. folders() does this for other scripts too.

Writing the clipboard needs macOS (run with --with pyobjc-framework-Cocoa). Elsewhere use --out and open the file.
"""
import argparse, copy, datetime as dt, html, json, random, re, string, sys, uuid
from pathlib import Path
from openpyxl import load_workbook
import config
from extract import legacy_name

TEMPLATE = Path(__file__).with_name("position_template.json")
TEXT_TEMPLATE = Path(__file__).with_name("text_template.json")
BAR_SECONDS = {"1": 60, "3": 180, "5": 300, "15": 900, "30": 1800, "60": 3600, "240": 14400, "D": 86400}


def rows_from(path):
    ws = load_workbook(path, data_only=True, read_only=True)["Trades"]
    it = ws.iter_rows(values_only=True); hdr = [legacy_name(h) for h in next(it)]
    return [dict(zip(hdr, r)) for r in it if any(v is not None for v in r)]


def default_label(path):
    return re.sub(r"\s*(Back|Forward|Replay)\s*Testing\s*$", "", Path(path).stem, flags=re.I).strip()


def epoch(naive_utc):
    return int(naive_utc.replace(tzinfo=dt.timezone.utc).timestamp())


def drawing(row, base, label, min_minutes=40):
    sym, tf = row["Symbol"], str(row.get("Timeframe") or "5")
    tick = config.symbol(sym).get("tick")
    if not tick:
        sys.exit(f"No tick size for {sym}. Set it with: config.py symbol {sym} tick <size>")
    d = copy.deepcopy(base); src = d["source"]; st = src["state"]
    long_ = str(row["Direction"]).lower() == "long"
    src["type"] = "LineToolRiskRewardLong" if long_ else "LineToolRiskRewardShort"
    # a fresh id: the trade's own Drawing id clashes with the original still on the chart, and TradingView re-creates
    # a clashing drawing late, outside its folder (9 Dec 2026). The name's "· id <id>" matches it back to the row.
    src["id"] = "".join(random.choices(string.ascii_letters + string.digits, k=6))
    d["modelId"] = str(uuid.uuid4())
    # a key of its own: the template's linkKey on every position made TradingView treat them as linked copies and
    # re-create them a moment after the paste, outside their folders (9 Dec 2026)
    src["linkKey"] = "".join(random.choices(string.ascii_letters + string.digits, k=12))
    r = row.get("Result R")
    st.update(symbol=sym, interval=tf,
              stopLevel=round(abs(row["Entry"] - row["Stop"]) / tick),
              profitLevel=round(abs(row["TP planned"] - row["Entry"]) / tick),
              title=" ".join(x for x in (label, f'{row.get("Fill time") or row["Entry time"]:%-d %b %y %H:%M}', str(row["Direction"]),
                                         str(row.get("Outcome") or ""), f"{r:+g}R" if isinstance(r, (int, float)) else "",
                                         str(row.get("Decision") or ""), f"· id {row.get('Drawing id') or src['id']}") if x))  # TradingView renews the id on paste; the name keeps it
    bar = BAR_SECONDS.get(tf, 300)
    entry_t = epoch(row["Entry (UTC)"]); shown_offset = row["Entry time"] - row["Entry (UTC)"]
    exit_shown = row.get("TradingView exit") or row.get("Exit time")
    pt = lambda t, p: {"time_t": t, "offset": 0, "price": p, "interval": tf}
    pts = [pt(entry_t, row["Entry"])]
    if exit_shown and row.get("Exit price") is not None:
        exit_t = epoch(exit_shown - shown_offset); exit_t -= exit_t % bar  # on its candle, as TradingView keeps it
        right = max(exit_t + 2 * bar, entry_t + min_minutes * 60)
        pts += [pt(right, row["Entry"]), pt(entry_t, row["Entry"]), pt(exit_t, row["Exit price"])]
    else:
        pts.append(pt(entry_t + max(12 * bar, min_minutes * 60), row["Entry"]))
    src["points"] = pts; d["geometry"] = d["geometry"][:2]
    # the sums TradingView keeps on a position it made itself (accountSize × risk % over the stop gives qty); left out,
    # it works them out after the paste and re-creates the drawing, outside its folder (9 Dec 2026)
    acct, risk_pct, lot = st.get("accountSize", 1000), st.get("risk", 1), st.get("lotSize", 1) or 1
    stop_pts, tp_pts = st["stopLevel"] * tick, st["profitLevel"] * tick
    qty = acct * risk_pct / 100 / stop_pts / lot if stop_pts else 0  # unrounded, exactly as TradingView works it out:
    # rounded (66.666667 for a 30 pt stop) it no longer matched, and those positions were re-created outside their folders
    num = lambda v: int(v) if float(v).is_integer() else v  # whole numbers as TradingView writes them
    st.update(qty=num(qty), amountStop=num(round(acct - qty * stop_pts * lot, 2)), amountTarget=num(round(acct + qty * tp_pts * lot, 2)),
              adjustedToSplitTime=int(dt.datetime.now(dt.timezone.utc).timestamp()))
    return d


def mark(row, base, cols, gap, height):
    """A text drawing with the first value in `cols`, outside the stop: under a long's, over a short's."""
    v = next((row.get(c) for c in cols if row.get(c) not in (None, "")), None)
    if v is None: return None
    tf = str(row.get("Timeframe") or "5"); long_ = str(row["Direction"]).lower() == "long"
    d = copy.deepcopy(base); src = d["source"]
    src["id"] = "".join(random.choices(string.ascii_letters + string.digits, k=6)); d["modelId"] = str(uuid.uuid4())
    text = f"{v:g}" if isinstance(v, (int, float)) else str(v)
    src["state"].update(symbol=row["Symbol"], interval=tf, text=text,
                        title=f'{row.get("Fill time") or row["Entry time"]:%-d %b %y %H:%M} {cols[0].split()[0]} {text}')
    price = row["Stop"] - gap if long_ else row["Stop"] + gap + height
    src["points"] = [{"time_t": epoch(row["Entry (UTC)"]) - BAR_SECONDS.get(tf, 300), "offset": 0, "price": price, "interval": tf}]
    return d


def trade_folder_name(row):
    r = row.get("Result R")
    return " ".join(x for x in (f'{row.get("Fill time") or row["Entry time"]:%-d %b %y %H:%M}', str(row["Direction"]),
                                str(row.get("Outcome") or ""), f"{r:+g}R" if isinstance(r, (int, float)) else "",
                                str(row.get("Decision") or "")) if x)


def folders(per_trade, top_name):
    """Object-tree folders for a paste: per_trade is [(row, [its clipboard drawings])]. Each trade's drawings go in a
    folder of their own (trade_folder_name), all inside one folder named top_name. Sets each drawing's groupId and
    returns the clipboard's "groups" list."""
    new_id = lambda: "".join(random.choices(string.ascii_letters + string.digits, k=6))
    top = new_id(); groups = [{"id": top, "name": top_name}]
    for row, drawings in per_trade:
        g = new_id(); groups.append({"id": g, "name": trade_folder_name(row), "parentId": top})
        for d in drawings: d["groupId"] = g
    return groups


def clip_html(sources, title, groups=None):
    data = {"sources": sources, "title": title}
    if groups: data["groups"] = groups
    payload = html.escape(json.dumps(data, separators=(",", ":")), quote=True)
    return f'<meta charset="utf-8"><span data-tradingview-clip="{payload}">{title}</span>'


def to_clipboard(clip_html, text):
    from AppKit import NSPasteboard, NSPasteboardTypeHTML, NSPasteboardTypeString
    pb = NSPasteboard.generalPasteboard(); pb.clearContents()
    pb.setString_forType_(clip_html, NSPasteboardTypeHTML); pb.setString_forType_(text, NSPasteboardTypeString)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workbook"); ap.add_argument("--id", nargs="+", default=[])
    ap.add_argument("--date", help="YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD, by entry date in the log's timezone")
    ap.add_argument("--direction", choices=["long", "short"]); ap.add_argument("--outcome")
    ap.add_argument("--last", type=int, help="the N most recent entries (after the other filters)")
    ap.add_argument("--min-minutes", type=int, default=40, help="minimum width of each box, so short trades stay visible")
    ap.add_argument("--mark", nargs="+", default=[], metavar="COLUMN",
                    help="add a text with this column's value (the first column that has one) outside each trade's stop")
    ap.add_argument("--mark-gap", type=float, default=5, help="pts between the stop and the text")
    ap.add_argument("--mark-height", type=float, default=12, help="the text's height in pts, to clear a short's stop")
    ap.add_argument("--refs", action="store_true", help="also the drawings stored with the trades (Chart Refs sheet, refs.py)")
    ap.add_argument("--no-folders", action="store_true", help="paste the drawings loose, not in a folder per trade")
    ap.add_argument("--label"); ap.add_argument("--out"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not (a.id or a.date or a.direction or a.outcome or a.last):
        sys.exit("Say which trades: --id, --date, --direction, --outcome and/or --last N.")
    path = config.workbook(a.workbook); rows = [r for r in rows_from(path) if r.get("Entry") is not None and r.get("Entry (UTC)")]
    if a.id: rows = [r for r in rows if r.get("Drawing id") in a.id]
    if a.date:
        lo, _, hi = a.date.partition(".."); lo, hi = dt.date.fromisoformat(lo), dt.date.fromisoformat(hi or lo)
        rows = [r for r in rows if lo <= r["Entry time"].date() <= hi]
    if a.direction: rows = [r for r in rows if str(r["Direction"]).lower() == a.direction]
    if a.outcome: rows = [r for r in rows if str(r.get("Outcome") or "").lower() == a.outcome.lower()]
    rows.sort(key=lambda r: r["Entry (UTC)"])
    if a.last: rows = rows[-a.last:]
    if not rows: sys.exit("No trades match.")
    label = a.label if a.label is not None else default_label(path)
    base = json.loads(TEMPLATE.read_text())
    # newest first: TradingView's object tree lists the last drawing pasted at the top, so this puts the oldest trade
    # there, as in the workbook
    # each trade's text goes just before its position
    tb = json.loads(TEXT_TEMPLATE.read_text()) if a.mark else None; sources = []; marked = 0; per_trade = []
    stored = {}
    if a.refs:
        from refs import clip_sources
        stored = clip_sources(path, [r.get("Drawing id") for r in rows], by_trade=True)
        print(f"{sum(len(v) for v in stored.values())} stored drawing(s) with them")
    for r in reversed(rows):
        own = []
        m = mark(r, tb, a.mark, a.mark_gap, a.mark_height) if a.mark else None
        if m: own.append(m); marked += 1
        own.append(drawing(r, base, label, a.min_minutes))
        # each trade's stored drawings just under its own position: TradingView builds the object-tree folders from
        # z-order, so a folder's drawings must sit next to each other (all stored drawings first, then all positions,
        # scattered each folder across the stack and garbled the folders when many trades were pasted, 9 Dec 2026)
        own = stored.get(r.get("Drawing id"), []) + own
        sources += own; per_trade.append((r, own))
    # the object tree sorts by z-order (highest at the top), not by paste order: number them so the tree reads oldest
    # trade first, each position with its text under it
    top = base["source"].get("zorder", 0) + len(sources)
    for k, s in enumerate(reversed(sources)): s["source"]["zorder"] = top - k
    for s in sources: print(s["source"]["state"]["title"])
    if a.mark: print(f"{marked} of {len(rows)} trades marked with {' / '.join(a.mark)}")
    title = "Drawings" if len(sources) > 1 else f'{str(rows[0]["Direction"]).lower()} position'
    groups = None if a.no_folders else folders(per_trade, label or "Trades")
    if groups: title = groups[0]["name"]; print(f"in folder {title!r}, one sub-folder per trade")
    model = str(uuid.uuid4())  # one model for the paste, as in TradingView's own copies
    for s in sources: s["modelId"] = model
    clip = clip_html(sources, title, groups)
    if a.out: Path(a.out).expanduser().write_text(clip); print(f"written to {a.out}")
    if a.dry_run: print(f"{len(sources)} drawing(s) — dry run, clipboard untouched"); return
    if not a.out or sys.platform == "darwin":
        if sys.platform != "darwin": sys.exit("The clipboard can only be written on macOS; use --out FILE.html.")
        to_clipboard(clip, title)
        print(f"{len(sources)} drawing(s) on the clipboard: click a {rows[0]['Symbol']} chart in TradingView and press ⌘V")


if __name__ == "__main__":
    main()
