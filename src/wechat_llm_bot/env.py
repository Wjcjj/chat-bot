from __future__ import annotations

import os
from pathlib import Path


def load_dotenv(path: Path = Path(".env")) -> list[str]:
    if not path.exists():
        return []

    loaded: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        parsed = _parse_env_line(raw_line)
        if parsed is None:
            continue
        key, value = parsed
        if key in os.environ:
            continue
        os.environ[key] = value
        loaded.append(key)
    return loaded


def _parse_env_line(line: str) -> tuple[str, str] | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("export "):
        line = line[len("export ") :].strip()
    if "=" not in line:
        return None

    key, value = line.split("=", 1)
    key = key.strip()
    if not key or not key.replace("_", "").isalnum() or key[0].isdigit():
        return None
    return key, _parse_env_value(value.strip())


def _parse_env_value(value: str) -> str:
    if not value:
        return ""
    if value[0] in {'"', "'"} and value.endswith(value[0]):
        return _unquote(value)
    return _strip_inline_comment(value).strip()


def _unquote(value: str) -> str:
    quote = value[0]
    inner = value[1:-1]
    if quote == '"':
        return bytes(inner, "utf-8").decode("unicode_escape")
    return inner


def _strip_inline_comment(value: str) -> str:
    escaped = False
    for index, char in enumerate(value):
        if char == "\\" and not escaped:
            escaped = True
            continue
        if char == "#" and not escaped and (index == 0 or value[index - 1].isspace()):
            return value[:index]
        escaped = False
    return value.replace("\\#", "#")
