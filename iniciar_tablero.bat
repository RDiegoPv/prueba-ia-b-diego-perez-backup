@echo off
cd /d "%~dp0"
title Bandeja inteligente de Lumina Pay

where python >nul 2>nul
if errorlevel 1 (
  echo No se encontro Python. Instalalo desde https://www.python.org y marca la opcion "Add Python to PATH".
  pause
  exit /b 1
)

python -c "import openpyxl" >nul 2>nul
if errorlevel 1 (
  echo Instalando la libreria para el Excel...
  python -m pip install -r requirements.txt
)

echo.
echo Paso 1 de 2: analizando los correos de data\correos.jsonl
python run.py --input data\correos.jsonl --profile data\perfil_empresa.json --output output\
if errorlevel 1 (
  echo Hubo un error al analizar los correos.
  pause
  exit /b 1
)

echo.
echo Paso 2 de 2: abriendo el tablero en el navegador. No cierres esta ventana mientras lo uses.
python app.py
pause
