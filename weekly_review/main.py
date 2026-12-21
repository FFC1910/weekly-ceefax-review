"""Brochfax: the Sunday night Ceefax-style week in review reel.

python weekly_review/main.py                         # build this week's reel (no posting)
python weekly_review/main.py --date 2026-12-20       # build the reel for the week containing that date
python weekly_review/main.py --from-json weekly_review/sample_week.json   # offline test
python weekly_review/main.py --scheduled --wait-until 19:00 --publish     # what the Sunday workflow runs
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pages import build_reel_pages, has_content, scorer_lines, short_comp  # noqa: E402
from reel import build_reel, render_slide, render_still  # noqa: E402

LONDON = ZoneInfo("Europe/London")
REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = REPO_ROOT / "output"
STATE_FILE = REPO_ROOT / "data" / "weekly_review_posted.json"

# The scheduled workflow fires twice (one cron for GMT, one for BST). Only the run that lands
# in this local-time window on a Sunday goes ahead; the other exits quietly.
WINDOW_START = (18, 0)
WINDOW_END = (19, 20)


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def build_caption(week: dict) -> str:
    end = date.fromisoformat(week["week_end"])
    lines = [f"📺 BROCHFAX | The week ending Sunday {end.day} {end.strftime('%B')}", ""]

    results = week.get("results", [])
    if results:
        lines.append("RESULTS")
        for r in sorted(results, key=lambda r: (r["date"], r.get("kickoff", ""))):
            team = "" if r.get("team") == "First Team" else f"{r.get('team')}: "
            opp = r.get("opponent", "")
            if r.get("ffc") is not None:
                if r.get("side") == "A":
                    score = f"{opp} {r['opp']}-{r['ffc']} Fraserburgh"
                else:
                    score = f"Fraserburgh {r['ffc']}-{r['opp']} {opp}"
            else:
                score = f"Fraserburgh v {opp} ({r.get('status') or 'TBC'})"
            lines.append(f"⚽ {team}{score} ({short_comp(r.get('competition', ''), 30)})")
            scorers = scorer_lines(r.get("scorers", []))
            if scorers:
                lines.append(f"     {', '.join(scorers)}")
        lines.append("")

    fixtures = week.get("fixtures", [])
    lines.append("NEXT WEEK")
    if fixtures:
        for f in sorted(fixtures, key=lambda f: (f["date"], f.get("kickoff", ""))):
            d = date.fromisoformat(f["date"])
            ko = ""
            if f.get("kickoff"):
                h, m = (int(x) for x in f["kickoff"].split(":"))
                ko = f", {(h % 12) or 12}.{m:02d}{'pm' if h >= 12 else 'am'}"
            team = f.get("team", "")
            ha = {"H": "H", "A": "A", "N": "N"}.get(f.get("side", "H"), "H")
            lines.append(f"🗓️ {d.strftime('%a')} {d.day} {d.strftime('%b')}{ko}: {team} v {f.get('opponent', '')} ({ha})")
    else:
        lines.append("No fixtures next week.")
    lines.append("")

    tables = week.get("tables") or {}
    positions = []
    for key, label in (("hfl", "Highland League"), ("u21", "Under 21s"), ("u18", "Under 18s")):
        t = tables.get(key)
        rows = t["rows"] if isinstance(t, dict) else (t or [])
        ours = next((r for r in rows if "fraserburgh" in r.get("club", "").lower()), None)
        if ours:
            positions.append(f"{label}: {_ordinal(ours['pos'])}, {ours['pts']} pts")
    if positions:
        lines.append("LEAGUE POSITIONS" if len(positions) > 1 else "LEAGUE POSITION")
        lines += [f"📊 {p}" for p in positions]
        lines.append("")

    news = week.get("news", [])
    if news:
        lines.append("NEWS")
        for n in news:
            lines.append(f"📰 {n.get('headline', '')}")
        lines.append("")

    lines.append("Full details at thebroch.online")
    return "\n".join(lines)


APP_TABLE_MAX_AGE_DAYS = 14


def attach_app_tables(week: dict) -> None:
    """Add the Under 21 and Under 18 tables from data/u21_table.json and data/u18_table.json.

    These come from COMET Live screenshots (see app_table_from_issue.py), so each one is
    left out if it's more than two weeks old.
    """
    for key in ("u21", "u18"):
        path = REPO_ROOT / "data" / f"{key}_table.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"Warning: could not read {path.name}: {exc}")
            continue
        as_at = date.fromisoformat(data["as_at"])
        age = (date.fromisoformat(week["week_end"]) - as_at).days
        if age > APP_TABLE_MAX_AGE_DAYS or age < -7:
            print(f"{data.get('team', key)} table is dated {as_at} ({age} days old); leaving it out.")
            continue
        week.setdefault("tables", {})[key] = {"rows": data["rows"], "as_at": data["as_at"]}


def carousel_pages(seq) -> list:
    """Pages for the Instagram carousel: everything but the closing sign-off, up to 10.
    If there are too many, the index goes first (it's only a contents page), then the end."""
    pages = [item.page for item in seq[:-1]]  # carousel_only pages (the index) included
    if len(pages) > 10:
        pages = [p for p in pages if p.number != 390]
    return pages[:10]


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def load_remote_state() -> dict:
    """The posted record as it is on GitHub right now (another run may have posted while we waited)."""
    import subprocess

    rel = STATE_FILE.relative_to(REPO_ROOT).as_posix()
    try:
        subprocess.run(["git", "fetch", "--depth=1", "origin", "HEAD"], cwd=REPO_ROOT,
                       capture_output=True, timeout=60, check=True)
        out = subprocess.run(["git", "show", f"FETCH_HEAD:{rel}"], cwd=REPO_ROOT,
                             capture_output=True, text=True, timeout=30)
        return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else {}
    except Exception as exc:  # noqa: BLE001
        print(f"Note: could not read the latest posted record from GitHub ({exc}).")
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def in_scheduled_window(now: datetime) -> bool:
    if now.weekday() != 6:
        return False
    t = (now.hour, now.minute)
    return WINDOW_START <= t <= WINDOW_END


def wait_until(hhmm: str, today: date) -> None:
    h, m = (int(x) for x in hhmm.split(":"))
    target = datetime(today.year, today.month, today.day, h, m, tzinfo=LONDON)
    delay = (target - datetime.now(LONDON)).total_seconds()
    if delay > 0:
        print(f"Waiting {delay / 60:.1f} minutes to post at {hhmm} UK time...", flush=True)
        time.sleep(delay)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="Any date in the week to review (YYYY-MM-DD). Default: today (UK).")
    ap.add_argument("--from-json", help="Use saved week data instead of scraping the website.")
    ap.add_argument("--output-dir", default=str(OUTPUT_DIR))
    ap.add_argument("--scheduled", action="store_true", help="Only run on Sunday between 18:00 and 19:20 UK time.")
    ap.add_argument("--wait-until", help="Hold the post until this UK time (HH:MM), e.g. 19:00.")
    ap.add_argument("--publish", action="store_true", help="Post the reel to Facebook (and the carousel to Instagram if configured).")
    ap.add_argument("--force", action="store_true", help="Post even if this week was already posted.")
    ap.add_argument("--check-connections", action="store_true",
                    help="Check the Facebook, Instagram and R2 secrets work, without posting anything.")
    args = ap.parse_args(argv)

    if args.check_connections:
        from publish import check_connections

        return 0 if check_connections() else 1

    now = datetime.now(LONDON)
    if args.scheduled and not in_scheduled_window(now):
        print(f"Outside the Sunday posting window ({now:%a %H:%M} UK time); nothing to do.")
        return 0

    today = date.fromisoformat(args.date) if args.date else now.date()
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.from_json:
        week = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
    else:
        from scrape import scrape_week

        week = scrape_week(today)
    attach_app_tables(week)
    (out_dir / "weekly_review_week.json").write_text(json.dumps(week, indent=2) + "\n", encoding="utf-8")
    print(f"Week {week['week_start']} to {week['week_end']}: {len(week.get('news', []))} news, "
          f"{len(week.get('results', []))} results, {len(week.get('fixtures', []))} fixtures")

    if not has_content(week):
        print("No news, no results and no fixtures next week: nothing to post this week.")
        return 0

    week_end = date.fromisoformat(week["week_end"])
    clock = datetime(week_end.year, week_end.month, week_end.day, 19, 0, 0, tzinfo=LONDON)
    seq = build_reel_pages(week)

    # Stills of each page, handy for checking a run in the workflow artifacts
    for i, item in enumerate(seq):
        sub = f"_{item.page.subpage[0]}" if item.page.subpage else ""
        render_still(item.page, out_dir / f"weekly_review_{i:02d}_p{item.page.number}{sub}.png", clock)

    # Instagram carousel: every page except the closing sign-off, 4:5 slides, at most 10
    slide_dir = out_dir / "weekly_review_slides"
    slide_dir.mkdir(parents=True, exist_ok=True)
    for old in slide_dir.glob("*.jpg"):
        old.unlink()
    slide_pages = carousel_pages(seq)
    slides = [render_slide(pg, slide_dir / f"slide_{i:02d}.jpg", clock) for i, pg in enumerate(slide_pages, start=1)]

    video = build_reel(seq, out_dir / f"weekly_review_{week['week_end']}.mp4",
                       start_clock=clock, music_key=week["week_end"])
    caption = build_caption(week)
    (out_dir / f"weekly_review_{week['week_end']}.txt").write_text(caption + "\n", encoding="utf-8")
    print("Caption:\n" + caption)

    if not args.publish:
        print("Not publishing (run with --publish to post).")
        return 0

    state = load_state()
    key = week["week_start"]
    entry = state.get(key, {})
    if entry.get("facebook") and not args.force:
        print(f"Week {key} was already posted to Facebook ({entry.get('facebook_video_id')}); skipping.")
        return 0

    if args.wait_until:
        wait_until(args.wait_until, now.date())
        remote = load_remote_state().get(key, {})
        if remote.get("facebook") and not args.force:
            print(f"Week {key} was posted by another run while this one waited; skipping.")
            return 0

    from publish import instagram_configured, publish_facebook_reel, publish_instagram_carousel

    failed = False
    video_id = publish_facebook_reel(video, caption)
    entry.update(facebook=True, facebook_video_id=video_id, facebook_posted_at=datetime.now(LONDON).isoformat())
    state[key] = entry
    save_state(state)  # record Facebook straight away so a later failure can't cause a repost

    if instagram_configured():
        if not entry.get("instagram") or args.force:
            try:
                media_id = publish_instagram_carousel(slides, caption, key_prefix=week["week_end"])
                entry.update(instagram=True, instagram_media_id=media_id,
                             instagram_posted_at=datetime.now(LONDON).isoformat())
                save_state(state)
            except Exception as exc:  # noqa: BLE001
                print(f"::warning::Instagram carousel failed: {exc}")
                failed = True
    else:
        print("Instagram not configured (needs IG_USER_ID and the R2_* secrets); Facebook only.")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
