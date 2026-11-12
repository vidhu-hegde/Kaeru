"""Smoke test: the environment has the packages and Python version we planned for."""

import sys

import httpx
import pydantic


def test_python_version_is_3_13() -> None:
    assert sys.version_info[:2] == (3, 13)


def test_pinned_packages_installed() -> None:
    assert pydantic.VERSION == "2.14.3"
    assert httpx.__version__ == "0.28.1"
