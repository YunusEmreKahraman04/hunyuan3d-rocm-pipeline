#!/usr/bin/env bash
# Uygulama menüsüne "Hunyuan3D Üretim" kısayolu ekler (Super tuşuna basıp ara, istersen Dock'a sabitle).
# Kısayol bir terminal penceresinde arayüzü başlatır ve tarayıcıda açar; pencereyi kapatınca arayüz de kapanır.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HEDEF="$HOME/.local/share/applications/hunyuan3d-uretim.desktop"
mkdir -p "$(dirname "$HEDEF")"
cat > "$HEDEF" <<EOF
[Desktop Entry]
Type=Application
Name=Hunyuan3D Üretim
Comment=Görselden Unity'ye hazır low-poly 3D model
Exec=bash "$REPO_DIR/ui/baslat.sh"
Icon=applications-graphics
Terminal=true
Categories=Graphics;3DGraphics;
EOF
chmod +x "$HEDEF"
update-desktop-database "$(dirname "$HEDEF")" 2>/dev/null || true
echo "Kısayol eklendi: $HEDEF"
