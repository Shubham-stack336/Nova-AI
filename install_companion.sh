#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "============================================"
echo "  Nova AI - Local Companion Installer"
echo "============================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] Python 3.10+ not found. Please install python3."
  exit 1
fi

if [ ! -d "companion_venv" ]; then
  echo "[1/2] Creating isolated companion environment..."
  python3 -m venv companion_venv
fi

echo "[2/2] Installing companion dependencies (no API keys stored)..."
./companion_venv/bin/python -m pip install --quiet --upgrade pip
./companion_venv/bin/pip install --quiet websockets pyautogui pillow pypdf python-dotenv

read -rp "Enter 6-character pairing code from Nova Web UI (or press Enter): " PAIR_CODE
if [ -z "${PAIR_CODE}" ]; then
  ./companion_venv/bin/python companion_agent.py
else
  ./companion_venv/bin/python companion_agent.py --pair "${PAIR_CODE}"
fi
