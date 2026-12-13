import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import mcos_store_github as g  # noqa: E402


class SignIn(unittest.TestCase):
    def test_device_flow(self):
        answers = iter([{"error": "authorization_pending"}, {"error": "slow_down", "interval": 0},
                        {"access_token": "tok"}])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(g, "TOKEN_FILE", os.path.join(tmp, "t.json")), \
                mock.patch.object(g, "_keyring", return_value=None), \
                mock.patch.object(g, "_post_form", side_effect=lambda url, f: next(answers)), \
                mock.patch.object(g.time, "sleep"):
            self.assertEqual(g.wait_for_sign_in({"device_code": "d", "interval": 0}), "tok")
            self.assertEqual(g.load_token(), "tok")
            self.assertEqual(oct(os.stat(g.TOKEN_FILE).st_mode & 0o777), "0o600")
            g.forget_token()
            self.assertIsNone(g.load_token())

    def test_denied(self):
        with mock.patch.object(g, "_post_form", return_value={"error": "access_denied"}), \
                mock.patch.object(g.time, "sleep"):
            with self.assertRaises(g.GitHubError):
                g.wait_for_sign_in({"device_code": "d", "interval": 0})

    def test_cancel(self):
        self.assertIsNone(g.wait_for_sign_in({"device_code": "d", "interval": 1}, lambda: True))


class Report(unittest.TestCase):
    def test_issue(self):
        calls = []

        def api(path, token, body=None):
            calls.append((path, token, body))
            return {"html_url": "https://github.com/o/r/issues/1"}
        with mock.patch.object(g, "api", side_effect=api):
            url = g.report_bug("tok", "o/r", " Crash ", "It crashed", "", "r", "1.0-1")
        self.assertEqual(url, "https://github.com/o/r/issues/1")
        path, token, body = calls[0]
        self.assertEqual((path, token, body["title"]), ("/repos/o/r/issues", "tok", "Crash"))
        self.assertIn("It crashed", body["body"])
        self.assertIn("App: r 1.0-1", body["body"])
        self.assertNotIn("What should have happened", body["body"])


if __name__ == "__main__":
    unittest.main()
