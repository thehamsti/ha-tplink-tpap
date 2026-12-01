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

This repository is the Core integration from Home Assistant **2026.11.3**, unchanged
except that it installs python-kasa **0.12.0.post1** from
[thehamsti/python-kasa](https://github.com/thehamsti/python-kasa) (0.12.0 plus
python-kasa#1592) and ships the translation files Core builds at release time.

Because it keeps the `tplink` domain, it **replaces the built-in integration in place**:
existing config entries, devices, entity IDs, automations and dashboards keep working,
and nothing is duplicated.

## Install (HACS / Marketplace)

1. Settings → Marketplace (HACS) → ⋮ → **Custom repositories**: add
   `https://github.com/thehamsti/ha-tplink-tpap`, type **Integration**.
2. Install **TP-Link Smart Home (TPAP)** and confirm that it replaces the built-in
   `tplink` integration.
3. Restart Home Assistant. Settings → Devices & services → TP-Link Smart Home now says
   *Custom integration* and shows version 0.1.0.

## Getting a TPAP device back

1. In the Tapo or Kasa app, turn **Third-Party Compatibility** off. With it on, the HS200
   on 1.4.0 announces AES, rejects it with 1003 and gives no TPAP login settings
   ([#1](https://github.com/thehamsti/ha-tplink-tpap/issues/1) tracks signing in with it
   on). Users report the setting is account-wide, so check your other TP-Link devices
   afterwards.
2. In Home Assistant, open the TP-Link entry that says *Authentication expired* (or
   ⋮ → **Reconfigure**) and enter your TP-Link account email and password. Both are
   case-sensitive. Each device signs in once; the TPAP settings and credentials are then
   stored in its config entry.

## Updating Home Assistant

This copy is pinned to the Core 2026.11.3 integration. Core 2026.12 moves to
python-kasa 0.13.0, still without TPAP. Before a Core update, check this repository for a
matching release. Once a python-kasa release with TPAP reaches Core, uninstall this
integration and restart to go back to the built-in one.

## Development

```sh
uv venv -p 3.14 && uv pip install --group test --group lint
ruff check . && ruff format --check .
pytest
```

`tests/components/tplink` is Core's test suite, pointed at `custom_components.tplink`.
`tests/test_tpap.py` checks that stored TPAP entries reach python-kasa's `TpapTransport`.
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
