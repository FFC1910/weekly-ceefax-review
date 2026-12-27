"""Offline checks for the weekly review: parsing, layout and caption.

Run: python -m unittest weekly_review/test_weekly_review.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import scrape  # noqa: E402
from main import build_caption, main  # noqa: E402
from pages import build_reel_pages, has_content, results_pages, scorer_lines, short_comp  # noqa: E402

NEWS_HTML = """
<div class="newsdate">Sunday 20th December 2026</div>
<div class="item"><div><h2><a href="news/1002/contract-extension-for-liam-gordon">Contract Extension for Liam Gordon</a></h2>
<a href="news/1002/contract-extension-for-liam-gordon">View</a></div>
<div><figure><a href="img/x.jpg"></a></figure><div>
<p>We are delighted to announce that Liam Gordon has agreed an extension to his contract until the summer of 2030.</p>
<p>Liam, currently on loan to Longside FC, has played six times.</p></div></div></div>
<div class="newsdate">Sunday 13th December 2026</div>
<div class="item"><div><h2><a href="news/1002/five-hundred-for-fig">Five Hundred for Fig</a></h2></div>
<div><p>Congratulations to Scott Barbour.</p></div></div>
"""

ROWS_HTML = """
<table><tr><th>Date</th><th>Team</th></tr>
<tr><td colspan="9"><strong>Fraserburgh score displayed first.</strong></td></tr>
<tr><td><a href="results/1011/20261115-banks-o-dee?sort=sdate"><strong>16 Dec 2026</strong></a> Wednesday 8:00pm</td>
<td>1st team</td><td><a href="results/1011/20261115-banks-o-dee?x=1">3-0</a></td><td>W</td><td><strong>Banks O Dee</strong></td>
<td>H</td><td>Bellslea Park</td><td>Aberdeenshire Shield (1st Round)</td><td><a href="results/1011/20261115-banks-o-dee?x=1">View</a></td></tr>
<tr><td><a href="results/1011/20261219-keith"><strong>19 Dec 2026</strong></a> Saturday 3:00pm</td>
<td>1st team</td><td><a href="results/1011/20261219-keith">2-1</a></td><td>W</td><td><strong>Keith</strong></td>
<td>A</td><td>Kynoch Park</td><td>Highland League</td><td><a href="results/1011/20261219-keith">View</a></td></tr>
<tr><td><a href="results/1011/20261214-x"><strong>14 Dec 2026</strong></a><br>Monday<br>7:30pm</td>
<td>Under 18's</td><td><a href="results/1011/20261214-x">P-P</a></td><td></td><td><strong>Buchanhaven Hearts</strong></td>
<td>A</td><td>Raemoss Park</td><td>Highland Youth League</td><td><a href="results/1011/20261214-x">View</a></td></tr>
</table>
"""

SCORERS_HTML = """
<div><h2>Fraserburgh</h2><div><div><a href="player/20">Scott Barbour</a> 25'</div></div></div>
<div><h6>Goalscorers</h6><div>
<div><img alt="Goal"><span><strong>25'</strong> <a href="player/20">Scott Barbour</a>.</span></div>
<div><img alt="Goal"><span><strong>27'</strong> <a href="player/18">Ryan Sargent</a>.</span></div>
<div><img alt="Goal"><span><strong>90+2'</strong> <a href="player/18">Ryan Sargent</a>.</span></div>
</div></div>
"""


def page_text(page):
    return ["".join(c.ch if isinstance(c.ch, str) else "#" for c in row) for row in page.cells]


class ScrapeTests(unittest.TestCase):
    def test_week_bounds(self):
        self.assertEqual(scrape.week_bounds(date(2026, 12, 20)), (date(2026, 12, 14), date(2026, 12, 20)))
        self.assertEqual(scrape.week_bounds(date(2026, 12, 14)), (date(2026, 12, 14), date(2026, 12, 20)))

    def test_news_only_this_week(self):
        with mock.patch.object(scrape, "fetch", return_value=NEWS_HTML):
            items = scrape.scrape_news(date(2026, 12, 14), date(2026, 12, 20), max_pages=1)
        self.assertEqual([i["headline"] for i in items], ["Contract Extension for Liam Gordon"])
        self.assertEqual(items[0]["date"], "2026-12-20")
        self.assertTrue(items[0]["summary"].startswith("We are delighted"))

    def test_result_rows_and_scorers(self):
        def fake_fetch(url, params=None, retries=3):
            return SCORERS_HTML if "/results/1011/" in url else ROWS_HTML

        with mock.patch.object(scrape, "fetch", side_effect=fake_fetch):
            results = scrape.scrape_results(date(2026, 12, 14), date(2026, 12, 20))
        self.assertEqual(len(results), 3)
        banks = next(r for r in results if r["opponent"] == "Banks O Dee")
        self.assertEqual((banks["ffc"], banks["opp"], banks["side"], banks["team"]), (3, 0, "H", "First Team"))
        self.assertEqual(banks["url"], "https://www.thebroch.online/results/1011/20261115-banks-o-dee")
        self.assertEqual(banks["kickoff"], "20:00")
        self.assertEqual([s["minute"] for s in banks["scorers"]], ["25", "27", "90+2"])
        pp = next(r for r in results if r["team"] == "Under 18s")
        self.assertIsNone(pp["ffc"])
        self.assertEqual(pp["status"], "P-P")
        self.assertEqual(pp["scorers"], [])
        self.assertEqual(pp["kickoff"], "19:30")  # day and time on separate lines


HFL_HTML = """
<form method="post" action="./"><input type="hidden" name="__VIEWSTATE" value="abc">
<select name="ctl00$season"><option selected value="27">2026/2027 Season</option></select>
<select name="ctl00$comp" onchange="__doPostBack()"><option selected value="1">Breedon Highland Football League</option>
<option value="5">SHFL Under 18 East</option></select></form>
<div>Breedon Highland Football League - 2026/2027 Season</div>
<table><tr><th></th><th>Pos</th><th>P</th></tr>
<tr><td>Inverurie Loco Works FC</td><td>2</td><td>21</td><td>14</td><td>5</td><td>2</td><td>49</td><td>29</td><td>20</td><td>47</td><td></td></tr>
<tr><td>Brora Rangers FC</td><td>1</td><td>20</td><td>14</td><td>6</td><td>0</td><td>69</td><td>22</td><td>47</td><td>48</td><td></td></tr>
<tr><td>Rothes FC</td><td>18</td><td>20</td><td>1</td><td>1</td><td>18</td><td>13</td><td>77</td><td>-64</td><td>4</td><td></td></tr>
</table>"""


class TableScrapeTests(unittest.TestCase):
    def test_parse_hfl_table(self):
        rows = scrape.parse_hfl_table(HFL_HTML)
        self.assertEqual([r["club"] for r in rows], ["Brora Rangers FC", "Inverurie Loco Works FC", "Rothes FC"])
        self.assertEqual(rows[2]["gd"], -64)

    @staticmethod
    def _table(**fraserburgh):
        rows = [{"pos": i, "club": f"Club {i} FC", "p": 2, "w": 1, "d": 0, "l": 1, "gf": 2, "ga": 2, "gd": 0,
                 "pts": 3} for i in range(1, 11)]
        rows[2].update({"club": "Fraserburgh FC", **fraserburgh})
        return rows

    def test_parse_bbc_table(self):
        labels = ["Played", "Won", "Drawn", "Lost", "Goals For", "Goals Against", "Goal Difference", "Points"]
        cells = "".join(f'<td aria-label="{x}">{n}</td>' for x, n in zip(labels, [19, 6, 4, 9, 30, 42, -12, 22]))
        rows = scrape.parse_bbc_table("<table><tr><th>Team</th></tr><tr><td aria-label='Team'><span>14</span>"
                                      f"<div><span>Banks O' Dee</span></div></td>{cells}</tr></table>")
        self.assertEqual(rows, [{"pos": 14, "club": "Banks O' Dee", "p": 19, "w": 6, "d": 4, "l": 9, "gf": 30,
                                 "ga": 42, "gd": -12, "pts": 22}])
        self.assertEqual(scrape.club_key("Banks O' Dee"), scrape.club_key("Banks o\u2019 Dee FC"))

    def test_bbc_table_used_only_when_league_site_is_behind(self):
        old = self._table()
        new = self._table(p=3, w=2, gf=5, gd=3, pts=6)
        for r in new:
            r["club"] = r["club"].replace(" FC", "")
        chosen = scrape.choose_hfl_table(old, new)
        self.assertEqual((chosen[2]["club"], chosen[2]["p"]), ("Fraserburgh FC", 3))
        self.assertIs(scrape.choose_hfl_table(new, old), new)  # BBC behind
        self.assertIs(scrape.choose_hfl_table(old, []), old)  # BBC not available
        self.assertIs(scrape.choose_hfl_table([], new), new)  # league site not available
        adjusted = self._table(pts=0)  # same games, different points: the league's word is final
        self.assertIs(scrape.choose_hfl_table(adjusted, old), adjusted)
        self.assertIs(scrape.choose_hfl_table(old, new[:9]), old)  # different clubs

    def test_tables_survive_bbc_refusal(self):
        with mock.patch.object(scrape, "scrape_hfl_table", return_value=self._table()), \
                mock.patch.object(scrape, "scrape_bbc_table", side_effect=RuntimeError("403")):
            self.assertEqual(scrape.scrape_tables()["hfl"], self._table())

    def test_selects_competition_by_postback(self):
        class Resp:
            def __init__(self, text):
                self.text = text

            def raise_for_status(self):
                pass

        posted = {}

        class FakeSession:
            def get(self, url, **kw):
                return Resp(HFL_HTML)

            def post(self, url, data=None, **kw):
                posted.update(data)
                return Resp(HFL_HTML.replace("Breedon Highland Football League - ", "SHFL Under 18 East - "))

        with mock.patch.object(scrape.requests, "Session", FakeSession):
            rows = scrape.scrape_hfl_table("SHFL Under 18 East")
        self.assertEqual(posted["ctl00$comp"], "5")
        self.assertEqual(posted["__EVENTTARGET"], "ctl00$comp")
        self.assertEqual(posted["__VIEWSTATE"], "abc")
        self.assertEqual(len(rows), 3)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        import main as main_mod

        self.week = json.loads((HERE / "sample_week.json").read_text(encoding="utf-8"))
        # Fixed copies of the Under 21 and Under 18 tables, so updating data/ can't fail the tests
        patcher = mock.patch.object(main_mod, "REPO_ROOT", HERE / "test_fixtures")
        patcher.start()
        self.addCleanup(patcher.stop)
        main_mod.attach_app_tables(self.week)

    def test_scorer_lines(self):
        lines = scorer_lines([{"name": "Ryan Sargent", "minute": "27"}, {"name": "Scott Barbour", "minute": "25"},
                              {"name": "Ryan Sargent", "minute": "33"}, {"name": "Jamie Barbour", "minute": "80"}])
        self.assertEqual(lines, ["Sargent 27,33", "S Barbour 25", "J Barbour 80"])

    def test_short_comp(self):
        self.assertEqual(short_comp("Aberdeenshire Shield (1st Round)", 27), "Aberdeenshire Shield Rd 1")
        self.assertEqual(short_comp("Highland League", 27), "Highland League")

    def test_away_result_puts_home_side_first(self):
        page = results_pages(self.week)[0]
        text = ["".join(c.ch if isinstance(c.ch, str) else "#" for c in row) for row in page.cells]
        self.assertTrue(any(row.startswith(" Keith") and row.rstrip().endswith("2") for row in text))

    def test_overflow_makes_subpages(self):
        week = dict(self.week)
        week["results"] = self.week["results"] * 6
        pages = results_pages(week)
        self.assertGreater(len(pages), 1)
        self.assertEqual(pages[0].subpage, (1, len(pages)))

    def test_reel_sequence_and_caption(self):
        seq = build_reel_pages(self.week)
        self.assertEqual([s.page.number for s in seq], [300, 390, 391, 392, 394, 395, 396, 393, 390])
        self.assertFalse(seq[0].search)
        self.assertTrue(seq[1].search)
        caption = build_caption(self.week)
        self.assertTrue(caption.startswith("📺 Your Broch week in review: results, scorers, league tables"))
        self.assertIn("Keith 1-2 Fraserburgh", caption)
        self.assertNotIn("Sargent", caption)  # scorers are in the reel, not the caption
        self.assertNotIn("LEAGUE POSITION", caption)

    def test_empty_sections_are_skipped(self):
        week = dict(self.week, news=[], fixtures=[])
        seq = build_reel_pages(week)
        self.assertEqual([s.page.number for s in seq], [300, 390, 392, 394, 395, 396, 390])
        index_text = page_text(seq[1].page)
        self.assertFalse(any("NEWS THIS WEEK" in r or "FIXTURES" in r for r in index_text[8:16]))
        self.assertTrue(any("LEAGUE TABLES" in r for r in index_text[8:16]))
        self.assertIn("League tables  394", page_text(seq[2].page)[26])
        self.assertIn("U21 Aberdeenshire League  395", page_text(seq[3].page)[26])
        self.assertIn("U18 Highland Youth League  396", page_text(seq[4].page)[26])
        self.assertIn("Back to the index", page_text(seq[5].page)[26])
        self.assertNotIn("NEWS", build_caption(week))

    def test_footer_points_to_next_present_page(self):
        week = dict(self.week, results=[])
        seq = build_reel_pages(week)
        self.assertEqual([s.page.number for s in seq], [390, 391, 394, 395, 396, 393, 390])
        self.assertIn("League tables  394", page_text(seq[1].page)[26])
        self.assertIn("fixtures  393", page_text(seq[4].page)[26])

    def test_table_page_layout(self):
        seq = build_reel_pages(self.week)
        page = next(s.page for s in seq if s.page.number == 394)
        text = page_text(page)
        row = next(r for r in text if "Fraserburgh" in r)
        self.assertEqual(row, " 3 Fraserburgh       22 13  7  2 +35  46")
        cell = page.cells[text.index(row)][3]
        self.assertEqual(cell.fg, (255, 255, 0))  # Fraserburgh highlighted in yellow
        self.assertTrue(any(r.startswith("18 Rothes") for r in text))

    def test_app_tables_from_files_and_age_limit(self):
        import main as main_mod

        week = {"week_end": "2026-12-27"}
        main_mod.attach_app_tables(week)
        self.assertEqual(week["tables"]["u21"]["rows"][1]["club"], "Fraserburgh")
        self.assertEqual(week["tables"]["u18"]["rows"][2]["club"], "Fraserburgh")
        old = {"week_end": "2027-01-17"}  # more than two weeks after the files' date
        main_mod.attach_app_tables(old)
        self.assertNotIn("tables", old)

    def test_page_sits_inside_instagram_crop(self):
        import teletext

        # Instagram's 4:5 feed crop keeps y 285-1635 of a 1080x1920 reel
        self.assertGreaterEqual(teletext.SAFE_TOP, 285 + 30)
        self.assertLessEqual(teletext.SAFE_BOTTOM, 1635 - 30)
        frame = teletext.compose_frame(teletext.render_grid(build_reel_pages(self.week)[0].page))
        self.assertEqual(frame.shape, (1920, 1080, 3))
        self.assertEqual(int(frame[:teletext.SAFE_TOP].max()), 0)  # nothing above the safe band
        self.assertEqual(int(frame[teletext.SAFE_BOTTOM:].max()), 0)  # nothing below it

    def test_headline_prefers_first_team_cup_win_then_league_win(self):
        from pages import pick_headline

        def res(team, comp, ffc, opp, day):
            return {"date": f"2026-12-{day:02d}", "team": team, "competition": comp, "ffc": ffc,
                    "opp": opp, "opponent": "X", "side": "H", "scorers": []}

        league_big = res("First Team", "Highland League", 7, 0, 19)
        cup_small = res("First Team", "Aberdeenshire Shield (1st Round)", 1, 0, 16)
        youth_cup = res("Under 18s", "SFA Youth Scottish Cup", 5, 0, 17)
        defeat = res("First Team", "Scottish Cup", 0, 3, 18)
        self.assertIs(pick_headline({"results": [league_big, cup_small, youth_cup, defeat]}), cup_small)
        self.assertIs(pick_headline({"results": [league_big, youth_cup, defeat]}), league_big)
        self.assertIs(pick_headline({"results": [youth_cup, defeat]}), youth_cup)
        self.assertIsNone(pick_headline({"results": [defeat]}))  # never headline a defeat

    def test_no_win_opens_on_the_index(self):
        week = dict(self.week, results=[dict(r, ffc=0, opp=2) for r in self.week["results"]])
        seq = build_reel_pages(week)
        self.assertEqual(seq[0].page.number, 390)
        self.assertFalse(seq[0].search)

    def test_headline_page_shows_the_score(self):
        seq = build_reel_pages(self.week)
        text = page_text(seq[0].page)
        self.assertIn("ABERDEENSHIRE SHIELD RD 1", text[5])
        self.assertTrue(any("Barbour 25" in r for r in text))

    def test_reel_length_and_index_only_in_carousel(self):
        from reel import REVEAL_SECONDS, SEARCH_SECONDS

        seq = build_reel_pages(self.week)
        reel = [s for s in seq if not s.carousel_only]
        self.assertNotIn(390, [s.page.number for s in reel[:-1]])  # index not in the reel...
        self.assertEqual(reel[-1].page.number, 390)  # ...apart from the sign-off
        total = sum((SEARCH_SECONDS if s.search else 0) + REVEAL_SECONDS + s.hold for s in reel)
        self.assertLess(total, 50)

    def test_carousel_slides(self):
        import tempfile as tf

        from PIL import Image

        from main import carousel_pages
        from reel import render_slide

        seq = build_reel_pages(self.week)
        pages = carousel_pages(seq)
        self.assertEqual([p.number for p in pages], [300, 390, 391, 392, 394, 395, 396, 393])
        with tf.TemporaryDirectory() as tmp:
            path = render_slide(pages[0], Path(tmp) / "s.jpg", __import__("datetime").datetime(2026, 12, 20, 19))
            with Image.open(path) as im:
                self.assertEqual((im.size, im.format), ((1080, 1350), "JPEG"))

    def test_dead_week_posts_nothing(self):
        week = {"week_start": "2026-12-14", "week_end": "2026-12-20", "news": [], "results": [], "fixtures": []}
        self.assertFalse(has_content(week))
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "week.json"
            src.write_text(json.dumps(week))
            self.assertEqual(main(["--from-json", str(src), "--output-dir", tmp, "--publish"]), 0)
            self.assertEqual(list(Path(tmp).glob("*.mp4")), [])


if __name__ == "__main__":
    unittest.main()


class NextMatchAndSkipTests(unittest.TestCase):
    U18 = {"date": "2027-01-04", "kickoff": "20:00", "team": "Under 18s", "opponent": "Huntly", "status": ""}
    FIRST = {"date": "2027-01-09", "kickoff": "15:00", "team": "First Team", "opponent": "Inverurie Loco Works", "status": ""}

    def test_next_matches_picks_next_game_and_next_first_team_game(self):
        off = dict(self.U18, date="2027-01-03", status="P-P")
        with mock.patch.object(scrape, "scrape_fixtures", return_value=[off, self.U18, self.FIRST]):
            self.assertEqual(scrape.scrape_next_matches(date(2027, 1, 4)), [self.U18, self.FIRST])
        with mock.patch.object(scrape, "scrape_fixtures", return_value=[self.FIRST, self.U18]):
            self.assertEqual(len(scrape.scrape_next_matches(date(2027, 1, 4))), 2)
        with mock.patch.object(scrape, "scrape_fixtures", side_effect=RuntimeError("down")):
            self.assertEqual(scrape.scrape_next_matches(date(2027, 1, 4)), [])

    def test_index_and_sign_off_show_next_match_only_without_fixtures(self):
        from pages import index_page

        week = {"week_end": "2026-12-27", "fixtures": [], "next_matches": [self.U18, self.FIRST]}
        for sign_off in (False, True):
            rows = page_text(index_page(week, sign_off=sign_off))
            self.assertIn("NEXT MATCH", rows[19])
            self.assertIn("Mon 4 Jan U18 v Huntly", rows[20])
            self.assertIn("Sat 9 Jan 1ST v Inverurie Loco Works", rows[21])
        rows = page_text(index_page(dict(week, fixtures=[self.U18])))
        self.assertIn("NEXT UP", rows[19])

    def test_skipped_sunday(self):
        import main as main_mod

        self.assertTrue(main_mod.is_skipped(date(2027, 1, 3)))
        self.assertFalse(main_mod.is_skipped(date(2026, 12, 27)))
        with mock.patch.object(main_mod, "in_scheduled_window", return_value=True), \
                mock.patch.object(main_mod, "is_skipped", return_value=True), \
                mock.patch.object(scrape, "scrape_week") as scraped:
            self.assertEqual(main(["--scheduled", "--publish"]), 0)
            scraped.assert_not_called()


class FacebookTokenTests(unittest.TestCase):
    def _response(self, body):
        resp = mock.Mock(ok=True, content=b"x")
        resp.json.return_value = body
        return resp

    def test_reel_is_posted_with_the_page_token(self):
        import os
        import publish

        env = {"FACEBOOK_PAGE_ID": "PAGE", "META_ACCESS_TOKEN": "USER", "FACEBOOK_PAGE_TOKEN": "", "FB_PAGE_ACCESS_TOKEN": ""}

        def get(url, params=None, **_):
            if params.get("fields") == "access_token":
                self.assertEqual(params["access_token"], "USER")
                return self._response({"access_token": "PAGE-TOKEN"})
            return self._response({"status": {"video_status": "ready"}})

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env), \
                mock.patch.object(publish.time, "sleep"), mock.patch.object(publish.requests, "get", side_effect=get), \
                mock.patch.object(publish.requests, "post", side_effect=lambda *a, **k: self._response(
                    {"video_id": "1", "success": True})) as post:
            video = Path(tmp) / "v.mp4"
            video.write_bytes(b"video")
            self.assertEqual(publish.publish_facebook_reel(video, "caption"), "1")
        start, upload, finish = post.call_args_list
        self.assertEqual(start.kwargs["data"]["access_token"], "PAGE-TOKEN")
        self.assertEqual(upload.kwargs["headers"]["Authorization"], "OAuth PAGE-TOKEN")
        self.assertEqual(finish.kwargs["data"]["access_token"], "PAGE-TOKEN")


class AppTableScreenshotTests(unittest.TestCase):
    FIXTURES = HERE / "test_fixtures"

    def setUp(self):
        try:
            import cv2  # noqa: F401
            import pytesseract

            pytesseract.get_tesseract_version()
        except Exception:  # noqa: BLE001
            self.skipTest("OpenCV/Tesseract not installed")

    def _check(self, team, pts):
        from app_table_ocr import read_table

        rows = read_table([self.FIXTURES / f"{team}_table_1.jpg", self.FIXTURES / f"{team}_table_2.jpg"])
        expected = json.loads((self.FIXTURES / "data" / f"{team}_table.json").read_text())["rows"]
        self.assertEqual(rows, expected)
        self.assertEqual([r["pts"] for r in rows], pts)

    def test_u21_alphabetical_list_is_ranked(self):
        self._check("u21", [18, 13, 12, 9, 9, 9, 7, 7, 6, 1, 0, 0, 0])

    def test_u18_alphabetical_list_is_ranked(self):
        self._check("u18", [19, 15, 13, 13, 12, 11, 10, 7, 7, 0])

    def test_bad_numbers_are_rejected_not_guessed(self):
        from app_table_ocr import TableReadError, read_screenshot, read_table

        real = read_screenshot

        def misread(path):
            rows = real(path)
            rows[0]["w"] += 1  # a misread digit breaks P = W + D + L
            return rows

        with mock.patch("app_table_ocr.read_screenshot", side_effect=misread):
            with self.assertRaises(TableReadError) as ctx:
                read_table([self.FIXTURES / "u21_table_1.jpg"])
        self.assertIn("W+D+L", str(ctx.exception))
