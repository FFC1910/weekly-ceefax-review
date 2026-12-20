# Brochfax: Fraserburgh FC's Sunday night review

A Ceefax-style reel posted every **Sunday at 19:00 UK time** to the Fraserburgh FC Facebook page (and Instagram, if configured): a look back at the week (Monday to Sunday) and ahead to the next one.

## Pages in the reel

| Page | What | Source |
|---|---|---|
| 390 Index | Contents, week ending date, next match | Built from the pages below |
| 391 Club news | News dated Monday to Sunday this week: date, headline, first sentence | thebroch.online news |
| 392 Results | This week's results for every team, home side first, with Fraserburgh scorers | thebroch.online results (date filter) and each match page's *Goalscorers* block |
| 394 Highland League | Full table, Fraserburgh highlighted | highlandfootballleague.com |
| 393 Fixtures | Next week's fixtures with kick-off, venue and competition | thebroch.online results (date filter) |
| 390 Index | Sign-off: "New every Sunday at 7pm" (flashing) | |

- A page with nothing on it is left out (and off the index). If there's no news, no results and no fixtures at all, nothing is posted that week.
- A page that doesn't fit becomes subpages (1/2, 2/2), as on Ceefax.
- The header clock starts at 19:00:00 and ticks; the page number rolls in green while it "searches"; pages draw in row by row. Music is picked from `assets/sounds/`, a different track each week.
- The caption lists results with scorers, next week's fixtures, the Highland League position and news headlines.

## League tables

Only the Highland League table is shown. The Under 21 (Aberdeenshire League) and Under 18 tables were left out because there's no reliable up-to-date source for them: the Highland League site's versions are empty or behind, and the app tables can't be read from a web page.

## Setting up posting

1. Repository secrets: `FACEBOOK_PAGE_ID`, `META_ACCESS_TOKEN`. For Instagram as well: `IG_USER_ID`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_BASE_URL` (without these it posts to Facebook only).
2. Run **Sunday Brochfax Weekly Review** from the Actions tab with *publish* unticked and check the reel and page stills in the run's artifacts.
3. Add the repository **variable** `WEEKLY_REVIEW_LIVE` = `true`. From then on it posts every Sunday at 19:00.

The workflow has two Sunday triggers (17:25 and 18:25 UTC); only the one landing between 18:00 and 19:20 UK time continues, so it works through GMT and BST. It builds the reel, waits until 19:00, checks no other run has posted that week, then posts and records it in `data/weekly_review_posted.json`.

## Running it yourself

```
pip install -r requirements.txt
python weekly_review/main.py                                   # this week's reel, not posted
python weekly_review/main.py --date 2026-12-20                 # any date in the week
python weekly_review/main.py --from-json weekly_review/sample_week.json   # offline sample
python -m unittest weekly_review/test_weekly_review.py
```

Output goes to `output/`: the MP4, caption text, scraped data and a still of each page.

## Files

- `weekly_review/scrape.py`: news, results with scorers, fixtures, Highland League table
- `weekly_review/teletext.py`: 40-column teletext grid, block graphics, double height, flash; 1080×1920 frames
- `weekly_review/pages.py`: page layouts
- `weekly_review/reel.py`: animation and MP4 encoding (25 fps)
- `weekly_review/publish.py`: Facebook Page Reel, Instagram Reel via a temporary R2 copy
- `weekly_review/main.py`: command line and caption
- `assets/fonts/DejaVuSansMono-Bold.ttf` (Bitstream Vera licence), `assets/sounds/` (music)
