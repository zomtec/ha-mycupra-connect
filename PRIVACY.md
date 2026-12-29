# Privacy / Datenschutz

> Version numbers in this document are versions of the original project. This fork is based on its version 5.18.0b3.

> **Summary:** MyCupra Connect runs entirely inside your Home Assistant instance.
> It reads the screen of the My CUPRA app on your own phone. It does not sign in
> to a manufacturer account and never asks for the password of one, and it
> sends nothing to a third-party service. We do not collect telemetry, we do
> not have a server, we do not have your data.

> **Kurzfassung:** MyCupra Connect läuft komplett in deiner Home-Assistant-Instanz
> und liest den Bildschirm der My-CUPRA-App auf deinem eigenen Handy. Es meldet
> sich an keinem Herstellerkonto an, fragt nie nach dessen Passwort und sendet
> nichts an Dienste Dritter. Wir sammeln keine Telemetrie, wir haben keinen
> Server, wir haben deine Daten nicht.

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

## What removing the integration does and does not delete

Removing the config entry does **not** remove:

- the last-known vehicle snapshot in `.storage/mycupra_connect_vehicles_<entry id>`,
  which holds the VIN and the last values
- the ADB key pair in `.storage/mycupra_connect_adbkey`
- repair notices it had raised

If you want all of that gone, remove the files by hand after removing the
integration. You can also revoke the debugging
authorisation in the developer options of the phone.

---

## What you should do as a user

- **Restrict who can access your Home Assistant.** Anyone who can log in to
  your HA can see every entity from this integration, including GPS. Services
  this integration registers are not restricted to admin users.
- **Use the diagnostics export with care, and know what it does not hide.** It
  redacts credentials, tokens, the address of the phone, email addresses, the
  VIN, the position including the heading, and the names of your charging
  locations. It does **not** redact your odometer reading, recent trips or
  charging and departure times. None of those identify you directly, but
  together they describe how you use the car. Always read an export before
  sharing it.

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
  HACS.
- Reproducible release ZIPs uploaded to GitHub Releases
- Source code under the GNU AGPL v3.0-or-later, fully auditable

---

## Changes to this policy

This policy may be updated when the integration adds features that change how
data is handled. The change log of this file is the git history of `PRIVACY.md`.

---

*Last updated: 2026-12-29 — only the companion phone is offered, the cloud channels and the optional third-party services are removed.*
