# Frequently Asked Questions / Häufig gestellte Fragen

> Audience: end-users + first-time installers.
> Version numbers in this document are versions of the original project. This fork is based on its version 5.18.0b3.

## 🆔 Entity-ID stability across versions

MyCupra Connect follows this policy (since v1.13.0):

- **Bug fixes that change a sensor's value** but keep the same
  meaning → keep the entity_id, ship as a PATCH or MINOR.
- **Schema-changing fixes that change what a sensor REPRESENTS** →
  ship a NEW entity_id with the updated meaning, deprecate the old
  one for 2 minor versions, then remove.

This protects your dashboards and long-term statistics from breaking
when we ship semantic improvements.

### When entity_ids DO change

- A vehicle is removed and re-added (HA assigns new entity_ids if
  the old ones were already taken by something else)
- A platform is renamed in HA core (rare, but happens — e.g. the
  switch_as_sensor pattern transition)
- We explicitly call out the change in the CHANGELOG

---

## 🛡️ Read-only Mode

If you want MyCupra Connect to give you vehicle telemetry **without any
risk of accidental commands** (e.g. for guest dashboards, automations
that should never actuate), enable Read-only Mode:

1. **Settings → Devices & Services → MyCupra Connect → Configure**
2. Toggle **"Read-only Mode"** on
3. Reload the integration

In Read-only Mode (since v1.12.0 / v1.13.0):

- **No** lock, climate, charging or departure timer controls
- **No** charge target
- **The refresh buttons that only read stay**
- Service-side enforcement (since v1.13.0) — even direct service calls
  (e.g. from automations) raise `read_only_mode_active`

Sensors and binary_sensors stay enabled — full read-only telemetry.

---

## 📱 Companion (ADB) phone: the app won't navigate after it wakes

If you use the **companion phone** channel with **"wake screen to poll"**
enabled and the reads come back empty, the phone is most likely waking to its
**lock screen** rather than to the car app. The screen turns on, but the
navigator finds none of the app's controls, so every nav step aborts safely
(you'll see `nav step '...' is not on the current screen; stopping the walk
here` in the debug log). This is common on **Huawei / EMUI** and other OEMs
whose lock screen reappears on every wake.

On a **dedicated** companion phone (one you use only for this, not your daily
phone), disable the lock screen once over ADB:

```bash
adb shell locksettings set-disabled true
```

The app is then immediately navigable after each wake. The integration
deliberately does **not** try to dismiss the lock screen itself — that is too
OEM- and device-specific to do safely — so a one-time `set-disabled` on the
dedicated phone is the clean route. (#1552)

> 🇩🇪 **Nur für ein dediziertes Companion-Handy** (nicht dein Alltags-Handy):
> Wenn der Companion-Kanal mit „wake screen to poll" leere Reads liefert, wacht
> das Handy meist auf dem **Sperrbildschirm** auf statt in der Auto-App (häufig
> auf Huawei/EMUI). Sperrbildschirm einmalig per ADB deaktivieren:
> `adb shell locksettings set-disabled true` — danach ist die App nach jedem
> Wecken sofort navigierbar.

---

## 📞 How do I report a bug?

1. **Settings → Devices & Services → MyCupra Connect → ⋮ → Diagnose herunterladen**
2. The downloaded JSON has VINs masked and the position, tokens, the address
   of the phone and the names of charging locations removed. Read it before you
   post it.
3. Open an issue at
   [github.com/zomtec/ha-mycupra-connect/issues/new](https://github.com/zomtec/ha-mycupra-connect/issues/new)

---

## 🎨 Dashboards — "Add to Dashboard" doesn't show my view

Most-common HA UI stumble — you're not doing anything wrong, the
picker just hides certain dashboards. Three usual causes:

1. **Dashboard is in YAML-mode** (most common): the `Add to
   Dashboard` flow only writes to **Storage-mode** dashboards.
   Check *Settings → Dashboards* — column "Mode" shows YAML vs
   Storage. YAML dashboards need manual `entities: - sensor.foo`
   edits in the YAML file.
2. **View doesn't exist yet**: HA only lists already-created
   views. Create an empty view first (Dashboard → pencil → "+
   Add View" → save), then retry.
3. **HA 2024+ "Sections" layout view**: occasionally rejects the
   quick-add workflow. Workaround: go into the view, edit-mode,
   "+ Add Card" → pick the entity manually.

Quickest workaround if nothing helps: navigate to the view, edit
mode, "+ Add Card" → "Entities" → filter `mycupra_connect` or your
VIN-last-6 to find your sensors.

Full guide: [`docs/dashboards.md`](dashboards.md).

---

## 📚 Where to find more details

- **Dashboard troubleshooting:** `docs/dashboards.md`
- **Per-release detail of the original project:** https://github.com/its-me-prash/vwgroup-connect-ha/blob/main/CHANGELOG.md
- **GitHub Issues:** https://github.com/zomtec/ha-mycupra-connect/issues
