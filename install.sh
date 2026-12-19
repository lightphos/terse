#!/bin/sh
# Install Terse tools to ~/.terse and put them on PATH via ~/.terse/bin.
#
#   curl -fsSL https://raw.githubusercontent.com/lightphos/terse/main/install.sh | sh
#
# Or from a local clone:
#   ./install.sh
#
# Env:
#   TERSE_HOME   install prefix (default: $HOME/.terse)
#   TERSE_REPO   git URL when installing via curl (default below)
#   TERSE_REF    git ref/branch/tag (default: main)

set -eu

TERSE_HOME="${TERSE_HOME:-${HOME}/.terse}"
TERSE_REPO="${TERSE_REPO:-https://github.com/lightphos/terse.git}"
TERSE_REF="${TERSE_REF:-main}"
COMPILER_DIR="${TERSE_HOME}/compiler"
BIN_DIR="${TERSE_HOME}/bin"
LIB_DIR="${TERSE_HOME}/lib"

echo "Terse install -> ${TERSE_HOME}"

# Resolve source tree: local repo (script lives in it) or shallow clone
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0" 2>/dev/null)" 2>/dev/null && pwd || true)
SRC=""

if [ -n "${SCRIPT_DIR}" ] && [ -f "${SCRIPT_DIR}/compiler/tersec.py" ]; then
  SRC="${SCRIPT_DIR}"
  echo "Using local tree: ${SRC}"
elif [ -f "./compiler/tersec.py" ]; then
  SRC=$(pwd)
  echo "Using cwd tree: ${SRC}"
else
  # curl | sh — $0 may be stdin; clone into cache
  CACHE="${TERSE_HOME}/src"
  echo "Cloning ${TERSE_REPO} (${TERSE_REF}) -> ${CACHE}"
  mkdir -p "${TERSE_HOME}"
  if [ -d "${CACHE}/.git" ]; then
    git -C "${CACHE}" fetch --depth 1 origin "${TERSE_REF}" 2>/dev/null || true
    git -C "${CACHE}" checkout -q "FETCH_HEAD" 2>/dev/null || git -C "${CACHE}" checkout -q "${TERSE_REF}"
  else
    rm -rf "${CACHE}"
    git clone --depth 1 --branch "${TERSE_REF}" "${TERSE_REPO}" "${CACHE}"
  fi
  SRC="${CACHE}"
fi

if [ ! -f "${SRC}/compiler/tersec.py" ]; then
  echo "error: compiler/tersec.py not found under ${SRC}" >&2
  exit 1
fi

case "$(uname -s 2>/dev/null || echo unknown)" in
  Darwin)
    TE_SOURCE="${SRC}/lib/tooling/mac/te"
    TE_DEST="${BIN_DIR}/te"
    ;;
  Linux)
    TE_SOURCE="${SRC}/lib/tooling/linux/te"
    TE_DEST="${BIN_DIR}/te"
    ;;
  MINGW*|MSYS*|CYGWIN*)
    TE_SOURCE="${SRC}/lib/tooling/win/te.exe"
    TE_DEST="${BIN_DIR}/te.exe"
    ;;
  *)
    echo "error: unsupported operating system for the te launcher: $(uname -s 2>/dev/null || echo unknown)" >&2
    exit 1
    ;;
esac
if [ ! -f "${TE_SOURCE}" ]; then
  echo "error: platform launcher not found: ${TE_SOURCE}" >&2
  exit 1
fi

# Require python3 + a C compiler (runtime builds)
if ! command -v python3 >/dev/null 2>&1; then
  echo "error: python3 is required" >&2
  exit 1
fi
if ! command -v cc >/dev/null 2>&1 && ! command -v gcc >/dev/null 2>&1 && ! command -v clang >/dev/null 2>&1; then
  echo "warning: no C compiler (cc/gcc/clang) on PATH — builds will fail until one is installed" >&2
fi

# OpenSSL (optional but required for HTTPS). Compiler auto-detects; install if missing.
_openssl_ok=0
if command -v pkg-config >/dev/null 2>&1 && pkg-config --exists openssl 2>/dev/null; then
  _openssl_ok=1
elif [ -f /usr/include/openssl/ssl.h ] || [ -f /usr/local/include/openssl/ssl.h ]; then
  _openssl_ok=1
elif [ -f /opt/homebrew/opt/openssl@3/include/openssl/ssl.h ] || [ -f /opt/homebrew/opt/openssl/include/openssl/ssl.h ]; then
  _openssl_ok=1
elif [ -f /usr/local/opt/openssl@3/include/openssl/ssl.h ]; then
  _openssl_ok=1
fi
if [ "$_openssl_ok" -eq 0 ]; then
  echo ""
  echo "note: OpenSSL development files not detected."
  echo "  HTTPS (sock.connect_tls) needs headers + libs; plain TCP/HTTP still works."
  echo "  Install:"
  echo "    macOS:   brew install openssl"
  echo "    Debian:  sudo apt install libssl-dev"
  echo "    Fedora:  sudo dnf install openssl-devel"
  echo "    Windows: pacman -S mingw-w64-ucrt-x86_64-openssl   # MSYS2"
  echo "             or: choco install openssl"
  echo "  Skip TLS:  export TERSE_NO_TLS=1"
  echo "  Override:  export OPENSSL_ROOT_DIR=/path/to/openssl"
  echo ""
fi

mkdir -p "${COMPILER_DIR}" "${BIN_DIR}" "${LIB_DIR}" "${TERSE_HOME}/out"

# Sync compiler package
rm -rf "${COMPILER_DIR}"
mkdir -p "${COMPILER_DIR}"
cp -R "${SRC}/compiler/." "${COMPILER_DIR}/"
# Drop caches / junk
rm -rf "${COMPILER_DIR}/__pycache__" "${COMPILER_DIR}/tersec/__pycache__" 2>/dev/null || true

# Sync standard libraries
if [ -d "${SRC}/lib" ]; then
  rm -rf "${LIB_DIR}"
  mkdir -p "${LIB_DIR}"
  cp -R "${SRC}/lib/." "${LIB_DIR}/"
fi

# Wrapper: tc
cat > "${BIN_DIR}/tc" << 'WRAP'
#!/usr/bin/env sh
set -eu
TERSE_HOME="${TERSE_HOME:-${HOME}/.terse}"
COMPILER="${TERSE_HOME}/compiler"
if [ ! -f "${COMPILER}/tersec.py" ]; then
  echo "error: Terse compiler not found at ${COMPILER}/tersec.py — re-run install.sh" >&2
  exit 1
fi
# Prefer package imports from the install tree
export PYTHONPATH="${COMPILER}${PYTHONPATH:+:$PYTHONPATH}"
export TERSE_HOME
# Default lib search includes installed libs
export TERSE_LIB="${TERSE_LIB:-${TERSE_HOME}/lib}"
exec python3 "${COMPILER}/tersec.py" "$@"
WRAP
chmod +x "${BIN_DIR}/tc"

# Optional: tersec alias same as tc
cp "${BIN_DIR}/tc" "${BIN_DIR}/tersec"
chmod +x "${BIN_DIR}/tersec"

# Install the native `te` launcher.
cp "${TE_SOURCE}" "${TE_DEST}"
chmod +x "${TE_DEST}"

_add_path_to_profile() {
  _profile=$1
  if [ -f "${_profile}" ] && grep -Fq "${BIN_DIR}" "${_profile}"; then
    echo "PATH already configured in ${_profile}"
    return
  fi
  printf '\n# Terse\nexport PATH="%s:$PATH"\n' "${BIN_DIR}" >> "${_profile}"
  echo "Added ${BIN_DIR} to PATH in ${_profile}"
}

_configure_path() {
  case "$(uname -s 2>/dev/null || echo unknown)" in
    MINGW*|MSYS*|CYGWIN*)
      if command -v powershell.exe >/dev/null 2>&1 && command -v cygpath >/dev/null 2>&1; then
        _windows_bin=$(cygpath -w "${BIN_DIR}")
        if TERSE_BIN_DIR="${_windows_bin}" powershell.exe -NoProfile -NonInteractive -Command '
          $bin = $env:TERSE_BIN_DIR.TrimEnd("\")
          $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
          $entries = @($userPath -split ";" | Where-Object { $_ -and $_.TrimEnd("\") -ine $bin })
          [Environment]::SetEnvironmentVariable("Path", (@($bin) + $entries -join ";"), "User")
        '; then
          echo "Added ${_windows_bin} to the Windows user PATH"
        else
          echo "warning: could not update the Windows user PATH; add ${_windows_bin} manually" >&2
        fi
      else
        echo "warning: PowerShell or cygpath not found; add ${BIN_DIR} to the Windows user PATH manually" >&2
      fi
      ;;
    *)
      case "${SHELL##*/}" in
        bash)
          _add_path_to_profile "${HOME}/.bashrc"
          _add_path_to_profile "${HOME}/.bash_profile"
          ;;
        zsh)
          if [ -f "${HOME}/.bashrc" ]; then
            _add_path_to_profile "${HOME}/.bashrc"
          fi
          _add_path_to_profile "${HOME}/.zshrc"
          ;;
        *)
          _add_path_to_profile "${HOME}/.profile"
          ;;
      esac
      ;;
  esac
}

_configure_path

echo ""
echo "Installed:"
echo "  compiler  ${COMPILER_DIR}"
echo "  libs      ${LIB_DIR}"
echo "  commands  ${BIN_DIR}/tc, ${BIN_DIR}/tersec, ${TE_DEST}"
echo ""
echo "  export TERSE_HOME=\"${TERSE_HOME}\""
echo ""
echo "Then:"
echo "  tc build path/to/app.te -o $HOME/.terse/out/app"
echo "  $HOME/.terse/out/app"
echo "  (On Windows, run $HOME/.terse/out/app.exe)"
echo ""

# Smoke check
if python3 "${COMPILER_DIR}/tersec.py" --help >/dev/null 2>&1 || \
   PYTHONPATH="${COMPILER_DIR}" python3 "${COMPILER_DIR}/tersec.py" 2>&1 | head -1 >/dev/null; then
  echo "Smoke: tersec.py is runnable."
fi

# If PATH already contains bin, note it
case ":${PATH}:" in
  *":${BIN_DIR}:"*) echo "PATH already includes ${BIN_DIR}";;
  *) echo "Open a new shell to use commands from ${BIN_DIR}.";;
esac
