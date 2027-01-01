#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=packaging/linux/arch.sh
source packaging/linux/arch.sh
version=$(python -c 'from companion import __version__; print(__version__)')
app_name=$(python -c 'from companion import APP_NAME; print(APP_NAME)')
base=t3-companion-$version-$arch
out="$PWD/dist/linux/$version/$arch"
license="$PWD/LICENSE"
project=$PWD
(cd "$out" && sha256sum -c SHA256SUMS)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
export QT_QPA_PLATFORM=offscreen APPIMAGELAUNCHER_DISABLE=1
unset PYTHONPATH
smoke() {
    echo "Testing $1"
    cmp "$license" "$(dirname "$(readlink -f "$1")")/../share/doc/t3-companion/copyright"
    python "$project/packaging/third_party.py" verify "$project/build/linux/work/T3-Companion" \
        "$(dirname "$(readlink -f "$1")")/../lib/t3-companion"
    [[ $("$1" --version) == "$app_name $version" ]]
    timeout 30 "$1" --demo-xt369p --smoke-test
    timeout 30 "$1" --demo-b50 --smoke-test
}
"$out/$base.AppImage" --appimage-extract > /dev/null
smoke "$work/squashfs-root/AppRun"

deb="$out/t3-companion_${version}-1_$deb_arch.deb"
[[ $(dpkg-deb -f "$deb" Version) == "$version-1" ]]
[[ $(dpkg-deb -f "$deb" Architecture) == "$deb_arch" ]]
dpkg-deb -x "$deb" deb
smoke "$work/deb/usr/bin/t3-companion"

rpm_file="$out/t3-companion-$version-1.$arch.rpm"
[[ $(rpm -qp --queryformat '%{VERSION}' "$rpm_file") == "$version" ]]
[[ $(rpm -qp --queryformat '%{ARCH}' "$rpm_file") == "$arch" ]]
mkdir rpm
(cd rpm && rpm2cpio "$rpm_file" | cpio --quiet -id --no-absolute-filenames)
smoke "$work/rpm/usr/bin/t3-companion"

# Install into a disposable user repository. CI needs no runtime download.
export FLATPAK_USER_DIR="$work/installation" XDG_DATA_HOME="$work/data"
id=io.github.rsipka.T3Companion
flatpak install --user --noninteractive --no-deps --no-related --bundle "$out/$base.flatpak"
location=$(flatpak info --user --show-location "$id")
[[ "$location" == "$work/installation/app/$id/$arch/stable/"* ]]
smoke "$location/files/bin/t3-companion"
if [[ ${1:-} == --sandbox ]]; then
    echo "Testing Flatpak sandbox"
    timeout 45 flatpak run --user --env=QT_QPA_PLATFORM=offscreen "$id" --smoke-test
fi
