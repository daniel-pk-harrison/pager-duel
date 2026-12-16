"""Loads the gate scripts, which are files run by name and not an installed package."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(path: str) -> ModuleType:
    """Import a script from its path in the repo."""
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root() -> Path:
    """Return the top folder of the repo."""
    return ROOT


@pytest.fixture(scope="session")
def policy() -> ModuleType:
    """Load the pull request rules."""
    return load("gates/policy.py")


@pytest.fixture(scope="session")
def guard() -> ModuleType:
    """Load the hook that refuses calls."""
    return load(".claude/hooks/guard.py")


@pytest.fixture(scope="session")
def keep_going() -> ModuleType:
    """Load the hook that sends the builder back to work."""
    return load(".claude/hooks/keep_going.py")
