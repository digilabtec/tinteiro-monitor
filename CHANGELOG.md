# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- The printer's identity is read from the printer (IEEE 1284 Device ID over USB or SNMP,
  mDNS record); the name shown is the reported one.
- Ink levels measured by the printer (chip or sensor) are shown as reported, from the
  `@BDC ST2` status or the Printer MIB supplies table; the estimate is used only when the
  printer reports the level as unknown.
- `data/models.toml` for the values a printer does not report, each with its source.
- Read-only checks against a real printer (`tests/test_live_printer.py`).
- Project documents: README, proposal, contributing guide, security policy, code of
  conduct, CI.
- Buttons for what the printer cannot do are disabled, with the reason in the tooltip.
- "Forget HTTPS certificate" in the Network tab.

### Security
- The Web Config is used over HTTPS with the printer's certificate pinned on first use;
  the Wi-Fi password is never sent over plain HTTP (it was before).

### Changed
- CUPS queues are found by their device URI and the USB device node by sysfs, instead of
  fixed names.
- The waste counter add-on gets the model and the counter addresses from the data file, or
  lets reinkpy detect them.
- Python 3.11 or newer is required (`tomllib`).
- Tests always run with temporary data folders (`tests/isolation.py`).

### Removed
- Model names from the code (only the old application name remains until the rename).

## [0.3.2] - 2026-12-21

Last version as part of `digilabtec/epson-l4150-toolkit` (folder `monitor/`), where the
earlier history is.
