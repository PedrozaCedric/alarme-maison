import pytest
@pytest.fixture(name="mock_bluetooth_adapters")
def _bt():
    yield
@pytest.fixture(name="mock_bleak_scanner_start")
def _bs():
    yield
