#!/usr/bin/env sh
cd "$(dirname "$0")" || exit 1
PY=python3
command -v python3 >/dev/null 2>&1 || PY=python
$PY -c "import openpyxl" >/dev/null 2>&1 || $PY -m pip install -r requirements.txt
echo "Paso 1 de 2: analizando los correos de data/correos.jsonl"
$PY run.py --input data/correos.jsonl --profile data/perfil_empresa.json --output output/ || exit 1
echo "Paso 2 de 2: abriendo el tablero en el navegador. Para cerrarlo presiona Ctrl+C."
$PY app.py
