from __future__ import annotations

from pathlib import Path

import pytest

from kai_backend.database import Database
from kai_backend.memory import MemoryManager
from kai_backend.redaction import contains_secrets, redact_secrets


@pytest.mark.parametrize(
    "text",
    [
        "my password is hunter2",
        "Password: S3cret!",
        "pwd = correcthorse",
        "the api key is sk-abcdef1234567890",
        "token: ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "use AIzaSyA1234567890abcdefghijklmnopqrst",
        "card 4111 1111 1111 1111",
        "OTP 482913",
    ],
)
def test_redacts_english_secrets(text: str) -> None:
    cleaned = redact_secrets(text)
    assert "[REDACTED]" in cleaned
    assert contains_secrets(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "મારો પાસવર્ડ hunter2 છે",
        "ગુપ્ત કોડ 4821",
        "मेरा पासवर्ड hunter2 है",
        "टोकन abc123xyz",
    ],
)
def test_redacts_gujarati_and_hindi_secrets(text: str) -> None:
    cleaned = redact_secrets(text)
    assert "[REDACTED]" in cleaned


@pytest.mark.parametrize(
    "text",
    [
        "open chrome and search for the latest news",
        "મને આજે ત્રણ કામ ગોઠવો",
        "set a timer for 10 minutes",
        "write a python script that renames files",
        "Chrome kholo ane YouTube par gaana vagad",
        "what does floating mean?",
        "my password is strong",  # not a secret value
        "",
    ],
)
def test_leaves_normal_text_untouched(text: str) -> None:
    assert redact_secrets(text) == text
    assert contains_secrets(text) is False


def test_redaction_preserves_surrounding_command() -> None:
    cleaned = redact_secrets("my password is hunter2 then open chrome")
    assert "open chrome" in cleaned
    assert "hunter2" not in cleaned


def test_database_redacts_persisted_messages(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    conv = db.create_conversation("Secrets")
    db.add_message(conv["id"], "user", "my password is hunter2")
    stored = db.list_messages(conv["id"])[0]["content"]
    assert "hunter2" not in stored
    assert "[REDACTED]" in stored


def test_memory_redacts_secret_values(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    memory = MemoryManager(db)
    memory.remember("wifi", "password: hunter2")
    row = memory.search("wifi")[0]
    assert "hunter2" not in row["content"]
    assert "[REDACTED]" in row["content"]


@pytest.mark.asyncio
async def test_secret_message_persisted_redacted(tmp_path: Path) -> None:
    """Messages are redacted at the persistence boundary."""
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    conv = db.create_conversation("Chat")
    db.add_message(conv["id"], "user", "api key: sk-test1234567890abcd")
    history = db.list_messages(conv["id"])
    assert "sk-test1234567890abcd" not in history[0]["content"]
