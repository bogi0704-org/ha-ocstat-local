"""Set up in the Home Assistant interface."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.components import network
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .broker import BrokerAuthError, BrokerError, check_broker
from .const import CONF_ADDRESS, CONF_AUTO_REPAIR, CONF_KEEP_CLOUD, CONF_RECEIVERS, DOMAIN
from .coordinator import receiver_name
from .hiflying import HiFlyingError, discover
from .receiver import is_ocstat


class OcstatConfigFlow(ConfigFlow, domain=DOMAIN):
    """Broker login first, then choose the receivers that were found."""

    def __init__(self) -> None:
        """Initialize."""
        self._data: dict[str, Any] = {}
        self._found: dict[str, str] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OcstatOptionsFlow:
        """Return the options flow."""
        return OcstatOptionsFlow()

    async def _search(self, address: str | None) -> dict[str, str]:
        """Return MAC -> address of all Ocstat receivers, and of no other device."""
        targets = (
            [address]
            if address
            else [str(ip) for ip in await network.async_get_ipv4_broadcast_addresses(self.hass)]
        )
        receivers = {}
        try:
            modules = await discover(targets)
        except HiFlyingError:
            return {}
        for module in modules.values():
            try:
                if await is_ocstat(module.ip, module.mac):
                    receivers[module.mac] = module.ip
            except HiFlyingError:
                continue
        return receivers

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the broker login the receivers should use."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
            address = (data.pop(CONF_ADDRESS, None) or "").strip() or None
            if "." not in data[CONF_HOST]:
                # Names like core-mosquitto only work inside Home Assistant
                errors[CONF_HOST] = "internal_host"
            elif not (
                data[CONF_HOST] + data[CONF_USERNAME] + data[CONF_PASSWORD]
            ).isprintable() or ("," in data[CONF_HOST] + data[CONF_USERNAME] + data[CONF_PASSWORD]):
                errors["base"] = "invalid_characters"
            else:
                try:
                    await check_broker(
                        data[CONF_HOST], data[CONF_PORT], data[CONF_USERNAME], data[CONF_PASSWORD]
                    )
                except BrokerAuthError:
                    errors["base"] = "invalid_auth"
                except BrokerError:
                    errors["base"] = "cannot_connect"
                else:
                    self._found = await self._search(address)
                    if self._found:
                        self._data = data
                        return await self.async_step_receivers()
                    errors["base"] = "no_receivers"

        text = TextSelector()
        schema = probatio.Schema(
            {
                probatio.Required(CONF_HOST): text,
                probatio.Required(CONF_PORT, default=1883): cv.port,
                probatio.Required(CONF_USERNAME): text,
                probatio.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                probatio.Optional(CONF_ADDRESS): text,
            }
        )
        suggested = user_input or {CONF_HOST: await network.async_get_source_ip(self.hass)}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_receivers(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the receivers."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if chosen := user_input[CONF_RECEIVERS]:
                return self.async_create_entry(
                    title="Ocstat / SmartTherm",
                    data={**self._data, CONF_RECEIVERS: {mac: self._found[mac] for mac in chosen}},
                    options={
                        CONF_KEEP_CLOUD: user_input[CONF_KEEP_CLOUD],
                        CONF_AUTO_REPAIR: True,
                    },
                )
            errors["base"] = "none_selected"
        choices = {
            mac: f"{receiver_name(mac)} ({ip}, {mac})" for mac, ip in sorted(self._found.items())
        }
        return self.async_show_form(
            step_id="receivers",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_RECEIVERS, default=list(choices)): cv.multi_select(
                        choices
                    ),
                    probatio.Required(CONF_KEEP_CLOUD, default=True): bool,
                }
            ),
            errors=errors,
        )


class OcstatOptionsFlow(OptionsFlowWithReload):
    """Cloud connection and automatic repair."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(key, default=options.get(key, True)): bool
                    for key in (CONF_AUTO_REPAIR, CONF_KEEP_CLOUD)
                }
            ),
        )
