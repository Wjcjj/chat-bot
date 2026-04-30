import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wechat_llm_bot.env import load_dotenv


class EnvTest(unittest.TestCase):
    def test_load_dotenv_sets_missing_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                "\n".join(
                    [
                        "# comment",
                        "LLM_PROVIDER=openai_compatible",
                        "LLM_MODEL=\"model-name\"",
                        "LLM_SYSTEM_PROMPT='hello # not comment'",
                        "EMPTY_VALUE=",
                        "INLINE_COMMENT=value # comment",
                        "ESCAPED_HASH=value\\#hash",
                    ]
                ),
                encoding="utf-8",
            )

            with patch.dict(os.environ, {}, clear=True):
                loaded = load_dotenv(path)

                self.assertEqual(
                    loaded,
                    [
                        "LLM_PROVIDER",
                        "LLM_MODEL",
                        "LLM_SYSTEM_PROMPT",
                        "EMPTY_VALUE",
                        "INLINE_COMMENT",
                        "ESCAPED_HASH",
                    ],
                )
                self.assertEqual(os.environ["LLM_PROVIDER"], "openai_compatible")
                self.assertEqual(os.environ["LLM_MODEL"], "model-name")
                self.assertEqual(os.environ["LLM_SYSTEM_PROMPT"], "hello # not comment")
                self.assertEqual(os.environ["EMPTY_VALUE"], "")
                self.assertEqual(os.environ["INLINE_COMMENT"], "value")
                self.assertEqual(os.environ["ESCAPED_HASH"], "value#hash")

    def test_load_dotenv_does_not_override_existing_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("LLM_PROVIDER=openai_compatible\nLLM_MODEL=file-model\n", encoding="utf-8")

            with patch.dict(os.environ, {"LLM_PROVIDER": "echo"}, clear=True):
                loaded = load_dotenv(path)

                self.assertEqual(loaded, ["LLM_MODEL"])
                self.assertEqual(os.environ["LLM_PROVIDER"], "echo")
                self.assertEqual(os.environ["LLM_MODEL"], "file-model")

    def test_missing_dotenv_is_noop(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_dotenv(Path(directory) / ".env"), [])


if __name__ == "__main__":
    unittest.main()
