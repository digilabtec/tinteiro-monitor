# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

Version 0.4.0 in preparation.

### Changed
- New name: **Tinteiro Monitor** (command `tinteiro-monitor`, application ID
  `io.github.digilabtec.TinteiroMonitor`). Settings, history, EEPROM backups and scans of
  the former `l4150-monitor` are copied on first start; the old folders stay untouched.

### Added
- AppStream metadata, a man page, and the packages install both.
- `.mailmap`, so that `git log` and `git shortlog` show one name for the author.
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

### Fixed
- The window froze when some tabs were opened: they ran external commands (`lpinfo -m`,
  which lists every installed driver, `lpstat`, `escputil`, a Python to look for the
  add-on) on the GUI thread. They now run in the background, and the slow answers are
  kept for the session. A test opens every tab and fails if a command starts on the GUI
  thread.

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
- Model names from the code.

## [0.3.2] - 2026-12-21

Last version as part of `digilabtec/epson-l4150-toolkit` (folder `monitor/`), where the
earlier history is.
