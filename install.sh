#!/usr/bin/env bash
# Manuscritos — instalação local (sem Flatpak)
# Requer: Python 3.10+, GTK4, libadwaita, PyMuPDF
# Uso: bash install.sh

set -e

APP_ID="io.github.ramoir23.Manuscritos"
INSTALL_DIR="${HOME}/.local"

echo "==> Instalando Manuscritos..."

# Dependência Python
if ! python3 -c "import fitz" 2>/dev/null; then
  echo "==> Instalando PyMuPDF..."
  pip3 install --user PyMuPDF
fi

# Copia o executável
mkdir -p "${INSTALL_DIR}/bin"
install -Dm755 src/main.py "${INSTALL_DIR}/bin/manuscritos"

# .desktop
mkdir -p "${INSTALL_DIR}/share/applications"
install -Dm644 data/${APP_ID}.desktop \
  "${INSTALL_DIR}/share/applications/${APP_ID}.desktop"

# Ícone SVG
mkdir -p "${INSTALL_DIR}/share/icons/hicolor/scalable/apps"
install -Dm644 "data/icons/hicolor/scalable/apps/${APP_ID}.svg" \
  "${INSTALL_DIR}/share/icons/hicolor/scalable/apps/${APP_ID}.svg"

# Metainfo
mkdir -p "${INSTALL_DIR}/share/metainfo"
install -Dm644 data/${APP_ID}.metainfo.xml \
  "${INSTALL_DIR}/share/metainfo/${APP_ID}.metainfo.xml"

# Atualiza cache de ícones
gtk-update-icon-cache "${INSTALL_DIR}/share/icons/hicolor" 2>/dev/null || true
update-desktop-database "${INSTALL_DIR}/share/applications" 2>/dev/null || true

echo ""
echo "✓ Manuscritos instalado com sucesso!"
echo "  Execute: manuscritos"
echo "  Ou procure 'Manuscritos' no launcher do seu DE."
