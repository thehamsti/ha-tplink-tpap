"""TPAP: the reason this fork exists.

HS200 wall switches on firmware 1.4.0 log in over TPAP. These tests run the
real python-kasa from thehamsti/python-kasa (only Device.connect and discovery
are mocked), so they fail against a python-kasa release without TPAP.
"""

import base64
from collections.abc import Generator
from unittest.mock import patch

from kasa_tpap import (
    AuthenticationError,
    Credentials,
    DeviceConfig,
    DeviceConnectionParameters,
    DeviceEncryptionType,
    DeviceFamily,
)
from kasa_tpap.device_factory import get_protocol
from kasa_tpap.deviceconfig import TpapParameters
from kasa_tpap.exceptions import SmartErrorCode, TimeoutError as KasaTimeoutError
from kasa_tpap.json import dumps as json_dumps
from kasa_tpap.transports import TpapTransport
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


async def test_entry_with_only_the_password_shadow_connects(
    hass: HomeAssistant,
) -> None:
    """An entry storing the device's password hash, and no account, logs in."""
    shadow_hash = base64.b64encode(
        json_dumps(
            {
                "pwd_shadow": {
                    "extra_crypt": {
                        "type": "password_shadow",
                        "params": {"passwd_id": 2},
                    },
                    "value": "ab" * 20,
                }
            }
        ).encode()
    ).decode()
    entry = _entry(TPAP_CONNECTION, **{CONF_CREDENTIALS_HASH: shadow_hash})
    entry.add_to_hass(hass)
    seen: list[DeviceConfig] = []

    async def connect(*, config: DeviceConfig):
        seen.append(config)
        switch = _hs200(TPAP_CONNECTION)
        switch.credentials_hash = shadow_hash
        return switch

    with patch("custom_components.tplink.Device.connect", side_effect=connect):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.data[CONF_CREDENTIALS_HASH] == shadow_hash
    transport = get_protocol(seen[0])._transport
    assert isinstance(transport, TpapTransport)
    assert transport._credentials is None
    assert transport.credentials_hash == shadow_hash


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


HANDSHAKE_1003 = AuthenticationError(
    "Unable to complete handshake: TRANSPORT_UNKNOWN_CREDENTIALS_ERROR(1003)",
    error_code=SmartErrorCode.TRANSPORT_UNKNOWN_CREDENTIALS_ERROR,
)


def _aes_advertising_hs200(update_error: Exception):
    """Return an HS200 discovered with AES whose AES login fails as given."""
    switch = _hs200(AES_CONNECTION)
    switch.update.side_effect = update_error
    return switch


async def _reauth(hass: HomeAssistant, entry: MockConfigEntry, discovered, connect):
    """Run a reauth with the test account; return the result and connect mock."""
    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    [flow] = hass.config_entries.flow.async_progress_by_handler(
        DOMAIN, match_context={"source": config_entries.SOURCE_REAUTH}
    )
    with (
        patch(
            "custom_components.tplink.config_flow.Discover.discover_single",
            return_value=discovered,
        ),
        patch(
            "custom_components.tplink.Device.connect", side_effect=connect
        ) as connect_mock,
    ):
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}
        )
        await hass.async_block_till_done()
    return result, connect_mock


async def test_reauth_falls_back_to_tpap_when_aes_handshake_gets_1003(
    hass: HomeAssistant,
) -> None:
    """With Third-Party Compatibility on, the switch announces AES but wants TPAP."""
    entry = _entry(AES_CONNECTION)
    entry.add_to_hass(hass)
    switch = _hs200(TPAP_CONNECTION)
    switch.credentials_hash = TPAP_CREDENTIALS_HASH
    attempts: list[DeviceConfig] = []

    async def connect(*, config: DeviceConfig):
        attempts.append(config)
        return switch

    result, _ = await _reauth(
        hass, entry, _aes_advertising_hs200(HANDSHAKE_1003), connect
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    fallback = attempts[0]
    assert fallback.host == HOST
    assert fallback.credentials == Credentials(USERNAME, PASSWORD)
    assert fallback.connection_type == DeviceConnectionParameters(
        DeviceFamily.SmartKasaSwitch,
        DeviceEncryptionType.Tpap,
        login_version=2,
        https=False,
        http_port=80,
        tpap=TpapParameters(tls=0, port=80, pake=[2], mac=MAC),
    )
    assert isinstance(get_protocol(fallback)._transport, TpapTransport)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data[CONF_CONNECTION_PARAMETERS] == TPAP_CONNECTION.to_dict()
    assert entry.data[CONF_CREDENTIALS_HASH] == TPAP_CREDENTIALS_HASH


async def test_reauth_does_not_fall_back_for_a_wrong_password(
    hass: HomeAssistant,
) -> None:
    """Only the 1003 handshake rejection means TPAP; a bad password stays an error."""
    entry = _entry(AES_CONNECTION)
    entry.add_to_hass(hass)
    wrong_password = AuthenticationError(
        "Error logging in: LOGIN_ERROR(-1501)", error_code=SmartErrorCode.LOGIN_ERROR
    )

    result, connect = await _reauth(
        hass, entry, _aes_advertising_hs200(wrong_password), _hs200(TPAP_CONNECTION)
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_PASSWORD: "invalid_auth"}
    connect.assert_not_called()


async def test_reauth_reports_a_refused_tpap_fallback(hass: HomeAssistant) -> None:
    """A TPAP login the switch refuses surfaces as invalid_auth with its reason."""
    entry = _entry(AES_CONNECTION)
    entry.add_to_hass(hass)

    result, connect = await _reauth(
        hass,
        entry,
        _aes_advertising_hs200(HANDSHAKE_1003),
        AuthenticationError("TPAP pake_share refused"),
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_PASSWORD: "invalid_auth"}
    assert result["description_placeholders"]["error"] == "TPAP pake_share refused"
    connect.assert_called_once()


async def test_discovery_keeps_saved_tpap_while_switch_announces_aes(
    hass: HomeAssistant,
) -> None:
    """An offline-at-boot switch must not lose its TPAP login to an AES announcement."""
    entry = _entry(TPAP_CONNECTION, **{CONF_CREDENTIALS_HASH: TPAP_CREDENTIALS_HASH})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.tplink.Device.connect",
        side_effect=KasaTimeoutError("offline"),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY

    with patch(
        "custom_components.tplink.Device.connect", return_value=_hs200(TPAP_CONNECTION)
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
            data={
                CONF_HOST: "192.0.2.94",
                CONF_MAC: MAC,
                CONF_ALIAS: "Office Light",
                CONF_DEVICE: _hs200(AES_CONNECTION),
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.0.2.94"
    assert entry.data[CONF_CONNECTION_PARAMETERS] == TPAP_CONNECTION.to_dict()
    assert entry.data[CONF_CREDENTIALS_HASH] == TPAP_CREDENTIALS_HASH
    assert entry.state is ConfigEntryState.LOADED


async def test_new_switch_announcing_aes_is_added_over_tpap(
    hass: HomeAssistant,
) -> None:
    """Adding a discovered 1.4.0 switch with compatibility on signs in over TPAP."""
    switch = _hs200(TPAP_CONNECTION)
    switch.credentials_hash = TPAP_CREDENTIALS_HASH

    async def connect(*, config: DeviceConfig):
        if config.connection_type.encryption_type is DeviceEncryptionType.Aes:
            raise HANDSHAKE_1003
        assert config.credentials == Credentials(USERNAME, PASSWORD)
        return switch

    with patch("custom_components.tplink.Device.connect", side_effect=connect):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
            data={
                CONF_HOST: HOST,
                CONF_MAC: MAC,
                CONF_ALIAS: "Office Light",
                CONF_DEVICE: _hs200(AES_CONNECTION),
            },
        )
        assert result["step_id"] == "discovery_auth_confirm"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CONNECTION_PARAMETERS] == TPAP_CONNECTION.to_dict()
    assert result["data"][CONF_CREDENTIALS_HASH] == TPAP_CREDENTIALS_HASH


async def test_one_sign_in_brings_back_every_switch(hass: HomeAssistant) -> None:
    """Signing in on one switch logs the others in over TPAP when they reload."""
    nursery_host, nursery_mac = "192.0.2.90", "f0:09:0d:00:00:90"
    office = _entry(AES_CONNECTION)
    nursery = MockConfigEntry(
        domain=DOMAIN,
        title="Nursery Light HS200",
        unique_id=nursery_mac,
        data={**office.data, CONF_HOST: nursery_host, CONF_ALIAS: "Nursery Light"},
    )
    office.add_to_hass(hass)
    nursery.add_to_hass(hass)
    tpap_logins: list[DeviceConfig] = []

    async def connect(*, config: DeviceConfig):
        if config.connection_type.encryption_type is DeviceEncryptionType.Aes:
            raise HANDSHAKE_1003
        tpap_logins.append(config)
        mac = MAC if config.host == HOST else nursery_mac
        switch = _mocked_device(
            device_config=config, mac=mac, model="HS200", ip_address=config.host
        )
        switch.credentials_hash = TPAP_CREDENTIALS_HASH
        return switch

    with patch("custom_components.tplink.Device.connect", side_effect=connect):
        await hass.config_entries.async_setup(office.entry_id)
        await hass.async_block_till_done()
    assert office.state is nursery.state is ConfigEntryState.SETUP_ERROR
    assert tpap_logins == []

    [flow] = hass.config_entries.flow.async_progress_by_handler(
        DOMAIN,
        match_context={
            "source": config_entries.SOURCE_REAUTH,
            "entry_id": office.entry_id,
        },
    )
    with (
        patch(
            "custom_components.tplink.config_flow.Discover.discover_single",
            return_value=_aes_advertising_hs200(HANDSHAKE_1003),
        ),
        patch("custom_components.tplink.Device.connect", side_effect=connect),
    ):
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}
        )
        await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert office.state is nursery.state is ConfigEntryState.LOADED
    assert {config.host for config in tpap_logins} == {HOST, nursery_host}
    nursery_tpap = DeviceConnectionParameters(
        DeviceFamily.SmartKasaSwitch,
        DeviceEncryptionType.Tpap,
        login_version=2,
        https=False,
        http_port=80,
        tpap=TpapParameters(tls=0, port=80, pake=[2], mac=nursery_mac.upper()),
    )
    assert nursery.data[CONF_CONNECTION_PARAMETERS] == nursery_tpap.to_dict()
    assert nursery.data[CONF_CREDENTIALS_HASH] == TPAP_CREDENTIALS_HASH
    assert office.data[CONF_CREDENTIALS_HASH] == TPAP_CREDENTIALS_HASH
    assert not hass.config_entries.flow.async_progress_by_handler(
        DOMAIN, match_context={"source": config_entries.SOURCE_REAUTH}
    )


async def test_setup_without_a_sign_in_does_not_try_tpap(hass: HomeAssistant) -> None:
    """Without credentials from a sign-in, startup does not spend a TPAP login."""
    entry = _entry(AES_CONNECTION)
    entry.add_to_hass(hass)
    with patch(
        "custom_components.tplink.Device.connect", side_effect=HANDSHAKE_1003
    ) as connect:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    connect.assert_called_once()
    assert entry.data[CONF_CONNECTION_PARAMETERS] == AES_CONNECTION.to_dict()
