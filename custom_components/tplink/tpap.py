"""TPAP login for switches that announce AES but refuse it."""

from dataclasses import replace
import logging

from kasa_tpap import (
    AuthenticationError,
    Credentials,
    Device,
    DeviceConfig,
    DeviceConnectionParameters,
    DeviceEncryptionType,
    DeviceFamily,
)
from kasa_tpap.deviceconfig import TpapParameters
from kasa_tpap.exceptions import SmartErrorCode

_LOGGER = logging.getLogger(__name__)

# With Third-Party Compatibility on, an HS200 on firmware 1.4.0 announces AES
# without TPAP settings and refuses the AES handshake with 1003, but accepts the
# account password over TPAP on its HTTP port (python-kasa#1592, #1847).
TPAP_BEHIND_AES_FAMILIES = {DeviceFamily.SmartKasaSwitch}


def tpap_config_behind_aes(
    config: DeviceConfig,
    mac: str,
    error: AuthenticationError,
    credentials: Credentials | None,
) -> DeviceConfig | None:
    """Return the TPAP login for a switch whose AES handshake got 1003."""
    ctype = config.connection_type
    if (
        not credentials
        or error.error_code is not SmartErrorCode.TRANSPORT_UNKNOWN_CREDENTIALS_ERROR
        or ctype.encryption_type is not DeviceEncryptionType.Aes
        or ctype.device_family not in TPAP_BEHIND_AES_FAMILIES
    ):
        return None
    _LOGGER.debug("%s refused AES with 1003, logging in over TPAP", config.host)
    return replace(
        config,
        credentials=credentials,
        connection_type=DeviceConnectionParameters(
            ctype.device_family,
            DeviceEncryptionType.Tpap,
            login_version=ctype.login_version,
            https=False,
            http_port=ctype.http_port,
            tpap=TpapParameters(tls=0, port=ctype.http_port, pake=[2], mac=mac),
        ),
    )


async def async_connect(
    config: DeviceConfig, mac: str, credentials: Credentials | None
) -> Device:
    """Connect, retrying over TPAP when the switch refuses AES with 1003."""
    try:
        return await Device.connect(config=config)
    except AuthenticationError as ex:
        if (tpap := tpap_config_behind_aes(config, mac, ex, credentials)) is None:
            raise
        return await Device.connect(config=tpap)


def announces_aes_for_saved_tpap(
    saved: dict | None, announced: DeviceConnectionParameters
) -> bool:
    """Return if discovery reports AES for an entry that logs in over TPAP."""
    saved = saved or {}
    return (
        saved.get("encryption_type") == DeviceEncryptionType.Tpap.value
        and saved.get("device_family") == announced.device_family.value
        and announced.encryption_type is DeviceEncryptionType.Aes
    )
