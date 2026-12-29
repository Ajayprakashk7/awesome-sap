import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import test_links as checker


class Checks(unittest.TestCase):
    def test_heading_and_image(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "banner.png").write_bytes(b"fixture")
            text = '# SAP Fiori & UI5\n[Jump](#sap-fiori--ui5)\n<img src="banner.png">'
            self.assertEqual(checker.validate(text, base), ([], []))

    def test_missing_image_and_anchor(self):
        with tempfile.TemporaryDirectory() as directory:
            errors, _ = checker.validate("[Jump](#absent)\n![a](assets/a.png)", Path(directory))
            self.assertEqual(len(errors), 2)

    def test_duplicate_headings(self):
        self.assertEqual(checker.anchors("## Same\n## Same"), {"same", "same-1"})

    def test_code_example_ignored(self):
        self.assertEqual(checker.validate('```md\n[bad](missing.jpg)\n[web:99]\n```', Path.cwd()), ([], []))

    def test_refuses_path_escape_and_bad_scheme(self):
        errors, _ = checker.validate("[x](../private)\n[x](file:///etc/passwd)\n[web:19]", Path.cwd())
        self.assertEqual(len(errors), 3)

    def test_unapproved_host_never_fetched(self):
        opener = Mock()
        for url in ("https://example.org", "http://help.sap.com/", "https://help.sap.com.evil.example/",
                    "https://user@help.sap.com/", "https://help.sap.com:8080/"):
            self.assertEqual(checker.probe(url, opener), "not-checked")
        opener.open.assert_not_called()

    def test_head_fallback(self):
        url = "https://help.sap.com/example"
        ok = Mock()
        ok.__enter__ = Mock(return_value=Mock(status=200))
        ok.__exit__ = Mock(return_value=None)
        opener = Mock()
        opener.open.side_effect = [HTTPError(url, 405, "HEAD unsupported", None, None), ok]
        self.assertEqual(checker.probe(url, opener), "reachable")
        self.assertEqual([call.args[0].method for call in opener.open.call_args_list], ["HEAD", "GET"])

    def test_confirmed_404_and_transient(self):
        url = "https://support.sap.com/example"
        opener = Mock()
        opener.open.side_effect = [HTTPError(url, 404, "missing", None, None),
                                    HTTPError(url, 404, "missing", None, None)]
        self.assertEqual(checker.probe(url, opener), "not-found")
        opener.open.side_effect = URLError("timeout")
        self.assertEqual(checker.probe(url, opener), "temporary")

    def test_redirect_refuses_unapproved_host(self):
        with self.assertRaises(HTTPError) as ctx:
            checker.ApprovedRedirects().redirect_request(
                Mock(full_url="https://help.sap.com/"), None, 302, "Redirect", {}, "https://example.org/")
        ctx.exception.close()


if __name__ == "__main__":
    unittest.main()
