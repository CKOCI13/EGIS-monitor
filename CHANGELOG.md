# Changelog

## 0.1.0 (2026-11-15)

- First version. Reads the Egis relay state from a Cerbo GX digital input (monitor only).
- Connected / Isolated with a 2 s debounce; switch log with the 12 V / 48 V voltages and D1 state at each switch
  (from the Nomadic D1/D2 monitor); counts, hours in each state, cycling warning; 24-hour timeline.
- Read-only web page on port 8089; USB-stick installer; `--simulate` and `--monitor` modes; unit tests.
- Not yet tested on real hardware.
