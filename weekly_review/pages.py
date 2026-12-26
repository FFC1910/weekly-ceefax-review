"""Build the Ceefax-style pages for the weekly review from the scraped week data."""
from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from teletext import (
    BLACK,
    BLUE,
    COLS,
    CYAN,
    GREEN,
    MAGENTA,
    RED,
    WHITE,
    YELLOW,
    Page,
    badge_bitmap,
    big_text_width,
    letters_bitmap,
)

PAGE_HEADLINE = 300
PAGE_INDEX = 390
PAGE_NEWS = 391
PAGE_RESULTS = 392
PAGE_FIXTURES = 393
PAGE_TABLE_HFL = 394
PAGE_TABLE_U21 = 395
PAGE_TABLE_U18 = 396

# key in week["tables"] -> (page number, title, team)
TABLES = {
    "hfl": (PAGE_TABLE_HFL, "HIGHLAND LEAGUE", "First Team"),
    "u21": (PAGE_TABLE_U21, "U21 ABERDEENSHIRE LEAGUE", ""),
    "u18": (PAGE_TABLE_U18, "U18 HIGHLAND YOUTH LEAGUE", ""),
}

BODY_TOP = 8
BODY_BOTTOM = 24  # inclusive
BODY_ROWS = BODY_BOTTOM - BODY_TOP + 1

TEAM_ORDER = {"First Team": 0, "Under 21s": 1, "Under 18s": 2}
TEAM_SHORT = {"First Team": "1ST", "Under 21s": "U21", "Under 18s": "U18"}


@dataclass
class ReelPage:
    page: Page
    hold: float  # seconds the page stays on screen once shown
    search: bool = True  # header "searches" for the page before it appears
    carousel_only: bool = False  # in the Instagram carousel but not the reel


# A body line is a list of (col, text, fg) segments
Line = list[tuple[int, str, tuple[int, int, int]]]


@dataclass
class Block:
    lines: list[Line] = field(default_factory=list)


def _d(iso: str) -> date:
    return date.fromisoformat(iso)


def _short_date(iso: str) -> str:
    d = _d(iso)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def _wrap(text: str, width: int) -> list[str]:
    return textwrap.wrap(text, width=width, break_long_words=True, break_on_hyphens=False) or [""]


def _fit(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1].rstrip() + "."


ROUND_ABBREVIATIONS = (
    (r"\((\d)(?:st|nd|rd|th) Round\)", r"Rd \1"),
    (r"\(Quarter[- ]Final\)", "QF"),
    (r"\(Semi[- ]Final\)", "SF"),
    (r"\(Final\)", "Final"),
    (r"\(League Stage\)", ""),
    (r"\(Group Stage\)", ""),
)


def short_comp(name: str, width: int) -> str:
    """Shorten competition names the way Ceefax did: rounds abbreviated, then League -> Lge."""
    out = re.sub(r"\s+", " ", name or "").strip()
    if len(out) <= width:
        return out
    for pattern, repl in ROUND_ABBREVIATIONS:
        out = re.sub(pattern, repl, out, flags=re.IGNORECASE)
    out = re.sub(r"\s+", " ", out).strip()
    if len(out) > width:
        out = re.sub(r"\bLeague\b", "Lge", out)
    if len(out) > width:
        out = re.sub(r"\bAberdeenshire\b", "Aberdeenshire"[:6] + ".", out)
    return _fit(out, width)


# ----- shared furniture -------------------------------------------------------------
def masthead(p: Page, word: str = "BROCHFAX", band=BLUE, letters=YELLOW) -> None:
    """The Ceefax masthead on rows 1-3, drawn entirely in block graphics.

    Three solid white boxes with black block letters cut into them (as the BBC logo was),
    then a coloured band of the same height with the page name in block letters.
    Canvas: 80 x 9 mosaic pixels (40 columns x 3 rows).
    """
    W, H = COLS * 2, 9
    canvas = [[BLACK] * W for _ in range(H)]

    # FFC boxes: 7 px wide, full height, 1 px apart; letters 5x7 with a 1 px border
    for i, ch in enumerate("FFC"):
        x0 = 2 + i * 8
        for y in range(H):
            for x in range(x0, x0 + 7):
                canvas[y][x] = WHITE
        glyph = letters_bitmap(ch)
        for y in range(7):
            for x in range(5):
                if glyph[y][x]:
                    canvas[1 + y][x0 + 1 + x] = BLACK

    # Band starts on a cell boundary straight after the boxes and runs to the edge
    band_x = 26
    for y in range(H):
        for x in range(band_x, W):
            canvas[y][x] = band
    text = letters_bitmap(word)
    tw = len(text[0])
    tx = band_x + max(1, (W - band_x - tw) // 2)
    for y in range(7):
        for x in range(tw):
            if text[y][x] and tx + x < W:
                canvas[1 + y][tx + x] = letters

    p.pixels(1, 0, canvas)


def title(p: Page, text: str, right: str = "", fg=WHITE) -> None:
    p.put(5, 1, _fit(text, 30), fg, double=True)
    if right:
        p.put(5, COLS - 1 - len(right), right, WHITE)


def dotted_rule(p: Page, row: int, fg=YELLOW) -> None:
    # A row of small mosaic dots (bottom-left sextant), as used under Ceefax titles
    for c in range(1, COLS - 1):
        p.mosaic(row, c, 0b010000, fg=fg)


def footer(p: Page, text: str, fg=YELLOW, bg=BLUE) -> None:
    p.fill(26, bg)
    p.put(26, max(0, (COLS - len(text)) // 2), text, fg, bg)
    # Fastext links
    p.put(27, 1, "News", RED)
    p.put(27, 11, "Results", GREEN)
    p.put(27, 22, "Fixtures", YELLOW)
    p.put(27, 34, "Index", CYAN)


def paginate(blocks: list[Block], make_page: Callable[[tuple[int, int] | None], Page]) -> list[Page]:
    """Pack blocks into as many subpages as needed without splitting a block."""
    groups: list[list[Block]] = [[]]
    used = 0
    for b in blocks:
        need = len(b.lines)
        if groups[-1] and used + need > BODY_ROWS:
            groups.append([])
            used = 0
        groups[-1].append(b)
        used += need
    total = len(groups)
    pages = []
    for i, group in enumerate(groups, start=1):
        p = make_page((i, total) if total > 1 else None)
        row = BODY_TOP
        for b in group:
            for line in b.lines[: BODY_BOTTOM - row + 1]:
                for col, text, fg in line:
                    p.put(row, col, text[: COLS - col], fg)
                row += 1
        pages.append(p)
    return pages


def _hold_for(page: Page) -> float:
    used = sum(1 for r in range(BODY_TOP, BODY_BOTTOM + 1) if any(
        not (isinstance(c.ch, str) and c.ch == " ") for c in page.cells[r]))
    return max(5.5, min(10.0, 3.5 + used * 0.35))


# ----- pages ----------------------------------------------------------------------------
def index_page(week: dict[str, Any], *, sign_off: bool = False) -> Page:
    p = Page(PAGE_INDEX)
    masthead(p)
    p.put(4, 1, "Fraserburgh FC", WHITE)
    end = _d(week["week_end"])
    p.put(5, 1, "THE WEEK AT BELLSLEA", YELLOW, double=True)
    p.put(5, 36, str(PAGE_INDEX), YELLOW, double=True)
    dotted_rule(p, 7)

    entries = [
        ("NEWS THIS WEEK", PAGE_NEWS, len(week.get("news", []))),
        ("RESULTS & SCORERS", PAGE_RESULTS, len(week.get("results", []))),
        ("NEXT WEEK'S FIXTURES", PAGE_FIXTURES, len(week.get("fixtures", []))),
        ("LEAGUE TABLES", _first_table_page(week), len(week.get("tables") or {})),
    ]
    row = 9
    for label, number, count in entries:
        if not count:
            continue  # empty sections are left out of the reel, so don't list them
        dots = "." * (31 - len(label))
        p.put(row, 1, label, YELLOW)
        p.put(row, 2 + len(label), dots, BLUE)
        p.put(row, 34, str(number), WHITE)
        row += 2

    p.put(17, 1, f"WEEK ENDING {end.strftime('%A').upper()} {end.day} {end.strftime('%B').upper()}", CYAN)

    fixtures = week.get("fixtures", [])
    if fixtures:
        f = fixtures[0]
        p.put(19, 1, "NEXT UP", WHITE)
        p.put(20, 1, _fit(f"{_short_date(f['date'])} {TEAM_SHORT.get(f['team'], f['team'])} v {f['opponent']}", 38), YELLOW)
    elif week.get("next_matches"):
        # Nothing next week, so point to the next games after that
        p.put(19, 1, "NEXT MATCH", WHITE)
        for i, f in enumerate(week["next_matches"][:2]):
            p.put(20 + i, 1, _fit(f"{_short_date(f['date'])} {TEAM_SHORT.get(f['team'], f['team'])} v {f['opponent']}", 38), YELLOW)

    if sign_off:
        p.put(24, 1, "New every Sunday at 7pm", WHITE, flash=True)
    footer(p, "Brochfax: The Broch at your fingertips")
    return p


def news_block(item: dict[str, Any]) -> Block:
    b = Block()
    b.lines.append([(1, _short_date(item["date"]).upper(), CYAN)])
    for ln in _wrap(item.get("headline", ""), 38)[:3]:
        b.lines.append([(1, ln, YELLOW)])
    for ln in _wrap(item.get("summary", ""), 38)[:5]:
        if ln:
            b.lines.append([(1, ln, WHITE)])
    b.lines.append([])
    return b


def news_pages(week: dict[str, Any], next_footer: str = f"Results and scorers  {PAGE_RESULTS}") -> list[Page]:
    blocks: list[Block] = []
    for item in week.get("news", []):
        blocks.append(news_block(item))
    if not blocks:
        blocks = [Block([[(1, "No club news this week.", WHITE)]])]

    def make(sub):
        p = Page(PAGE_NEWS, sub)
        masthead(p, "NEWS", band=RED, letters=WHITE)
        title(p, "CLUB NEWS", f"{sub[0]}/{sub[1]}" if sub else "")
        dotted_rule(p, 7, fg=RED)
        footer(p, next_footer)
        return p

    return paginate(blocks, make)


def _surname_labels(names: list[str]) -> dict[str, str]:
    """Ceefax style surnames, with an initial when two scorers share a surname."""
    by_surname: dict[str, set[str]] = {}
    for n in names:
        by_surname.setdefault(n.split()[-1] if n.split() else n, set()).add(n)
    labels = {}
    for n in names:
        parts = n.split()
        surname = parts[-1] if parts else n
        if "own goal" in n.lower() or n.lower() in {"og", "o.g."}:
            labels[n] = "Own goal"
        elif len(by_surname.get(surname, ())) > 1 and len(parts) > 1:
            labels[n] = f"{parts[0][0]} {surname}"
        else:
            labels[n] = surname
    return labels


def scorer_lines(scorers: list[dict[str, str]]) -> list[str]:
    order: list[str] = []
    minutes: dict[str, list[str]] = {}
    for s in scorers:
        name = s.get("name", "").strip()
        if not name:
            continue
        if name not in minutes:
            order.append(name)
            minutes[name] = []
        if s.get("minute"):
            minutes[name].append(s["minute"])
    labels = _surname_labels(order)
    return [f"{labels[n]} {','.join(minutes[n])}".strip() for n in order]


def result_block(r: dict[str, Any]) -> Block:
    b = Block()
    comp = r.get("competition", "")
    b.lines.append([(1, _short_date(r["date"]), GREEN), (12, short_comp(comp, 27), GREEN)])

    home_is_ffc = r.get("side", "H") != "A"
    ffc_name, opp_name = "Fraserburgh", r.get("opponent", "")
    if r.get("ffc") is not None:
        hs, as_ = (r["ffc"], r["opp"]) if home_is_ffc else (r["opp"], r["ffc"])
        left = (ffc_name, YELLOW) if home_is_ffc else (opp_name, WHITE)
        right = (opp_name, WHITE) if home_is_ffc else (ffc_name, YELLOW)
        line: Line = [
            (1, _fit(left[0], 15), left[1]),
            (17, str(hs), WHITE),
            (20, _fit(right[0], 15), right[1]),
            (36, str(as_), WHITE),
        ]
        if r.get("extra"):
            line.append((38, "*", MAGENTA))
        b.lines.append(line)
        col = 1 if home_is_ffc else 20
        for s in scorer_lines(r.get("scorers", [])):
            b.lines.append([(col + 1, _fit(s, 17), CYAN)])
        if r.get("extra"):
            b.lines.append([(2, "* after extra time" if r["extra"] == "aet" else "* won/lost on penalties", MAGENTA)])
    else:
        left = ffc_name if home_is_ffc else opp_name
        right = opp_name if home_is_ffc else ffc_name
        b.lines.append([(1, _fit(left, 15), WHITE), (17, "v", WHITE), (20, _fit(right, 15), WHITE)])
        status = {"P-P": "POSTPONED", "A-A": "ABANDONED", "VOID": "MATCH VOID", "UF": "UNFULFILLED"}.get(
            r.get("status", ""), r.get("status", "") or "RESULT TBC")
        b.lines.append([(2, status, MAGENTA)])
    b.lines.append([])
    return b


def results_pages(week: dict[str, Any], next_footer: str = f"Next week's fixtures  {PAGE_FIXTURES}") -> list[Page]:
    results = sorted(
        week.get("results", []),
        key=lambda r: (TEAM_ORDER.get(r.get("team", ""), 9), r["date"], r.get("kickoff", "")),
    )
    blocks: list[Block] = []
    current_team = None
    for r in results:
        b = result_block(r)
        if r.get("team") != current_team:
            current_team = r.get("team")
            b.lines.insert(0, [(1, (current_team or "").upper(), YELLOW)])
        blocks.append(b)
    if not blocks:
        blocks = [Block([[(1, "No matches played this week.", WHITE)]])]

    def make(sub):
        p = Page(PAGE_RESULTS, sub)
        masthead(p, "RESULTS", band=GREEN, letters=BLUE)
        title(p, "THIS WEEK'S RESULTS", f"{sub[0]}/{sub[1]}" if sub else "")
        dotted_rule(p, 7, fg=GREEN)
        footer(p, next_footer)
        return p

    return paginate(blocks, make)


def fixtures_pages(week: dict[str, Any], next_footer: str = f"Back to the index  {PAGE_INDEX}") -> list[Page]:
    fixtures = sorted(week.get("fixtures", []), key=lambda f: (f["date"], f.get("kickoff", ""),
                                                               TEAM_ORDER.get(f.get("team", ""), 9)))
    blocks: list[Block] = []
    current_day = None
    for f in fixtures:
        b = Block()
        if f["date"] != current_day:
            current_day = f["date"]
            d = _d(f["date"])
            b.lines.append([(1, f"{d.strftime('%A').upper()} {d.day} {d.strftime('%B').upper()}", YELLOW)])
        home_is_ffc = f.get("side", "H") != "A"
        opp = f.get("opponent", "")
        match = f"Fraserburgh v {opp}" if home_is_ffc else f"{opp} v Fraserburgh"
        if f.get("side") == "N":
            match += " (N)"
        b.lines.append([(1, TEAM_SHORT.get(f.get("team", ""), "")[:3], CYAN), (5, _fit(match, 34), WHITE)])
        ko = f.get("kickoff", "")
        if ko:
            h, m = (int(x) for x in ko.split(":"))
            ko = f"{(h % 12) or 12}.{m:02d}{'pm' if h >= 12 else 'am'}"
        detail = "  ".join(x for x in (ko or "KO TBC", f.get("venue", "")) if x)
        if f.get("status"):
            detail = {"P-P": "POSTPONED"}.get(f["status"], f["status"])
        b.lines.append([(5, _fit(detail, 34), GREEN)])
        if f.get("competition"):
            b.lines.append([(5, short_comp(f["competition"], 34), CYAN)])
        b.lines.append([])
        blocks.append(b)
    if not blocks:
        blocks = [Block([[(1, "No fixtures next week.", WHITE)]])]

    def make(sub):
        p = Page(PAGE_FIXTURES, sub)
        masthead(p, "FIXTURES", band=MAGENTA, letters=WHITE)
        title(p, "COMING UP NEXT WEEK", f"{sub[0]}/{sub[1]}" if sub else "")
        dotted_rule(p, 7, fg=MAGENTA)
        footer(p, next_footer)
        return p

    return paginate(blocks, make)


def _first_table_page(week: dict[str, Any]) -> int:
    tables = week.get("tables") or {}
    for key, (number, _title, _team) in TABLES.items():
        if tables.get(key):
            return number
    return PAGE_TABLE_HFL


def short_club(name: str) -> str:
    name = re.sub(r"\s+", " ", name or "").strip()
    name = re.sub(r"\s*\b(F\.?C\.?|AFC)\s*$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"\s+(Juniors\s+)?U\d{2}s?$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"\s+1st Team$", "", name, flags=re.IGNORECASE)
    name = name.replace("Inverurie Loco Works", "Inverurie Locos")
    name = name.replace("Hall Russell United", "Hall Russell Utd")
    name = re.sub(r"^Westdyke( CC)?( Juniors)?", "Westdyke", name)
    name = name.replace("Strathspey Thistle", "Strathspey")
    name = name.replace("Buchanhaven Hearts", "Buchanhaven H.")
    return _fit(name, 17)


def table_page(key: str, rows: list[dict[str, Any]], next_footer: str, as_at: str | None = None) -> Page:
    number, heading, team = TABLES[key]
    p = Page(number)
    masthead(p, "TABLES", band=CYAN, letters=BLUE)
    p.put(4, 1, team, WHITE)
    if as_at:
        d = _d(as_at)
        stamp = f"at {d.day} {d.strftime('%b')}"
        p.put(4, COLS - 1 - len(stamp), stamp, WHITE)
    p.put(5, 1, _fit(heading, 30), YELLOW, double=True)
    # Column headings replace the dotted rule on a table page
    p.put(7, 0, f"{'':>2} {'':<17}{'P':>3}{'W':>3}{'D':>3}{'L':>3}{'GD':>4}{'Pts':>4}", CYAN)
    last_row = 25  # tables may use row 25 as well
    for i, r in enumerate(rows[: last_row - BODY_TOP + 1]):
        club = short_club(r.get("club", ""))
        ours = "fraserburgh" in (r.get("club", "").lower())
        gd = r.get("gd", 0)
        line = (f"{r.get('pos', i + 1):>2} {club:<17}{r.get('p', 0):>3}{r.get('w', 0):>3}"
                f"{r.get('d', 0):>3}{r.get('l', 0):>3}{('+' if gd > 0 else '') + str(gd):>4}{r.get('pts', 0):>4}")
        p.put(BODY_TOP + i, 0, line[:COLS], YELLOW if ours else WHITE)
    footer(p, next_footer)
    return p


def table_pages(week: dict[str, Any], next_footer: str = f"Next week's fixtures  {PAGE_FIXTURES}") -> list[Page]:
    tables = week.get("tables") or {}
    keys = [k for k in TABLES if tables.get(k)]
    pages = []
    for i, key in enumerate(keys):
        nxt = keys[i + 1] if i + 1 < len(keys) else None
        next_name = TABLES[nxt][1].title() if nxt else ""
        footer_text = f"{next_name}  {TABLES[nxt][0]}" if nxt else next_footer
        t = tables[key]
        rows = t["rows"] if isinstance(t, dict) else t
        as_at = t.get("as_at") if isinstance(t, dict) else None
        pages.append(table_page(key, rows, footer_text, as_at))
    return pages


# ----- headline page ------------------------------------------------------------------------
def _is_league(comp: str) -> bool:
    return "league" in (comp or "").lower()


def _is_friendly(comp: str) -> bool:
    return "friendl" in (comp or "").lower()


def pick_headline(week: dict[str, Any]) -> dict[str, Any] | None:
    """The week's headline result: first-team cup wins, then first-team league wins, then
    other first-team wins, then the youth teams' wins in the same order. Bigger margins and
    later games first. Never a defeat or a draw: with no wins, there's no headline page."""
    wins = [r for r in week.get("results", []) if r.get("ffc") is not None and r["ffc"] > r["opp"]]
    if not wins:
        return None

    def kind(r):
        comp = r.get("competition", "")
        return 2 if _is_friendly(comp) else 1 if _is_league(comp) else 0  # cup first

    return min(wins, key=lambda r: (TEAM_ORDER.get(r.get("team", ""), 9), kind(r),
                                    -(r["ffc"] - r["opp"]), _neg_date(r["date"])))


def _neg_date(iso: str) -> int:
    return -date.fromisoformat(iso).toordinal()


def _big_name(name: str, cols: int) -> str:
    """A club name for block letters: drop trailing words until it fits."""
    words = re.sub(r"[^A-Za-z0-9' -]", "", short_club(name)).upper().split()
    while words and big_text_width(" ".join(words)) > cols:
        words.pop()
    return " ".join(words) or short_club(name).upper()[: cols // 3]


def headline_page(r: dict[str, Any]) -> Page:
    p = Page(PAGE_HEADLINE)
    masthead(p)
    team = r.get("team", "First Team")
    d = _d(r["date"])
    p.put(4, 1, team, WHITE)
    p.put(4, COLS - 1 - len(f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"),
          f"{d.strftime('%a')} {d.day} {d.strftime('%b')}", WHITE)
    p.put(5, 1, _fit(short_comp(r.get("competition", ""), 26).upper(), 38), CYAN, double=True)

    home_is_ffc = r.get("side", "H") != "A"
    home = ("Fraserburgh", r["ffc"]) if home_is_ffc else (r.get("opponent", ""), r["opp"])
    away = (r.get("opponent", ""), r["opp"]) if home_is_ffc else ("Fraserburgh", r["ffc"])
    for row, (name, goals) in ((8, home), (12, away)):
        ours = name == "Fraserburgh"
        score = str(goals)
        score_cols = big_text_width(score)
        big = _big_name(name, COLS - 3 - score_cols - 1)
        p.big_text(row, 1, big, fg=YELLOW if ours else WHITE, bg=BLACK)
        p.big_text(row, COLS - 1 - score_cols, score, fg=YELLOW if ours else WHITE, bg=BLACK)

    # Club badge in block graphics, bottom right
    p.pixels(15, COLS - 15, badge_bitmap())

    lines = scorer_lines(r.get("scorers", []))
    row = 16
    for ln in lines[:5]:
        p.put(row, 2, _fit(ln, 21), CYAN, double=True)
        row += 2
    if r.get("extra"):
        p.put(min(row, 24), 2, "after extra time" if r["extra"] == "aet" else "on penalties", MAGENTA)
    footer(p, f"All this week's results  {PAGE_RESULTS}")
    return p


def has_content(week: dict[str, Any]) -> bool:
    return bool(week.get("news") or week.get("results") or week.get("fixtures"))


def build_reel_pages(week: dict[str, Any]) -> list[ReelPage]:
    """Headline (if there's a win), index, the sections that have something in them, sign-off."""
    sections = [
        (bool(week.get("news")), news_pages, f"Club news  {PAGE_NEWS}"),
        (bool(week.get("results")), results_pages, f"Results and scorers  {PAGE_RESULTS}"),
        (bool(week.get("tables")), table_pages, f"League tables  {_first_table_page(week)}"),
        (bool(week.get("fixtures")), fixtures_pages, f"Next week's fixtures  {PAGE_FIXTURES}"),
    ]
    present = [(builder, label) for ok, builder, label in sections if ok]

    seq: list[ReelPage] = []
    headline = pick_headline(week)
    if headline:
        seq.append(ReelPage(headline_page(headline), hold=5.0, search=False))
    # The index is in the carousel and opens the reel when there's no headline; after a
    # headline it's left out of the reel to keep it short (main.carousel_pages adds it back).
    seq.append(ReelPage(index_page(week), hold=4.5, search=bool(seq), carousel_only=bool(seq)))
    for i, (builder, _label) in enumerate(present):
        next_footer = present[i + 1][1] if i + 1 < len(present) else f"Back to the index  {PAGE_INDEX}"
        prev_number = None
        for p in builder(week, next_footer):
            # Subpages of one page rotate in place; a new page number is "searched" for
            hold = 4.5 if builder is table_pages else _hold_for(p)
            seq.append(ReelPage(p, hold=hold, search=p.number != prev_number))
            prev_number = p.number
    seq.append(ReelPage(index_page(week, sign_off=True), hold=2.5))
    return seq
