# SA818S Programmer for AllStarLink USB Dongles

`sa818-tui` is a Linux terminal application that reads and programs the NiceRF
SA818S radio module in AURSINC AllStar USB dongles. It runs in a terminal.

![The sa818-tui main screen, showing a radio's settings beside the new settings
form and the suggested AllStarLink configuration](docs/sa818-tui.svg)

*Screenshot taken with simulated radio data.*

## Contents

- [Features](#features)
- [Supported hardware](#supported-hardware)
- [Installation](#installation)
- [Usage](#usage)
- [AllStarLink configuration](#allstarlink-configuration)
- [Troubleshooting](#troubleshooting)
- [Other tools in this repository](#other-tools-in-this-repository)
- [Development](#development)
- [Credits and license](#credits-and-license)

## Features

- Detects dongles automatically and identifies each by its USB port
- Reads the settings and firmware version stored in the radio
- Programs frequencies, CTCSS or DCS tones, bandwidth and squelch
- Verifies every programming operation by reading the settings back
- Keeps your settings on screen, so several radios can be programmed alike
- Sets volume, audio filters and tail tone
- Suggests AllStarLink configuration for the selected dongle
- Shows the raw serial traffic for diagnosis

> [!IMPORTANT]
> You are responsible for operating legally. Transmit only on frequencies your
> license and local band plan permit, and identify your station as required.
> Connect a suitable antenna or dummy load before transmitting.

## Supported hardware

| Item | Details |
|---|---|
| Radio module | SA818S; developed with an SA818S-CE (400–470 MHz), firmware `SA818S_V1.1` |
| Programming interface | CH340 USB serial adapter (`1a86:7523`), 9600 baud, 8N1 |
| Audio and control interface | C-Media CM108B (`0d8c:0012`) |

Hardware testing has been limited to AURSINC dongles with this module.
SR-FRS modules use a different command format and are not supported by
`sa818-tui`; see [SR-FRS command-line tool](#sr-frs-command-line-tool).

### PROGRAM and USE modes

The orientation of the USB-C plug on the dongle selects its mode:

| Mode | The computer sees | Purpose |
|---|---|---|
| **PROGRAM** | A serial port | Reading and programming the radio |
| **USE** | A sound card | Normal operation, for example with AllStarLink |

The radio cannot be read or programmed in USE mode.

## Installation

### Requirements

- Linux
- Python 3.9 or later
- [pyserial](https://pypi.org/project/pyserial/) 3.5 or later and
  [Textual](https://textual.textualize.io/) 2.1 or later (installed
  automatically by `pipx`)

Tested on Debian 13 with Python 3.13 and Textual 2.1.2 and 8.2.8.

### Install with pipx

```bash
sudo apt install git pipx
git clone https://github.com/chevybowtie/Aursinc-AllStar-Node.git
cd Aursinc-AllStar-Node
pipx install .
```

If your shell cannot find `sa818-tui`, run `pipx ensurepath` and open a new
terminal.

To update an existing installation:

```bash
git pull
pipx install --force .
```

### Run without installing

On Debian, you can use the distribution packages and run from the repository:

```bash
sudo apt install python3-serial python3-textual
python3 -m sa818tui
```

### Serial port access

Your user account needs permission to open the serial port. On Debian and
derivatives, add it to the `dialout` group, then log out and back in:

```bash
sudo usermod -aG dialout "$USER"
```

## Usage

```bash
sa818-tui                       # detect dongles automatically
sa818-tui --port /dev/ttyUSB0   # use a specific serial port
```

### Program a radio

1. Connect the dongle in **PROGRAM** orientation. It is detected and read
   automatically.
2. Edit the values under **New settings**. An asterisk (`*`) under **On the
   radio** marks each value that differs.
3. Press **F2**. The application writes the settings, reads them back and reports
   whether they match.
4. To program another dongle identically, connect it and press **F2** again.
5. Return each dongle to **USE** orientation.

If more than one dongle is connected, choose one from the list at the top.

If you press **F2** before the application is ready, for example while it is
still reading a newly connected radio, nothing is written and the status line
tells you to press it again. Problems with a write stay on screen until your next
action.

### Keys

| Key | Action |
|---|---|
| **F2** | Program the radio |
| **F5** | Read the radio |
| **F10** | Quit, after any write in progress has finished |

### Radio settings

| Setting | Accepted values |
|---|---|
| RX and TX frequency | 134–174 MHz or 400–470 MHz, in 12.5 kHz steps. The module's own band limits also apply. |
| RX and TX tone | None, 38 CTCSS tones, or 83 DCS codes (normal or inverted) |
| Bandwidth | 12.5 kHz (narrow) or 25 kHz (wide) |
| Squelch | 0 (open) to 8 |

### Audio settings

| Setting | Values |
|---|---|
| Volume | 1 to 8 |
| Pre/de-emphasis, high-pass and low-pass filters | On or Off |
| Tail tone | On or Off |

These settings **cannot be read back**, so the values on screen do not reflect
the radio's current state. Each is sent only when you press its button. **Set
filters** sends all three filter choices together.

### Previous settings

Each time you program a radio successfully, its previous settings are recorded in
**Serial log**. The log is discarded when you quit.

## AllStarLink configuration

In USE mode the dongle serves as the radio interface for an
[AllStarLink](https://allstarlink.github.io/) node. The node software runs on the
computer, not on the dongle.

The **AllStarLink settings** section of the application shows suggested values
for the dongle last selected. The following example is for a dongle on USB port
`3-1` and node number `1999`.

`simpleusb.conf`:

```ini
[1999](node-main)
devstr = 3-1:1.0
hdwtype = 0
eeprom = 0
carrierfrom = usbinvert
ctcssfrom = no
invertptt = no
rxboost = no
deemphasis = no
preemphasis = no
plfilter = yes
```

`rpt.conf`:

```ini
[1999](node-main)
rxchannel = SimpleUSB/1999
duplex = 1
```

- Replace `1999` with your node number.
- `devstr` identifies the USB port. Keep the dongle in the same port, or update
  the value if you move it.
- `deemphasis` and `preemphasis` assume the radio's emphasis filter is on.
- Set audio levels with `simpleusb-tune-menu`.

Receive detection (`carrierfrom`), tone filtering by the radio (`ctcssfrom`) and
transmit keying (`hdwtype`, `invertptt`) have been verified on one dongle. The
remaining values are starting points that have not been tested with a running
AllStarLink node.

See the AllStarLink documentation for
[installation](https://allstarlink.github.io/install/debian/install/) and
[`simpleusb.conf`](https://allstarlink.github.io/config/simpleusb_conf/).

## Troubleshooting

| Symptom | What to check |
|---|---|
| "No dongle in PROGRAM mode found" | Flip the USB-C plug. In PROGRAM mode, `lsusb` lists `1a86:7523`. |
| "Cannot open" the port: permission denied | Confirm that your user has [serial port access](#serial-port-access). |
| "Cannot open" the port: busy or locked | Close any other program using the serial port. |
| "The radio ... is not responding" | Confirm PROGRAM mode, reconnect the dongle and press **F5**. |
| **F10** opens a terminal menu | Your terminal is using the key. Disable that shortcut in its preferences. |

## Other tools in this repository

These tools come from the upstream project.

### SR-FRS command-line tool

`srfrs.py` programs **SR-FRS** modules. It requires pyserial.

```bash
python3 srfrs.py --port /dev/ttyUSB0 version
python3 srfrs.py --port /dev/ttyUSB0 radio --frequency 438.500 --offset -5
python3 srfrs.py --port /dev/ttyUSB0 volume --level 5
python3 srfrs.py radio --help
```

> [!WARNING]
> `srfrs.py` always selects wide bandwidth. It also sends `1` as the final
> programming field, which the
> [SR-FRS specification](SR_FRS_1WU%20%20%28UHF%29%20walkie%20talkie%20transceiver%20%26%20data%20transfer%20%20module%20%20spec.%20V106.pdf)
> defines as enabling transmit busy lock.

### Windows programming tool

[`SA818_SR110_Tools.zip`](SA818_SR110_Tools.zip) contains a prebuilt Windows
x64 program for SA818, SR110 and SR-FRS modules. It requires the CH340 USB
driver. Its source code is not included in this repository.

## Development

Run the tests from the repository root. They require `pyserial` and `textual`,
but no radio hardware.

```bash
python3 -m unittest discover tests
```

Check code style with [Ruff](https://docs.astral.sh/ruff/):

```bash
ruff check
```

| Path | Contents |
|---|---|
| `sa818tui/app.py` | Terminal user interface |
| `sa818tui/protocol.py` | SA818S serial protocol and validation |
| `sa818tui/ports.py` | Dongle detection |
| `sa818tui/jobs.py` | Tasks performed on a connected radio |
| `sa818tui/display.py` | Formatting of settings |
| `sa818tui/allstar.py` | Suggested AllStarLink configuration |
| `tests/` | Unit tests and a simulated radio |

### References

- [NiceRF SA818S datasheet, V1.3](https://atta.szlcsc.com/upload/public/pdf/source/20231208/F2554A1B630832D89CB7DAA4AD683607.pdf)
  (in Chinese)
- [AllStarLink `app_rpt` source](https://github.com/AllStarLink/app_rpt)

## Credits and license

This repository is a fork of
[jumbo5566/SRFRS](https://github.com/jumbo5566/SRFRS). `srfrs.py` was written by
Fred (W6BSD) for the SR-FRS module by BG7IYN.

Distributed under the BSD 2-Clause License. See [`LICENSE`](LICENSE).

This is an independent project, not affiliated with or endorsed by AURSINC,
NiceRF or AllStarLink.
