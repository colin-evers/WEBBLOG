import os
import re
import unittest

from flaskblog import create_app
from flaskblog.models import User, Post
from flaskblog.users import routes as user_routes


class TestAuthAndSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config["TESTING"] = True

    def setUp(self):
        user_routes._FAILED_LOGINS.clear()

    def tearDown(self):
        user_routes._FAILED_LOGINS.clear()

    def _authed_client(self, user_id):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess["user_id"] = str(user_id)
            sess["_user_id"] = str(user_id)
        return client

    @staticmethod
    def _extract_csrf(html_text):
        m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html_text)
        if not m:
            raise AssertionError("CSRF token not found in form HTML")
        return m.group(1)

    def test_config_and_secret_key_hardening(self):
        sk = self.app.config["SECRET_KEY"]
        self.assertTrue(sk and len(sk) >= 64)
        self.assertNotEqual(sk, "5791628bb0b13ce0c676dfde280ba245")
        self.assertEqual(self.app.config["MAX_CONTENT_LENGTH"], 5 * 1024 * 1024)
        self.assertTrue(self.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(self.app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertTrue(self.app.config["REMEMBER_COOKIE_HTTPONLY"])

    def test_security_headers_present(self):
        client = self.app.test_client()
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(
            resp.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin"
        )
        self.assertIn("camera=()", resp.headers.get("Permissions-Policy", ""))

    def test_hsts_header_when_https_cookie_flag_enabled(self):
        orig = self.app.config.get("SESSION_COOKIE_SECURE")
        try:
            self.app.config["SESSION_COOKIE_SECURE"] = True
            resp = self.app.test_client().get("/")
            self.assertIn("max-age=31536000", resp.headers.get("Strict-Transport-Security", ""))
        finally:
            self.app.config["SESSION_COOKIE_SECURE"] = orig

    def test_only_expected_user_accounts_exist(self):
        with self.app.app_context():
            names = sorted(u.username for u in User.query.all())
            self.assertEqual(names, ["Admin", "GuestUser"])
            self.assertGreaterEqual(Post.query.count(), 180)

    def test_unauthenticated_routes_redirect(self):
        anon = self.app.test_client()
        protected = (
            "/intro",
            "/methods",
            "/trades",
            "/pnl",
            "/pnl/data",
            "/daily-mnq",
            "/daily-mnq/data",
            "/about",
            "/post/395",
            "/pdf/121426",
            "/static/pdf/weekly121426.pdf",
            "/detach_viewer/121426",
            "/embed_viewer/121426",
        )
        for path in protected:
            resp = anon.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302, f"{path} expected 302, got {resp.status_code}")

    def test_rbac_guest_blocked_admin_allowed(self):
        guest = self._authed_client(4)
        admin = self._authed_client(2)
        for path in ("/post/new", "/account", "/register", "/post/395/update"):
            self.assertEqual(guest.get(path).status_code, 403, f"GuestUser should get 403 on {path}")
            self.assertEqual(admin.get(path).status_code, 200, f"Admin should get 200 on {path}")

    def test_authenticated_pdf_route_and_path_traversal_guard(self):
        admin = self._authed_client(2)
        self.assertEqual(admin.get("/pdf/../../site.db").status_code, 404)
        self.assertEqual(admin.get("/pdf/invalid").status_code, 404)
        self.assertEqual(admin.get("/detach_viewer/invalid").status_code, 404)
        self.assertEqual(admin.get("/embed_viewer/invalid").status_code, 404)

        sample_pdf = os.path.join(self.app.root_path, "static", "pdf", "weekly121426.pdf")
        if os.path.isfile(sample_pdf):
            resp = admin.get("/pdf/121426")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.mimetype, "application/pdf")
            self.assertTrue(resp.data.startswith(b"%PDF-"))

    def test_csrf_enforced_on_post_delete(self):
        admin = self._authed_client(2)
        resp = admin.post("/post/395/delete")
        self.assertEqual(resp.status_code, 400)

    def test_login_rate_limiter_resists_spoofed_xff(self):
        anon = self.app.test_client()
        csrf = self._extract_csrf(anon.get("/login").get_data(as_text=True))
        for i in range(10):
            r = anon.post(
                "/login",
                data={"csrf_token": csrf, "email": "admin@demos.com", "password": "wrong"},
                headers={"X-Forwarded-For": f"10.0.0.{i + 1}, 198.51.100.77"},
            )
            self.assertEqual(r.status_code, 200)

        r11 = anon.post(
            "/login",
            data={"csrf_token": csrf, "email": "admin@demos.com", "password": "wrong"},
            headers={"X-Forwarded-For": "10.0.0.99, 198.51.100.77"},
        )
        self.assertEqual(r11.status_code, 429)

        # Same IP is also blocked on frontpage /
        csrf_fp = self._extract_csrf(anon.get("/").get_data(as_text=True))
        r_fp = anon.post(
            "/",
            data={"csrf_token": csrf_fp, "email": "admin@demos.com", "password": "wrong"},
            headers={"X-Forwarded-For": "10.0.0.100, 198.51.100.77"},
        )
        self.assertEqual(r_fp.status_code, 429)

    def test_reset_password_anti_enumeration(self):
        anon = self.app.test_client()
        csrf = self._extract_csrf(anon.get("/reset_password").get_data(as_text=True))
        expected = "If an account with that email exists, password reset instructions have been sent."

        r_known = anon.post(
            "/reset_password",
            data={"csrf_token": csrf, "email": "Admin@demos.com"},
            headers={"X-Real-IP": "198.51.100.201"},
            follow_redirects=True,
        )
        r_unknown = anon.post(
            "/reset_password",
            data={"csrf_token": csrf, "email": "doesnotexist@example.com"},
            headers={"X-Real-IP": "198.51.100.202"},
            follow_redirects=True,
        )
        self.assertIn(expected, r_known.get_data(as_text=True))
        self.assertIn(expected, r_unknown.get_data(as_text=True))
        self.assertNotIn("no account with that email", r_unknown.get_data(as_text=True).lower())

    def test_reset_token_round_trip(self):
        with self.app.app_context():
            admin = User.query.filter_by(username="Admin").first()
            self.assertIsNotNone(admin)
            token = admin.get_reset_token(expires_sec=300)
            resolved = User.verify_reset_token(token)
            self.assertIsNotNone(resolved)
            self.assertEqual(resolved.id, admin.id)
            self.assertIsNone(User.verify_reset_token(token + "corrupted"))

    def test_admin_only_theme_switcher_and_global_persistence(self):
        from flaskblog import load_site_theme, save_site_theme

        orig = load_site_theme(self.app)
        admin = self._authed_client(2)
        guest = self._authed_client(4)
        anon = self.app.test_client()

        try:
            # Admin sees Theme button in navbar; GuestUser does not
            admin_html = admin.get("/intro").get_data(as_text=True)
            guest_html = guest.get("/intro").get_data(as_text=True)
            self.assertIn('id="wbThemeBtn"', admin_html)
            self.assertNotIn('id="wbThemeBtn"', guest_html)

            # Extract CSRF meta token from Admin / Guest pages
            m_adm = re.search(r'name="csrf-token"\s+content="([^"]+)"', admin_html)
            m_gst = re.search(r'name="csrf-token"\s+content="([^"]+)"', guest_html)
            self.assertIsNotNone(m_adm)
            self.assertIsNotNone(m_gst)

            # GuestUser receives 403 on POST /admin/theme
            r_gst = guest.post(
                "/admin/theme",
                json={"theme": "bloomberg", "style": "dark"},
                headers={"X-CSRFToken": m_gst.group(1)},
            )
            self.assertEqual(r_gst.status_code, 403)

            # Admin updates site-wide theme/style
            r_adm = admin.post(
                "/admin/theme",
                json={"theme": "koyfin", "style": "dark"},
                headers={"X-CSRFToken": m_adm.group(1)},
            )
            self.assertEqual(r_adm.status_code, 200)
            self.assertEqual(r_adm.get_json(), {"ok": True, "theme": "koyfin", "style": "dark"})

            # Choice propagates to GuestUser login and unauthenticated frontpage /
            self.assertIn('data-theme="koyfin" data-style="dark"', guest.get("/intro").get_data(as_text=True))
            self.assertIn('data-theme="koyfin" data-style="dark"', anon.get("/").get_data(as_text=True))
        finally:
            save_site_theme(self.app, orig["theme"], orig["style"])


if __name__ == "__main__":
    unittest.main()
