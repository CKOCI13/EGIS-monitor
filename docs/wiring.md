# Wiring the Egis relay to a Cerbo GX digital input

## Egis wires (XD Series Flex 2 spec sheet, Rev 6.3, Fig 1)

| Wire | Function | Used here |
| --- | --- | --- |
| Black | Ground return, fused at 7.5–10 A | Shared ground reference |
| Red | Remote control: +V forces on, ground or float = off/auto (depends on wiring option) | No |
| Brown | Momentary ON (+V up to 3 s) / start isolation input | No |
| Green | Momentary OFF (+V up to 1 s) / start isolation input | No |
| **Yellow** | **External LED / relay output: grounded while the relay is closed** (max 400 mA) | **Yes** |

The marine-style Egis remote switch panels use these same wires. Brown/green are the buttons; yellow drives the panel's LED. If your van has such a panel, the yellow wire already has an LED on it from +12 V. Use the diode below.

## Connection

```
                    1N5817
Egis YELLOW  ───────|<|──────── Cerbo digital input  (+ / signal pin)
                  stripe
                 (cathode)
                 toward Egis

Van ground   ────────────────── Cerbo digital input  (− / ground pin)
(same ground as Egis black)
```

- **Relay closed:** the Egis grounds the yellow wire. The diode conducts and the Cerbo input is pulled low (about 0.3 V).
- **Relay open:** the yellow wire floats, or sits near 12 V if an LED is on it. The diode blocks, and the Cerbo's own pull-up holds the input at 3.3 V.

Without the diode, a floating yellow wire also works. But any 12 V on it would reach the Cerbo, whose inputs are rated for 5 V maximum.

## Before connecting

1. With the Cerbo **not** connected, measure the yellow wire to ground with the relay closed (should be about 0 V) and open (floating or up to 12 V).
2. Check that the Cerbo and the Egis share the same ground. In the LTV both go to chassis ground.
3. Keep the wire short or twisted with its ground. The Cerbo inputs use a weak pull-up and can pick up noise on long runs.

## Not covered (yet)

- **Controlling the relay** (forcing it on/off from a Cerbo relay through the red wire). This is possible, but it changes how the van behaves, so it's left for a later, separate step.
- **Start isolation** (brown/green inputs used as isolation lines).
