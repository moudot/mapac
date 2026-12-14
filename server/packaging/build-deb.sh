#!/bin/sh
# Construit mapac-server_<version>_all.deb avec dpkg-deb (aucune dépendance de build hors dpkg).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$(dirname "$HERE")
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/mapac_server/__init__.py")
OUT=${1:-$SRC/..}
ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT

install -d "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/lib/python3/dist-packages/mapac_server" \
           "$ROOT/usr/lib/systemd/system" "$ROOT/etc/mapac" "$ROOT/usr/share/doc/mapac-server/examples"
install -m 0644 "$SRC"/mapac_server/*.py "$ROOT/usr/lib/python3/dist-packages/mapac_server/"
install -m 0755 "$HERE/mapac-server.bin" "$ROOT/usr/bin/mapac-server"
install -m 0755 "$HERE/mapac-admin.bin" "$ROOT/usr/bin/mapac-admin"
install -m 0644 "$HERE/mapac.service" "$ROOT/usr/lib/systemd/system/mapac.service"
install -m 0640 "$HERE/mapac.conf" "$ROOT/etc/mapac/mapac.conf"
install -m 0644 "$HERE/copyright" "$ROOT/usr/share/doc/mapac-server/copyright"
install -m 0644 "$HERE/hardening.conf" "$ROOT/usr/share/doc/mapac-server/hardening.conf"
for f in README.md README-technique.md; do
    [ -f "$SRC/$f" ] && install -m 0644 "$SRC/$f" "$ROOT/usr/share/doc/mapac-server/$f"
done
for f in "$HERE"/examples/*; do
    [ -f "$f" ] && install -m 0644 "$f" "$ROOT/usr/share/doc/mapac-server/examples/"
done
install -m 0755 "$HERE/postinst" "$HERE/prerm" "$HERE/postrm" "$ROOT/DEBIAN/"
echo /etc/mapac/mapac.conf > "$ROOT/DEBIAN/conffiles"
SIZE=$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$SIZE/" "$HERE/control" > "$ROOT/DEBIAN/control"
(cd "$ROOT" && find usr etc -type f -exec md5sum {} + | grep -v ' etc/' > DEBIAN/md5sums)
find "$ROOT" -type d -exec chmod 0755 {} +
DEB="$OUT/mapac-server_${VERSION}_all.deb"
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$DEB" >/dev/null
echo "$DEB"
