#!/usr/bin/env bash
# Builds l4150-monitor_<version>-1_all.deb (pure Python, works on Debian 13+,
# Ubuntu 24.04+). Needs dpkg-deb; on other systems run it in a container:
#   docker run --rm -v "$PWD":/src -w /src debian:trixie monitor/packaging/debian/build-deb.sh
set -euo pipefail
cd "$(dirname "$0")/../.."             # monitor/
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/l4150_monitor/__init__.py)
PKG=l4150-monitor
OUT=${OUT:-dist}
ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT

mkdir -p "$ROOT/DEBIAN" "$ROOT/usr/lib/python3/dist-packages" "$ROOT/usr/bin"
cp -r src/l4150_monitor "$ROOT/usr/lib/python3/dist-packages/"
find "$ROOT" -name __pycache__ -prune -exec rm -rf {} +
install -m755 packaging/l4150-monitor.sh "$ROOT/usr/bin/l4150-monitor"
install -Dm644 src/l4150_monitor/data/l4150-monitor.desktop "$ROOT/usr/share/applications/l4150-monitor.desktop"
install -Dm644 src/l4150_monitor/data/l4150-monitor.svg "$ROOT/usr/share/icons/hicolor/scalable/apps/l4150-monitor.svg"
install -Dm644 src/l4150_monitor/data/l4150-monitor.png "$ROOT/usr/share/icons/hicolor/128x128/apps/l4150-monitor.png"
install -Dm644 ../LICENSE "$ROOT/usr/share/doc/$PKG/LICENSE"
cat > "$ROOT/usr/share/doc/$PKG/copyright" <<EOF
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: $PKG
Source: https://github.com/digilabtec/epson-l4150-toolkit

Files: *
Copyright: 2026 Andre A. Prado <digilabtec.hd@gmail.com>
License: Apache-2.0
 On Debian systems the full text is in /usr/share/common-licenses/Apache-2.0.
EOF
SIZE=$(du -sk "$ROOT/usr" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION-1
Architecture: all
Maintainer: Andre A. Prado <digilabtec.hd@gmail.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-pyside6.qtwidgets | python3-venv, cups-client, escputil, avahi-utils
Recommends: ghostscript, python3-pyside6.qtsvg, qt6-translations-l10n, printer-driver-escpr, sane-utils, python3-numpy, python3-pil, git, python3-venv, libnotify-bin
Section: utils
Priority: optional
Homepage: https://github.com/digilabtec/epson-l4150-toolkit
Description: manutenção e monitoramento da Epson L4150 / ET-2700
 Status pela rede (SNMP e Web Config) e pelo USB, teste de bicos, limpeza de
 cabeça e limpeza guiada, alinhamento da cabeça (gutenprint), contador das
 almofadas de tinta (via reinkpy, instalada à parte), contadores de páginas,
 economia de energia, Wi-Fi e Wi-Fi Direct, fila de impressão, análise de
 qualidade por scan e histórico, com ícone na bandeja e notificações.
EOF
mkdir -p "$OUT"
dpkg-deb --root-owner-group --build "$ROOT" "$OUT/${PKG}_${VERSION}-1_all.deb"
echo "Gerado: $OUT/${PKG}_${VERSION}-1_all.deb"
