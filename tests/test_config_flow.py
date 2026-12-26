"""Setup in the interface."""

import pytest

from custom_components.ocstat.const import DOMAIN

from .conftest import IP1, MAC1, MAC2
from .fakes import LOGIN


async def start(hass, broker, **changes):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert flow["step_id"] == "user"
    data = {"host": "127.0.0.1", "port": broker.port, "username": LOGIN[0], "password": LOGIN[1]}
    return await hass.config_entries.flow.async_configure(flow["flow_id"], data | changes)


async def test_setup(hass, broker, receivers):
    result = await start(hass, broker)
    assert result["step_id"] == "receivers"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"receivers": [], "keep_cloud": True}
    )
    assert result["errors"] == {"base": "none_selected"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"receivers": [MAC1, MAC2], "keep_cloud": True}
    )
    assert result["type"] == "create_entry"
    assert result["data"]["receivers"] == {MAC1: IP1, MAC2: "127.0.0.3"}
    assert not any(r.writes for r in receivers)
    await hass.async_block_till_done()


async def test_other_devices_are_not_offered(hass, broker, receivers):
    """Many products use this Wi-Fi module."""
    receivers[1].config |= {"NETP": "TCP,Client,502,www.example.com", "SOCKB": "NONE"}
    result = await start(hass, broker)
    assert list(result["data_schema"].schema["receivers"].options) == [MAC1]


async def test_address(hass, broker, receivers):
    result = await start(hass, broker, address=IP1)
    assert list(result["data_schema"].schema["receivers"].options) == [MAC1]


@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({"password": "wrong"}, {"base": "invalid_auth"}),
        ({"host": "core-mosquitto"}, {"host": "internal_host"}),
        ({"password": "a,b"}, {"base": "invalid_characters"}),
        ({"port": 1}, {"base": "cannot_connect"}),
        ({"address": "127.0.0.4"}, {"base": "no_receivers"}),
    ],
)
async def test_errors(hass, broker, receivers, changes, errors):
    assert (await start(hass, broker, **changes))["errors"] == errors


async def test_options(hass, entry, receivers):
    assert await hass.config_entries.async_setup(entry.entry_id)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"keep_cloud": False, "auto_repair": False}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options == {"keep_cloud": False, "auto_repair": False}
