#!/usr/bin/env python3
"""Handle the cue9 BQ27220 flash log for TI GPCCEDV.

The firmware stores rows in a flash partition, so the cell can drain with the
USB cable disconnected and the log survives a brownout.

Start a run, then disconnect USB:

    ./gauge-csv.py --start

After the discharge, reconnect USB and pull the file:

    ./gauge-csv.py --dump --out roomtemp_lowrate.csv

The four columns are ElapsedTime,Voltage,Current,Temperature. Time is seconds,
voltage is mV, current is mA (negative while discharging), and temperature is
degrees C from the BQ27220.
"""

from __future__ import annotations

import argparse
import glob
import os
import select
import sys
import termios
import time
import tty

HEADER = "ElapsedTime,Voltage,Current,Temperature"


def header(with_soc: bool) -> str:
    return HEADER + (",SOC\n" if with_soc else "\n")


def find_port() -> str:
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        raise SystemExit("No /dev/cu.usbmodem* port found. Is cue9 plugged in?")
    if len(ports) > 1:
        raise SystemExit(
            "More than one USB serial port found:\n  "
            + "\n  ".join(ports)
            + "\nPick one with --port."
        )
    return ports[0]


def open_port(path: str) -> int:
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError as error:
        raise SystemExit(f"Cannot open {path}: {error}") from error
    try:
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[4] = attrs[5] = termios.B115200
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except termios.error as error:
        os.close(fd)
        raise SystemExit(f"Cannot configure {path}: {error}") from error
    return fd


def send(fd: int, line: str) -> None:
    os.write(fd, (line + "\n").encode())


def wait_for(fd: int, marker: str, timeout: float) -> bool:
    deadline = time.time() + timeout
    buffer = b""
    while time.time() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if not ready:
            continue
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        buffer += chunk
        while b"\n" in buffer:
            raw, buffer = buffer.split(b"\n", 1)
            if marker in raw.decode("utf-8", "replace"):
                return True
    return False


def start(args, fd: int) -> int:
    send(fd, "CSV ON")
    if not wait_for(fd, "CSV_START", 20.0):
        print("No CSV_START. The capture did not start.", file=sys.stderr)
        return 1
    print("capture started on the device", file=sys.stderr)
    print("Disconnect USB now, then attach the discharge load.", file=sys.stderr)
    print("After the run, reconnect USB and use --dump.", file=sys.stderr)
    return 0


def dump(args, fd: int) -> int:
    send(fd, "CSV DUMP")
    out = open(args.out, "w", encoding="utf-8", buffering=1)
    out.write(header(args.soc))
    started = False
    rows = 0
    deadline = time.time() + 20.0
    buffer = b""
    try:
        while True:
            ready, _, _ = select.select([fd], [], [], 0.5)
            if not ready:
                if not started and time.time() > deadline:
                    print("No CSV_START from the dump.", file=sys.stderr)
                    return 1
                continue
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buffer += chunk
            while b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                if "CSV_START" in line:
                    started = True
                    deadline = float("inf")
                    continue
                if "CSV_END" in line:
                    print(f"wrote {rows} rows to {args.out}", file=sys.stderr)
                    return 0
                if not started:
                    continue
                marker = line.find("CSV,")
                if marker < 0:
                    continue
                fields = line[marker + 4:].split(",")
                if len(fields) < 4:
                    continue
                try:
                    elapsed = int(fields[0])
                    voltage = int(fields[1])
                    current = int(fields[2])
                    temperature = float(fields[3])
                    soc = int(fields[4]) if len(fields) > 4 else 0
                except ValueError:
                    continue
                if args.soc:
                    out.write(f"{elapsed},{voltage},{current},{temperature:.1f},{soc}\n")
                else:
                    out.write(f"{elapsed},{voltage},{current},{temperature:.1f}\n")
                rows += 1
    finally:
        out.close()


def live(args, fd: int) -> int:
    send(fd, "CSV ON")
    out = None
    rows = 0
    started = False
    buffer = b""
    try:
        while True:
            ready, _, _ = select.select([fd], [], [], 0.5)
            if not ready:
                continue
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buffer += chunk
            while b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                if "CSV_START" in line:
                    if out is not None:
                        out.close()
                    out = open(args.out, "w", encoding="utf-8", buffering=1)
                    out.write(header(args.soc))
                    started = True
                    rows = 0
                    print(f"started {args.out}", file=sys.stderr)
                    continue
                if "CSV_END" in line:
                    if not started:
                        continue
                    print(f"stopped after {rows} rows", file=sys.stderr)
                    return 0
                marker = line.find("CSV,")
                if marker < 0:
                    continue
                fields = line[marker + 4:].split(",")
                if len(fields) < 4:
                    continue
                try:
                    elapsed = int(fields[0])
                    voltage = int(fields[1])
                    current = int(fields[2])
                    temperature = float(fields[3])
                    soc = int(fields[4]) if len(fields) > 4 else 0
                except ValueError:
                    continue
                if not started:
                    out = open(args.out, "w", encoding="utf-8", buffering=1)
                    out.write(header(args.soc))
                    started = True
                    rows = 0
                if args.soc:
                    out.write(f"{elapsed},{voltage},{current},{temperature:.1f},{soc}\n")
                else:
                    out.write(f"{elapsed},{voltage},{current},{temperature:.1f}\n")
                rows += 1
                if rows % 10 == 0:
                    print(
                        f"{elapsed}s  {voltage} mV  {current:+d} mA  "
                        f"{temperature:.1f} C",
                        file=sys.stderr,
                    )
                if voltage <= args.cutoff_mv:
                    send(fd, "CSV OFF")
                    print(
                        f"cutoff {voltage} mV reached after {rows} rows",
                        file=sys.stderr,
                    )
                    return 0
    finally:
        if out is not None:
            out.close()
        send(fd, "CSV OFF")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--start", action="store_true", help="start a flash run and exit")
    mode.add_argument("--dump", action="store_true", help="dump the last flash run")
    mode.add_argument("--live", action="store_true", help="capture the live USB stream")
    parser.add_argument("--out", help="CSV file to write (required for --dump and --live)")
    parser.add_argument("--port", help="serial port; default is the first /dev/cu.usbmodem*")
    parser.add_argument(
        "--cutoff-mv",
        type=int,
        default=3500,
        help="live mode only: stop at or below this voltage (default 3500)",
    )
    parser.add_argument(
        "--soc",
        action="store_true",
        help="add the gauge SOC as a fifth column",
    )
    args = parser.parse_args()

    if (args.dump or args.live) and not args.out:
        parser.error("--out is required with --dump and --live")

    port = args.port or find_port()
    fd = open_port(port)
    try:
        if args.start:
            return start(args, fd)
        if args.dump:
            return dump(args, fd)
        return live(args, fd)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    finally:
        os.close(fd)


if __name__ == "__main__":
    raise SystemExit(main())
