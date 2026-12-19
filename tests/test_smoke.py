import job_tracker
import run_feed


def test_package_imports():
    assert job_tracker.__version__


def test_cli_has_main():
    # The real run is covered in test_feed.py with fake fetchers (calling main() here would hit the network).
    assert callable(run_feed.main)
