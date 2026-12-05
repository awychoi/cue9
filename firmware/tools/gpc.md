# GPCCEDV capture

TI builds the CEDV coefficients from six discharge logs, not from a capacity
number. This is the capture side. The coefficients come from the GPCCEDV tool.

## Runs

| File | Temperature | Current |
|---|---|---|
| `lowtemp_lowrate.csv` | 0 °C | 220 mA (0.2C) |
| `lowtemp_highrate.csv` | 0 °C | 550 mA (0.5C) |
| `roomtemp_lowrate.csv` | 25 °C | 220 mA |
| `roomtemp_highrate.csv` | 25 °C | 550 mA |
| `hightemp_lowrate.csv` | 50 °C | 220 mA |
| `hightemp_highrate.csv` | 50 °C | 550 mA |

## Before each run

1. Charge at room temperature to 4.2 V. Do not charge at 0 °C or 50 °C.
2. Put the cell in the chamber and let it settle for at least 1 hour.
3. Use a constant-current load. Do not use cue9's own load: the screen and
   Wi-Fi make it swing between about 70 and 140 mA. Keep the display state
   fixed if the ESP32's own draw is included.

## Capture

The firmware stores the log in a 512 KB flash partition. USB is only needed to
start and dump the run, so the cell can drain untethered.

```sh
./firmware/tools/gauge-csv.py --start
```

`--start` erases the previous log, starts the capture, and exits. Disconnect
USB, attach the load, and let it discharge. The log survives a reset or
brownout.

Check the first few rows before walking away: current must be flat and
negative, and the temperature must be steady.

After the run, reconnect USB and pull the log:

```sh
./firmware/tools/gauge-csv.py --dump --out roomtemp_lowrate.csv
```

The dump is fast. It does not need the load connected, and it does not start a
new run. Do not start the next run until the current file is dumped.

The columns are:

```text
ElapsedTime,Voltage,Current,Temperature
```

Current is negative while discharging. Temperature is the BQ27220's own
sensor, not a cell thermocouple. Keep the sensor's placement consistent across
all six runs.

## After the six runs

Upload the six CSVs and a `config.txt` to the TI GPCCEDV tool. Use one cell and
the last voltage from each log as `CellTermV` (typically 3.4 to 3.5 V). The
tool returns the CEDV coefficients. Send them back and I will write them to the
gauge.
