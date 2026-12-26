# Brochfax: Fraserburgh FC's Sunday night review

A Ceefax-style weekly round-up posted every **Sunday at 19:00 UK time**: a reel on the Fraserburgh FC Facebook page and, if configured, a carousel of the same pages on Instagram. It looks back at the week (Monday to Sunday) and ahead to the next one.

## Pages in the reel

| Page | What | Source |
|---|---|---|
| 300 Headline | The week's big result in block letters, scorers, and the club badge in block graphics | Results below: first-team cup win, then first-team league win (bigger margin, then later game), then youth wins. No win, no headline page: it opens on the index |
| 390 Index | Contents, week ending date, next match | Built from the pages below |
| 391 Club news | News dated Monday to Sunday this week: date, headline, first sentence | thebroch.online news |
| 392 Results | This week's results for every team, home side first, with Fraserburgh scorers | thebroch.online results (date filter) and each match page's *Goalscorers* block |
| 394 Highland League | Full table, Fraserburgh highlighted | highlandfootballleague.com, cross-checked with BBC Sport: the BBC table is used only if it has more games in it, or the league site can't be read |
| 395 Aberdeenshire League | Under 21s table, with the date it's correct to | `data/u21_table.json`, from COMET Live screenshots (below) |
| 396 Highland Youth League | Under 18s table, with the date it's correct to | `data/u18_table.json`, from COMET Live screenshots (below) |
| 393 Fixtures | Next week's fixtures with kick-off, venue and competition | thebroch.online results (date filter) |
| 390 Index | Sign-off: "New every Sunday at 7pm" (flashing) | |

- A page with nothing on it is left out (and off the index). If there's no news, no results and no fixtures at all, nothing is posted that week.
- With no fixtures next week, the index and sign-off show "Next match" instead: the next game after that, and the next first-team game if it's a different one.
- To skip a Sunday, add its date to `data/skip_dates.json` (e.g. `"2027-01-03"`). Manual runs ignore the list.
- A page that doesn't fit becomes subpages (1/2, 2/2), as on Ceefax.
- The header clock starts at 19:00:00 and ticks; the page number rolls in green while it "searches"; pages draw in row by row. Music is picked from `assets/sounds/`, a different track each week.
- The caption lists results with scorers, next week's fixtures, league positions and news headlines.
- In the reel the page is scaled to about 88% and placed between y 330 and 1510, so it survives Instagram's 4:5 crop in the feed and on the profile grid, and stays clear of the caption in full-screen Reels.
- The Instagram carousel uses every page except the closing sign-off (up to 10; the index is dropped first if there are more), as full-size 1080×1350 (4:5) JPEGs, uploaded briefly to R2 so Instagram can fetch them.

## Updating the Under 21 and Under 18 tables (every Tuesday)

These tables come from the Scottish FA's COMET Live app, the official source (the Highland League site's Under 18 table falls behind and it has no Aberdeenshire League table). A reminder arrives at 07:00 every Tuesday.

1. In COMET Live, screenshot the whole table: **GPH Builders Merchants Aberdeenshire League** (Under 21s) and **SHFLU17 26/27** (Under 18s). Two screenshots each if it doesn't fit on one screen; overlapping is fine.
2. Open an issue in this repo titled **`u21table`** with the Under 21 screenshots, and another titled **`u18table`** with the Under 18 ones (anything after the word is fine, e.g. `u21table 22 Dec`).
3. The **Update Under 21 / Under 18 table** workflow reads them, checks every row (P = W + D + L, GD = GF − GA), works out points (3W + D), saves the table, replies with what it read and closes the issue.
4. If anything doesn't add up it replies saying what and changes nothing. Add a comment with fresh screenshots to try again.

The app often lists clubs alphabetically. When it does, clubs are ranked here by points, then goal difference, then goals scored; when the app's list is already in points order, its order is kept (the league's own tie-breaks).

Numbers are read by matching each digit against digit shapes from earlier screenshots of the app (`assets/app_table_digits.npz`), which is far more reliable than general OCR for that font. If the app changes its look, reads will fail the checks rather than produce wrong numbers.

Each table page shows "at <date>" and is left out of the reel if its file is more than 14 days old.

## Setting up posting

1. Repository secrets: `FACEBOOK_PAGE_ID`, `META_ACCESS_TOKEN`. For the Instagram carousel as well: `IG_USER_ID`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_BASE_URL` (without these it posts to Facebook only).
2. Run **Sunday Brochfax Weekly Review** from the Actions tab with *publish* unticked and check the reel and page stills in the run's artifacts.
3. Add the repository **variable** `WEEKLY_REVIEW_LIVE` = `true`. From then on it posts every Sunday at 19:00.

The workflow has two Sunday triggers (17:25 and 18:25 UTC); only the one landing between 18:00 and 19:20 UK time continues, so it works through GMT and BST. It builds the reel, waits until 19:00, checks no other run has posted that week, then posts and records it in `data/weekly_review_posted.json`.

## Running it yourself

```
pip install -r requirements.txt            # plus the tesseract-ocr package for screenshots
python weekly_review/main.py                                   # this week's reel, not posted
python weekly_review/main.py --date 2026-12-20                 # any date in the week
python weekly_review/main.py --from-json weekly_review/sample_week.json   # offline sample
python weekly_review/app_table_from_issue.py --team u18 --images a.jpg b.jpg --dry-run   # read screenshots
python -m unittest weekly_review/test_weekly_review.py
```

Output goes to `output/`: the MP4, caption text, scraped data, a still of each page, and the carousel slides in `output/weekly_review_slides/`.

## Files

- `weekly_review/scrape.py`: news, results with scorers, fixtures, Highland League table
- `weekly_review/teletext.py`: 40-column teletext grid, block graphics, double height, flash; 1080×1920 frames
- `weekly_review/pages.py`: page layouts
- `weekly_review/reel.py`: animation and MP4 encoding (25 fps)
- `weekly_review/publish.py`: Facebook Page Reel; Instagram carousel via temporary R2 copies
- `weekly_review/main.py`: command line, caption, Under 21/18 table loading
- `weekly_review/app_table_ocr.py`, `weekly_review/app_table_from_issue.py`: tables from COMET Live screenshots
- `assets/fonts/DejaVuSansMono-Bold.ttf` (Bitstream Vera licence), `assets/sounds/` (music), `assets/app_table_digits.npz`
