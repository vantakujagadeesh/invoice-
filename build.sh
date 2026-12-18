#!/usr/bin/env bash
# Render native-Python build script.
# Installs system tools (poppler, tesseract) then Python deps.
set -e

# Install system packages available on Render's Ubuntu image
apt-get install -y poppler-utils tesseract-ocr tesseract-ocr-eng 2>/dev/null || true

pip install --upgrade pip
pip install -r requirements.txt
