# WeChat LLM Personal Assistant

Minimal Python implementation for a personal WeChat iLink / ClawBot text bot.

See [System Architecture](docs/architecture.md) for component diagrams, login and message-flow sequences, memory behavior, and planned extension points.

## What Works

- QR login through the iLink `get_bot_qrcode` / `get_qrcode_status` flow.
- Browser QR rendering from iLink QR image content or login URL.
- Local credential persistence.
- Long polling with a durable `get_updates_buf` cursor.
- Text-only inbound message parsing.
- Text replies through `sendmessage` with the inbound `context_token`.
- OpenAI-compatible chat completion adapter.
- Full per-chat conversation history saved locally, with recent-context and summary memory.
- Safe OpenAI-style tool calling with an allowlisted `web_search` tool.

Media and RAG are intentionally not implemented yet.

## Configuration

The bot reads configuration from environment variables and automatically loads a project-root `.env` file if present. Existing shell environment variables take priority over `.env`.

| Variable | Default | Notes |
| --- | --- | --- |
| `WECHAT_BOT_STATE_DIR` | OS user data dir | Stores credentials and cursor. |
| `WECHAT_BOT_ILINK_BASE_URL` | `https://ilinkai.weixin.qq.com` | iLink API base URL. |
| `WECHAT_BOT_LOGIN_BROWSER` | auto-detect | Optional Edge/Chrome executable path for the QR login window. |
| `WECHAT_BOT_ALLOWED_USERS` | empty | Optional comma-separated `from_user_id` allowlist. |
| `WECHAT_BOT_LOG_FILE` | `logs/wechat-llm-bot.log` | Rotating runtime log file path. |
| `LLM_PROVIDER` | `echo` | Use `openai_compatible` for real model calls. |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible API base URL. |
| `LLM_API_KEY` | empty | Required for `openai_compatible`. |
| `LLM_MODEL` | empty | Required for `openai_compatible`. |
| `WECHAT_BOT_WEB_SEARCH_ENABLED` | `true` | Enables the allowlisted `web_search` tool. |
| `WECHAT_BOT_WEB_SEARCH_PROVIDER` | `duckduckgo` | Use `google_custom_search` to call Google Custom Search JSON API. |
| `WECHAT_BOT_WEB_SEARCH_MAX_RESULTS` | `5` | Maximum structured search results returned to the LLM. |
| `WECHAT_BOT_WEB_SEARCH_TIMEOUT_SECONDS` | `10` | Timeout for the web search HTTP request. |
| `GOOGLE_CSE_API_KEY` | empty | Google Custom Search JSON API key. |
| `GOOGLE_CSE_ID` | empty | Programmable Search Engine ID (`cx`). |
| `WECHAT_BOT_GOOGLE_CSE_DAILY_LIMIT` | `100` | Local hard cap for Google search calls per calendar day. |

Example PowerShell setup:

```powershell
$env:LLM_PROVIDER="openai_compatible"
$env:LLM_BASE_URL="https://api.openai.com/v1"
$env:LLM_API_KEY="..."
$env:LLM_MODEL="..."
```

Or copy `.env.example` to `.env` and edit local values:

```powershell
Copy-Item .env.example .env
notepad .env
```

## Run

```powershell
python -m pip install -e .
python -m wechat_llm_bot login
python -m wechat_llm_bot run
```

Press `Ctrl+C` to stop the continuous poll loop. The CLI exits cleanly with code `130` and does not print a traceback for this normal shutdown path.

The bot writes runtime logs to `logs/wechat-llm-bot.log` by default and keeps console logs enabled. You can change the file path or verbosity:

```powershell
python -m wechat_llm_bot login --force --log-level DEBUG --log-file logs\login-debug.log
```

Logs record login states, response key names, polling counts, and message/reply lengths. They intentionally avoid token values, QR payloads, `context_token`, and raw chat text.

When `LLM_PROVIDER=openai_compatible`, the bot exposes only one tool to the model: `web_search`. By default it uses DuckDuckGo instant-answer JSON, but `WECHAT_BOT_WEB_SEARCH_PROVIDER=google_custom_search` switches it to Google Custom Search JSON API. Unknown or unsafe tool names are blocked by the local allowlist. Tool logs record names, success state, result counts, and quota counts, not raw search queries or result text.

Google Custom Search requires an API key and a Programmable Search Engine ID (`cx`). Official Google documentation currently describes 100 free queries per day for existing customers, so this project defaults to a local `WECHAT_BOT_GOOGLE_CSE_DAILY_LIMIT=100`. The local count is stored in `tool_usage.json` under the bot state directory. It records today's `YYYY-MM-DD` date and count; when the date changes, the next search starts a fresh daily count automatically.

When the bot successfully uses `web_search`, the final reply starts with `（已使用 web_search 检索网页）`.

When tools are enabled, the LLM request also includes a built-in tool-use policy. It nudges the model to search only for current, recent, time-sensitive, or externally verifiable information, and to keep search queries concise without private or sensitive data.

Conversation history is stored under the bot state directory in `conversations/` as local JSON files. The bot saves all user/assistant messages locally, sends the latest 100 role messages to the LLM as direct context, and folds older messages into a concise summary memory. These files contain raw chat text; delete the `conversations/` directory to reset memory.

The login command opens a local browser page for QR scanning. When the scan is confirmed, the controlled browser window closes automatically. If no controllable Edge/Chrome executable is found, the page opens in the default browser and changes to a completed state after login.

If the page reports that no QR image was found, check the response keys shown on the page and in the terminal. The QR image is served by the local login page at `/qr.png`. The `qrcode` field itself is a polling token for `get_qrcode_status`, not the scannable QR payload. The confusingly named `qrcode_img_content` may be either image content or the URL/payload that should be encoded into the scannable QR image.

For local smoke testing without an LLM key, leave `LLM_PROVIDER` unset. The bot will use the echo provider.

## Test

```powershell
python -m unittest
```
