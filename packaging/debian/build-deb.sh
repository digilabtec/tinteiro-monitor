#!/usr/bin/env bash
# Builds tinteiro-monitor_<version>-1_all.deb (pure Python; Debian 13+, Ubuntu 24.04+).
# This is a quick local package for testers, not Debian packaging (that will use
# debhelper and pybuild). Needs dpkg-deb; elsewhere run it in a container:
#   docker run --rm -v "$PWD":/src -w /src debian:trixie packaging/debian/build-deb.sh
set -euo pipefail
cd "$(dirname "$0")/../.."             # source tree root
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/tinteiro_monitor/__init__.py)
VERSION=${VERSION/.dev/\~dev}           # 0.4.0.dev0 -> 0.4.0~dev0 (sorts before 0.4.0)
PKG=tinteiro-monitor
ID=io.github.digilabtec.TinteiroMonitor
DATA=src/tinteiro_monitor/data
OUT=${OUT:-dist}
ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT

mkdir -p "$ROOT/DEBIAN" "$ROOT/usr/lib/python3/dist-packages" "$ROOT/usr/bin"
cp -r src/tinteiro_monitor "$ROOT/usr/lib/python3/dist-packages/"
find "$ROOT" -name __pycache__ -prune -exec rm -rf {} +
install -m755 packaging/$PKG.sh "$ROOT/usr/bin/$PKG"
install -Dm644 "$DATA/$ID.desktop" "$ROOT/usr/share/applications/$ID.desktop"
install -Dm644 "$DATA/$ID.metainfo.xml" "$ROOT/usr/share/metainfo/$ID.metainfo.xml"
install -Dm644 "$DATA/$ID.svg" "$ROOT/usr/share/icons/hicolor/scalable/apps/$ID.svg"
install -Dm644 "$DATA/$ID.png" "$ROOT/usr/share/icons/hicolor/128x128/apps/$ID.png"
install -Dm644 packaging/$PKG.1 "$ROOT/usr/share/man/man1/$PKG.1"
gzip -9n "$ROOT/usr/share/man/man1/$PKG.1"
install -Dm644 NOTICE "$ROOT/usr/share/doc/$PKG/NOTICE"
cat > "$ROOT/usr/share/doc/$PKG/copyright" <<EOF
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: Tinteiro Monitor
Source: https://github.com/digilabtec/tinteiro-monitor

Files: *
Copyright: 2026 André A. Prado <digilabtec.hd@gmail.com>
License: Apache-2.0
 On Debian systems the full text is in /usr/share/common-licenses/Apache-2.0.
EOF
SIZE=$(du -sk "$ROOT/usr" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION-1
Architecture: all
Maintainer: André A. Prado <digilabtec.hd@gmail.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.11), python3-pyside6.qtwidgets | python3-venv, cups-client, avahi-utils
Recommends: escputil, ghostscript, python3-pyside6.qtsvg, qt6-translations-l10n, sane-utils, python3-numpy, python3-pil, libnotify-bin
Suggests: git, python3-venv
Section: utils
Priority: optional
Homepage: https://github.com/digilabtec/tinteiro-monitor
Description: maintenance and ink levels for inkjet printers
 Status and alerts, ink levels, nozzle check, guided head cleaning, head
 alignment, print queues and jobs, Wi-Fi setup and test pages, with a tray
 icon and notifications. The printer model is read from the printer and
 only what it can do is offered; ink levels without a sensor are estimated.
EOF
mkdir -p "$OUT"
dpkg-deb --root-owner-group --build "$ROOT" "$OUT/${PKG}_${VERSION}-1_all.deb"
echo "Built: $OUT/${PKG}_${VERSION}-1_all.deb"
