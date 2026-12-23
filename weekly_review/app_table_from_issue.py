"""Update a team's league table from COMET Live screenshots attached to a GitHub issue.

Run by .github/workflows/app-tables.yml when an issue whose title starts with "u21table"
(Under 21s) or "u18table" (Under 18s) is opened, edited or commented on. It downloads the screenshots, reads them, checks every
row, writes the table, and replies on the issue (closing it) with what it read. If the
screenshots can't be read cleanly it replies saying why and leaves the file alone.

Locally: python weekly_review/app_table_from_issue.py --team u18 --images shot1.jpg shot2.jpg
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app_table_ocr import TableReadError, markdown_table, read_table  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
TEAMS = {
    "u21": {"team": "Under 21s", "competition": "Aberdeenshire League",
            "source": "COMET Live: GPH Builders Merchants Aberdeenshire League (screenshots via GitHub issue)"},
    "u18": {"team": "Under 18s", "competition": "Highland Youth League",
            "source": "COMET Live: SHFL U17/U18 26/27 (screenshots via GitHub issue)"},
}


def table_file(team: str) -> Path:
    return REPO_ROOT / "data" / f"{team}_table.json"


def team_from_title(title: str) -> str | None:
    t = title.strip().lower().replace(" ", "")
    for key in TEAMS:
        if t.startswith(f"{key}table"):
            return key
    return None
LONDON = ZoneInfo("Europe/London")
UUID = r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"


def _headers(token: str, accept: str = "application/vnd.github+json") -> dict[str, str]:
    h = {"Accept": accept, "User-Agent": "broch-weekly-review"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def issue_image_urls(repo: str, number: int, token: str) -> list[str]:
    """Attachment links from the issue and its comments.

    In a private repo the plain user-attachments links 404 for the Actions token, but the
    rendered HTML carries short-lived signed links (private-user-images...?jwt=...) that work.
    """
    api = f"https://api.github.com/repos/{repo}/issues/{number}"
    full = _headers(token, "application/vnd.github.full+json")
    items = [requests.get(api, headers=full, timeout=30).json()]
    comments = requests.get(f"{api}/comments", headers=full, params={"per_page": 100}, timeout=30)
    if comments.ok:
        items += comments.json()
    # The repo is public: only use screenshots the owner posted, never a stranger's.
    owner = repo.split("/")[0].lower()
    items = [it for it in items if ((it.get("user") or {}).get("login") or "").lower() == owner]
    text = "\n".join((it.get("body") or "") + "\n" + (it.get("body_html") or "") for it in items)

    raw = list(dict.fromkeys(re.findall(
        r"https://(?:github\.com/user-attachments/(?:assets|files)/|github-production-user-asset-[^\s/]+"
        r"\.s3\.amazonaws\.com/)[^\s\)\>\"'<]+", text)))
    signed: dict[str, str] = {}
    for u in re.findall(r"https://private-user-images\.githubusercontent\.com/[^\s\"'<>]+", text):
        u = html.unescape(u)
        m = re.search(UUID, u)
        if m:
            signed.setdefault(m.group(1), u)
    urls = []
    for u in raw:
        m = re.search(UUID, u)
        urls.append(signed.pop(m.group(1)) if m and m.group(1) in signed else u)
    return urls + list(signed.values())


def download(urls: list[str], token: str, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, url in enumerate(urls, start=1):
        first = {"User-Agent": "broch-weekly-review"} if "private-user-images" in url else _headers(token)
        resp = requests.get(url, headers=first, timeout=60)
        if resp.status_code in (401, 403, 404):
            resp = requests.get(url, headers={"User-Agent": "broch-weekly-review"}, timeout=60)
        if not resp.ok or not resp.content.startswith((b"\xff\xd8\xff", b"\x89PNG")):
            print(f"Warning: attachment {i} couldn't be downloaded as an image (HTTP {resp.status_code})")
            continue
        ext = ".png" if resp.content.startswith(b"\x89PNG") else ".jpg"
        path = folder / f"u21_{i}{ext}"
        path.write_bytes(resp.content)
        paths.append(path)
    return paths


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def comment(repo: str, number: int, token: str, body: str, close: bool = False) -> None:
    api = f"https://api.github.com/repos/{repo}/issues/{number}"
    requests.post(f"{api}/comments", headers=_headers(token), json={"body": body}, timeout=30).raise_for_status()
    if close:
        requests.patch(api, headers=_headers(token), json={"state": "closed"}, timeout=30).raise_for_status()


def save_table(team: str, rows: list[dict], as_at: str) -> None:
    data = {**TEAMS[team], "as_at": as_at, "rows": rows}
    path = table_file(team)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issue", type=int, help="Issue number holding the screenshots")
    ap.add_argument("--team", choices=sorted(TEAMS), help="u21 or u18 (default: from the issue title)")
    ap.add_argument("--images", nargs="*", help="Read these screenshot files instead of an issue")
    ap.add_argument("--as-at", help="Date the table is correct to (YYYY-MM-DD). Default: today (UK).")
    ap.add_argument("--dry-run", action="store_true", help="Read and check, but don't save or comment")
    args = ap.parse_args(argv)

    repo = os.getenv("GITHUB_REPOSITORY", "")
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN", "")
    as_at = args.as_at or datetime.now(LONDON).date().isoformat()

    team = args.team
    if not team and args.issue and repo:
        issue = requests.get(f"https://api.github.com/repos/{repo}/issues/{args.issue}",
                             headers=_headers(token), timeout=30).json()
        team = team_from_title(issue.get("title") or "")
    if not team:
        ap.error("say which table with --team, or title the issue u21table or u18table")
    label = TEAMS[team]["team"]

    if args.images:
        paths = [Path(p) for p in args.images]
    elif args.issue and repo:
        urls = issue_image_urls(repo, args.issue, token)
        paths = download(urls, token, Path("/tmp/u21_screens"))
        if not paths:
            if not args.dry_run:
                comment(repo, args.issue, token,
                        "⚠️ I couldn't find any screenshots on this issue to read. Attach the table "
                        "screenshot(s) from the app (both halves if it doesn't fit on one screen) and "
                        "I'll try again.")
            print("No screenshots found.")
            return 1
    else:
        ap.error("give --issue (in GitHub Actions) or --images")

    try:
        rows = read_table(paths)
    except TableReadError as exc:
        msg = (f"⚠️ I couldn't read the {label} table cleanly, so I haven't changed it:\n\n"
               + "\n".join(f"- {line}" for line in str(exc).splitlines())
               + "\n\nPlease attach fresh screenshots of the whole table (a comment here is fine) "
                 "and I'll try again.")
        print(msg)
        if args.issue and repo and not args.dry_run:
            comment(repo, args.issue, token, msg)
        return 1

    table = markdown_table(rows)
    print(table)
    if args.dry_run:
        return 0
    save_table(team, rows, as_at)
    if args.issue and repo:
        d = datetime.fromisoformat(as_at)
        ours = next(r for r in rows if r["club"] == "Fraserburgh")
        comment(repo, args.issue, token,
                f"✅ {label} table updated (as at {d.day} {d.strftime('%B')}). Fraserburgh are "
                f"{ordinal(ours['pos'])} "
                f"on {ours['pts']} points. This is what I read; it'll be in Sunday's reel:\n\n{table}\n\n"
                "If anything's wrong, reopen this issue and add a comment with new screenshots.",
                close=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
