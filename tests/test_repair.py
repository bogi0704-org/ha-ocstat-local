"""Checks and repairs."""

import asyncio
from datetime import timedelta

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.ocstat import const
from custom_components.ocstat.const import DOMAIN

from .conftest import IP1, MAC1, MAC2
from .fakes import CLOUD_NETP


async def setup(hass, entry, repairs=True):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.repairs_allowed = repairs
    return entry.runtime_data


def status(coordinator, mac=MAC1):
    return coordinator.data[mac].status.value


async def test_healthy_is_left_alone(hass, entry, receivers):
    coordinator = await setup(hass, entry)
    await coordinator.async_refresh()
    assert status(coordinator) == status(coordinator, MAC2) == "connected"
    assert coordinator.data[MAC1].cloud_link
    await asyncio.sleep(0.05)  # the last datagram is still on its way
    assert all(not r.reboots and not r.writes and not r.command_mode for r in receivers)


async def test_power_cut_is_repaired(hass, entry, receivers):
    coordinator = await setup(hass, entry)
    for receiver in receivers:
        receiver.power_cut()
    await coordinator.async_refresh()
    assert status(coordinator) == status(coordinator, MAC2) == "connected"
    for receiver in receivers:
        assert receiver.reboots == 1
        assert receiver.live["MQID"] == receiver.mac
        assert receiver.live["MQTOPIC"] == f"{receiver.mac}/up,{receiver.mac}/down"
        assert receiver.live["SOCKB"] == const.CLOUD_SOCKET
    assert coordinator.data[MAC1].last_repair


async def test_start_reads_only_then_repairs(hass, entry, receivers):
    """A repair must not block the start of Home Assistant."""
    receivers[0].power_cut()
    coordinator = await setup(hass, entry, repairs=False)
    assert status(coordinator) == "not_connected"
    assert not receivers[0].reboots
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.repairs_allowed
    assert receivers[0].reboots == 1


async def test_no_repair_without_broker(hass, entry, receivers, broker):
    """After a power cut the broker may come back later than the receivers."""
    coordinator = await setup(hass, entry)
    await broker.stop()
    receivers[0].power_cut()
    for _ in range(5):
        await coordinator.async_refresh()
    assert status(coordinator) == status(coordinator, MAC2) == "broker_unavailable"
    assert not any(r.reboots or r.writes for r in receivers)
    await broker.start()
    await coordinator.async_refresh()
    assert status(coordinator) == status(coordinator, MAC2) == "connected"
    assert [r.reboots for r in receivers] == [1, 0]


async def test_limit(hass, entry, receivers, monkeypatch):
    """A receiver that forgets its settings is not rebooted in a loop."""
    coordinator = await setup(hass, entry)
    receiver = receivers[0]
    receiver.power_cut()
    receiver.forget_on_reboot = True
    issue = (DOMAIN, f"repair_failed_{MAC1}")
    for _ in range(6):
        await coordinator.async_refresh()
    assert receiver.reboots == const.MAX_REPAIRS
    assert status(coordinator) == "repair_failed"
    assert ir.async_get(hass).async_get_issue(*issue)
    # Tries again when the time has passed
    receiver.forget_on_reboot = False
    monkeypatch.setattr(const, "REPAIR_WINDOW", timedelta(0))
    await coordinator.async_refresh()
    assert status(coordinator) == "connected"
    assert not ir.async_get(hass).async_get_issue(*issue)


async def test_refused_setting_is_rolled_back(hass, entry, receivers):
    coordinator = await setup(hass, entry)
    receivers[0].power_cut()
    receivers[0].refuse = {"MQID"}
    receivers[0].config["MQID"] = "ACCF23FF7310"
    await coordinator.async_refresh()
    assert receivers[0].config["NETP"] == CLOUD_NETP
    assert not receivers[0].reboots
    assert status(coordinator) == "not_connected"


async def test_empty_first_answer(hass, entry, receivers):
    """Seen on real receivers: the first command of a session is not answered properly."""
    for receiver in receivers:
        receiver.empty_first = True
    coordinator = await setup(hass, entry)
    receivers[0].power_cut()
    await coordinator.async_refresh()
    assert status(coordinator) == status(coordinator, MAC2) == "connected"
    assert [r.reboots for r in receivers] == [1, 0]


async def test_lost_handshake(hass, entry, receivers):
    """The packet that opens a session is not acknowledged."""
    coordinator = await setup(hass, entry)
    receivers[0].power_cut()
    receivers[0].lose_ok = 1
    receivers[1].lose_ok = 2
    await coordinator.async_refresh()
    assert status(coordinator) == status(coordinator, MAC2) == "connected"
    assert [r.reboots for r in receivers] == [1, 0]


async def test_lost_datagram(hass, entry, receivers):
    coordinator = await setup(hass, entry)
    receivers[0].power_cut()
    receivers[0].drop_writes = 1
    await coordinator.async_refresh()
    assert status(coordinator) == "connected"


async def test_wrong_login_is_repaired(hass, entry, receivers):
    coordinator = await setup(hass, entry)
    receivers[0].config["MQLOGIN"] = receivers[0].live["MQLOGIN"] = "admin,admin"
    await coordinator.async_refresh()
    assert status(coordinator) == "connected"
    assert receivers[0].reboots == 1


async def test_link_down_needs_three_checks(hass, entry, receivers):
    coordinator = await setup(hass, entry)
    receivers[0].link_broken = True
    for _ in range(const.LINK_DOWN_CHECKS - 1):
        await coordinator.async_refresh()
    assert not receivers[0].reboots
    assert status(coordinator) == "not_connected"
    await coordinator.async_refresh()
    assert receivers[0].reboots == 1


async def test_unreachable_does_not_affect_the_other(hass, entry, receivers):
    coordinator = await setup(hass, entry)
    receivers[0].silent = True
    receivers[1].power_cut()
    await coordinator.async_refresh()
    assert status(coordinator) == "unreachable"
    assert status(coordinator, MAC2) == "connected"


async def test_swapped_addresses(hass, entry, receivers):
    """The router may give a receiver the old address of the other one."""
    receivers[0].mac, receivers[1].mac = MAC2, MAC1
    receivers[0].set_up()
    receivers[1].set_up()
    coordinator = await setup(hass, entry)
    assert status(coordinator) == status(coordinator, MAC2) == "connected"
    assert not any(r.writes for r in receivers)
    assert entry.data["receivers"][MAC2] == IP1


async def test_auto_repair_off(hass, entry, receivers):
    hass.config_entries.async_update_entry(
        entry, options={"keep_cloud": True, "auto_repair": False}
    )
    coordinator = await setup(hass, entry)
    receivers[0].power_cut()
    await coordinator.async_refresh()
    assert status(coordinator) == "not_connected"
    assert not receivers[0].reboots


async def test_cloud_off(hass, entry, receivers):
    hass.config_entries.async_update_entry(
        entry, options={"keep_cloud": False, "auto_repair": True}
    )
    coordinator = await setup(hass, entry)
    await coordinator.async_refresh()
    assert receivers[0].live["SOCKB"] == "NONE"
    assert status(coordinator) == "connected"
    assert not coordinator.data[MAC1].cloud_link


def entity(hass, platform, key, mac=MAC1):
    from homeassistant.helpers import entity_registry as er

    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{mac}_{key}")


async def press(hass):
    await hass.services.async_call(
        "button", "press", {"entity_id": entity(hass, "button", "reconnect")}, blocking=True
    )


async def test_entities_and_button(hass, entry, receivers, broker):
    await setup(hass, entry)
    assert hass.states.get(entity(hass, "binary_sensor", "ha_link")).state == "on"
    assert hass.states.get(entity(hass, "binary_sensor", "cloud_link")).state == "on"
    assert hass.states.get(entity(hass, "sensor", "status")).state == "connected"
    assert hass.states.get(entity(hass, "sensor", "last_repair")).state == "unknown"
    await press(hass)
    assert [r.reboots for r in receivers] == [1, 0]
    assert hass.states.get(entity(hass, "sensor", "last_repair")).state != "unknown"
    await broker.stop()
    with pytest.raises(HomeAssistantError):
        await press(hass)
    assert receivers[0].reboots == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_password_is_never_logged(hass, entry, receivers, caplog):
    caplog.set_level("DEBUG")
    coordinator = await setup(hass, entry)
    receivers[0].power_cut()
    receivers[0].refuse = {"MQLOGIN"}
    receivers[0].config["MQLOGIN"] = "admin,admin"
    await coordinator.async_refresh()
    assert "MQLOGIN was not accepted" in caplog.text
    assert "secret" not in caplog.text
