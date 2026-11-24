import pytest
from backend.process_lock import ProcessLock
from launcher import check_dependencies


def test_windows_lock_rejects_duplicate_and_releases(tmp_path):
    path = tmp_path / 'instance.lock'
    lock = ProcessLock(path)
    try:
        with pytest.raises(RuntimeError,match='already running'):
            ProcessLock(path)
    finally:
        lock.close()
    next_lock = ProcessLock(path)
    next_lock.close()


def test_launcher_checks_built_frontend():
    assert check_dependencies()['frontend'] == 'ready'
