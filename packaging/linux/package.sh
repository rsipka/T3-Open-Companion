#!/usr/bin/env bash
set -euo pipefail
umask 022
cd "$(dirname "$0")/../.."
# shellcheck source=packaging/linux/arch.sh
source packaging/linux/arch.sh
id=io.github.rsipka.T3Companion
name=t3-companion
version=$(python -c 'from companion import __version__; print(__version__)')
app_name=$(python -c 'from companion import APP_NAME; print(APP_NAME)')
base=$name-$version-$arch
mkdir -p build/linux dist/linux
work=$(mktemp -d "$PWD/build/linux/packages.XXXXXX")
trap 'rm -rf "$work"' EXIT
out="$work/out"
root="$work/native"
prefix="$root/usr"
mkdir -p "$out" "$prefix"/{bin,lib,share/applications,share/icons/hicolor/96x96/apps}
cp -a build/linux/frozen/T3-Companion "$prefix/lib/$name"
install -Dm644 LICENSE "$prefix/share/doc/$name/copyright"
cmp LICENSE "$prefix/lib/$name/LICENSE"
chmod -R go-w "$prefix/lib/$name"
cat > "$prefix/bin/$name" <<'EOF'
#!/bin/sh
exec "$(dirname "$(readlink -f "$0")")/../lib/t3-companion/T3-Companion" "$@"
EOF
chmod +x "$prefix/bin/$name"
desktop="$id.desktop"
cat > "$prefix/share/applications/$desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$app_name
Comment=Plot and record ATORCH T3, XT369P and B50 readings
Exec=$name
Icon=$id
Terminal=false
Categories=Science;Electronics;
EOF
desktop-file-validate "$prefix/share/applications/$desktop"
icon="share/icons/hicolor/96x96/apps/$id.png"
QT_QPA_PLATFORM=offscreen python - "$prefix/$icon" <<'PY'
import sys
from PySide6.QtWidgets import QApplication
from companion.theme import mark
app = QApplication([])
if not mark().pixmap(96, 96).save(sys.argv[1]):
    sys.exit("Cannot save icon")
PY

# AppImage type 2 consists of the runtime followed by the SquashFS filesystem.
runtime="$PWD/build/linux/runtime-20251108-$arch"
if [[ ! -f $runtime ]]; then
    curl -fsSL --retry 3 https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-"$arch" -o "$work/runtime"
    mv "$work/runtime" "$runtime"
fi
echo "$runtime_sha  $runtime" | sha256sum -c -
app="$work/AppDir"
mkdir "$app"
cp -al "$prefix" "$app/usr"
ln -s "usr/bin/$name" "$app/AppRun"
ln -s "usr/share/applications/$desktop" "$app/$desktop"
ln -s "usr/$icon" "$app/$id.png"
ln -s "$id.png" "$app/.DirIcon"
mksquashfs "$app" "$work/fs" -all-root -noappend -no-progress -quiet -comp zstd
cat "$runtime" "$work/fs" > "$out/$base.AppImage"
chmod +x "$out/$base.AppImage"

# The same prefix becomes /app inside the Flatpak sandbox.
flat="$work/flat"
mkdir -p "$flat/var"
cp -al "$prefix" "$flat/files"
cat > "$flat/metadata" <<EOF
[Application]
name=$id
runtime=org.freedesktop.Platform/$arch/25.08
sdk=org.freedesktop.Sdk/$arch/25.08
EOF
flatpak build-finish --command="$name" --share=network --share=ipc \
  --socket=wayland --socket=fallback-x11 --device=dri --system-talk-name=org.bluez \
  --filesystem=xdg-documents --filesystem=xdg-download "$flat"
flatpak build-export "$work/repo" "$flat" stable
flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo \
  "$work/repo" "$out/$base.flatpak" "$id" stable

mkdir "$root/DEBIAN"
cat > "$root/DEBIAN/control" <<EOF
Package: $name
Version: $version-1
Architecture: $deb_arch
Maintainer: rsipka <rsipka@users.noreply.github.com>
Section: science
Priority: optional
Installed-Size: $(du -sk "$prefix" | cut -f1)
Depends: libc6 (>= 2.39), libgl1, libegl1, libdbus-1-3, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-shape0, libxcb-xinerama0, libx11-xcb1, libfontconfig1, libglib2.0-0t64
Recommends: bluez
Description: Desktop measurement and logging for ATORCH T3, XT369P and B50 meters
EOF
dpkg-deb --root-owner-group -Zzstd --build "$root" "$out/${name}_${version}-1_$deb_arch.deb"

export T3_PREFIX="$prefix"
rpmbuild -bb --define "_tmppath $work" --define "_topdir $work/rpm" --define "_rpmdir $out" \
  --define '_rpmfilename %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}.rpm' \
  --define "app_version $version" packaging/linux/companion.spec.in
(cd "$out" && sha256sum -- *.AppImage *.deb *.flatpak *.rpm > SHA256SUMS)
mkdir -p "dist/linux/$version/$arch"
cp --preserve=mode "$out"/* "dist/linux/$version/$arch/"
