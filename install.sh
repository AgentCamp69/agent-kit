#!/bin/sh
# Installs kit for the current user on any Linux distro. No root needed.
set -eu
src="${KIT_SRC:-https://raw.githubusercontent.com/AgentCamp69/agent-kit/main/kit.py}"
lib="$HOME/.local/share/agent-kit"
bin="$HOME/.local/bin"

py=
for p in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python3.9; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
        py=$(command -v "$p")
        break
    fi
done
if [ -z "$py" ]; then
    echo "kit needs Python 3.9 or newer. Install it, then run this again:"
    if command -v apt-get >/dev/null; then echo "  sudo apt install python3"
    elif command -v dnf >/dev/null; then echo "  sudo dnf install python3"
    elif command -v pacman >/dev/null; then echo "  sudo pacman -S python"
    elif command -v zypper >/dev/null; then echo "  sudo zypper install python311"
    elif command -v apk >/dev/null; then echo "  sudo apk add python3"
    elif command -v xbps-install >/dev/null; then echo "  sudo xbps-install python3"
    elif command -v emerge >/dev/null; then echo "  sudo emerge dev-lang/python"
    else echo "  (use your distro's package manager)"; fi
    exit 1
fi

mkdir -p "$lib" "$bin"
case "$src" in
    http*) if command -v curl >/dev/null 2>&1; then curl -fsSL "$src" -o "$lib/kit.py.new"
           else wget -qO "$lib/kit.py.new" "$src"; fi ;;
    *) cp "$src" "$lib/kit.py.new" ;;
esac
"$py" "$lib/kit.py.new" uuid 1 >/dev/null     # make sure it runs before replacing the old one
mv "$lib/kit.py.new" "$lib/kit.py"
rm -f "$bin/kit"
printf '#!/bin/sh\nexec "%s" "%s" "$@"\n' "$py" "$lib/kit.py" > "$bin/kit"
chmod +x "$bin/kit"

echo "Installed. Run: kit"
case ":$PATH:" in
    *":$bin:"*) ;;
    *) echo "First add this to your shell's startup file, then open a new terminal:"
       echo "  export PATH=\"\$HOME/.local/bin:\$PATH\"      (fish: fish_add_path ~/.local/bin)" ;;
esac
