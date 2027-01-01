import pytest


@pytest.fixture(scope="session", autouse=True)
def no_shared_store():
    """Nothing that a test builds may reach the user's real store. A test about sharing chooses a store of its own."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("UAVIARY_CONTROLLER_STORE", "off")
        yield
