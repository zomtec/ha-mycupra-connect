# Dashboard Guide — MyCupra Connect entities in Home Assistant Lovelace

> Audience: end-users who already have MyCupra Connect installed and want
> to surface the entities on a Lovelace dashboard. Covers the most
> frequent "Add to Dashboard does nothing" troubleshooting.

---

## 🎯 Quick start — add an entity to an existing view

If you just want to drop a sensor onto a card you already have:

1. Open the view you want
2. Click the **pencil** (Edit Dashboard) in the top-right corner
3. Click **+ Add Card** → pick the card type (Entities, Glance,
   Gauge, Sensor)
4. Search for your entity by VIN (last 6 chars) or
   `mycupra_connect` substring

If you went via **Settings → Devices → MyCupra Connect → \[entity\] →
Add to Dashboard** instead and your target view didn't appear, see
the next section.

---

## ❓ "Add to Dashboard" doesn't show my view

`Add to Dashboard` is a Home Assistant feature that opens a picker
listing all eligible dashboards + views. There are three common
reasons your existing view doesn't appear:

### Reason 1 — Dashboard is YAML-mode (most common)

`Add to Dashboard` only writes into **Storage-mode** dashboards
(UI-editable). If your dashboard is maintained via
`configuration.yaml` or `dashboards/*.yaml` files, HA cannot inject
new cards into it — the picker hides those dashboards.

**Check:**
- *Settings → Dashboards*
- Look at the **Mode** column for your dashboard
- `Storage` = UI-editable → will appear in the picker
- `YAML` = manual file-based → will NOT appear

**Workaround for YAML dashboards:** add the entity reference
manually to the YAML file. Example for an Entities card:

```yaml
type: entities
entities:
  - sensor.tavascan_adb_battery_level
  - sensor.tavascan_adb_electric_range
  - sensor.tavascan_adb_charging_status
```

### Reason 2 — The target view doesn't exist yet

HA's picker only lists **already-created** views. If you see your
dashboard but no sub-views, you need to create the empty view first:

1. Open the dashboard
2. Click the **pencil** (Edit) top-right
3. Click **+ Add View** (the `+` tab next to your existing views)
4. Save the empty view
5. Re-try **Add to Dashboard** — the new view will now appear

### Reason 3 — View uses the new "Sections" layout (HA 2024+)

The newer Sections layout sometimes refuses cards added via the
quick-workflow. Workaround:

1. Navigate to the view
2. Edit Mode (pencil top-right) → **+ Add Card**
3. Select the entity manually from the picker

---

## 🧱 Other 3rd-party cards that work with MyCupra Connect

Generic cards work with the entities, for example:

- **[Ultra-Vehicle-Card](https://github.com/WJDDesigns/Ultra-Vehicle-Card)** —
  full-featured visual dashboard card
- **[vehicle-info-card](https://github.com/ngocjohn/vehicle-info-card)** —
  Mercedes-MBUX-style layout
- **[Mushroom](https://github.com/piitaya/lovelace-mushroom)** —
  template cards for compact mobile-friendly tiles
- **[card-mod](https://github.com/thomasloven/lovelace-card-mod)** —
  style any other card with custom CSS
- **[button-card](https://github.com/custom-cards/button-card)** —
  custom action buttons (for example Start Climate)

---

## 🔍 Finding the entity IDs you want

MyCupra Connect entity-IDs follow the pattern:

```
<platform>.<car>_adb_<entity name>
```

Examples (for a vehicle named "Tavascan"):

```
sensor.tavascan_adb_battery_level
sensor.tavascan_adb_electric_range
sensor.tavascan_adb_charging_status
binary_sensor.tavascan_adb_doors_locked
device_tracker.tavascan_adb_location
climate.tavascan_adb_climate_control
```

**Quickest way to discover them:**

1. *Developer Tools → States* (left sidebar bottom)
2. Filter: `mycupra_connect` (or your model name / VIN-last-6)
3. Copy the `entity_id` column

---

## 🆘 Still stuck?

- Check [`docs/FAQ.md`](FAQ.md) for general installation +
  configuration questions
- Open an [Issue](https://github.com/zomtec/ha-mycupra-connect/issues)
  with the **HA version**, **integration version**, and your
  **dashboard mode** (Storage / YAML) — saves a back-and-forth round

---

*Last updated: 2026-12-29*
