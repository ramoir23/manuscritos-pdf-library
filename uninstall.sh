#!/usr/bin/env bash
# Manuscritos — desinstalação local
set -e

APP_ID="io.github.ramoir23.Manuscritos"
INSTALL_DIR="${HOME}/.local"

echo "==> Removendo Manuscritos..."

rm -f "${INSTALL_DIR}/bin/manuscritos"
rm -f "${INSTALL_DIR}/share/applications/${APP_ID}.desktop"
rm -f "${INSTALL_DIR}/share/icons/hicolor/scalable/apps/${APP_ID}.svg"
rm -f "${INSTALL_DIR}/share/metainfo/${APP_ID}.metainfo.xml"

update-desktop-database "${INSTALL_DIR}/share/applications" 2>/dev/null || true

echo "✓ Manuscritos removido."
echo "  Os dados (~/.local/share/manuscritos/) não foram removidos."
echo "  Para remover também os dados: rm -rf ~/.local/share/manuscritos"
