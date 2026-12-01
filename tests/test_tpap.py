"""TPAP: the reason this fork exists.

HS200 wall switches on firmware 1.4.0 log in over TPAP. These tests run the
real python-kasa from thehamsti/python-kasa (only Device.connect and discovery
are mocked), so they fail against a python-kasa release without TPAP.
"""

from collections.abc import Generator
import base64
from unittest.mock import patch

from kasa import (
    AuthenticationError,
    Credentials,
    DeviceConfig,
    DeviceConnectionParameters,
    DeviceEncryptionType,
    DeviceFamily,
)
from kasa.device_factory import get_protocol
from kasa.deviceconfig import TpapParameters
from kasa.json import dumps as json_dumps
from kasa.transports import TpapTransport
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tplink.const import (
    CONF_CONNECTION_PARAMETERS,
    CONF_CREDENTIALS_HASH,
    CONF_USES_HTTP,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_ALIAS,
    CONF_DEVICE,
    CONF_HOST,
    CONF_MAC,
    CONF_MODEL,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.translation import async_get_translations

from .components.tplink import _mocked_device

HOST = "192.0.2.93"
MAC = "f0:09:0d:00:00:93"
USERNAME = "owner@example.invalid"
PASSWORD = "not-a-real-password"

AES_CONNECTION = DeviceConnectionParameters(
    DeviceFamily.SmartKasaSwitch,
    DeviceEncryptionType.Aes,
    login_version=2,
    https=False,
    http_port=80,
)
TPAP_CONNECTION = DeviceConnectionParameters(
    DeviceFamily.SmartKasaSwitch,
    DeviceEncryptionType.Tpap,
    login_version=2,
    https=False,
    http_port=80,
    tpap=TpapParameters(tls=0, port=80, pake=[2], mac=MAC),
)
TPAP_CREDENTIALS_HASH = base64.b64encode(
    json_dumps({"un": USERNAME, "pwd": PASSWORD}).encode()
).decode()


@pytest.fixture(autouse=True)
def no_network_discovery() -> Generator[None]:
    """Keep the integration's broadcast discovery off the network."""
    with patch("custom_components.tplink.Discover.discover", return_value={}):
        yield


def _entry(connection: DeviceConnectionParameters, **data: str) -> MockConfigEntry:
    """Return an HS200 entry the way the integration stores it."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Office Light HS200",
        unique_id=MAC,
        data={
            CONF_HOST: HOST,
            CONF_ALIAS: "Office Light",
            CONF_MODEL: "HS200",
            CONF_CONNECTION_PARAMETERS: connection.to_dict(),
            CONF_USES_HTTP: True,
            **data,
        },
    )


def _hs200(connection: DeviceConnectionParameters):
    """Return a mocked HS200 whose config carries the given connection."""
    return _mocked_device(
        device_config=DeviceConfig(HOST, connection_type=connection),
        mac=MAC,
        alias="Office Light",
        model="HS200",
        ip_address=HOST,
    )


async def test_stored_tpap_entry_connects_over_tpap(hass: HomeAssistant) -> None:
    """A saved TPAP entry reaches the TPAP transport with its stored credentials."""
    entry = _entry(TPAP_CONNECTION, **{CONF_CREDENTIALS_HASH: TPAP_CREDENTIALS_HASH})
    entry.add_to_hass(hass)
    seen: list[DeviceConfig] = []

    async def connect(*, config: DeviceConfig):
        seen.append(config)
        return _hs200(TPAP_CONNECTION)

    with patch("custom_components.tplink.Device.connect", side_effect=connect):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    [config] = seen
    assert config.connection_type == TPAP_CONNECTION
    assert config.credentials_hash == TPAP_CREDENTIALS_HASH

    protocol = get_protocol(config)
    assert protocol is not None
    transport = protocol._transport
    assert isinstance(transport, TpapTransport)
    assert transport._credentials == Credentials(USERNAME, PASSWORD)
    url = transport._build_app_url(TPAP_CONNECTION.tpap)
    assert (url.scheme, url.host, url.port) == ("http", HOST, 80)


async def test_failed_aes_entry_moves_to_tpap_then_reauths(hass: HomeAssistant) -> None:
    """The path a 1.4.0 HS200 takes once it announces TPAP.

    The entry still holds AES parameters, which the switch answers with 1003.
    Discovery then reports TPAP, the entry switches to it, and a reauth with
    the account stores the TPAP parameters and credentials.
    """
    entry = _entry(AES_CONNECTION, **{CONF_CREDENTIALS_HASH: "AES/old=="})
    entry.add_to_hass(hass)

    with patch(
        "custom_components.tplink.Device.connect",
        side_effect=AuthenticationError("TRANSPORT_UNKNOWN_CREDENTIALS_ERROR(1003)"),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert CONF_CREDENTIALS_HASH not in entry.data

    switch = _hs200(TPAP_CONNECTION)
    with patch(
        "custom_components.tplink.Device.connect",
        side_effect=AuthenticationError("TPAP: no credential candidates available"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
            data={
                CONF_HOST: HOST,
                CONF_MAC: MAC,
                CONF_ALIAS: "Office Light",
                CONF_DEVICE: switch,
            },
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_CONNECTION_PARAMETERS] == TPAP_CONNECTION.to_dict()
    assert entry.state is ConfigEntryState.SETUP_ERROR

    [reauth] = hass.config_entries.flow.async_progress_by_handler(
        DOMAIN, match_context={"source": config_entries.SOURCE_REAUTH}
    )
    assert reauth["step_id"] == "reauth_confirm"

    switch.credentials_hash = TPAP_CREDENTIALS_HASH
    with (
        patch(
            "custom_components.tplink.config_flow.Discover.discover_single",
            return_value=switch,
        ) as discover_single,
        patch("custom_components.tplink.Device.connect", return_value=switch),
    ):
        result = await hass.config_entries.flow.async_configure(
            reauth["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}
        )
        await hass.async_block_till_done()

    discover_single.assert_awaited_once_with(
        HOST, credentials=Credentials(USERNAME, PASSWORD), port=None
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data[CONF_CONNECTION_PARAMETERS] == TPAP_CONNECTION.to_dict()
    assert entry.data[CONF_CREDENTIALS_HASH] == TPAP_CREDENTIALS_HASH


async def test_entity_names_are_translated(hass: HomeAssistant) -> None:
    """Custom integrations only get names from translations/, not strings.json."""
    entry = _entry(TPAP_CONNECTION, **{CONF_CREDENTIALS_HASH: TPAP_CREDENTIALS_HASH})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.tplink.Device.connect", return_value=_hs200(TPAP_CONNECTION)
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    strings = await async_get_translations(hass, "en", "entity", {DOMAIN})
    assert (
        strings[f"component.{DOMAIN}.entity.switch.auto_update_enabled.name"]
        == "Auto-update enabled"
    )


