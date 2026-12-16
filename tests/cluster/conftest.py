"""Cluster tests create a real kind cluster.

On a cold CI runner the setup (image build, kind create, kind load, waiting
for readiness) runs for minutes, far past the project's global faulthandler
hang-kill timeout, and pytest would exit mid-setup with an opaque thread
dump. The per-test timer is cancelled for every test in this directory; the
fast suite keeps the project default.
"""

import faulthandler

import pytest


def pytest_runtest_setup(item: pytest.Item) -> None:
    faulthandler.cancel_dump_traceback_later()
