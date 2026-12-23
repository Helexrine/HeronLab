"""Shared pytest setup: allow the placeholder hostnames used by in-process test clients."""
import os

import pytest

os.environ.setdefault("HERON_ALLOWED_HOSTS", "testserver,test,heron.local")

# Run the suite in parallel when pytest-xdist is installed; without it, pytest stays serial.
# Files are kept whole on one worker because tests in a file share fixed directories
# under tests/.test_tmp. Pass `-n 0` to run serially.
_MAX_WORKERS = 8


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    if hasattr(config, "workerinput"):  # already inside a worker
        return
    if not config.pluginmanager.hasplugin("xdist"):
        return
    if config.option.usepdb or config.option.collectonly:
        return
    if config.option.numprocesses is None:
        workers = min(os.cpu_count() or 1, _MAX_WORKERS)
        config.option.numprocesses = workers
        config.option.tx = ["popen"] * workers
    if config.option.numprocesses and config.option.dist in ("no", "load"):
        config.option.dist = "loadfile"
