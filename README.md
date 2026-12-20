# Brochfax: Fraserburgh FC's Sunday night review

A Ceefax-style reel posted every **Sunday at 19:00 UK time** to the Fraserburgh FC Facebook page (and Instagram, if configured): a look back at the week (Monday to Sunday) and ahead to the next one.

## Pages in the reel

| Page | What | Source |
|---|---|---|
| 390 Index | Contents, week ending date, next match | Built from the pages below |
| 391 Club news | News dated Monday to Sunday this week: date, headline, first sentence | thebroch.online news |
| 392 Results | This week's results for every team, home side first, with Fraserburgh scorers | thebroch.online results (date filter) and each match page's *Goalscorers* block |
| 394 Highland League | Full table, Fraserburgh highlighted | highlandfootballleague.com |
| 395 Aberdeenshire League | Under 21s table, with the date it's correct to | `data/u21_table.json`, updated from app screenshots (below) |
| 396 Under 18 East | Full table | highlandfootballleague.com |
| 393 Fixtures | Next week's fixtures with kick-off, venue and competition | thebroch.online results (date filter) |
| 390 Index | Sign-off: "New every Sunday at 7pm" (flashing) | |

- A page with nothing on it is left out (and off the index). If there's no news, no results and no fixtures at all, nothing is posted that week.
- A page that doesn't fit becomes subpages (1/2, 2/2), as on Ceefax.
- The header clock starts at 19:00:00 and ticks; the page number rolls in green while it "searches"; pages draw in row by row. Music is picked from `assets/sounds/`, a different track each week.
- The caption lists results with scorers, next week's fixtures, league positions and news headlines.

## Updating the Under 21 table (after Monday's game)

The Aberdeenshire League table isn't published on a web page, so it comes from the app:

1. Take screenshots of the whole table in the app (two if it doesn't fit on one screen; overlapping is fine).
2. Open an issue in this repo titled **`u21table`** (e.g. `u21table 22 Dec`) and attach the screenshots.
3. The **Update Under 21 table** workflow reads them, checks every row (P = W + D + L, GD = GF − GA, points = 3W + D, clubs in points order), saves `data/u21_table.json`, replies with the table it read and closes the issue.
4. If anything doesn't add up, it replies saying what and changes nothing. Add a comment with new screenshots to try again.

Numbers are read by matching each digit against digit shapes from earlier screenshots of the same app (`assets/u21_digits.npz`), which is much more reliable than general OCR for that font. If the app changes its look, the reads will start failing the checks rather than producing wrong numbers.

The table page shows "at <date>" and is left out of the reel if the file is more than 14 days old.

## Setting up posting

1. Repository secrets: `FACEBOOK_PAGE_ID`, `META_ACCESS_TOKEN`. For Instagram as well: `IG_USER_ID`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_BASE_URL` (without these it posts to Facebook only).
2. Run **Sunday Brochfax Weekly Review** from the Actions tab with *publish* unticked and check the reel and page stills in the run's artifacts.
3. Add the repository **variable** `WEEKLY_REVIEW_LIVE` = `true`. From then on it posts every Sunday at 19:00.

The workflow has two Sunday triggers (17:25 and 18:25 UTC); only the one landing between 18:00 and 19:20 UK time continues, so it works through GMT and BST. It builds the reel, waits until 19:00, checks no other run has posted that week, then posts and records it in `data/weekly_review_posted.json`.

## Running it yourself

```
pip install -r requirements.txt            # plus the tesseract-ocr package for screenshots
python weekly_review/main.py                                   # this week's reel, not posted
python weekly_review/main.py --date 2026-12-20                 # any date in the week
python weekly_review/main.py --from-json weekly_review/sample_week.json   # offline sample
python weekly_review/u21_from_issue.py --images a.jpg b.jpg --dry-run    # read screenshots
python -m unittest weekly_review/test_weekly_review.py
```

Output goes to `output/`: the MP4, caption text, scraped data and a still of each page.

## Files

- `weekly_review/scrape.py`: news, results with scorers, fixtures, Highland League site tables
- `weekly_review/teletext.py`: 40-column teletext grid, block graphics, double height, flash; 1080×1920 frames
- `weekly_review/pages.py`: page layouts
- `weekly_review/reel.py`: animation and MP4 encoding (25 fps)
- `weekly_review/publish.py`: Facebook Page Reel, Instagram Reel via a temporary R2 copy
- `weekly_review/main.py`: command line, caption, Under 21 table loading
- `weekly_review/u21_ocr.py`, `weekly_review/u21_from_issue.py`: Under 21 table from screenshots
- `assets/fonts/DejaVuSansMono-Bold.ttf` (Bitstream Vera licence), `assets/sounds/` (music), `assets/u21_digits.npz`
