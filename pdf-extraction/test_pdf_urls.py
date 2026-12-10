import os
import unittest
from unittest.mock import MagicMock, call, patch

from main import MAX_REDIRECTS, PermanentError, _download


def reply(status, location=None):
    response = MagicMock()
    response.__enter__.return_value = response
    response.status = status
    response.getheader.return_value = location
    response.read.return_value = b"sample PDF"
    return response


@patch.dict(os.environ, {"PDF_ALLOWED_HOSTS": "files.example,cdn.example"})
class PDFSourceTests(unittest.TestCase):
    @patch("main.HTTPSConnection")
    def test_allowed_relative_and_cross_host_redirects(self, connect):
        conn = connect.return_value
        conn.getresponse.side_effect = [
            reply(302, "/next"), reply(307, "https://cdn.example/a.pdf?version=1"), reply(200),
        ]
        self.assertEqual(_download("https://files.example/a"), b"sample PDF")
        self.assertEqual(connect.call_args_list, [
            call("files.example", timeout=30), call("files.example", timeout=30),
            call("cdn.example", timeout=30),
        ])
        self.assertEqual(conn.request.call_args_list, [
            call("GET", "/a"), call("GET", "/next"), call("GET", "/a.pdf?version=1"),
        ])

    @patch("main.HTTPSConnection")
    def test_empty_allowlist(self, connect):
        with patch.dict(os.environ, {"PDF_ALLOWED_HOSTS": ""}):
            with self.assertRaises(PermanentError) as error:
                _download("https://files.example/a")
        self.assertEqual(error.exception.code, "source_not_allowed")
        connect.assert_not_called()

    @patch("main.HTTPSConnection")
    def test_disallowed_redirect_is_never_fetched(self, connect):
        for target in ("https://other.example/a", "http://files.example/a", "https://cdn.example:8443/a"):
            with self.subTest(target=target):
                connect.reset_mock()
                connect.return_value.getresponse.return_value = reply(302, target)
                with self.assertRaises(PermanentError) as error:
                    _download("https://files.example/a")
                self.assertEqual(error.exception.code, "source_not_allowed")
                connect.assert_called_once_with("files.example", timeout=30)

    @patch("main.HTTPSConnection")
    def test_redirect_loop_stops(self, connect):
        connect.return_value.getresponse.return_value = reply(302, "/again")
        with self.assertRaises(PermanentError) as error:
            _download("https://files.example/a")
        self.assertEqual(error.exception.code, "fetch_failed")
        self.assertEqual(connect.call_count, MAX_REDIRECTS + 1)
