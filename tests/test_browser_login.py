import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from urllib.request import urlopen

from wechat_llm_bot.browser_login import open_browser_login


class BrowserLoginTest(unittest.TestCase):
    def test_serves_qr_login_page_without_launching_browser(self):
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stdout(io.StringIO()):
                session = open_browser_login(
                    {"qrcode": "qr", "qrcode_img_content": "data:image/png;base64,aGVsbG8="},
                    Path(directory),
                    launch_browser=False,
                )
            try:
                with urlopen(session.url, timeout=2) as response:
                    body = response.read().decode("utf-8")
                with urlopen(session.url + "qr.png", timeout=2) as response:
                    qr_bytes = response.read()

                self.assertIn("WeChat Bot Login", body)
                self.assertIn('<img src="/qr.png"', body)
                self.assertEqual(qr_bytes, b"hello")
            finally:
                session.close()

    def test_generates_qr_from_qrcode_img_content_url(self):
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stdout(io.StringIO()):
                session = open_browser_login(
                    {"qrcode": "polling-token", "qrcode_img_content": "https://liteapp.weixin.qq.com/q/example"},
                    Path(directory),
                    launch_browser=False,
                )
            try:
                with urlopen(session.url + "qr.png", timeout=2) as response:
                    qr_bytes = response.read()

                self.assertTrue(qr_bytes.startswith(b"\x89PNG"))
            finally:
                session.close()

    def test_status_endpoint_reflects_login_state(self):
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stdout(io.StringIO()):
                session = open_browser_login({"qrcode": "qr"}, Path(directory), launch_browser=False)
            try:
                with urlopen(session.url + "status", timeout=2) as response:
                    waiting = json.loads(response.read().decode("utf-8"))
                session.state.status = "confirmed"
                with urlopen(session.url + "status", timeout=2) as response:
                    confirmed = json.loads(response.read().decode("utf-8"))

                self.assertEqual(waiting, {"status": "waiting"})
                self.assertEqual(confirmed, {"status": "confirmed"})
            finally:
                session.close()

    def test_generates_image_from_raw_qrcode_content(self):
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stdout(io.StringIO()):
                session = open_browser_login(
                    {"qrcode": "polling-token", "url": "https://scan.example/login"},
                    Path(directory),
                    launch_browser=False,
                )
            try:
                with urlopen(session.url, timeout=2) as response:
                    body = response.read().decode("utf-8")
                with urlopen(session.url + "qr.png", timeout=2) as response:
                    qr_bytes = response.read()

                self.assertIn('<img src="/qr.png"', body)
                self.assertTrue(qr_bytes.startswith(b"\x89PNG"))
                self.assertIn("Open login link", body)
            finally:
                session.close()

    def test_finds_nested_qrcode_url(self):
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stdout(io.StringIO()):
                session = open_browser_login(
                    {"data": {"qrcode": "polling-token", "qrcode_url": "https://scan.example/nested"}},
                    Path(directory),
                    launch_browser=False,
                )
            try:
                with urlopen(session.url + "qr.png", timeout=2) as response:
                    qr_bytes = response.read()

                self.assertTrue(qr_bytes.startswith(b"\x89PNG"))
            finally:
                session.close()

    def test_shows_response_keys_when_qrcode_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stdout(io.StringIO()) as output:
                session = open_browser_login(
                    {"data": {"qrcode": "polling-token", "unexpected": "value"}},
                    Path(directory),
                    launch_browser=False,
                )
            try:
                with urlopen(session.url, timeout=2) as response:
                    body = response.read().decode("utf-8")

                self.assertIn("No QR image was found", body)
                self.assertIn("data.qrcode", body)
                self.assertIn("data.unexpected", body)
                self.assertIn("WeChat QR response keys: data, data.qrcode, data.unexpected", output.getvalue())
            finally:
                session.close()


if __name__ == "__main__":
    unittest.main()
