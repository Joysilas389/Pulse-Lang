#!/usr/bin/env sh
# Installs a `pulse` command that runs this checkout. Works on Termux, Linux and macOS.
# No pip, no internet, no dependencies: only Python 3.10+.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
if [ -n "$PREFIX" ] && [ -d "$PREFIX/bin" ] && [ -w "$PREFIX/bin" ]; then
  BIN="$PREFIX/bin"            # Termux
else
  BIN="$HOME/.local/bin"
  mkdir -p "$BIN"
fi
PY="$(command -v python3 || command -v python)"
if [ -z "$PY" ]; then
  echo "Python not found. On Termux run: pkg install python" >&2
  exit 1
fi
cat > "$BIN/pulse" <<WRAP
#!/usr/bin/env sh
PYTHONPATH="$HERE\${PYTHONPATH:+:\$PYTHONPATH}" exec "$PY" -m pulse "\$@"
WRAP
chmod +x "$BIN/pulse"
cat > "$BIN/argon" <<WRAP
#!/usr/bin/env sh
PYTHONPATH="$HERE\${PYTHONPATH:+:\$PYTHONPATH}" exec "$PY" -m pulse argon "\$@"
WRAP
chmod +x "$BIN/argon"
echo "Installed: $BIN/pulse and $BIN/argon (the Pulse IDE)"
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "Add $BIN to your PATH, e.g.: echo 'export PATH=\"$BIN:\$PATH\"' >> ~/.profile" ;;
esac
"$BIN/pulse" version
