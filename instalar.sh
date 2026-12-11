#!/usr/bin/env bash
# Instala el bot en Mac/Linux (ejecutar una sola vez)
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
echo "Listo. Llena el archivo .env y luego ejecuta: .venv/bin/python bot.py"
