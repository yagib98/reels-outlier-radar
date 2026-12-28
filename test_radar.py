import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import radar as r

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
ACTIVE = {"a": "GLOBAL_COUPLE", "b": "TR"}


def row(code, views, tag="a", **extra):
    return dict(shortCode=code, videoPlayCount=views, hashtag=tag,
                timestamp=(NOW-timedelta(days=1)).isoformat(), **extra)


def group(tag="a", base=10000):
    return [row("low", 500, tag), row("mid", base, tag)]


class RadarTests(unittest.TestCase):
    def isolate_cache(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(r, "ROOT", Path(folder)))
        r.save("seed_cache.json", {})

    def test_rotation(self):
        topics = r.read("topics.json", dict)
        for monday in (NOW-timedelta(days=2), datetime(2025, 12, 29, tzinfo=timezone.utc)):
            tags = set()
            for offset in (0, 2, 4):
                active, known = r.rotation(topics, monday+timedelta(days=offset))
                self.assertEqual(r.Counter(active.values()), {k.upper(): v for k, v in r.QUOTAS.items()})
                tags.update(active)
            self.assertEqual(tags, set(known))

    @patch("radar.scrape")
    def test_seed(self, scrape):
        self.isolate_cache()
        active = ACTIVE.copy()
        for invalid in ([], [None, "https://evilinstagram.com/reel/x/", "https://instagram.com/p/x/"]):
            r.add_seeds(invalid, active, {}, "test")
        scrape.assert_not_called()
        scrape.return_value = [{"hashtags": ["viral", "A", "one", "two", "three"]},
                               {"caption": "#two #three #funny"}]
        r.add_seeds(["https://www.instagram.com/reel/test/?q=1"], active, {"two": "TR"}, "test")
        self.assertEqual(active, dict(ACTIVE, two="TR", three="GLOBAL_COUPLE"))

    @patch("radar.scrape")
    def test_mixed_seeds_and_cache(self, scrape):
        self.isolate_cache()
        base = "https://www.instagram.com/reel/"
        seeds = ["https://instagram.com/reel/A?q=test", {"url": base+"B/", "pool": "TR_TREND"},
                 base+"A/", {"url": base+"X/", "pool": "INVALID"}]
        scrape.return_value = [{"shortCode": "B", "caption": "#yerel #viral"},
                               {"inputUrl": base+"A/", "hashtags": ["home"]}]
        for _ in range(2):
            active = ACTIVE.copy()
            r.add_seeds(seeds, active, {}, "test")
            self.assertEqual(active, dict(ACTIVE, home="GLOBAL_COUPLE", yerel="TR"))
        scrape.assert_called_once_with("instagram-scraper", {"directUrls": [base+"A/", base+"B/"],
                                                           "resultsType": "details"}, "test")
        self.assertEqual(r.read("seed_cache.json", dict)[base+"B/"]["pool"], "TR_TREND")
        seeds[1]["pool"] = "GLOBAL_EXPERT"
        active = {}
        r.add_seeds(seeds, active, {}, "test")
        self.assertEqual(active["yerel"], "GLOBAL_EXPERT")
        scrape.assert_called_once()

    @patch("radar.scrape")
    def test_partial_cache(self, scrape):
        self.isolate_cache()
        urls = ["https://www.instagram.com/reel/"+x+"/" for x in "ABC"]
        scrape.return_value = [{"inputUrl": urls[0], "hashtags": ["one"]},
                               {"inputUrl": urls[1], "error": "missing"}, {"hashtags": ["ambiguous"]},
                               {"inputUrl": urls[2], "hashtags": []}]
        r.add_seeds(urls, {}, {}, "test")
        self.assertEqual(set(r.read("seed_cache.json", dict)), {urls[0], urls[2]})
        scrape.side_effect = r.requests.Timeout()
        active = {}
        r.add_seeds(urls, active, {}, "test")
        self.assertEqual(scrape.call_args.args[1]["directUrls"], [urls[1]])
        self.assertEqual(active, {"one": "GLOBAL_COUPLE"})

    def test_media_types(self):
        for kind in ("Image", "Photo", "GraphImage", "Sidecar", "GraphSidecar", "Carousel", "carousel_container"):
            self.assertIsNone(r.video_metrics(dict(type=kind, videoUrl="clip", playCount=90000)))
        self.assertIsNone(r.video_metrics(dict(productType="carousel_container", type="Video")))
        for hint in (dict(type="Video"), dict(productType="clips"), dict(type="Reel"),
                     dict(videoDuration=34), dict(videoUrl="clip")):
            self.assertIsNotNone(r.video_metrics(hint))
        self.assertIsNone(r.video_metrics(dict(videoPlayCount=True, playCount="NaN", videoUrl=[])))
        item, = r.rank(group()+[row("win", "bad", videoViewCount=300, playCount="55000",
                                     videoDuration="34")], ACTIVE, [], NOW)
        self.assertEqual((item["views"], item["duration"]), (55000, 34))

    def test_funnel(self):
        rows = [None, {"error": "bad"}, row("photo", 999999, type="Photo"),
                row("old", 10000), row("short", 10000, videoDuration=8),
                row("low", 10000), row("mid", 30000), row("below", 50000),
                row("seen", 90000), row("new", 100000)]
        rows[3]["timestamp"] = (NOW-timedelta(days=8)).isoformat()
        stats = r.Counter()
        items = r.rank(rows, ACTIVE, ["seen"], NOW, stats)
        self.assertEqual([i["post_id"] for i in items], ["new"])
        self.assertEqual(stats, r.Counter(raw=10, valid=8, video=7, matched=7, unique=7,
                                         age=6, duration=5, views=3, baseline=3, outlier=2, unseen=1, new=1))
        with redirect_stdout(io.StringIO()) as log:
            r.print_funnel(8, stats)
        self.assertNotIn("Kalibrasyon", log.getvalue())

    def test_zero_warning(self):
        for rows, expected in [(group()+[row("z", 1000)], "Minimum izlenme"),
                               ([], "ham kayıt döndürmedi"),
                               ([row("z", 90000)], "Hesaplanabilir medyan")]:
            stats = r.Counter()
            self.assertEqual(r.rank(rows, ACTIVE, [], NOW, stats), [])
            with redirect_stdout(io.StringIO()) as log:
                r.print_funnel(8, stats)
            lines = log.getvalue().splitlines()
            self.assertIn("Filtre Hunisi Özeti", lines[0])
            self.assertIn("Kalibrasyon uyarısı", lines[-1])
            self.assertIn(expected, lines[-1])

    @patch.dict(os.environ, {"APIFY_TOKEN": "test"}, clear=True)
    @patch("radar.requests.post")
    def test_all_errors_log_and_fail(self, post):
        topics = r.read("topics.json", dict)
        self.isolate_cache()
        (r.ROOT/"docs").mkdir()
        r.save("topics.json", topics)
        for path in ("seed_reels.json", "seen.json", "docs/data.json"):
            r.save(path, [])
        post.return_value.json.return_value = [{"error": "missing"}, None]
        with redirect_stdout(io.StringIO()) as log, self.assertRaisesRegex(ValueError, "Apify"):
            r.main()
        self.assertIn("Ham kayıt: 2", log.getvalue())
        self.assertIn("En çok eleme Geçerli API kaydı", log.getvalue())
        self.assertEqual(r.read("docs/data.json"), [])

    def test_source(self):
        record = dict(inputUrl="https://www.instagram.com/explore/tags/B/", hashtags=["a"])
        self.assertEqual(r.source(record, ACTIVE), "b")
        self.assertEqual(r.source(dict(record, hashtag="#A"), ACTIVE), "a")
        self.assertEqual(r.source({"hashtags": ["viral", "b"]}, ACTIVE), "b")

    def test_bounds(self):
        for views, t, duration, age, expected in [
                (45000, "a", 12, 7, True), (44999, "a", 65, 2, False),
                (45000, "a", 65, 7.01, False), (45000, "a", 65, 1, True),
                (20000, "b", None, 1, True), (19999, "b", 20, 1, False),
                (50000, "a", 11, 1, False), (50000, "a", 66, 1, False)]:
            rows = group(t, 8000) + [row("x", views, t, videoDuration=duration)]
            rows[-1]["timestamp"] = (NOW-timedelta(days=age)).isoformat()
            self.assertEqual(bool(r.rank(rows, ACTIVE, [], NOW)), expected)
        self.assertFalse(r.rank(group()+[row("x", 46000)], ACTIVE, ["x"], NOW))
        self.assertFalse(r.rank(group("a", 25000)+[row("x", 50000)], ACTIVE, [], NOW))
        self.assertFalse(r.rank([row("x", 50000)], ACTIVE, [], NOW))

    def test_ranking(self):
        rows = []
        for t, median in [("a", 20000), ("b", 10000)]:
            rows += group(t, median)+[row("x", 60000, t, likesCount=300, commentsCount=100,
                                         ownerFollowersCount=149999, id="999")]
            rows[-1]["timestamp"] = NOW.isoformat()
        winner, = r.rank(rows, ACTIVE, [], NOW)
        self.assertEqual(winner["tag"], "b")
        self.assertEqual(winner["engagement_rate"], 1)
        self.assertEqual(winner["rank_score"], 240000*6*1.25)
        self.assertFalse(r.rank(rows, ACTIVE, ["999"], NOW))

    def test_balance(self):
        items = [dict(bucket=b, rank_score=100-i) for b in r.BADGES for i in range(7)]
        self.assertEqual(r.Counter(x["bucket"] for x in r.balanced(items)), dict.fromkeys(r.BADGES, 2))
        self.assertEqual(len(r.balanced(items[:7])), 6)

    def test_numeric_id_and_permalink(self):
        rows = group() + [row(None, 60000, id="123456789")]
        item, = r.rank(rows, ACTIVE, [], NOW)
        self.assertEqual(item["url"], "https://www.instagram.com/reel/HW80V/")
        self.assertFalse(r.rank(rows, ACTIVE, ["123456789"], NOW))
        rows[-1]["url"] = "https://www.instagram.com/p/abcDEF/?source=test"
        item, = r.rank(rows, ACTIVE, [], NOW)
        self.assertEqual(item["post_id"], "abcDEF")

    @patch("radar.requests.get")
    @patch("radar.requests.post")
    def test_telegram(self, post, get):
        video = "https://test.cdninstagram.com/example.mp4"
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {}
        response.iter_content.return_value = [b"sample"]
        post.return_value.json.return_value = {"ok": True}
        item, = r.rank(group()+[row("x", 60000, videoUrl=video, caption="<tag>")], ACTIVE, [], NOW)
        self.assertTrue(r.telegram(item, "test", "chat"))
        self.assertTrue(post.call_args.args[0].endswith("/sendVideo"))
        response.headers = {"Content-Length": str(48*1024*1024)}
        self.assertTrue(r.telegram(item, "test", "chat"))
        self.assertTrue(post.call_args.args[0].endswith("/sendMessage"))
        self.assertIn("&lt;tag&gt;", post.call_args.kwargs["data"]["text"])
        self.assertFalse(r.download("https://example.org", io.BytesIO()))

    @patch.dict(os.environ, {"APIFY_TOKEN": "test"}, clear=True)
    @patch("radar.requests.post")
    def test_run(self, post):
        topics = r.read("topics.json", dict)
        def fake(url, **kwargs):
            payload = kwargs["json"]
            self.assertEqual(payload["resultsType"], "reels")
            self.assertEqual(payload["resultsLimit"], 20)
            self.assertEqual(len(payload["hashtags"]), 8)
            t = payload["hashtags"][0]
            rows = group(t)+[row("x", 60000, t)]
            for record in rows:
                record["timestamp"] = datetime.now(timezone.utc).isoformat()
            return Mock(json=lambda: rows)
        post.side_effect = fake
        with tempfile.TemporaryDirectory() as folder, patch.object(r, "ROOT", Path(folder)):
            (r.ROOT/"docs").mkdir()
            r.save("topics.json", topics)
            r.save("seed_reels.json", [])
            r.save("seen.json", list(range(2500)))
            r.save("docs/data.json", [{"post_id": str(i)} for i in range(120)])
            r.main()
            r.main()
            self.assertEqual(post.call_count, 2)
            self.assertEqual(len(r.read("seen.json")), 2500)
            self.assertEqual(len(r.read("docs/data.json")), 120)
            self.assertEqual(r.read("docs/data.json")[0]["post_id"], "x")
            self.assertNotIn("video_url", r.read("docs/data.json")[0])
