## What and why

<!-- One topic per pull request. Link the issue: "Fixes #123". -->

## How it was tested

- [ ] `uvx ruff check src tests`
- [ ] `python3 -m unittest discover -s tests -v`
- [ ] Read-only live checks on a real printer (`LIVE_PRINTER=1 ...`): model ____
- [ ] Functions that print, clean or write to the printer, tried on: ____ (or "not tried")

## Checklist

- [ ] No model names in the code (data goes to `models.toml`, with a source)
- [ ] No personal data (serial number, MAC or IP addresses, Wi-Fi names)
- [ ] `CHANGELOG.md` updated
- [ ] Commits signed off (`git commit -s`); `Assisted-by:` trailer if an AI assistant helped
