"""Scrape this week's news, results (with scorers) and next week's fixtures from thebroch.online."""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag

BASE_URL = "https://www.thebroch.online/"
NEWS_URL = "https://www.thebroch.online/news/1002"
MATCHES_URL = "https://www.thebroch.online/results/1011"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": BASE_URL,
}

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

COMPLETED_CODES = {"W", "D", "L", "WKW", "WKL"}
STATUS_SCORES = {"P-P": "P-P", "A-A": "A-A", "UF": "UF", "VD": "VOID"}


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def week_bounds(today: date) -> tuple[date, date]:
    """Monday and Sunday of the week containing `today`."""
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=6)


def fetch(url: str, *, params: dict[str, str] | None = None, retries: int = 3) -> str:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            return resp.text
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Could not fetch {url}: {last}")


def parse_long_date(text: str) -> date | None:
    """'Sunday 20th December 2026' or '20 Dec 2026' -> date."""
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\s+(\d{4})", text or "")
    if not m:
        return None
    month = MONTHS.get(m.group(2)[:3].lower())
    if not month:
        return None
    try:
        return date(int(m.group(3)), month, int(m.group(1)))
    except ValueError:
        return None


# ----- news ---------------------------------------------------------------------
def _first_sentence(text: str, limit: int = 220) -> str:
    text = clean(text)
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    out = m.group(1) if m else text
    return out if len(out) <= limit else out[: limit - 3].rstrip() + "..."


def scrape_news(start: date, end: date, max_pages: int = 3) -> list[dict[str, Any]]:
    """News items whose listed date falls between start and end (inclusive), newest first."""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page_no in range(1, max_pages + 1):
        html = fetch(NEWS_URL, params={"offset": str(page_no)} if page_no > 1 else None)
        soup = BeautifulSoup(html, "html.parser")
        current: date | None = None
        current_item: dict[str, Any] | None = None
        oldest_on_page: date | None = None

        for el in soup.find_all(True):
            if not isinstance(el, Tag):
                continue
            # Date headers are leaf elements whose whole text is a long date
            if not el.find(True):
                txt = clean(el.get_text(" "))
                if re.fullmatch(
                    r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+\d{1,2}(st|nd|rd|th)?\s+[A-Za-z]+\s+\d{4}",
                    txt,
                ):
                    current = parse_long_date(txt)
                    if current and (oldest_on_page is None or current < oldest_on_page):
                        oldest_on_page = current
                    current_item = None
                    continue
            if el.name in ("h2", "h3"):
                link = el.find("a", href=True)
                if not link or "/news/" not in urljoin(BASE_URL, link["href"]):
                    continue
                url = urljoin(BASE_URL, link["href"])
                if url in seen:
                    current_item = None
                    continue
                seen.add(url)
                current_item = None
                if current and start <= current <= end:
                    current_item = {
                        "date": current.isoformat(),
                        "headline": clean(link.get_text(" ")),
                        "summary": "",
                        "url": url,
                    }
                    items.append(current_item)
                continue
            if el.name == "p" and current_item is not None and not current_item["summary"]:
                txt = clean(el.get_text(" "))
                if txt and txt.lower() not in {"view", "edit"}:
                    current_item["summary"] = _first_sentence(txt)

        if oldest_on_page is None or oldest_on_page < start:
            break
    items.sort(key=lambda i: i["date"], reverse=True)
    return items


# ----- matches ------------------------------------------------------------------
def _team_label(raw: str) -> str:
    low = raw.lower()
    if "21" in low:
        return "Under 21s"
    if "18" in low:
        return "Under 18s"
    if "1st" in low or "first" in low:
        return "First Team"
    return clean(raw).replace("'", "")


def _match_rows(start: date, end: date, kind: str) -> list[dict[str, Any]]:
    params = {
        "fstartdate": start.strftime("%d/%m/%Y"),
        "fenddate": end.strftime("%d/%m/%Y"),
        "fsea": "all",
        "frt": kind,  # "results" | "fixtures" | "all"
        "sort": "sdate",
        "order": "asc",
    }
    soup = BeautifulSoup(fetch(MATCHES_URL, params=params), "html.parser")
    rows: list[dict[str, Any]] = []
    for tr in soup.select("table tr"):
        cells = tr.find_all("td")
        if len(cells) < 8:
            continue
        date_lines = [clean(x) for x in cells[0].stripped_strings]
        if not date_lines:
            continue
        d = parse_long_date(date_lines[0])
        if d is None or not (start <= d <= end):
            continue
        # The day and time may be one line ("Monday 7:30pm") or separate lines
        day_time = " ".join(date_lines[1:])
        tm = re.search(r"(\d{1,2})[:.](\d{2})\s*([ap]\.?m)", day_time, re.IGNORECASE)
        kickoff = ""
        if tm:
            hour = int(tm.group(1)) % 12 + (12 if tm.group(3).lower().startswith("p") else 0)
            kickoff = f"{hour:02d}:{tm.group(2)}"

        link = None
        for c in (cells[8] if len(cells) > 8 else None, cells[2], cells[0]):
            if c is not None and c.find("a", href=True):
                link = c.find("a", href=True)
                break
        url = urljoin(BASE_URL, link["href"].split("?", 1)[0]) if link else ""

        rows.append(
            {
                "date": d.isoformat(),
                "kickoff": kickoff,
                "team": _team_label(clean(cells[1].get_text(" "))),
                "score_text": clean(cells[2].get_text(" ")),
                "code": clean(cells[3].get_text(" ")).upper(),
                "opponent": clean(cells[4].get_text(" ")),
                "side": (clean(cells[5].get_text(" ")).upper() or "H")[:1],
                "venue": clean(cells[6].get_text(" ")),
                "competition": clean(cells[7].get_text(" ")),
                "url": url,
            }
        )
    return rows


def parse_scorers(html: str) -> list[dict[str, str]]:
    """Fraserburgh goalscorers from a match page: [{'name': 'Ryan Sargent', 'minute': "27"}]."""
    soup = BeautifulSoup(html, "html.parser")
    heading = None
    for h in soup.find_all(re.compile(r"^h[1-6]$")):
        if clean(h.get_text(" ")).lower().startswith("goalscorer"):
            heading = h
            break
    scorers: list[dict[str, str]] = []
    if heading is not None:
        block = heading.find_next_sibling() or heading.parent
        text = clean(block.get_text(" ")) if block else ""
        # "25' Scott Barbour . 27' Ryan Sargent ." (minute first)
        for m in re.finditer(r"(\d{1,3}(?:\s*\+\s*\d{1,2})?)\s*'\s*(.+?)\s*\.(?=\s*\d{1,3}(?:\s*\+\s*\d{1,2})?\s*'|\s*$)", text):
            name = clean(m.group(2))
            if name:
                scorers.append({"name": name, "minute": m.group(1).replace(" ", "")})
    return scorers


def scrape_results(start: date, end: date) -> list[dict[str, Any]]:
    results = []
    for row in _match_rows(start, end, "results"):
        score = row["score_text"]
        m = re.match(r"^(\d+)\s*-\s*(\d+)", score)
        status = ""
        if m and row["code"] in COMPLETED_CODES | {""}:
            ffc, opp = int(m.group(1)), int(m.group(2))  # site shows Fraserburgh score first
        else:
            ffc = opp = None
            status = STATUS_SCORES.get(score.upper(), score.upper() or "TBC")
        extra = ""
        if re.search(r"\bpens?\b", score, re.IGNORECASE):
            extra = "pens"
        elif re.search(r"\baet\b", score, re.IGNORECASE):
            extra = "aet"
        scorers: list[dict[str, str]] = []
        if ffc and row["url"]:
            try:
                scorers = parse_scorers(fetch(row["url"]))
            except Exception as exc:  # noqa: BLE001
                print(f"Warning: could not read scorers from {row['url']}: {exc}")
        results.append({**row, "ffc": ffc, "opp": opp, "status": status, "extra": extra, "scorers": scorers})
    return results


def scrape_fixtures(start: date, end: date) -> list[dict[str, Any]]:
    out = []
    for row in _match_rows(start, end, "fixtures"):
        status = row["score_text"].upper()
        row["status"] = STATUS_SCORES.get(status, "")
        out.append(row)
    return out


NEXT_MATCH_LOOKAHEAD_DAYS = 42


def scrape_next_matches(start: date) -> list[dict[str, Any]]:
    """For a week with no fixtures: the next game after it, and the next first-team game if different."""
    try:
        upcoming = [f for f in scrape_fixtures(start, start + timedelta(days=NEXT_MATCH_LOOKAHEAD_DAYS))
                    if not f["status"]]
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not look up the next match: {exc}")
        return []
    upcoming.sort(key=lambda f: (f["date"], f["kickoff"]))
    first_team = next((f for f in upcoming if f["team"] == "First Team"), None)
    picked = upcoming[:1]
    if first_team is not None and first_team not in picked:
        picked.append(first_team)
    return picked


def scrape_week(today: date) -> dict[str, Any]:
    start, end = week_bounds(today)
    next_start, next_end = start + timedelta(days=7), end + timedelta(days=7)
    news = scrape_news(start, end)
    fixtures = scrape_fixtures(next_start, next_end)
    return {
        "tables": scrape_tables(),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "week_start": start.isoformat(),
        "week_end": end.isoformat(),
        "news": news,
        "results": scrape_results(start, end),
        "fixtures": fixtures,
        "next_matches": [] if fixtures else scrape_next_matches(next_end + timedelta(days=1)),
    }


# ----- league tables -------------------------------------------------------------------
HFL_TABLE_URL = "https://www.highlandfootballleague.com/LeagueTable/"
# Only the first team's table: there's no reliable up-to-date source for the Under 21
# (Aberdeenshire League) or Under 18 tables.
HFL_COMPETITIONS = {
    "hfl": "Breedon Highland Football League",
}


def _int(text: str) -> int | None:
    m = re.search(r"-?\d+", text or "")
    return int(m.group()) if m else None


def parse_hfl_table(html: str) -> list[dict[str, Any]]:
    """Rows of the league table on a highlandfootballleague.com LeagueTable page.

    Columns: club, Pos, P, W, D, L, GF, GA, GD, Pts (plus an empty trailing cell).
    """
    soup = BeautifulSoup(html, "html.parser")
    rows: list[dict[str, Any]] = []
    for tr in soup.find_all("tr"):
        cells = [clean(td.get_text(" ")) for td in tr.find_all("td")]
        if len(cells) < 10 or not cells[0]:
            continue
        nums = [_int(c) for c in cells[1:10]]
        if any(n is None for n in nums):
            continue
        pos, p, w, d, l, gf, ga, gd, pts = nums
        rows.append({"pos": pos, "club": cells[0], "p": p, "w": w, "d": d, "l": l,
                     "gf": gf, "ga": ga, "gd": gd, "pts": pts})
    rows.sort(key=lambda r: r["pos"])
    return rows


def _form_fields(soup: BeautifulSoup) -> dict[str, str]:
    """All the fields an ASP.NET page posts back (view state, selects, hidden inputs)."""
    data: dict[str, str] = {}
    for inp in soup.find_all("input"):
        name = inp.get("name")
        if name and inp.get("type", "text").lower() in ("hidden", "text"):
            data[name] = inp.get("value", "")
    for sel in soup.find_all("select"):
        name = sel.get("name")
        if not name:
            continue
        chosen = sel.find("option", selected=True) or sel.find("option")
        if chosen is not None:
            data[name] = chosen.get("value", clean(chosen.get_text()))
    return data


def scrape_hfl_table(competition: str) -> list[dict[str, Any]]:
    """Current season's table for a competition on the Highland League site.

    The site switches competition with an auto-posting drop-down, so this selects the
    competition the way the browser does (an ASP.NET postback) and reads the table.
    """
    session = requests.Session()
    first = session.get(HFL_TABLE_URL, headers=HEADERS, timeout=30)
    first.raise_for_status()
    soup = BeautifulSoup(first.text, "html.parser")
    title = clean(soup.get_text(" "))
    if f"{competition} -" in title:  # already showing (the default competition)
        return parse_hfl_table(first.text)

    select = None
    value = None
    for sel in soup.find_all("select"):
        for opt in sel.find_all("option"):
            if clean(opt.get_text()).lower() == competition.lower():
                select, value = sel, opt.get("value", clean(opt.get_text()))
                break
        if select is not None:
            break
    if select is None:
        raise RuntimeError(f"'{competition}' is not in the Highland League table list")

    data = _form_fields(soup)
    data[select["name"]] = value
    data["__EVENTTARGET"] = select["name"]
    data["__EVENTARGUMENT"] = ""
    form = soup.find("form")
    action = urljoin(HFL_TABLE_URL, form.get("action") or "") if form is not None else HFL_TABLE_URL
    resp = session.post(action, data=data, headers={**HEADERS, "Referer": HFL_TABLE_URL}, timeout=30)
    resp.raise_for_status()
    if competition.lower() not in resp.text.lower():
        raise RuntimeError(f"The Highland League site didn't switch to '{competition}'")
    return parse_hfl_table(resp.text)


# ----- BBC cross-check -----------------------------------------------------------------
BBC_TABLE_URL = "https://www.bbc.co.uk/sport/football/scottish-highland-league/table"
BBC_COLUMNS = {"Played": "p", "Won": "w", "Drawn": "d", "Lost": "l", "Goals For": "gf",
               "Goals Against": "ga", "Goal Difference": "gd", "Points": "pts"}


def club_key(name: str) -> str:
    """Club name reduced to letters, so "Banks O' Dee" and "Banks o' Dee FC" match."""
    name = re.sub(r"\s*\bF\.?C\.?\s*$", "", clean(name), flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]", "", name.lower())


def parse_bbc_table(html: str) -> list[dict[str, Any]]:
    """Rows of the BBC Sport table. Cells are found by their aria-label, not their styling."""
    rows: list[dict[str, Any]] = []
    for tr in BeautifulSoup(html, "html.parser").find_all("tr"):
        cells = {td.get("aria-label"): td for td in tr.find_all("td")}
        if "Team" not in cells or not set(BBC_COLUMNS) <= set(cells):
            continue
        m = re.match(r"(\d+)\s+(.+)", clean(cells["Team"].get_text(" ")))
        nums = {key: _int(cells[label].get_text(" ")) for label, key in BBC_COLUMNS.items()}
        if not m or any(n is None for n in nums.values()):
            continue
        rows.append({"pos": int(m.group(1)), "club": m.group(2), **nums})
    rows.sort(key=lambda r: r["pos"])
    return rows


def table_adds_up(rows: list[dict[str, Any]]) -> bool:
    return (len(rows) >= 10
            and [r["pos"] for r in rows] == list(range(1, len(rows) + 1))
            and any(club_key(r["club"]) == "fraserburgh" for r in rows)
            and all(r["p"] == r["w"] + r["d"] + r["l"] and r["gd"] == r["gf"] - r["ga"] for r in rows))


def scrape_bbc_table() -> list[dict[str, Any]]:
    # One plain request. If the BBC says no, the league site's table is used on its own.
    resp = requests.get(BBC_TABLE_URL, headers={"User-Agent": "broch-weekly-review"}, timeout=30)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    rows = parse_bbc_table(resp.text)
    if not table_adds_up(rows):
        raise RuntimeError(f"the page didn't give a complete table ({len(rows)} rows read)")
    return rows


def choose_hfl_table(league: list[dict[str, Any]], bbc: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The league site's table, unless the BBC's has more games in it (or it's the only one)."""
    if not bbc:
        return league
    if not league:
        print("Highland League table: league site not available, using the BBC's.")
        return bbc
    ours = {club_key(r["club"]): r for r in league}
    theirs = {club_key(r["club"]): r for r in bbc}
    if set(ours) != set(theirs):
        print("Warning: the BBC and league site tables list different clubs; using the league site's: "
              + ", ".join(sorted(set(ours) ^ set(theirs))))
        return league
    stats = tuple(BBC_COLUMNS.values())
    differ = [k for k in ours if any(ours[k][s] != theirs[k][s] for s in stats)]
    for k in differ:
        a, b = ours[k], theirs[k]
        print(f"  {a['club']}: league site P{a['p']} {a['pts']}pts, BBC P{b['p']} {b['pts']}pts")
    played, bbc_played = sum(r["p"] for r in league), sum(r["p"] for r in bbc)
    if bbc_played > played:
        print("Highland League table: the league site is behind, using the BBC's.")
        return [{**r, "club": ours[club_key(r["club"])]["club"]} for r in bbc]
    if differ:
        print("Highland League table: the two differ but the league site isn't behind, using the league site's.")
    else:
        print("Highland League table: league site and BBC agree.")
    return league


def scrape_tables() -> dict[str, list[dict[str, Any]]]:
    tables: dict[str, list[dict[str, Any]]] = {}
    for key, competition in HFL_COMPETITIONS.items():
        rows: list[dict[str, Any]] = []
        try:
            rows = scrape_hfl_table(competition)
            if not rows:
                print(f"Warning: no rows found in the {competition} table")
        except Exception as exc:  # noqa: BLE001
            print(f"Warning: could not read the {competition} table: {exc}")
        bbc: list[dict[str, Any]] = []
        try:
            bbc = scrape_bbc_table()
        except Exception as exc:  # noqa: BLE001
            print(f"Warning: could not cross-check the table with the BBC: {exc}")
        rows = choose_hfl_table(rows, bbc)
        if rows:
            tables[key] = rows
    return tables
