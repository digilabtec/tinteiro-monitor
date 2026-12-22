# Proposal: Tinteiro Monitor, maintenance and monitoring for inkjet printers on Linux

Status: proposal, 2026-12-22. Phases 0 to 3 of the roadmap are done (section 7). Written for the OpenPrinting maintainers and for distribution packagers, to
explain what the project is, why it exists, what it covers today and what still has to change before it
can be packaged. All numbers below were measured on the date above; the commands are in the last section.

## 1. Purpose

Owners of Epson inkjet printers on Linux can print (ESC/P-R driver, Gutenprint, IPP Everywhere on newer
models), but the maintenance side has no native desktop tool:

- nozzle check, head cleaning and head alignment are command-line only (`escputil`) or need the
  proprietary Epson Printer Utility, which covers few models;
- ink tank models ("ink bottle" supplies) have no level sensor, so the desktop shows nothing useful;
- there is no guidance about when a cleaning is worth it, and every cleaning sends ink to the waste pads.

The app is a Qt desktop program that puts these tasks in one window, with a tray icon, notifications,
CUPS queue and job handling, test pages, a scan-based print quality check and an ink estimate for
printers without sensors. Maintenance operations are guarded: the CUPS queue must be empty, the printer
must not be printing, only one USB operation at a time, and a warning above a daily number of cleanings.

It is not a driver and does not replace CUPS, IPP or a Printer Application. It talks to the printer only
for status and maintenance.

## 2. What already exists, and what is different

| Tool | License | What it does | Gap this project fills |
|---|---|---|---|
| [epson_print_conf](https://github.com/ircama/epson_print_conf) | EUPL-1.2 | Tk GUI and CLI; SNMP and USB (IEEE 1284.4); status decoding, cleaning, nozzle test, waste counters, large model database | not a desktop app (no tray, notifications, CUPS queues/jobs, test pages, Wi-Fi setup, ink estimate for tank models) |
| [reinkpy](https://codeberg.org/atufi/reinkpy) | AGPL-3.0 | waste counter reading and reset, model database | single task |
| `escputil` (Gutenprint) | GPL-2.0 | nozzle check, cleaning, alignment, ink levels on some models | command line only |
| Epson Printer Utility | proprietary | ink levels, nozzle check, cleaning | few models, x86 only, polls the printer constantly |
| GNOME Settings, KDE print-manager | free | supply levels reported by CUPS/IPP | no maintenance; nothing for printers without IPP or without level sensors |

The intention is to cooperate, not to duplicate: the USB transport should come from
[`epson-usb`](https://pypi.org/project/epson-usb/) (MIT), from the author of epson_print_conf, instead of
our own raw device code.

## 3. No model names in the code: the printer describes itself

The goal is that the program shows what the printer reports and decides what it can do from that, with
no brand or model hard-coded. Tested on an Epson L4150 (2016, USB and Wi-Fi):

| Source | Field | Value read |
|---|---|---|
| USB, IEEE 1284 Device ID | `MFG` / `MDL` / `CMD` | `EPSON` / `L4150 Series` / `ESCPL2,BDC,D4,D4PX,ESCPR1,END4,GENEP` |
| SNMP, Host Resources MIB | `hrDeviceDescr` | `EPSON L4150 Series` |
| SNMP, Printer MIB (RFC 3805) | `prtGeneralPrinterName` | `L4150 Series` |
| SNMP, PWG Port Monitor MIB | IEEE 1284 Device ID | same string as over USB |
| SNMP, Printer MIB supplies | description / level | `Black Ink Bottle` / `-2` (unknown) |
| SNMP, Epson `@BDC ST2` status | ink field `0x0f` | level `0x69` (105) on all four inks: no sensor |

From these the app builds a capability profile:

- display name from `DES`/`MDL`;
- Epson maintenance commands available if `MFG:EPSON` and `CMD` lists `D4` or `BDC`;
- ink levels: printers with a chip or level sensor report a real level, and the app shows it as reported
  (from `@BDC ST2`, else the Printer MIB supplies table); only when the printer reports "unknown", as ink
  tank printers without sensor do, the app estimates the level (pages, page coverage, cleanings, a photo
  of the tanks, user corrections);
- each feature shown only if the device supports it.

Note: this L4150 does not speak IPP (TCP 631 is closed), so IPP attributes cannot be the only source.

## 4. Coverage by feature

| Feature | Based on | Expected coverage | Tested |
|---|---|---|---|
| Status, alerts, page count | Printer MIB (RFC 3805) | any network printer | L4150 |
| Ink level, reported | `@BDC ST2` over SNMP, then the Printer MIB supplies table | printers with a chip or sensor | parser tested with a synthetic block; no such printer tested yet |
| Ink level, estimated | pages, page coverage, cleanings, photo, user corrections | printers that report "unknown" | L4150 |
| Nozzle check, head cleaning | `escputil -n` / `-c` (generic ESC/P2 remote commands) | Epson inkjets over USB; Gutenprint lists 595 ESC/P2 models | L4150 |
| Head alignment | `escputil -a` with a Gutenprint model | only models Gutenprint knows | not yet |
| Printer queue setup | Epson ESC/P-R driver | 804 PPDs installed here | L4150 |
| Counters, Wi-Fi, power settings | the printer's Web Config pages | varies with the firmware generation | L4150 only |
| Print quality check | scan of a printed test page (SANE) | Epson multifunction printers | L4150 |
| Waste counter reading and reset | reinkpy, run in a separate process | 1,588 model names, 1,125 with reset values | L4150 |

The biggest open point is hardware coverage: everything was tested on one printer. Before calling it
generic it needs at least one cartridge model and one newer ink tank model with IPP.

## 5. What has to change before packaging

Blocking:

1. ~~Model-specific values in 19 source files.~~ Done in phase 1: a device module reads the identity,
   CUPS queues are found by device URI, the USB node comes from sysfs, and per-model data (yields, waste
   counter addresses and limits, Gutenprint model) is in `data/models.toml`, where "unknown" is the
   default. A unit test fails if a model name from that file appears in the code.
2. The UI is Portuguese only (about 200 strings, no `tr()`). English becomes the source language and
   Brazilian Portuguese a Qt Linguist translation.
3. The name, application ID, desktop file and icon must not contain a vendor trademark. The description
   may say "for Epson inkjet printers".
4. Free dependencies only in the base package: the scan check must work with the free SANE backends
   (`epsonscan2` optional), and the waste counter reset leaves the base package and becomes a separate,
   optional add-on (it relies on keys taken from vendor software, which packagers will rightly question).

Needed for review:

5. ~~Capability-driven UI~~ done: what the printer cannot do is disabled, with the reason. Still open: Web
   Config pages of other firmware generations.
6. Security: ~~Wi-Fi credentials over HTTP~~ done: the Web Config is used over HTTPS with the certificate
   pinned on first use, and secrets are never sent over HTTP. Still open: queue creation through polkit
   (cups-pk-helper) instead of calling `pkexec lpadmin`.
7. CI (unit tests, ruff, `desktop-file-validate`, `appstreamcli validate`), an AppStream `metainfo.xml`,
   a man page and a changelog.
8. Small, reviewable changes. Parts of the code were written with an AI coding assistant; this is
   disclosed, the code is reviewed by the author and tested on real hardware.

## 6. Distribution path

There is no single place to "merge" an application into Linux distributions. The plan:

1. a standalone upstream project under a neutral name, in English, with versioned releases;
2. Flathub first (AppStream required; permissions: network, CUPS socket, USB);
3. Arch User Repository;
4. Debian through an ITP and a sponsor (base package without non-free or reset parts), then its
   derivatives;
5. at OpenPrinting, ask first where such a tool fits in the ecosystem (for example a link from the printer
   pages, or maintenance functions for a Printer Application), instead of proposing a merge.

## 7. Roadmap

| Phase | Deliverable | Done when |
|---|---|---|
| 0 | ~~neutral name; base package versus add-ons~~ done 2026-12-22: **Tinteiro Monitor**, `io.github.digilabtec.TinteiroMonitor`; the waste counter tools become a separate optional add-on | decision recorded |
| 1 | ~~dynamic identity: device module and capability profile; reported ink levels~~ done 2026-12-22 | no model name in the code (unit test); read-only live checks pass on the L4150 over USB and Wi-Fi |
| 2 | ~~generic transport~~ done 2026-12-22 without new dependencies: USB device node from sysfs, ink and status from SNMP `@BDC ST2`, USB status through `escputil`. `epson-usb` (MIT) is postponed: version 0.1.2, not packaged by any major distribution yet, and it detaches the kernel printer driver while it works | no fixed device path (unit test) |
| 3 | ~~capability-driven UI, HTTPS with pinning~~ done 2026-12-22; polkit (cups-pk-helper) for queue creation still open | buttons disabled with the reason; Web Config read over HTTPS with a pinned certificate on the tested printer |
| 4 | internationalisation | English and Brazilian Portuguese |
| 5 | packaging: AppStream, CI, Flatpak manifest, Debian packaging | validators green in CI |
| 6 | hardware matrix with volunteers (2 or 3 other models) | report per model |
| 7 | Flathub submission, Debian ITP, OpenPrinting discussion | requests open |

Testers with other Epson inkjet printers are welcome: the read-only checks in section 8 are enough for a
first report.

## 8. How the numbers were measured (2026-12-22)

| Number | Command |
|---|---|
| IEEE 1284 Device ID over USB | `cat /sys/class/usbmisc/lp*/device/ieee1284_id` |
| SNMP identity and supplies | SNMP GET of `1.3.6.1.2.1.25.3.2.1.3.1`, `1.3.6.1.2.1.43.5.1.1.16.1`, `1.3.6.1.4.1.2699.1.2.1.2.1.1.3.1`, `1.3.6.1.2.1.43.11.1.1.6.1.1`, `1.3.6.1.2.1.43.11.1.1.9.1.1` |
| Epson status | SNMP GET of `1.3.6.1.4.1.1248.1.2.2.1.1.1.4.1` (`@BDC ST2`), field `0x0f` |
| IPP not available | TCP connect to port 631 |
| HTTPS Web Config | `curl -k https://<printer>/PRESENTATION/ADVANCED/INFO_PRTINFO/TOP` → 200 |
| Gutenprint ESC/P2 models | `escputil -M \| wc -l` → 595 |
| ESC/P-R PPDs | `lpinfo -m \| grep -ic escpr` → 804 |
| reinkpy models | parsed from `reinkpy/epson.toml`: 1,588 names, 1,125 with reset values |
| Model strings in the code | before phase 1: `grep -rli 'l4150\|et-2700\|epson' monitor/src` → 19 files; after: `tests/test_device.py` (`NoModelNamesInCode`), only `__init__.py` keeps the former name, to migrate its data folders |
| Tests | `python3 -m unittest discover -s tests` → 53 pass (7 live checks skipped without a printer); `LIVE_PRINTER=1 LIVE_WASTE=1 python3 -m unittest discover -s tests -p test_live_printer.py` → 7 pass on the L4150 |
