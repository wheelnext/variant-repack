import socket

import pytest


@pytest.fixture
def deny_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repacking fixtures must never download wheels or load provider services."""

    def fail_connect(*args: object, **kwargs: object) -> None:
        raise AssertionError("Network access is forbidden in fixture tests")

    monkeypatch.setattr(socket.socket, "connect", fail_connect)
    monkeypatch.setattr(socket, "create_connection", fail_connect)
