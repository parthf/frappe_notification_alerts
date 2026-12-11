#!/usr/bin/env bash
# One command to build and run the desktop companion on Ubuntu/Debian.
# Installs only what is missing, so it is safe to run again.
#
#   ./scripts/bootstrap.sh          set up, then run the app against your ERPNext site
#   ./scripts/bootstrap.sh mock     set up, then run the app with the mock site (no ERPNext)
#   ./scripts/bootstrap.sh build    set up, then build the .deb / .AppImage installers
#
# Staff never need this: they install the prebuilt .deb/.exe/.dmg.
set -euo pipefail
cd "$(dirname "$0")/.."

step() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }

APT_PACKAGES=(libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev
	libssl-dev build-essential curl file pkg-config)

missing=()
for pkg in "${APT_PACKAGES[@]}"; do
	dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" || missing+=("$pkg")
done
if ((${#missing[@]})); then
	step "Installing system libraries (asks for your password once): ${missing[*]}"
	sudo apt-get update -qq
	sudo apt-get install -y "${missing[@]}"
else
	step "System libraries already installed"
fi

# shellcheck disable=SC1091
[ -f "$HOME/.cargo/env" ] && source "$HOME/.cargo/env"
if ! command -v cargo >/dev/null; then
	step "Installing Rust (into ~/.cargo, no sudo)"
	curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
	# shellcheck disable=SC1091
	source "$HOME/.cargo/env"
else
	step "Rust already installed: $(cargo --version)"
fi

if ! command -v npm >/dev/null; then
	echo "Node.js/npm is required (https://nodejs.org or: sudo apt install nodejs npm)." >&2
	exit 1
fi
step "Installing the Tauri CLI"
npm install --no-audit --no-fund --silent

case "${1:-dev}" in
	mock)
		step "Starting the mock site on http://localhost:8787 and the app (first build takes a few minutes)"
		node mock/server.mjs &
		MOCK=$!
		trap 'kill $MOCK 2>/dev/null' EXIT
		npx tauri dev
		;;
	build)
		step "Building installers (a few minutes)"
		npx tauri build
		step "Installers:"
		ls -1 src-tauri/target/release/bundle/deb/*.deb src-tauri/target/release/bundle/appimage/*.AppImage 2>/dev/null
		;;
	*)
		step "Starting the app (first build takes a few minutes)"
		echo "Then open http://localhost:8000/app/desktop-notifications and click Connect this computer."
		npx tauri dev
		;;
esac
