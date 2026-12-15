"""Secret masking tests to keep tokens out of logs and the UI."""

from __future__ import annotations

from core.security import clear_secrets, mask_text, mask_value, register_secret


def test_masks_known_secrets() -> None:
    clear_secrets()
    register_secret("super-secret-token")
    assert mask_value("super-secret-token") == "supe...oken"
    assert "super-secret-token" not in mask_text("token=super-secret-token")


def test_masks_token_shapes_without_registration() -> None:
    clear_secrets()
    telegram = "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"
    discord = "MTAx.abcdefghijklmnopqrstuv.abcdefghijklmnopqrstuvwxyz12"
    assert telegram not in mask_text("token " + telegram)
    assert discord not in mask_text("token " + discord)


def test_empty_and_short_values_are_safe() -> None:
    clear_secrets()
    register_secret("")
    assert mask_value("") == ""
    assert mask_text("plain text") == "plain text"
