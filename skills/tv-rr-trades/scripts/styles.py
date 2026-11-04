"""Keep the user's own column styling on the Trades sheet across rebuilds.

Every save rebuilds the sheet and sets its own widths and alignment, which would undo changes the user made in Excel.
So before a rebuild, capture() reads each column's width and its data cells' alignment (horizontal, vertical, wrap)
from the workbook as it is, by column name, and merges them into <TV_RR_HOME>/styles/<workbook name>.json; apply()
puts them back after the rebuild (extract.py's save, then enrich.py's, the last writer). A column that disappears for
a while keeps its remembered style. To forget a column's style, delete its entry from the JSON file.
"""
import json
from pathlib import Path
import config

STORE = config.HOME / "styles"
KEYS = ("horizontal", "vertical", "wrap_text")


def _file(path):
    return STORE / f"{Path(path).stem}.json"


def capture(path):
    """Read the column styling of the Trades sheet as it is now and remember it. Quietly does nothing without a file."""
    path = Path(path)
    if not path.exists(): return
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    try: ws = load_workbook(path)["Trades"]
    except Exception: return
    saved = load(path)
    for i, h in enumerate(c.value for c in ws[1]):
        if not h: continue
        x = {}
        w = ws.column_dimensions[get_column_letter(i + 1)].width
        if w: x["width"] = round(float(w), 2)
        if ws.max_row >= 2:
            a = ws.cell(2, i + 1).alignment
            x["align"] = {k: getattr(a, k) for k in KEYS if getattr(a, k) not in (None, False)}
        saved[str(h)] = x
    STORE.mkdir(parents=True, exist_ok=True); _file(path).write_text(json.dumps(saved, indent=1, sort_keys=True))


def load(path):
    try: return json.loads(_file(path).read_text())
    except (OSError, ValueError): return {}


def apply(ws, path):
    """Put the remembered widths and data-cell alignment back on the Trades sheet `ws` (header row untouched)."""
    saved = load(path)
    if not saved: return
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter
    for i, h in enumerate(c.value for c in ws[1]):
        x = saved.get(str(h))
        if not x: continue
        L = get_column_letter(i + 1)
        if x.get("width"): ws.column_dimensions[L].width = x["width"]
        if "align" in x:
            al = Alignment(**{k: x["align"].get(k) for k in KEYS})
            for r in range(2, ws.max_row + 1): ws.cell(r, i + 1).alignment = al
