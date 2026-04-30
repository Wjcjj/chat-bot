# System Architecture

This document is the living architecture reference for the WeChat LLM Personal Assistant. Update it whenever a change affects components, data flow, state, external integrations, or operational behavior.

## Current Scope

The current implementation is a text-only personal WeChat bot:

- Login uses the WeChat iLink / ClawBot QR flow.
- Runtime receives messages through long polling.
- Text messages are normalized and sent to an LLM.
- OpenAI-compatible LLM calls may use one allowlisted tool: `web_search`.
- Replies are sent back through iLink `sendmessage`.
- Credentials, cursor state, full chat history, and summary memory are stored locally.
- External RAG, media handling, and desktop control are planned extensions, not current behavior.

## Component Overview

```mermaid
flowchart TB
    User["WeChat user"] --> WeChat["WeChat client"]
    WeChat <--> ILink["WeChat iLink / ClawBot API"]

    CLI["CLI entrypoint\nmain.py / __main__.py"] --> Env["Env loader\n.env + shell env"]
    CLI --> Logging["Logging config\nconsole + rotating file"]
    CLI --> Auth["Authenticator\nauth.py"]
    CLI --> Bot["BotService\nbot.py"]

    Auth --> BrowserLogin["Browser login page\nbrowser_login.py"]
    Auth --> ILinkClient["ILinkClient\nilink.py"]
    Bot --> ILinkClient
    ILinkClient --> JsonTransport["JsonTransport\nhttp_client.py"]
    JsonTransport <--> ILink

    Bot --> Messages["Message parser\nmessages.py"]
    Bot --> Store["JsonStore\nstorage.py"]
    Bot --> LLM["LLM adapter\nllm.py"]
    LLM --> LLMProvider["OpenAI-compatible API\nor EchoLLM"]
    LLM --> Tools["Tool registry\ntools.py"]
    Tools --> Search["Search provider\nDuckDuckGo or Google Custom Search"]

    Store --> StateFiles["Local state dir\ncredentials / cursor / conversations"]
    Tools --> ToolUsage["Local state dir\ntool_usage.json"]
    Tools -. "future" .-> Rag["External RAG service"]
```

## Runtime Data Flow

```mermaid
flowchart LR
    Poll["Poll iLink getupdates"] --> Extract["Extract finished text messages"]
    Extract --> Allowlist["Check allowed users"]
    Allowlist --> MemoryLoad["Load summary + latest 100 role messages"]
    MemoryLoad --> LLMCall["Call LLM reply"]
    LLMCall --> ToolCheck["Optional web_search tool call"]
    ToolCheck --> LLMFinal["LLM final answer"]
    LLMFinal --> Send["Send iLink text reply"]
    Send --> SaveHistory["Append full local history"]
    SaveHistory --> MaybeSummarize["Summarize old unsummarized messages"]
    MaybeSummarize --> NextPoll["Continue polling"]

    Allowlist -->|blocked| Ignore["Log ignore event"]
    Poll -->|failure| ErrorLog["Log exception and sleep"]
```

Normal successful empty polls log at `DEBUG`, so default `INFO` output stays quiet. Polling failures still use exception logging.

## Login Sequence

```mermaid
sequenceDiagram
    participant User as User
    participant CLI as CLI login command
    participant Auth as Authenticator
    participant ILink as iLink API
    participant Page as Local browser login page
    participant Store as JsonStore

    User->>CLI: python -m wechat_llm_bot login
    CLI->>Auth: login(force)
    Auth->>ILink: get_bot_qrcode(bot_type)
    ILink-->>Auth: qrcode token + QR payload fields
    Auth->>Page: serve / with /qr.png
    Page-->>User: show QR in browser
    User->>ILink: scan and confirm in WeChat
    loop until confirmed / failed
        Auth->>ILink: get_qrcode_status(qrcode token)
        ILink-->>Auth: login status
    end
    Auth->>Store: save credentials.json
    Auth->>Page: mark complete and close controlled browser
    CLI-->>User: login saved
```

Important QR behavior:

- `qrcode` is the polling token for `get_qrcode_status`.
- The scannable QR image is generated from `qrcode_img_content` or login URL fields such as `url` / `qrcode_url`.
- If no QR payload is available, the login page shows response key paths without exposing token values.

## Message Handling Sequence

```mermaid
sequenceDiagram
    participant Bot as BotService
    participant Store as JsonStore
    participant ILink as iLink API
    participant Parser as messages.py
    participant LLM as LLM adapter
    participant Tools as tools.py
    participant Search as Web search API

    loop continuous run
        Bot->>Store: load cursor
        Bot->>ILink: getupdates(cursor)
        ILink-->>Bot: messages + next cursor
        Bot->>Store: save cursor if advanced
        Bot->>Parser: extract_text_messages(messages)
        Parser-->>Bot: text messages

        alt no text messages
            Bot->>Bot: debug log only
        else text messages found
            Bot->>Store: load summary + latest 100 role messages
            Bot->>LLM: reply(user_text, history, memory_summary, tools)
            opt LLM requests web_search
                LLM->>Tools: validate and execute web_search
                Tools->>Search: GET structured search JSON
                Search-->>Tools: search results
                Tools-->>LLM: sanitized tool result
            end
            LLM-->>Bot: final assistant text
            Bot->>ILink: sendmessage(to_user_id, context_token, text)
            ILink-->>Bot: send response
            Bot->>Store: append user + assistant messages
            Bot->>Store: load unsummarized old messages
            opt old messages outside 100-message context
                Bot->>LLM: summarize(existing_summary, old_messages)
                LLM-->>Bot: updated summary
                Bot->>Store: save summary + summary_message_count
            end
        end
    end
```

## Memory Model

```mermaid
flowchart TB
    ConversationFile["conversations/<sha256(chat_id)>.json"] --> FullHistory["messages\nfull local user/assistant history"]
    ConversationFile --> Summary["summary\nlong-term memory"]
    ConversationFile --> Count["summary_message_count\nhow much history is summarized"]

    FullHistory --> Recent["Latest 100 role messages"]
    FullHistory --> Older["Older unsummarized messages"]
    Older --> Summarizer["LLM summarize"]
    Summary --> Prompt["Reply prompt"]
    Recent --> Prompt
    Summarizer --> Summary
```

Memory rules:

- Full user/assistant history is preserved locally and is not truncated by normal operation.
- The direct LLM context is capped at the latest 100 role messages.
- Messages older than the 100-message window are folded into `summary` once they have not been summarized yet.
- Summary update failures are logged but do not undo a reply that was already sent.
- Conversation files contain raw chat text and must be treated as sensitive local data.
- Delete the `conversations/` directory to reset memory.

## Local State

The state directory defaults to the OS user data location, or `WECHAT_BOT_STATE_DIR` when configured.

| File / directory | Owner | Purpose | Sensitivity |
| --- | --- | --- | --- |
| `credentials.json` | `storage.py` / `auth.py` | iLink token and account identifiers | Secret |
| `cursor.json` | `storage.py` / `bot.py` | Durable `get_updates_buf` polling cursor | Low |
| `conversations/` | `storage.py` / `bot.py` | Full chat history, summary, summary progress | Sensitive |
| `tool_usage.json` | `tools.py` | Daily Google Custom Search quota count | Low |
| `logs/wechat-llm-bot.log` | `logging_config.py` | Runtime diagnostics, including sanitized tool execution events | Sanitized, but still operational data |

Logs must not include token values, API keys, QR payloads, `context_token`, raw chat text, raw search queries, or raw search results.

## Error Handling and Shutdown

```mermaid
flowchart LR
    Run["run_forever loop"] --> Once["run_once"]
    Once -->|success| Continue["continue polling"]
    Once -->|exception| LogFailure["LOGGER.exception Poll loop failed"]
    LogFailure --> Sleep["sleep poll_error_sleep_seconds"]
    Sleep --> Continue
    Run -->|Ctrl+C| Keyboard["KeyboardInterrupt"]
    Keyboard --> Main["main catches interrupt"]
    Main --> Exit["print Stopped.\nexit code 130"]
```

## Tool Calling

### Current: web_search only

The M2 path adds a small allowlisted tool registry. Only `web_search` is implemented.

```mermaid
sequenceDiagram
    participant Bot as BotService
    participant LLM as LLM adapter
    participant Provider as OpenAI-compatible API
    participant Tools as Tool registry
    participant Search as Web search provider

    Bot->>LLM: user message + memory + tool registry
    LLM->>Provider: chat/completions with web_search schema
    Provider-->>LLM: tool request: web_search
    LLM->>Tools: validate and execute web_search
    Tools->>Search: search query
    Search-->>Tools: search results
    Tools-->>LLM: tool result
    LLM->>Provider: original context + tool result
    Provider-->>LLM: final answer
    LLM-->>Bot: final answer
```

Tool constraints:

- The registry exposes `web_search` only.
- Keep tools allowlisted.
- When tools are enabled, the LLM adapter injects a built-in tool-use policy system message. It tells the model to use `web_search` only for current, recent, time-sensitive, or externally verifiable information, and to avoid private or sensitive data in search queries.
- Unknown tool names return a local error result and are not executed.
- `web_search` can use DuckDuckGo instant-answer JSON or Google Custom Search JSON API.
- Google Custom Search requires `GOOGLE_CSE_API_KEY`, `GOOGLE_CSE_ID`, and `WECHAT_BOT_WEB_SEARCH_PROVIDER=google_custom_search`.
- Google Custom Search calls are protected by a local daily quota file, defaulting to `WECHAT_BOT_GOOGLE_CSE_DAILY_LIMIT=100`, so free quota is not burned indefinitely.
- The daily quota stores `date`, `count`, and `limit` in `tool_usage.json`; when the date changes, the next call starts a fresh daily count.
- Final replies are prefixed with `（已使用 web_search 检索网页）` when `web_search` completed successfully.
- During a tool-call loop, provider-specific assistant fields required for continuation are preserved. This includes DeepSeek thinking-mode `reasoning_content`, which is returned only inside the in-flight tool-call conversation and is not persisted to local chat history.
- If a provider returns a DSML text tool invocation instead of standard OpenAI `tool_calls`, the LLM adapter narrowly recognizes `web_search` invocations, converts them to internal tool calls, and continues through the same allowlist path instead of sending DSML markup to the user.
- Final text replies are guarded against tool-call markup. If a model still emits DSML markup after the tool round limit, the bot returns a safe natural-language fallback instead of forwarding markup to WeChat.
- Logs record tool names, success state, and result counts, not raw queries or result text.
- Do not implement `rag_query` until the later RAG milestone.

### Later: external RAG

External RAG should be added as a separate connector after M2. It should cite retrieved context and keep endpoint secrets out of logs.

## Maintenance Rules

Future development must update this document when any of these change:

- CLI commands or runtime modes.
- Login, polling, sendmessage, or iLink payload behavior.
- Local state file format or retention rules.
- LLM request shape, memory injection, or summary behavior.
- Logging and redaction policy.
- Tool calling, web search, RAG, media, or desktop-control architecture.
- Important failure, retry, or shutdown behavior.

When the implementation changes, update the relevant diagram and the prose near it in the same change set.
