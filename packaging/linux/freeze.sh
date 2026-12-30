#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ $(uname -sm) == 'Linux x86_64' ]]
python -m PyInstaller --noconfirm --windowed --onedir --name T3-Companion \
  --distpath build/linux/frozen --workpath build/linux/work --specpath build/linux \
  --collect-submodules bleak "$PWD/companion/__main__.py"
install -m 644 LICENSE build/linux/frozen/T3-Companion/LICENSE
QT_QPA_PLATFORM=offscreen timeout 30 build/linux/frozen/T3-Companion/T3-Companion --smoke-test
