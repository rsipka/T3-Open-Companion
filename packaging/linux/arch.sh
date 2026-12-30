#!/usr/bin/env bash
# Native builds only. Debian and the kernel use different architecture names.
arch=$(uname -m)
case "$arch" in
    x86_64)
        deb_arch=amd64
        runtime_sha=2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d
        ;;
    aarch64)
        deb_arch=arm64
        runtime_sha=00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444
        ;;
    *) echo "Unsupported Linux architecture: $arch" >&2; exit 1 ;;
esac
[[ $(uname -s) == Linux && $(dpkg --print-architecture) == "$deb_arch" &&
   ${EXPECTED_ARCH:-$arch} == "$arch" ]] || {
    echo "Expected a native Linux build matching $arch" >&2
    exit 1
}
export arch deb_arch runtime_sha
