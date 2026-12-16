import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: needs Kokoro or HyperFrames (run with -m slow)")


def pytest_collection_modifyitems(config, items):
    import pytest
    if config.getoption("-m"):
        return
    skip = pytest.mark.skip(reason="slow test; run with -m slow")
    for it in items:
        if "slow" in it.keywords:
            it.add_marker(skip)
