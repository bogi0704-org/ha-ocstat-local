"""Fixtures."""

from ipaddress import IPv4Address
from unittest.mock import patch

import pytest
import pytest_socket
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ocstat import const, hiflying
from custom_components.ocstat.const import DOMAIN

from .fakes import LOGIN, FakeBroker, FakeReceiver

MAC1, MAC2 = "AABBCCDD0001", "AABBCCDD0002"
IP1, IP2 = "127.0.0.2", "127.0.0.3"


@pytest.fixture(autouse=True)
def mock_bluetooth_adapters():
    """Replace the fixture of the same name, it needs the Bluetooth packages."""


@pytest.fixture(autouse=True)
def fast(monkeypatch, enable_custom_integrations, socket_enabled):
    """Allow local sockets and shorten all waits."""
    pytest_socket.socket_allow_hosts(["127.0.0.1", IP1, IP2, "127.0.0.4"])
    for name, value in (
        ("REPLY_TIMEOUT", 0.1),
        ("QUIET_TIME", 0.02),
        ("SETTLE_TIME", 0.01),
        ("DISCOVERY_TIME", 0.1),
    ):
        monkeypatch.setattr(hiflying, name, value)
    for name in ("CONFIRM_DELAY", "REBOOT_WAIT", "VERIFY_INTERVAL"):
        monkeypatch.setattr(const, name, 0)
    with (
        patch(
            "homeassistant.components.network.async_get_ipv4_broadcast_addresses",
            return_value={IPv4Address(IP1), IPv4Address(IP2)},
        ),
        patch("homeassistant.components.network.async_get_source_ip", return_value="127.0.0.1"),
    ):
        yield


@pytest.fixture
async def broker():
    """Return a running broker."""
    fake = FakeBroker()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def receivers(broker):
    """Return two receivers that are set up."""
    fakes = [FakeReceiver(IP1, MAC1, broker), FakeReceiver(IP2, MAC2, broker)]
    for fake in fakes:
        fake.set_up()
        await fake.start()
    yield fakes
    for fake in fakes:
        fake.stop()


@pytest.fixture
def entry(hass, broker):
    """Return a config entry."""
    mock = MockConfigEntry(
        domain=DOMAIN,
        title="Ocstat",
        data={
            "host": "127.0.0.1",
            "port": broker.port,
            "username": LOGIN[0],
            "password": LOGIN[1],
            "receivers": {MAC1: IP1, MAC2: IP2},
        },
        options={"keep_cloud": True, "auto_repair": True},
    )
    mock.add_to_hass(hass)
    return mock
