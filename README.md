# Tinteiro Monitor

Maintenance and ink levels for inkjet printers on Linux.

> Pre-alpha. *Tinteiro* is Portuguese for "inkwell". Questions about where this project
> fits are open at
> [OpenPrinting/libcupsfilters discussion #553](https://github.com/OpenPrinting/libcupsfilters/discussions/553).

A Qt desktop app for the maintenance side of inkjet printers on Linux: status and alerts,
ink levels, nozzle check, head cleaning with guidance, head alignment, CUPS queues and jobs,
Wi-Fi setup, test pages and a scan-based print quality check. It does not replace the
driver, CUPS or a Printer Application.

**No model is hard-coded.** The app reads what the printer reports about itself (IEEE 1284
Device ID over USB, SNMP or mDNS) and decides from that what it can do:

| The printer reports | The app |
|---|---|
| its name and model (`MFG`, `MDL`, `DES`) | shows that name |
| the maintenance command sets (`CMD` with `D4`/`BDC`) | offers nozzle check, cleaning, USB status |
| ink levels from a chip or sensor | shows them as reported |
| ink levels as "unknown" (ink tank printers without sensor) | estimates them from pages, page coverage, cleanings, a photo of the tanks and the user's corrections |

The few values a printer cannot report (ink yield, waste counter limits, Gutenprint model
for the alignment) are in [`src/tinteiro_monitor/data/models.toml`](src/tinteiro_monitor/data/models.toml),
keyed by the reported model, each with its source. A printer that is not listed still works;
those values are then shown as unknown.

Purpose, comparison with existing tools, coverage and roadmap:
**[docs/PROPOSAL.md](docs/PROPOSAL.md)**.

## Status

- Tested on one printer (an ink tank model without level sensor), over USB and Wi-Fi.
- Phases 0 to 3 of the roadmap are done: the name, the identity read from the printer (a unit test
  fails if a model name from `models.toml` appears in the code), ink levels from the printer when
  it measures them, the web interface over HTTPS with a pinned certificate, and buttons only for
  what the printer can do. Open questions about where this project fits are in
  [OpenPrinting/libcupsfilters discussion #553](https://github.com/OpenPrinting/libcupsfilters/discussions/553).
- The user interface is still in Brazilian Portuguese (`LEIAME.md` is the user guide);
  English as source language is phase 4.
- Testers with other inkjet printers are welcome: `tests/test_live_printer.py` runs read-only
  checks and prints nothing.

## Run

```
cd src && python3 -m tinteiro_monitor          # needs PySide6, CUPS client tools, avahi-utils
python3 -m unittest discover -s tests -v       # unit tests, no printer needed
LIVE_PRINTER=1 python3 -m unittest discover -s tests -p test_live_printer.py -v   # read-only, real printer
```

Optional: `escputil` (Gutenprint) for nozzle check, cleaning and alignment; `ghostscript` for
page coverage; SANE for the quality check. The waste counter tools use
[reinkpy](https://codeberg.org/atufi/reinkpy) (AGPL-3.0), installed separately as an add-on and
run in a separate process.

## Install

Packages are built from each release: `packaging/arch/PKGBUILD` (Arch) and
`packaging/debian/build-deb.sh` (a quick `.deb` for testers on Debian 13+ and Ubuntu 24.04+).
Flathub and Debian packages are planned. Data of the former name (`l4150-monitor`) is copied
on first start and left in place.

## Origin and license

Extracted with its history from the `monitor/` folder of
[digilabtec/epson-l4150-toolkit](https://github.com/digilabtec/epson-l4150-toolkit).
Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Parts of the code were written
with the help of an AI coding assistant; the author reviews it and tests it on real hardware.
Brand and model names appear only as the printers report them, to describe compatibility.
 A Phoenix Akili project. https://www.linkedin.com/company/phoenix-akili/
