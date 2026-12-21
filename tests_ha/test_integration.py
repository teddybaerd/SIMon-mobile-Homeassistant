"""Exercise SIMon mobile in Home Assistant without contacting the provider."""

from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.simon_mobile.api import (
    SimonMobileApi,
    SimonMobileAuthError,
    SimonMobileMfaRequired,
    SimonMobileConnectionError,
)
from custom_components.simon_mobile.const import CONF_PASSWORD, CONF_USERNAME, DOMAIN
from custom_components.simon_mobile.diagnostics import async_get_config_entry_diagnostics

PHONE = "+4915200000000"
PASSWORD = "example-test-password"
INPUT = {CONF_USERNAME: "0152 00000000", CONF_PASSWORD: PASSWORD}
MFA_INFO = {"mfaInfo": {"msisdn": PHONE, "active": False, "loginPossible": True}}
CONSUMPTIONS = {
    "consumptions": {
        "detailedConsumptions": [
            {
                "id": "test-plan",
                "name": "Test plan",
                "type": "Tariff",
                "consumptions": [
                    {
                        "type": "DATA", "unit": "GB", "max": 25,
                        "consumed": 10, "left": 15,
                        "expirationDate": "2030-01-01T00:00:00+00:00",
                    }
                ],
            }
        ]
    }
}


async def test_setup_sensors_diagnostics_and_unload(hass):
    """Run login, API normalization, sensor setup and unloading."""
    async def graphql(operation_name, query):
        return {"mfaInfo": MFA_INFO, "consumptions": CONSUMPTIONS}[operation_name]

    with (
        patch.object(SimonMobileApi, "_async_login") as login,
        patch.object(SimonMobileApi, "_async_graphql", side_effect=graphql),
    ):
        form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert form["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(form["flow_id"], INPUT)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        entry = result["result"]
        assert entry.state is ConfigEntryState.LOADED
        assert entry.data[CONF_USERNAME] == PHONE
        login.assert_awaited_once()

        registry = er.async_get(hass)
        for key, expected in {
            "data_total": 25, "data_used": 10, "data_remaining": 15,
            "data_used_percent": 40,
        }.items():
            entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.unique_id}_{key}")
            assert entity_id is not None
            assert float(hass.states.get(entity_id).state) == pytest.approx(expected)

        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
        assert PHONE not in repr(diagnostics)
        assert PASSWORD not in repr(diagnostics)
        assert diagnostics["last_update_success"]
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (SimonMobileAuthError, "invalid_auth"),
        (SimonMobileMfaRequired, "mfa_required"),
        (SimonMobileConnectionError, "cannot_connect"),
    ],
)
async def test_login_errors(hass, error, expected):
    """Show appropriate errors without creating an entry."""
    with patch.object(SimonMobileApi, "async_validate_login", side_effect=error):
        form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(form["flow_id"], INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_invalid_number(hass):
    """Reject invalid numbers before calling the API."""
    with patch.object(SimonMobileApi, "async_validate_login") as login:
        form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {CONF_USERNAME: "invalid", CONF_PASSWORD: PASSWORD}
        )
    assert result["errors"] == {"base": "invalid_msisdn"}
    login.assert_not_awaited()
