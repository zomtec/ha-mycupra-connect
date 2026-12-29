# Using MyCupra Connect with evcc

[evcc](https://evcc.io) can read the state of charge, the range and the charging status of the car from Home Assistant. evcc uses the REST API of Home Assistant for this; nothing extra runs inside this integration.

This is the read path only, meant for evcc together with a wallbox. For CUPRA the integration reads the state of charge and the range so far. The charging status appears once the app screens for charging are supported.

## 1. One-time setup in Home Assistant

1. **Enable the charge-status sensor.** The diagnostic sensor **evcc charge status** reports evcc's `A`/`B`/`C` status. It exists only for cars with charging data and is **disabled by default**: open the device page of the car, find *evcc charge status* and enable it.
2. **Create a long-lived access token.** HA profile → *Security* → *Long-lived access tokens*. It grants API access and sits in `evcc.yaml` in plain text; you can revoke it on the same page at any time.
3. **Find your entity IDs** in *Developer Tools → States*. The IDs below are examples, yours depend on the name of the car and the language of Home Assistant.

   | evcc field | Home Assistant entity | Notes |
   |---|---|---|
   | `soc` | `sensor.<car>_adb_battery_level` | % |
   | `range` | `sensor.<car>_adb_electric_range` | km |
   | `status` | `sensor.<car>_adb_evcc_charge_status` | the sensor from step 1 (A/B/C) |

## 2. The vehicle in evcc

Paste into `evcc.yaml`, replacing `<HA_URL>`, `<TOKEN>` and the entity IDs. Leave out `status` as long as the sensor does not exist for your car:

```yaml
vehicles:
  - name: mycupra
    type: custom
    title: My CUPRA
    capacity: 77            # usable battery kWh (set the value of your car)
    soc:
      source: http
      uri: <HA_URL>/api/states/sensor.<car>_adb_battery_level
      headers: { Authorization: "Bearer <TOKEN>" }
      jq: .state | tonumber
    range:
      source: http
      uri: <HA_URL>/api/states/sensor.<car>_adb_electric_range
      headers: { Authorization: "Bearer <TOKEN>" }
      jq: .state | tonumber
    status:
      source: http
      uri: <HA_URL>/api/states/sensor.<car>_adb_evcc_charge_status
      headers: { Authorization: "Bearer <TOKEN>" }
      jq: .state
```

## 3. Verify

1. `curl -s -H "Authorization: Bearer <TOKEN>" <HA_URL>/api/states/sensor.<car>_adb_battery_level` returns JSON with the state of charge.
2. Restart evcc and open its UI: the vehicle shows the same state of charge and range. Check the log of evcc for `[http]` parse errors.
3. Status: charging is `C`, not charging is `A`. The app does not show whether the cable is in, so a car that is plugged in and idle is reported as `A` and not as `B`.

If the phone cannot be read for a while, state of charge and range keep the last known value.
