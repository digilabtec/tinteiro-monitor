# Contributing

Thank you for helping. The most useful contribution right now is a report from a printer
that has not been tested yet (see "Printer reports" below).

## Ground rules

- **No model names in the code.** Everything the printer can report is read from it
  (`core/device.py`, `core/supplies.py`). Values it cannot report go to
  `src/tinteiro_monitor/data/models.toml`, each with its source. `tests/test_device.py` fails
  if a model name from that file appears in a `.py` file.
- **Nothing that prints, cleans or writes to the printer runs without the user asking**, and
  every USB operation goes through `usb.usb_guard()` (empty CUPS queue, not printing, one
  operation at a time).
- **No personal data** in commits, issues or logs: serial numbers, MAC and IP addresses,
  Wi-Fi names and passwords. The Device ID contains the serial number (`SN:`); remove it.
- The base package uses free software only. The waste counter tools are an optional add-on
  that runs reinkpy (AGPL-3.0) in a separate process; keep it that way.

## Workflow

1. Open an issue first for anything bigger than a small fix.
2. One topic per pull request, on a branch from `main`. Keep it small enough to review.
3. Run before pushing:
   ```
   uvx ruff check src tests
   QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
   ```
   If you have a printer, also the read-only live checks (nothing is printed):
   ```
   LIVE_PRINTER=1 QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -p test_live_printer.py -v
   ```
4. Add or update tests for the behaviour you change. Say in the pull request what was tested
   on real hardware, on which printer, and what was not.
5. Update `CHANGELOG.md` (section "Unreleased").

## Commits

- English, imperative subject of at most 72 characters, a body that explains why.
  Prefixes as in the history: `feat:`, `fix:`, `docs:`, `test:`, `chore:`, `refactor:`.
- Sign off every commit (`git commit -s`), certifying the
  [Developer Certificate of Origin](https://developercertificate.org/).
- If an AI assistant helped to write the change, say so with an `Assisted-by:` trailer.
  You are still responsible for every line: review it and test it.

## Code style

- Python 3.11+, PySide6. Lint with ruff (configuration in `pyproject.toml`).
- Standard library first; new dependencies need a reason in the pull request and must be
  packaged in the major distributions.
- `core/` has no Qt widgets and can be tested without a display; `ui/` holds the windows.
- External programs are called through `core/proc.run()` with a timeout, never through a shell.

## Printer reports

Open an issue with the "Printer report" template. The read-only live checks and the
"Informações" tab give everything needed. With a report we can add the model's data to
`models.toml` and mark what works.

## License

By contributing you agree that your contribution is licensed under the Apache License 2.0.
