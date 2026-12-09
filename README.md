# TP-Link Smart Home (TPAP)

Home Assistant's built-in **TP-Link Smart Home** (`tplink`) integration, packaged as a
custom integration that runs on a python-kasa build with **TPAP** support.

TP-Link firmware such as **HS200 1.4.0** (November 2026) moved some Kasa and Tapo devices
to TPAP, a new local login. Home Assistant 2026.11 uses python-kasa 0.12.0, which does
not speak TPAP, so these devices fail with
`TRANSPORT_UNKNOWN_CREDENTIALS_ERROR(1003)` or "Unsupported device ... encrypt_type='TPAP'"
([python-kasa#1847](https://github.com/python-kasa/python-kasa/issues/1847),
[home-assistant/core#194200](https://github.com/home-assistant/core/issues/194200)).
TPAP support exists in the unmerged
[python-kasa#1592](https://github.com/python-kasa/python-kasa/pull/1592) by
[@ZeliardM](https://github.com/ZeliardM), which users report working on HS200, EP25,
KP125M, P110 and others.

This repository is the Core integration from Home Assistant **2026.11.3**. It installs
**python-kasa-tpap** 0.12.0.post3 from [thehamsti/python-kasa](https://github.com/thehamsti/python-kasa)
(python-kasa 0.12.0 plus python-kasa#1592, packaged as the module `kasa_tpap` so it sits
next to the python-kasa that Home Assistant and other integrations install), ships the
translation files Core builds at release time,
and changes one thing: a switch that refuses AES with 1003 is signed in over TPAP, at
sign-in and when it reloads after another device's sign-in (see below).

Because it keeps the `tplink` domain, it **replaces the built-in integration in place**:
existing config entries, devices, entity IDs, automations and dashboards keep working,
and nothing is duplicated.

## Install (HACS / Marketplace)

1. Settings → Marketplace (HACS) → ⋮ → **Custom repositories**: add
   `https://github.com/thehamsti/ha-tplink-tpap`, type **Integration**.
2. Install **TP-Link Smart Home (TPAP)** and confirm that it replaces the built-in
   `tplink` integration.
3. Restart Home Assistant. Settings → Devices & services → TP-Link Smart Home now says
   *Custom integration* and shows its version.

## Getting a TPAP device back

Open the TP-Link entry that says *Authentication expired* (Settings → Devices & services,
under *Attention required*, **Reconfigure**) and enter your TP-Link account email and
password. Both are case-sensitive. One sign-in is enough: the other TP-Link devices
waiting for one reload with the same account, and each stores its TPAP settings and
credentials in its config entry.

For devices that keep the password hashed (an HS200 asks for `password_shadow`), the
entry stores only that hash after the first login, not your email and password
(python-kasa 0.12.0.post2). Home Assistant keeps credentials unencrypted in
`.storage`, so this keeps your TP-Link cloud password out of it and its backups; the
hash still lets someone on your network log in to the device itself.

**Third-Party Compatibility can stay on.** With it on, an HS200 on 1.4.0 announces AES,
refuses the AES handshake with `TRANSPORT_UNKNOWN_CREDENTIALS_ERROR(1003)` before any
login, and publishes no TPAP settings, yet accepts the account password over TPAP on its
HTTP port ([python-kasa#1592](https://github.com/python-kasa/python-kasa/pull/1592)
reports). When sign-in gets exactly that error from a `SMART.KASASWITCH`, this
integration tries once more over TPAP (`tls 0`, the announced port, account password).
Any other error is reported as before. Discovery also no longer swaps a working entry's
TPAP settings for the AES it announces while the switch is offline at boot.

## Updating Home Assistant

This copy is the Core 2026.11.3 integration and runs on Core 2026.12 as well. Up to
0.1.3 it installed its TPAP build under the python-kasa name, and Home Assistant replaced
it with PyPI's python-kasa whenever another integration upgraded that package (pytapo, used
by Tapo Controls, requires it unpinned), so the switches stopped loading after Core updates.
Since 0.1.4 it imports only `kasa_tpap`, which nothing else installs or upgrades. Once a python-kasa release with TPAP reaches Core, uninstall this
integration and restart to go back to the built-in one.

## Development

```sh
uv venv -p 3.14 && uv pip install --group test --group lint
ruff check . && ruff format --check .
pytest
```

`tests/components/tplink` is Core's test suite, pointed at `custom_components.tplink`.
`tests/test_tpap.py` covers TPAP entries reaching python-kasa's `TpapTransport` and the
sign-in retry over TPAP.
To move to a newer Core, copy `homeassistant/components/tplink` and
`tests/components/tplink` from the new tag, then reapply the commits after
"Import the tplink integration from Home Assistant Core 2026.11.3".

## Credits and license

- Integration code and tests: [Home Assistant](https://github.com/home-assistant/core)
  contributors, Apache-2.0 (see `LICENSE` and `NOTICE`).
- TPAP: [@ZeliardM](https://github.com/ZeliardM) and the
  [python-kasa](https://github.com/python-kasa/python-kasa) maintainers, GPL-3.0. python-kasa
  is installed at runtime from its own repository and is not part of this one.

Not affiliated with TP-Link or Home Assistant / Nabu Casa.
