"""Tests for logging configuration."""

from __future__ import annotations


def test_configure_logging_accepts_numeric_string_level(monkeypatch) -> None:
    """Numeric ``LOG_LEVEL`` values should not break import-time logging setup."""
    from gitingest.utils import logging_config

    monkeypatch.setenv("LOG_LEVEL", "7")
    monkeypatch.setenv("LOG_FORMAT", "human")

    logging_config.configure_logging()
