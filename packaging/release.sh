#!/usr/bin/env bash
# Run in a directory containing this workflow's four downloaded artifacts.
set -euo pipefail
version=${1:?Expected application version}
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $GITHUB_REF_NAME == "v$version" ]] || {
    echo "Expected tag v$version" >&2
    exit 1
}
assets=()
checksums=()
verify_build() {
    local manifest="SHA256SUMS.$1" computed asset
    shift
    for asset in "$@"; do
        [[ -s $asset ]] || { echo "Missing $asset" >&2; exit 1; }
    done
    # Compare exactly, including duplicates. Never trust paths in a manifest.
    computed=$(sha256sum -- "$@")
    LC_ALL=C sort -- "$manifest" | diff -u <(printf '%s\n' "$computed" | LC_ALL=C sort) - || {
        echo "Package list or checksum mismatch in $manifest" >&2
        exit 1
    }
    assets+=("$@")
    checksums+=("$computed")
}
verify_linux() {
    local arch=$1 deb=$2
    verify_build "linux-$arch" \
        "t3-companion-$version-$arch.AppImage" \
        "t3-companion_${version}-1_$deb.deb" \
        "t3-companion-$version-1.$arch.rpm" \
        "t3-companion-$version-$arch.flatpak"
}
verify_linux x86_64 amd64
verify_linux aarch64 arm64
for arch in x64 arm64; do
    verify_build "windows-$arch" "t3-companion-$version-windows-$arch.zip"
done
printf '%s\n' "${checksums[@]}" > SHA256SUMS
# A tag moved during a build must not publish the previous commit's binaries.
target=$(gh api "repos/$GITHUB_REPOSITORY/commits/$GITHUB_REF_NAME" --jq .sha)
[[ $target == "$GITHUB_SHA" ]] || { echo "Tag target changed" >&2; exit 1; }
gh release create "$GITHUB_REF_NAME" --repo "$GITHUB_REPOSITORY" --verify-tag \
    --title "T3 Open Companion $GITHUB_REF_NAME" --generate-notes "${assets[@]}" SHA256SUMS
