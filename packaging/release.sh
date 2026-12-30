#!/usr/bin/env bash
# Run in a directory containing this workflow's two downloaded artifacts.
set -euo pipefail
version=${1:?Expected application version}
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $GITHUB_REF_NAME == "v$version" ]] || {
    echo "Expected tag v$version" >&2
    exit 1
}
linux=(
    "t3-companion-$version-x86_64.AppImage"
    "t3-companion_${version}-1_amd64.deb"
    "t3-companion-$version-1.x86_64.rpm"
    "t3-companion-$version-x86_64.flatpak"
)
windows="t3-companion-$version-windows-x64.zip"
assets=("${linux[@]}" "$windows")
for asset in "${assets[@]}"; do
    [[ -s $asset ]] || { echo "Missing $asset" >&2; exit 1; }
done
# Hash only the expected filenames. Compare every line, including duplicates.
verify_manifest() {
    local manifest=$1 computed=$2
    LC_ALL=C sort -- "$manifest" | diff -u <(printf '%s\n' "$computed" | LC_ALL=C sort) - || {
        echo "Package list or checksum mismatch in $manifest" >&2
        exit 1
    }
}
linux_sums=$(sha256sum -- "${linux[@]}")
windows_sums=$(sha256sum -- "$windows")
verify_manifest SHA256SUMS "$linux_sums"
verify_manifest SHA256SUMS.windows "$windows_sums"
printf '%s\n' "$linux_sums" "$windows_sums" > SHA256SUMS
# A tag moved during a build must not publish the previous commit's binaries.
target=$(gh api "repos/$GITHUB_REPOSITORY/commits/$GITHUB_REF_NAME" --jq .sha)
[[ $target == "$GITHUB_SHA" ]] || { echo "Tag target changed" >&2; exit 1; }
gh release create "$GITHUB_REF_NAME" --repo "$GITHUB_REPOSITORY" --verify-tag \
    --title "T3 Open Companion $GITHUB_REF_NAME" --generate-notes "${assets[@]}" SHA256SUMS
