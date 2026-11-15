# EGIS monitor

Watch the Egis battery relay in an LTV (or any van) on a Victron Cerbo GX: when it connects the chassis batteries to the rear busbar, when it isolates them, and how often it switches.

> **Status: v0.1.0, not yet tested on real hardware.** The logic is tested; the Cerbo side needs a first run. See "Check it" below.

**Monitor only.** It reads one Cerbo digital input and never sends anything to the relay.

## What you get

- **Relay state:** Connected or Isolated, and for how long. The Cerbo's own device list also shows the input.
- **Switch log:** every switch with the time, the 12 V and 48 V voltages, and the Nomadic D1/D2 state at that moment. The D1/D2 values need the [Nomadic D1/D2 monitor](https://github.com/CKOCI13) installed.
- **Counts:** switches in the last hour, today and in total, plus hours connected and isolated.
- **Cycling warning:** more than 6 switches in an hour (adjustable) is flagged. This catches the solar / D1 / Egis loop that can make charging start and stop.
- **24-hour timeline and web page:** `http://<cerbo-ip>:8089`, read only.

## Why

In the LTV, the Egis relay sits between the two chassis AGM batteries and the rear busbar. Its DIP switches decide when it connects and isolates (for example, isolating at 12.5 V). Whether the van's 12 V loads run from the chassis batteries or from the Lithionics through the Nomadic D1 depends on it. Until now there was no way to see what it was doing.

## Parts

- 1 wire from the Egis **yellow** wire to a Cerbo **digital input**.
- 1 wire from the Cerbo digital input's **ground (−)** terminal to the van's ground (the same ground the Egis uses).
- A **1N5817 Schottky diode** (recommended, costs cents), and a spare Cerbo digital-input connector if yours is in use.

Full details and a diagram: [docs/wiring.md](docs/wiring.md).

## Wiring in short

The Egis spec sheet (XD Series Flex 2, Rev 6.3) says the yellow wire is *"External LED / Relay (Ground when Relay Closed)"*. It can sink up to 400 mA. A Cerbo digital input has a 10 kΩ pull-up to 3.3 V and is triggered by being pulled to ground. So:

```
Egis yellow ──|<|── Cerbo digital input (+)      diode: stripe (cathode) toward the Egis
Van ground  ─────── Cerbo digital input (−)
```

**Never put 12 V on a Cerbo digital input.** It can only take 5 V. If a remote LED or Egis switch panel is also wired to the yellow wire, the yellow wire can sit near 12 V while the relay is open. The diode blocks that: the Cerbo still sees "low" when the Egis grounds the wire, and nothing reaches the Cerbo when it doesn't. Measure the yellow wire with a meter (relay open, Cerbo not connected) before connecting.

## Cerbo settings

1. **Settings > Integrations > Digital I/O:** set the input you wired to **Generic I/O**. A door alarm or similar type also works.
2. Open the input from the **device list**, go to **Setup**, and name it **Egis relay**. The monitor finds it by that name.
3. Leave alarms off.

## Install

Same USB-stick method as the Nomadic monitors:

1. Run `./make-usb-installer.sh`, or download `venus-data-egis-monitor.tar.gz` from Releases.
2. Copy it to the top folder of a USB stick or SD card.
3. Put the stick in the Cerbo and restart the Cerbo. It installs itself and renames the file to `.installed`.

By SSH instead: copy `dbus-egis-monitor` to `/data/`, then run `sh /data/dbus-egis-monitor/install.sh`.

## Check it

1. Open `http://<cerbo-ip>:8089`.
2. With the van running from the chassis batteries (relay closed), the page should say **Connected**.
3. If it says **Isolated** instead, set `closed_state = 1` in `/data/dbus-egis-monitor/config.ini`, then run `svc -t /service/dbus-egis-monitor`.
4. Log: `tail -F /var/log/dbus-egis-monitor/current | tai64nlocal`

## Cycling

If the page shows the cycling warning, the relay is connecting and isolating over and over. A common cause is the relay's close voltage (DS2–DS3) sitting below the voltage the D1 or the solar lifts the busbar to. The relay isolates, the busbar rises, the relay reconnects, the chassis batteries pull it down, and the cycle repeats. The switch log's 12 V column shows the voltages where it happens, which tells you which DIP setting to change. See the Egis spec sheet's DIP chart.

## Try it without a Cerbo

`python3 dbus-egis-monitor/egis_monitor.py --simulate` runs a pretend relay. Then open `http://localhost:8089`.

Tests: `python3 -m unittest discover -s tests -v`

## Related

- Nomadic D1/D2 monitor and control for the Cerbo GX: https://github.com/CKOCI13
- Egis Mobile Electric XD Series spec sheet: from Egis (www.egismobile.com)

## License

MIT No Attribution. Use at your own risk; you are working on your van's electrical system.
