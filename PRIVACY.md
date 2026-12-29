# Privacy / Datenschutz

> Version numbers in this document are versions of the original project. This fork is based on its version 5.18.0b3.

> **Summary:** MyCupra Connect runs entirely inside your Home Assistant instance.
> It reads the screen of the My CUPRA app on your own phone. It does not sign in
> to a manufacturer account and never asks for the password of one. Every
> third-party service is **off until you switch it on**. We do not collect
> telemetry, we do not have a server, we do not have your data.

> **Kurzfassung:** MyCupra Connect läuft komplett in deiner Home-Assistant-Instanz
> und liest den Bildschirm der My-CUPRA-App auf deinem eigenen Handy. Es meldet
> sich an keinem Herstellerkonto an und fragt nie nach dessen Passwort. Jeder
> Dienst eines Dritten ist **ausgeschaltet, bis du ihn einschaltest**. Wir sammeln
> keine Telemetrie, wir haben keinen Server, wir haben deine Daten nicht.

---

## What data the integration handles

| Data | Where it goes | Stored where |
|---|---|---|
| Address of the phone or the add-on, add-on or agent token | Only between your phone or add-on and your HA | HA config entry, as plain text |
| ADB key | Your phone, to authorise HA | `.storage/mycupra_connect_adbkey` |
| Phone screen content | Only between your phone and your HA | Not persisted |
| Vehicle data (charge level, range, lock, …) | HA | HA recorder (your database) and the last-known snapshot in `.storage` |
| VIN | HA | HA config entry and device registry, last-known snapshot |

The My CUPRA app on the phone talks to CUPRA on its own, under the terms of the app.

**Nothing in this list goes to the maintainer.** There are no analytics.

---

## Optional third-party services

Every row is **OFF by default**. None of it happens unless you turn it on in
HA → MyCupra Connect → Configure.

| Feature | Goes to | Default | What is sent |
|---|---|---|---|
| Reverse geocoding (parking address) | `nominatim.openstreetmap.org` (OpenStreetMap) | **OFF** | The vehicle coordinate rounded to 3 decimals (~110 m), plus a `User-Agent` naming the integration. Results are cached per cell, so the same parking spot is not re-queried. **Up to and including 5.2.3b1 this was not true:** the rounding reached only the cache key and the request carried the full-precision coordinate. Fixed as of 5.2.3. |
| ABRP telemetry | `api.iternio.com` (A Better Route Planner) | **OFF** | Only when your own automation calls the `mycupra_connect.abrp_send` service — there is no automatic feed. Then: time, state of charge, charging and parked flags, position, heading, battery capacity and temperature, outside temperature, estimated range and odometer, under the ABRP token you supply. Speed is never sent. |
| Spritmonitor.de charging log | `api.spritmonitor.de` (Spritmonitor.de) | **OFF** | Only for the cars you choose a Spritmonitor vehicle for, once per finished charging session, under the API token you supply: date, odometer, energy in kWh, charge level at the end, charging duration and AC/DC. No location and no VIN; the entry's key is a salted hash. |

---

## What removing the integration does and does not delete

Removing the config entry does **not** remove:

- the last-known vehicle snapshot in `.storage/mycupra_connect_vehicles_<entry id>`,
  which holds the VIN and the last values
- the ADB key pair in `.storage/mycupra_connect_adbkey`
- any `utility_meter` helpers the integration created for you
- repair notices it had raised

If you want all of that gone, remove the files by hand after removing the
integration and delete the helpers in HA. You can also revoke the debugging
authorisation in the developer options of the phone.

---

## What you should do as a user

- **Restrict who can access your Home Assistant.** Anyone who can log in to
  your HA can see every entity from this integration, including GPS. Services
  this integration registers are not restricted to admin users.
- **Use the diagnostics export with care, and know what it does not hide.** It
  redacts credentials, S-PIN, tokens, email address, the VIN, licence plate,
  nickname, parking address, image URLs and GPS coordinates. It does **not**
  redact your odometer reading, recent trips, charging history including
  station names and addresses, your preferred workshop's name, address, phone
  and coordinates, the driver score, or the heading. None of those identify you
  directly, but together they describe where you drive. Always read an export
  before sharing it. A GPS-precision defect on two report surfaces
  ([#1378](https://github.com/its-me-prash/vwgroup-connect-ha/issues/1378)) is
  fixed **as of 5.2.3**, so an export made with **5.2.3b1 or earlier can still
  contain a precise coordinate** — including one you have already attached to
  an issue. Deleting the comment does not remove the attached file; ask for it
  to be removed if that matters to you.

---

## EU / GDPR (DSGVO) considerations

MyCupra Connect itself is **not a data processor under Article 28 GDPR**
because it does not run on a service we operate. It runs on your Home Assistant
instance, owned and controlled by you, the data subject.

The maintainer of this project does not collect, store, transmit or process any
personal data of users.

---

## EU Cyber Resilience Act (CRA)

MyCupra Connect is a community-maintained, non-commercial open-source
integration. It is not "commercial software" under the CRA, but the maintainer
voluntarily follows CRA-aligned practices:

- No telemetry to the maintainer, no analytics, no remote update channel beyond
  HACS. (The optional ABRP feed above is telemetry you send to a service of your
  choosing, under your own token — it never reaches us.)
- Reproducible release ZIPs uploaded to GitHub Releases
- Source code under the GNU AGPL v3.0-or-later, fully auditable

---

## Changes to this policy

This policy may be updated when the integration adds features that change how
data is handled. The change log of this file is the git history of `PRIVACY.md`.

---

*Last updated: 2026-12-29 — only the companion phone is offered, the descriptions of the cloud channels are removed.*
