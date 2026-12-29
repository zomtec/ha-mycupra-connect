# MyCupra Connect

Read a CUPRA in Home Assistant through the official My CUPRA app, which runs on a spare Android phone and is read over ADB.

> [!WARNING]
> **Work in progress.** Reading the My CUPRA app has not been tested with a real car and phone by this project yet. It is read-only: controls are planned but do not exist for CUPRA. There is no release yet.

## Disclaimer

This is an independent community project. It is not affiliated with, endorsed by, or sponsored by CUPRA, SEAT S.A. or the Volkswagen Group. CUPRA, My CUPRA and Tavascan are trademarks of their respective owners. The icon shows the CUPRA emblem only to say which car this integration is for.

[![License](https://img.shields.io/github/license/zomtec/ha-mycupra-connect?style=flat-square)](LICENSE)
[![Home Assistant](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fzomtec%2Fha-mycupra-connect%2Fmain%2Fhacs.json&query=%24.homeassistant&label=Home%20Assistant&prefix=%E2%89%A5&color=41BDF5&style=flat-square)](https://www.home-assistant.io)

## Origin

Based on **VW Group Connect** (`vag_connect`) by **@its-me-prash** — https://github.com/its-me-prash/vwgroup-connect-ha

This repository is a modified version, forked at 5.18.0b3 and changed since December 2026. The code still contains the other brands and channels of the original, they will be removed. The [changelog](https://github.com/its-me-prash/vwgroup-connect-ha/blob/main/CHANGELOG.md) and the [contributors](https://github.com/its-me-prash/vwgroup-connect-ha/blob/main/CONTRIBUTORS.md) of the original are in its repository.

Please report problems with this version [here](https://github.com/zomtec/ha-mycupra-connect/issues), not to the original project.

## What it reads

| Value | Source in the app |
| --- | --- |
| State of charge | Overview |
| Electric range | Overview |
| Locked or unlocked | Overview |
| Ignition | Overview |

The patterns for these values come from screens of a CUPRA Born. The Tavascan is the target of this project, its screens have not been captured yet.

## Requirements

- A spare Android phone with the My CUPRA app, signed in and with the car selected. You sign in to the app yourself, the integration never asks for the password.
- The phone stays powered, reachable in the network and without a lock screen.
- ADB access to the phone. Android 11 and newer offer wireless debugging, which needs the [ADB Bridge add-on](https://github.com/its-me-prash/vwgroup-app-adb-bridge) of the original project. Older phones can be connected directly.

## Installation

Copy `custom_components/mycupra_connect` into the `custom_components` directory of your Home Assistant configuration and restart Home Assistant.

The badge above shows the oldest supported Home Assistant version.

## Set up the integration

1. Open **Settings > Devices & services > Add integration** and search for **MyCupra Connect**.
2. Choose the companion phone (ADB).
3. Select **CUPRA** and enter the address of the phone and the VIN of the car shown in the app. With the add-on, tick **Connect through the ADB Bridge add-on** and enter the address and the token of the add-on instead.
4. Accept the debugging prompt on the phone.

If the address of the phone or the token of the add-on changes later, open the menu of the entry and choose **Reconfigure**.

Leave the S-PIN empty. It is only used for locking, which does not exist for CUPRA.

## Privacy

Screens of the app contain the VIN, the location and your name. Do not attach raw screen dumps to an issue. [PRIVACY.md](https://github.com/zomtec/ha-mycupra-connect/blob/main/PRIVACY.md) describes how the integration handles data.

## Documentation

These documents come from the original project and describe the Volkswagen app unless they say otherwise.

- [Companion phone](https://github.com/zomtec/ha-mycupra-connect/blob/main/docs/COMPANION.md): connection to the phone, polling, limits, troubleshooting
- [Frequently asked questions](https://github.com/zomtec/ha-mycupra-connect/blob/main/docs/FAQ.md)

## License

[AGPL-3.0-or-later](LICENSE). See also [NOTICE](NOTICE), [NOTICE.md](NOTICE.md) and [ATTRIBUTION.md](ATTRIBUTION.md).
