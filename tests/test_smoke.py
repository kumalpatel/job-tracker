import job_tracker
from run_feed import main


def test_package_imports():
    assert job_tracker.__version__


def test_run_feed_stub_exits_cleanly():
    assert main() == 0
