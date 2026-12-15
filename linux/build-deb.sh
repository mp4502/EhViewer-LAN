#!/bin/sh
set -eu
umask 022
cd "$(dirname "$0")/.."

test -f linux/main.py || { echo "Missing linux/main.py" >&2; exit 1; }
mkdir -p build
work=$(mktemp -d /tmp/ehviewer-lan.XXXXXXXX)
trap 'rm -rf "$work"' EXIT
out=$(mktemp -d build/.ehviewer-lan.XXXXXXXX)
trap 'rm -rf "$work" "$out"' EXIT

# Stage on a Linux filesystem so file modes are preserved even on WSL.
stage="$work/package"
install -d "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/share/ehviewer-lan"
install -m 644 linux/*.py "$stage/usr/share/ehviewer-lan/"
install -Dm 644 linux/ehviewer-lan.desktop "$stage/usr/share/applications/ehviewer-lan.desktop"
install -Dm 644 fastlane/metadata/android/en-US/images/icon.png \
    "$stage/usr/share/icons/hicolor/512x512/apps/ehviewer-lan.png"
install -Dm 644 LICENSE "$stage/usr/share/doc/ehviewer-lan/copyright"

cat > "$stage/usr/bin/ehviewer-lan" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 -B /usr/share/ehviewer-lan/main.py "$@"
EOF
chmod 755 "$stage/usr/bin/ehviewer-lan"

cat > "$stage/DEBIAN/control" <<'EOF'
Package: ehviewer-lan
Version: 0.3.0
Section: graphics
Priority: optional
Architecture: all
Maintainer: EhViewer LAN contributors <noreply@example.invalid>
Depends: python3 (>= 3.9), python3-pyqt5 (>= 5.15), qt5-image-formats-plugins
Recommends: fonts-noto-cjk
Description: Desktop reader for a paired EhViewer phone
 Browse galleries and manage downloads, local favorites and saved images on the phone.
EOF

dpkg-deb -Zxz --root-owner-group --build "$stage" "$out"
mv -v "$out"/*.deb build/
