#!/bin/bash
#
# Install Node.js 22.24.0 and the coros-mcp CLI under ~/.local/node.
#
# The application always invokes the binaries by absolute path, so this
# script does not touch the user's shell configuration. It is idempotent:
# when both node and coros-mcp are already present it only prints the
# login commands and exits.
#
# Usage:
#   scripts/install-coros.sh
#
set -euo pipefail

NODE_VERSION="22.24.0"
NODE_DIR="$HOME/.local/node"
NODE_BIN="$NODE_DIR/bin/node"
COROS_BIN="$NODE_DIR/bin/coros-mcp"

print_login_instructions() {
  echo "COROS is installed. To connect your account, run:"
  echo "  $COROS_BIN login-start"
  echo "  $COROS_BIN login-finish <code>"
}

if [[ -x "$NODE_BIN" && -x "$COROS_BIN" ]]; then
  echo "Node.js and coros-mcp are already installed in $NODE_DIR."
  print_login_instructions
  exit 0
fi

if [[ ! -x "$NODE_BIN" ]]; then
  case "$(uname -m)" in
    arm64) NODE_ARCH="arm64" ;;
    x86_64) NODE_ARCH="x64" ;;
    *)
      echo "error: unsupported architecture: $(uname -m)" >&2
      exit 1
      ;;
  esac

  ARCHIVE="node-v${NODE_VERSION}-darwin-${NODE_ARCH}.tar.gz"
  DIST_URL="https://nodejs.org/dist/v${NODE_VERSION}"

  DOWNLOAD_DIR="$(mktemp -d)"
  trap 'rm -rf "$DOWNLOAD_DIR"' EXIT

  echo "Downloading $ARCHIVE from nodejs.org..."
  curl -fsSL -o "$DOWNLOAD_DIR/$ARCHIVE" "$DIST_URL/$ARCHIVE"
  curl -fsSL -o "$DOWNLOAD_DIR/SHASUMS256.txt" "$DIST_URL/SHASUMS256.txt"

  EXPECTED_SHA="$(awk -v file="$ARCHIVE" '$2 == file { print $1 }' "$DOWNLOAD_DIR/SHASUMS256.txt")"
  if [[ -z "$EXPECTED_SHA" ]]; then
    echo "error: no SHA-256 entry for $ARCHIVE in the published SHASUMS256.txt" >&2
    exit 1
  fi
  ACTUAL_SHA="$(shasum -a 256 "$DOWNLOAD_DIR/$ARCHIVE" | awk '{ print $1 }')"
  if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then
    echo "error: SHA-256 mismatch for $ARCHIVE" >&2
    echo "  expected: $EXPECTED_SHA" >&2
    echo "  actual:   $ACTUAL_SHA" >&2
    exit 1
  fi
  echo "SHA-256 verified against the published SHASUMS256.txt."

  mkdir -p "$NODE_DIR"
  tar -xzf "$DOWNLOAD_DIR/$ARCHIVE" -C "$NODE_DIR" --strip-components=1
fi

if [[ ! -x "$COROS_BIN" ]]; then
  export PATH="$NODE_DIR/bin:$PATH"
  npm install -g coros-mcp
fi

print_login_instructions
