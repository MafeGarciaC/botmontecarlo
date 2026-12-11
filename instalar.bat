@echo off
REM Instala el bot (ejecutar una sola vez)
cd /d %~dp0
python -m venv .venv
call .venv\Scripts\activate
pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo Listo. Ahora abre el archivo .env con el Bloc de notas y llena los datos.
pause
