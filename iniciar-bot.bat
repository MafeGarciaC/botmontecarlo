@echo off
REM Inicia el bot. Para que arranque solo, pon un acceso directo en shell:startup
cd /d %~dp0
call .venv\Scripts\activate
:inicio
python bot.py
echo El bot se detuvo. Reiniciando en 10 segundos...
timeout /t 10
goto inicio
