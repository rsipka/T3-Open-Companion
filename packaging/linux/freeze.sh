#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=packaging/linux/arch.sh
source packaging/linux/arch.sh
python -m PyInstaller --noconfirm --windowed --onedir --name T3-Companion \
  --distpath build/linux/frozen --workpath build/linux/work --specpath build/linux \
  --collect-submodules bleak "$PWD/companion/__main__.py"
install -m 644 LICENSE build/linux/frozen/T3-Companion/LICENSE
python packaging/third_party.py generate build/linux/work/T3-Companion build/linux/frozen/T3-Companion
QT_QPA_PLATFORM=offscreen timeout 30 build/linux/frozen/T3-Companion/T3-Companion --smoke-test
