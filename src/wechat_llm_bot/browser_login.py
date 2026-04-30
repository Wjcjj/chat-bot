from __future__ import annotations

import base64
import binascii
import html
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import qrcode


LOGGER = logging.getLogger(__name__)


@dataclass
class _LoginState:
    status: str = "waiting"


@dataclass(frozen=True)
class _LoginPage:
    html: str
    qr_png: bytes | None
    qr_source: str


class BrowserLoginSession:
    def __init__(
        self,
        *,
        server: ThreadingHTTPServer,
        thread: threading.Thread,
        state: _LoginState,
        url: str,
        browser_process: subprocess.Popen[bytes] | None,
        profile_dir: tempfile.TemporaryDirectory[str] | None,
    ) -> None:
        self.server = server
        self.thread = thread
        self.state = state
        self.url = url
        self.browser_process = browser_process
        self.profile_dir = profile_dir
        self._closed = False

    def complete(self) -> None:
        self.state.status = "confirmed"
        LOGGER.info("Browser login session marked confirmed")
        if self.browser_process is None:
            time.sleep(1)
        self.close()

    def fail(self) -> None:
        self.state.status = "failed"
        LOGGER.info("Browser login session marked failed")
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        _close_browser_process(self.browser_process)
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        if self.profile_dir is not None:
            self.profile_dir.cleanup()
        LOGGER.info("Browser login session closed")


def open_browser_login(response: dict[str, Any], state_dir: Path, *, launch_browser: bool = True) -> BrowserLoginSession:
    state = _LoginState()
    page = _build_login_page(response)
    if page.qr_png is None:
        print(f"WeChat QR response keys: {', '.join(_flatten_keys(response)) or '<none>'}")
        LOGGER.warning("No scannable QR payload found response_keys=%s", ",".join(_flatten_keys(response)) or "<none>")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_factory(page, state))
    thread = threading.Thread(target=server.serve_forever, name="wechat-login-page", daemon=True)
    thread.start()

    host, port = server.server_address
    url = f"http://{host}:{port}/"
    browser_process = None
    profile_dir = None
    if launch_browser:
        browser_process, profile_dir = _open_browser_window(url, state_dir)
    print(f"WeChat login page opened: {url}")
    LOGGER.info("Browser login page opened url=%s qr_source=%s controlled_browser=%s", url, page.qr_source, browser_process is not None)
    return BrowserLoginSession(
        server=server,
        thread=thread,
        state=state,
        url=url,
        browser_process=browser_process,
        profile_dir=profile_dir,
    )


def extract_qrcode_value(response: dict[str, Any]) -> str | None:
    return _first_string(response, {"qrcode", "qr_code", "qr", "code"})


def _handler_factory(page: _LoginPage, state: _LoginState) -> type[BaseHTTPRequestHandler]:
    class LoginHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/status"):
                self._write_json({"status": state.status})
                return
            if self.path.startswith("/qr.png"):
                self._write_png(page.qr_png)
                return
            self._write_html(page.html)

        def log_message(self, format: str, *args: object) -> None:
            return

        def _write_html(self, content: str) -> None:
            data = content.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _write_json(self, value: dict[str, str]) -> None:
            data = json.dumps(value).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _write_png(self, data: bytes | None) -> None:
            if data is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return LoginHandler


def _build_login_page(response: dict[str, Any]) -> _LoginPage:
    link = _first_string(response, {"url", "qrcode_url", "qr_url"})
    qr_png, qr_source = _qr_png(response, link)
    link_html = ""
    if link:
        safe_link = html.escape(link, quote=True)
        link_html = f'<p><a href="{safe_link}" target="_blank" rel="noreferrer">Open login link</a></p>'
    if qr_png is not None:
        image_html = '<img src="/qr.png" alt="WeChat login QR code">'
        help_html = ""
    else:
        image_html = '<div class="missing-qr">No QR image was found in the login response.</div>'
        keys = html.escape(", ".join(_flatten_keys(response)) or "<none>")
        help_html = f'<p class="debug">Response keys: {keys}</p>'

    page_html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>WeChat Bot Login</title>
  <style>
    body {{
      align-items: center;
      background: #f6f7f9;
      color: #202124;
      display: flex;
      font-family: Arial, sans-serif;
      justify-content: center;
      min-height: 100vh;
      margin: 0;
    }}
    main {{
      background: #fff;
      border: 1px solid #dde1e6;
      border-radius: 8px;
      padding: 28px;
      text-align: center;
      width: min(420px, calc(100vw - 32px));
    }}
    img {{
      border: 1px solid #e5e7eb;
      border-radius: 8px;
      height: 260px;
      object-fit: contain;
      width: 260px;
    }}
    .missing-qr {{
      border: 1px dashed #c7ccd4;
      border-radius: 8px;
      color: #6b7280;
      margin: 0 auto;
      padding: 32px 18px;
      width: min(300px, calc(100% - 36px));
    }}
    .debug {{
      color: #6b7280;
      font-size: 12px;
      overflow-wrap: anywhere;
    }}
    p {{
      line-height: 1.5;
    }}
    #status {{
      color: #4b5563;
      font-size: 14px;
      margin-top: 18px;
    }}
  </style>
</head>
<body>
  <main>
    <h1>WeChat Bot Login</h1>
    <p>Scan with WeChat to authorize this bot.</p>
    {image_html}
    {link_html}
    {help_html}
    <p id="status">Waiting for confirmation...</p>
  </main>
  <script>
    async function pollStatus() {{
      try {{
        const response = await fetch('/status', {{ cache: 'no-store' }});
        const data = await response.json();
        if (data.status === 'confirmed') {{
          document.getElementById('status').textContent = 'Login confirmed. Closing window...';
          window.close();
          return;
        }}
        if (data.status === 'failed') {{
          document.getElementById('status').textContent = 'Login failed. You can close this window.';
          return;
        }}
      }} catch (error) {{
        document.getElementById('status').textContent = 'Waiting for the login service...';
      }}
      setTimeout(pollStatus, 500);
    }}
    pollStatus();
  </script>
</body>
</html>
"""
    return _LoginPage(html=page_html, qr_png=qr_png, qr_source=qr_source)


def _qr_png(response: dict[str, Any], link: str | None) -> tuple[bytes | None, str]:
    qr_content = _first_string(
        response,
        {"qrcode_img_content", "qrcode_image", "qrcode_image_content", "qr_img_content", "qr_image"},
    )
    if qr_content:
        decoded = _decode_png_content(qr_content)
        if decoded:
            return decoded, "image-content"
        return _qrcode_png(qr_content), "image-content-payload"
    if link:
        return _qrcode_png(link), "login-url"
    return None, "missing"


def _decode_png_content(content: str) -> bytes | None:
    if content.lower().startswith("data:"):
        content = content.split(",", 1)[-1]
    try:
        return base64.b64decode(content, validate=True)
    except (ValueError, binascii.Error):
        return None


def _qrcode_png(content: str) -> bytes:
    qr = qrcode.QRCode(border=2)
    qr.add_data(content)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _first_string(data: Any, keys: set[str]) -> str | None:
    if isinstance(data, dict):
        for key, value in data.items():
            if key in keys:
                text = _optional_str(value)
                if text:
                    return text
        for value in data.values():
            nested = _first_string(value, keys)
            if nested:
                return nested
    elif isinstance(data, list):
        for item in data:
            nested = _first_string(item, keys)
            if nested:
                return nested
    return None


def _flatten_keys(data: Any, prefix: str = "") -> list[str]:
    if not isinstance(data, dict):
        return []
    keys: list[str] = []
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        keys.append(path)
        if isinstance(value, dict):
            keys.extend(_flatten_keys(value, path))
    return keys


def _open_browser_window(
    url: str, state_dir: Path
) -> tuple[subprocess.Popen[bytes] | None, tempfile.TemporaryDirectory[str] | None]:
    browser_path = _find_browser()
    if browser_path is None:
        LOGGER.info("No controlled browser found; falling back to default browser")
        webbrowser.open(url)
        return None, None

    state_dir.mkdir(parents=True, exist_ok=True)
    profile_dir = tempfile.TemporaryDirectory(prefix="wechat-llm-login-browser-", dir=str(state_dir))
    args = [
        browser_path,
        f"--app={url}",
        f"--user-data-dir={profile_dir.name}",
        "--no-first-run",
        "--disable-extensions",
    ]
    try:
        process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        profile_dir.cleanup()
        LOGGER.exception("Failed to launch controlled browser; falling back to default browser")
        webbrowser.open(url)
        return None, None
    LOGGER.info("Controlled browser launched executable=%s", browser_path)
    return process, profile_dir


def _find_browser() -> str | None:
    configured = _optional_str(os.environ.get("WECHAT_BOT_LOGIN_BROWSER"))
    if configured:
        return configured

    for command in ("msedge", "msedge.exe", "chrome", "chrome.exe"):
        found = shutil.which(command)
        if found:
            return found

    candidates: list[Path] = []
    for root_name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        root = os.environ.get(root_name)
        if not root:
            continue
        candidates.extend(
            [
                Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe",
            ]
        )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def _close_browser_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
        else:
            process.kill()


def _optional_str(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None
