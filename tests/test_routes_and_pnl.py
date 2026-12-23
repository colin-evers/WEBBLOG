import os
import re
import unittest
from unittest.mock import patch

from flaskblog import create_app
from flaskblog.main import pnl_analytics


_MOCK_MNQ_PAYLOAD = {
    "summary": {
        "symbol": "MNQ=F",
        "name": "Micro E-mini Nasdaq-100 Futures",
        "exchange": "CME",
        "last_date": "2026-12-21",
        "last_price": 28100.0,
        "prev_close": 27370.0,
        "change_pts": 730.0,
        "change_pct": 2.67,
        "open": 28000.0,
        "high": 28200.0,
        "low": 27950.0,
        "day_range": 250.0,
        "volume": 500000,
        "avg_vol_20": 450000,
        "yhod": 27382.25,
        "ylod": 27092.5,
        "yhod_date": "2026-12-18",
        "hi_52w": 28500.0,
        "lo_52w": 21000.0,
        "dist_52w_hi_pct": -1.4,
        "atr14": 650.0,
        "ema20": 27000.0,
        "ema50": 27500.0,
        "ema200": 27800.0,
        "ema200_diff": 300.0,
        "bar_count": 2,
        "market_time_utc": "2026-12-21 15:00 UTC",
        "fetched_utc": "2026-12-21 15:00 UTC",
        "stale": False,
        "error": None,
    },
    "bars": [
        {"time": "2026-12-18", "open": 27250.0, "high": 27382.25, "low": 27092.5, "close": 27370.0, "volume": 240000},
        {"time": "2026-12-21", "open": 28000.0, "high": 28200.0, "low": 27950.0, "close": 28100.0, "volume": 500000},
    ],
    "ema20": [{"time": "2026-12-21", "value": 27000.0}],
    "ema50": [{"time": "2026-12-21", "value": 27500.0}],
    "ema200": [{"time": "2026-12-21", "value": 27800.0}],
}


class TestRoutesAndAnalytics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config["TESTING"] = True

    def _admin_client(self):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess["user_id"] = "2"
            sess["_user_id"] = "2"
        return client

    def test_frontpage_and_404(self):
        anon = self.app.test_client()
        r = anon.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("fp-hero", html)
        self.assertNotIn("wb-cme-pill", html)
        self.assertEqual(anon.get("/nonexistent-route-xyz").status_code, 404)

    def test_core_authenticated_routes_and_asset_scoping(self):
        client = self._admin_client()
        for path in ("/intro", "/methods", "/trades", "/pnl", "/about", "/user/Admin"):
            resp = client.get(path)
            self.assertEqual(resp.status_code, 200, f"{path} returned {resp.status_code}")
            html = resp.get_data(as_text=True)
            self.assertNotIn("study.css", html)
            self.assertNotIn("MathJax", html)
            self.assertNotIn("/static/stylesheet.css", html)
            self.assertNotIn("cmeStatusPill", html)

        # /post/395 selectively loads stylesheet.css and includes day-jump highlight script
        r_post = client.get("/post/395")
        self.assertEqual(r_post.status_code, 200)
        post_html = r_post.get_data(as_text=True)
        self.assertIn("/static/stylesheet.css", post_html)
        self.assertIn("pv2-day-highlight", post_html)
        self.assertNotIn("study.css", post_html)
        self.assertNotIn("MathJax", post_html)

    def test_methods_collapsible_cards_and_lazy_images(self):
        client = self._admin_client()
        html = client.get("/methods").get_data(as_text=True)
        self.assertEqual(html.count("<details"), 9)
        self.assertEqual(html.count("</details>"), 9)
        self.assertNotIn("mv2-jumpbar", html)
        self.assertIn("sec-traffic-light", html)
        self.assertIn("traffic_light_3pane_live.png", html)
        self.assertIn("traffic_light_amber_vs_green.png", html)
        self.assertIn("setup5_climax_capitulation_20u.png", html)
        lazy_imgs = re.findall(r'loading="lazy"\s+decoding="async"', html)
        self.assertEqual(len(lazy_imgs), 23)

    def test_pnl_dashboard_data_and_disk_cache(self):
        client = self._admin_client()
        resp = client.get("/pnl/data")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertGreaterEqual(data["summary"]["total_days"], 800)
        self.assertGreaterEqual(len(data["months"]), 40)
        self.assertGreater(data["summary"]["total_net"], 0)

        with self.app.app_context():
            cached = pnl_analytics.get_pnl_dashboard_data()
            self.assertTrue(all(isinstance(k, int) for k in cached["post_stats"].keys()))
            cache_path = os.path.join(self.app.instance_path, "pnl_cache.json")
            self.assertTrue(os.path.isfile(cache_path))
            # Multi-session reports inside Post 396 follow CME Globex 18:00 EST trading-day rollover:
            # 2026-12-21 00:20..02:15 -> Mon 2026-12-21 ($1,703.30)
            # 2026-12-21..22 22:54..00:24 -> Tue 2026-12-22 ($1,734.70)
            # 2026-12-22 20:07..20:33 -> Wed 2026-12-23 ($1,694.40)
            p396 = cached["post_stats"].get(396)
            self.assertIsNotNone(p396)
            self.assertAlmostEqual(p396["net"], 5132.40, places=2)
            self.assertEqual(p396["days"], 3)
            self.assertEqual(p396["trades"], 16)
            self.assertEqual(p396["contracts"], 282)

            by_date = {d["date"]: d for d in cached["days"]}
            self.assertAlmostEqual(by_date["2026-12-21"]["net"], 1703.30, places=2)
            self.assertAlmostEqual(by_date["2026-12-22"]["net"], 1734.70, places=2)
            self.assertAlmostEqual(by_date["2026-12-23"]["net"], 1694.40, places=2)
            # Post 395 (Dec 14-18) has all 5 Mon-Fri trading days separated cleanly
            for iso_d in ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"):
                self.assertIn(iso_d, by_date)
                self.assertEqual(by_date[iso_d]["post_id"], 395)
            # Zero Sunday/Saturday dates after CME Globex rollover (2026-10-25 18:09 -> Mon 2026-10-26)
            self.assertEqual([d["date"] for d in cached["days"] if d["dow"] >= 5], [])
            self.assertIn("2026-10-26", by_date)
            self.assertEqual(by_date["2026-10-26"]["post_id"], 388)
            # Post 249 2-digit slash date ('2/15/24') separates Wed Feb 14 and Thu Feb 15 cleanly
            self.assertAlmostEqual(by_date["2024-02-14"]["net"], 213.04, places=2)
            self.assertAlmostEqual(by_date["2024-02-15"]["net"], 132.72, places=2)
            # Post 354 (030226) aligned cleanly to Mar 2-6, 2026
            for iso_d in ("2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06"):
                self.assertIn(iso_d, by_date)
                self.assertEqual(by_date[iso_d]["post_id"], 354)

        pnl_html = client.get("/pnl").get_data(as_text=True)
        self.assertIn("?day=", pnl_html)
        self.assertNotIn('id="underwaterChart"', pnl_html)

    @patch("flaskblog.main.routes.get_mnq_daily_data", return_value=_MOCK_MNQ_PAYLOAD)
    def test_daily_mnq_page_and_json_endpoint(self, mock_mnq):
        client = self._admin_client()
        r_page = client.get("/daily-mnq")
        self.assertEqual(r_page.status_code, 200)
        html = r_page.get_data(as_text=True)
        self.assertIn("Daily MNQ Chart", html)
        self.assertIn("mqRecentSessions", html)
        self.assertIn("setVisibleLogicalRange", html)
        self.assertIn('id="mqSymbolGroup"', html)
        self.assertIn('data-symbol="MNQ=F"', html)
        self.assertIn('data-symbol="MES=F"', html)
        self.assertIn('data-symbol="MYM=F"', html)
        self.assertNotIn("togJournal", html)

        r_json = client.get("/daily-mnq/data")
        self.assertEqual(r_json.status_code, 200)
        payload = r_json.get_json()
        self.assertEqual(payload["summary"]["symbol"], "MNQ=F")
        self.assertEqual(len(payload["bars"]), 2)
        self.assertIn("journal_days", payload)
        mock_mnq.assert_called_with(force_refresh=False, symbol="MNQ=F")

        # 3-index symbol normalization (MES=F, MYM=F, and invalid fallback -> MNQ=F)
        r_mes = client.get("/daily-mnq/data?symbol=MES=F")
        self.assertEqual(r_mes.status_code, 200)
        mock_mnq.assert_called_with(force_refresh=False, symbol="MES=F")

        r_bad = client.get("/daily-mnq/data?symbol=INVALID_TICKER")
        self.assertEqual(r_bad.status_code, 200)
        mock_mnq.assert_called_with(force_refresh=False, symbol="MNQ=F")

    @patch("flaskblog.main.routes.get_mnq_daily_data", return_value=_MOCK_MNQ_PAYLOAD)
    @patch(
        "flaskblog.main.routes.get_mnq_15m_data",
        return_value={
            "interval": "15m",
            "summary": {"symbol": "MYM=F", "interval": "15m", "bar_count": 2, "fetched_utc": "2026-12-22 11:45 UTC"},
            "bars": [
                {"time": 1797938100, "open": 49820.0, "high": 49850.0, "low": 49810.0, "close": 49840.0, "volume": 12000},
                {"time": 1797939000, "open": 49840.0, "high": 49860.0, "low": 49830.0, "close": 49855.0, "volume": 15000},
            ],
            "ema20": [{"time": 1797939000, "value": 49835.0}],
            "ema50": [],
            "ema200": [],
        },
    )
    def test_daily_mnq_15m_endpoint(self, mock_15m, mock_daily):
        client = self._admin_client()
        r = client.get("/daily-mnq/data?symbol=MYM=F&interval=15m")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data["interval"], "15m")
        self.assertEqual(len(data["bars"]), 2)
        self.assertEqual(data["summary"]["yhod"], 27382.25)
        self.assertEqual(data["summary"]["ylod"], 27092.5)
        mock_15m.assert_called_with(force_refresh=False, symbol="MYM=F")
        mock_daily.assert_called_with(symbol="MYM=F")

    def test_viewers_reference_authenticated_pdf_route(self):
        client = self._admin_client()
        r_det = client.get("/detach_viewer/121426")
        r_emb = client.get("/embed_viewer/121426")
        self.assertEqual(r_det.status_code, 200)
        self.assertEqual(r_emb.status_code, 200)
        self.assertIn("/pdf/121426", r_det.get_data(as_text=True))
        self.assertIn("/pdf/121426", r_emb.get_data(as_text=True))

    def test_all_templates_inherit_theme_css_without_hardcoded_palette(self):
        tpl_root = os.path.join(self.app.root_path, "templates")
        palette_re = re.compile(
            r"#191970|midnightblue|#2c3e6b|#4a607a|#9ba6b1|#8896a4|#243866|#3b5375|rgba\(\s*25\s*,\s*25\s*,\s*112",
            re.I,
        )
        script_re = re.compile(r"<script\b[^>]*>.*?</script>", re.I | re.S)
        checked = 0
        for root, _, files in os.walk(tpl_root):
            for fname in files:
                if not fname.endswith(".html"):
                    continue
                checked += 1
                path = os.path.join(root, fname)
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                inherits = (
                    "theme.css" in text
                    or 'extends "layout.html"' in text
                    or "extends 'layout.html'" in text
                )
                self.assertTrue(inherits, f"{fname} does not inherit theme.css")
                css_only = script_re.sub("", text)
                self.assertEqual(palette_re.findall(css_only), [], f"Hardcoded palette color in {fname}")
        self.assertEqual(checked, 21)


if __name__ == "__main__":
    unittest.main()
