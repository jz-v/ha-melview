# Home Assistant - Mitsubishi Electric Wi-Fi Control

<p align="left">
  <img src="https://github.com/jz-v/ha-melview/blob/master/logo.png" alt="Mitsubishi Electric Logo" height="75" align="middle" />
  <img src="https://github.com/jz-v/ha-melview/blob/master/adapter.png" alt="Adapter" height="192" align="middle" />
</p>

## General
Home Assistant integration for [AU/NZ Mitsubishi Electric Air Conditioners with a Wi-Fi adapter](https://www.mitsubishielectric.com.au/product/wi-fi-controller/).

Features:
 - fast (local) commands
 - zone control support (for ducted systems)
 - zone temperature and humidity sensors (zone controllers that report them)
 - vertical and horizontal air direction, as the climate entity's swing modes (units with adjustable vanes)
 - standby/preheating detection
 - room temperature sensor entity
 - Lossnay ERV support (experimental, see below)

Note: this integration will only work for units in Australia and New Zealand.

## Installation
Requires Home Assistant 2025.8 or newer. Please completely remove any existing custom components for melview prior to installing this one.

1. Click this button to open the repository in your Home Assistant:

   [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jz-v&repository=ha-melview&category=integration)

   On Home Assistant 2026.11 or newer this opens the built-in Marketplace (**Settings → Marketplace**). On older versions it opens HACS, which has to be [installed](https://hacs.xyz) first.
2. Install the integration (in HACS the button is **Download**).
3. If you installed with HACS, restart Home Assistant. The Marketplace does not need a restart for a first install.
4. Click this button to add the integration:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=melview)

## Configuration
Setup asks for:
 - **Email** and **Password**: your Mitsubishi Electric Wi-Fi Control app login.
 - **Local commands (faster)**: also send commands to the adapter over LAN, see [About 'local commands'](#about-local-commands). Default: on.

Local commands can be changed later under **Settings → Devices & services → Mitsubishi Electric Wi-Fi Control → Configure**. Changes apply as soon as they are saved.

Each unit gets a room temperature sensor (and the [Lossnay sensors](#lossnay-support)). To hide one you don't need, disable it on its entity settings page.

## Compatible devices
This integration is intended to work with any AU/NZ region Wi-Fi adapter connecting to the melview API:
 - MAC-568IF-E
 - MAC-578IF-E
 - MAC-588IF-E.

Personally tested on the following combination:
 - PEA-M140HAA ducted air conditioning unit
 - MAC-568IF-E Wi-Fi adapter.


## About 'local commands'
These Wi-Fi adapters require an internet connection, however, it is possible for commands to be 'pushed' locally over LAN:
 - First, command is sent to the melview server, requesting a local command key
 - Response received with local command key
 - Local command key is sent to the adapter via LAN.

In practice, this is still much quicker than waiting up to 30 seconds for the adapter to check in with the melview server to receive commands.

For truly local control, these adapters are also compatible with the ECHONETLite protocol, which has a [very well maintained HACS integration](https://github.com/scottyphillips/echonetlite_homeassistant). However, the ECHONETLite protocol does not support zones, nor 0.5 deg temperature steps.

## Lossnay support
Lossnay ERV units with Wi-Fi Control can now be added as a unique device.
Devices include a **fan entity** with adjustable speed and presets, as well as additional sensors for:  
- Fresh Air (outdoor air temperature)  
- Pre-warmed (supply air temperature after heat recovery)  
- Stale Air (exhaust air temperature)  
- Core Efficiency.

Support is experimental due to limited testing. If you encounter a problem please [report an issue](#reporting-issues).

## Reporting issues
Always attach a diagnostics download to a [new issue](https://github.com/jz-v/ha-melview/issues/new):
1. **Settings → Devices & services → Mitsubishi Electric Wi-Fi Control**, open the **⋮** menu and choose **Download diagnostics**. For a problem with one unit, use **Download diagnostics** on that unit's device page instead.
2. Attach the downloaded file to the issue. Your email, password and zone names are left out automatically; unit names, unit IDs and the unit's local IP address are included.

If the problem is an error or unexpected behaviour, also include debug logs: from the same **⋮** menu choose **Enable debug logging**, reproduce the problem, then choose **Disable debug logging** and attach the file that downloads. Debug logs leave out your password and name, but can include your email address and unit and zone names; remove as you see fit.

## Removal
On Home Assistant 2026.11 or newer:
1. **Settings → Marketplace**, open **Mitsubishi Electric Wi-Fi Control**, open the **⋮** menu and choose **Uninstall**.
2. Choose **Delete and uninstall**. This deletes the setup, with its devices and entities, and removes the files.
3. If a repair under **Settings → System → Repairs** asks you to restart, restart Home Assistant.

On older versions:
1. **Settings → Devices & services → Mitsubishi Electric Wi-Fi Control**, open the **⋮** menu and choose **Delete**.
2. To remove the files as well, open HACS, find **Mitsubishi Electric Wi-Fi Control**, open the **⋮** menu and choose **Remove**, then restart Home Assistant.

## Attributions
 - Forked from https://github.com/haggis663/ha-melview (WTFPL licensed)
 - Original repository https://github.com/zacharyrs/ha-melview (WTFPL licensed)
 - Original reverse-engineering of melview API via https://github.com/NovaGL/diy-melview

## License
This project is licensed under the MIT License.

