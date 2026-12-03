#!/usr/bin/env sh
# Instala o Opus Cleaner só para o seu usuário (sem sudo).
#   ./install.sh            instala
#   ./install.sh --remove   desinstala
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor/256x256/apps"

if [ "$1" = "--remove" ]; then
    rm -f "$BIN/opus-cleaner" "$APPS/opus-cleaner.desktop" "$ICONS/opus-cleaner.png"
    echo "Opus Cleaner removido."
    exit 0
fi

mkdir -p "$BIN" "$APPS" "$ICONS"
install -m 755 "$DIR/OpusCleaner" "$BIN/opus-cleaner"
install -m 644 "$DIR/opus-cleaner.png" "$ICONS/opus-cleaner.png"
install -m 644 "$DIR/opus-cleaner.desktop" "$APPS/opus-cleaner.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" || true

echo "Opus Cleaner instalado. Procure por \"Opus Cleaner\" no menu de aplicativos"
echo "ou rode: opus-cleaner"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Aviso: $BIN não está no seu PATH.";; esac
