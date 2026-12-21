"""Read a league table (Under 21s, Under 18s) from COMET Live app screenshots.

The table comes from a phone app with a fixed layout (dark background, light text):
for each club a name line (position circle, badge, name, "NN pts" pill) and under it
a line of seven numbers: MP W D L GF GA GD. Long tables come as two overlapping
screenshots.

Numbers are read by matching each digit against digit shapes taken from earlier
screenshots of the same app (assets/app_table_digits.npz), which is far more reliable for
this rounded font than general OCR. Club names are read with Tesseract and matched to
known club names.

Every row is checked: P = W + D + L and GD = GF - GA (points are worked out as 3W + D).
A table that fails any check is rejected rather than guessed. If the app lists the clubs
in points order, that order is kept (the league's own tie-breaks); if not (the app often
lists them alphabetically), they're ranked here by points, goal difference, goals scored.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
DIGITS_FILE = REPO_ROOT / "assets" / "app_table_digits.npz"

# Column centres (MP W D L GF GA GD) and other x positions, for a 1159 px wide screenshot
COLS = [155, 250, 343, 436, 530, 623, 716]
REF_WIDTH = 1159
INK = 135  # grey level of text against the dark background
GW, GH = 16, 24
MAX_DIGIT_DISTANCE = 0.22  # above this a glyph is not one of our digits

KNOWN_CLUBS = [
    "Inverurie Loco Works", "Turriff United", "Dyce", "Formartine United", "Keith",
    "Fraserburgh", "Stonehaven", "Huntly", "Westdyke CC Juniors", "Deveronvale", "Buchanhaven Hearts",
    "Hall Russell United", "Elgin City", "Buckie Thistle", "Banks o' Dee", "Peterhead",
    "Cove Rangers", "Inverurie", "Longside", "Brora Rangers", "Nairn County", "Lossiemouth",
    "Forres Mechanics", "Rothes", "Strathspey Thistle", "Clachnacuddin", "Wick Academy",
    "Invergordon", "Montrose", "Aberdeen",
]


class TableReadError(Exception):
    """The screenshots couldn't be read into a table that passes every check."""


@dataclass
class _Templates:
    glyphs: np.ndarray
    labels: np.ndarray


_TEMPLATES: _Templates | None = None


def _templates() -> _Templates:
    global _TEMPLATES
    if _TEMPLATES is None:
        data = np.load(DIGITS_FILE)
        _TEMPLATES = _Templates(data["glyphs"], data["labels"])
    return _TEMPLATES


# ----- image helpers ---------------------------------------------------------------------
def _bands(g: np.ndarray, x0: int, x1: int) -> list[tuple[int, int]]:
    """Horizontal strips containing text within x0..x1."""
    prof = (g[:, x0:x1] > INK).sum(1)
    out, start = [], None
    for y, v in enumerate(prof):
        if v > 3 and start is None:
            start = y
        elif v <= 3 and start is not None:
            if y - start > 12:
                out.append((start, y))
            start = None
    return out


def _components(cell: np.ndarray) -> list[tuple[int, int, int, np.ndarray]]:
    b = (cell > INK).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(b, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area < 15:
            continue
        out.append((x, w, h, (lab[y:y + h, x:x + w] == i).astype(np.uint8) * 255))
    out.sort(key=lambda t: t[0])
    return out


def _norm(glyph: np.ndarray) -> np.ndarray:
    return cv2.resize(glyph, (GW, GH), interpolation=cv2.INTER_AREA).astype(np.float32) / 255


def _read_number(comps) -> int | None:
    """Digits (and a leading minus) left to right -> int, or None if anything isn't a digit."""
    t = _templates()
    text = ""
    for _x, w, h, glyph in comps:
        if w > h * 0.9 and h < 12:  # short and wide: a minus sign
            text += "-"
            continue
        dist = np.abs(t.glyphs - _norm(glyph)[None]).mean(axis=(1, 2))
        i = int(np.argmin(dist))
        if dist[i] > MAX_DIGIT_DISTANCE:
            return None
        text += str(t.labels[i])
    return int(text) if re.fullmatch(r"-?\d+", text) else None


def _read_name(g: np.ndarray, y0: int, y1: int, k: float) -> str:
    import pytesseract

    crop = g[max(0, y0):y1, int(280 * k):int(780 * k)]
    if crop.size == 0:
        return ""
    c = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    _, c = cv2.threshold(255 - c, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    c = cv2.copyMakeBorder(c, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    text = pytesseract.image_to_string(c, config="--psm 6")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_club(raw: str) -> tuple[str, bool]:
    """(club name, matched a known club?)"""
    text = re.sub(r"\bUnder\s*\d{2}s?\b", " ", raw, flags=re.IGNORECASE)
    text = re.sub(r"\b[Uu]?\s?[1Il2]\s?[0-9Il8]'?s\b", " ", text)  # U18s, u18's, 21s, 21's
    text = re.sub(r"\b[Uu]\s?[1Il2]\s?[0-9Il8]\b", " ", text)  # U18, U21 (and OCR slips)
    text = re.sub(r"\b(F\.?\s?C\.?|1st Team|1st|Ist|Team)(?=\W|$)", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"[^A-Za-z' ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return raw.strip(), False
    lowered = [c.lower() for c in KNOWN_CLUBS]
    match = difflib.get_close_matches(text.lower(), lowered, n=1, cutoff=0.6)
    if not match:
        # Try the longest known name contained in the text (OCR may add stray words)
        contained = [c for c in KNOWN_CLUBS if c.lower() in text.lower()]
        if contained:
            return max(contained, key=len), True
        return text, False
    return KNOWN_CLUBS[lowered.index(match[0])], True


# ----- reading --------------------------------------------------------------------------
def read_screenshot(path: str | Path) -> list[dict[str, Any]]:
    """Rows (club, p, w, d, l, gf, ga, gd, name_ok) in screen order."""
    img = cv2.imread(str(path))
    if img is None:
        raise TableReadError(f"{Path(path).name} isn't an image I can open.")
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    H, W = g.shape
    k = W / REF_WIDTH
    rows: list[dict[str, Any]] = []
    last_bottom = 0
    for y0, y1 in _bands(g, int(120 * k), int(760 * k)):
        a, b = max(0, y0 - 4), min(H, y1 + 4)
        if (g[a:b, int(775 * k):int(900 * k)] > INK).sum() > 20:  # "NN pts" pill: a name line
            continue
        if y1 - y0 > 70 * k:  # a two-line club name
            continue
        comps = [_components(g[a:b, int((c - 42) * k):int((c + 42) * k)]) for c in COLS]
        if not all(comps):
            continue
        nums = [_read_number(c) for c in comps]
        if any(n is None for n in nums):
            last_bottom = b  # header line or something that isn't numbers
            continue
        # The club name sits between the previous line of numbers and this one
        raw_name = _read_name(g, last_bottom, a, k)
        club, ok = clean_club(raw_name)
        p, w, d, l, gf, ga, gd = nums
        rows.append({"club": club, "p": p, "w": w, "d": d, "l": l, "gf": gf, "ga": ga, "gd": gd,
                     "name_ok": ok, "raw_name": raw_name})
        last_bottom = b
    return rows


def check_row(r: dict[str, Any]) -> list[str]:
    problems = []
    if r["w"] + r["d"] + r["l"] != r["p"]:
        problems.append(f"{r['club']}: W+D+L = {r['w'] + r['d'] + r['l']} but played {r['p']}")
    if r["gf"] - r["ga"] != r["gd"]:
        problems.append(f"{r['club']}: GF-GA = {r['gf'] - r['ga']} but GD shows {r['gd']}")
    return problems


def read_table(paths: list[str | Path]) -> list[dict[str, Any]]:
    """Merge one or more (overlapping) screenshots into a checked league table."""
    merged: list[dict[str, Any]] = []
    problems: list[str] = []
    for path in paths:
        for r in read_screenshot(path):
            same = next((m for m in merged if m["club"] == r["club"]), None)
            if same is not None:
                keys = ("p", "w", "d", "l", "gf", "ga", "gd")
                if any(same[x] != r[x] for x in keys):
                    problems.append(f"{r['club']} reads differently in two screenshots")
                continue
            merged.append(r)
    if len(merged) < 6:
        raise TableReadError(f"Only found {len(merged)} clubs; is the whole table in the screenshots?")
    for r in merged:
        problems += check_row(r)
        r["pts"] = 3 * r["w"] + r["d"]
    if not any(r["club"] == "Fraserburgh" for r in merged):
        problems.append("Fraserburgh isn't in the table I read")
    unknown = [r["raw_name"] for r in merged if not r["name_ok"]]
    if unknown:
        problems.append("Couldn't match these club names: " + "; ".join(unknown))
    if problems:
        raise TableReadError("\n".join(problems))
    # A table already in points order is the app's own ranking (its tie-breaks may not be
    # goal difference), so keep it. Otherwise (e.g. listed alphabetically) rank it here.
    if [r["pts"] for r in merged] != sorted((r["pts"] for r in merged), reverse=True):
        merged.sort(key=lambda r: (-r["pts"], -r["gd"], -r["gf"], r["club"]))
    return [
        {"pos": i, "club": r["club"], "p": r["p"], "w": r["w"], "d": r["d"], "l": r["l"],
         "gf": r["gf"], "ga": r["ga"], "gd": r["gd"], "pts": r["pts"]}
        for i, r in enumerate(merged, start=1)
    ]


def markdown_table(rows: list[dict[str, Any]]) -> str:
    out = ["| # | Club | P | W | D | L | GF | GA | GD | Pts |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        club = f"**{r['club']}**" if r["club"] == "Fraserburgh" else r["club"]
        out.append(f"| {r['pos']} | {club} | {r['p']} | {r['w']} | {r['d']} | {r['l']} | "
                   f"{r['gf']} | {r['ga']} | {r['gd']:+d} | {r['pts']} |".replace("+0 |", "0 |"))
    return "\n".join(out)
