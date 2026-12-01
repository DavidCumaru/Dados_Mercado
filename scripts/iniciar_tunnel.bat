@echo off
rem pasta do projeto = pasta acima de scripts\ (funciona em qualquer PC)
cd /d "%~dp0.."
set "PY=C:\Users\david\AppData\Local\Programs\Python\Python310\python.exe"
if not exist "%PY%" set "PY=python"
if not exist logs mkdir logs
set "PORTA=8010"
for /f "usebackq tokens=1,* delims==" %%a in (".env") do if /i "%%a"=="MERCADINHO_API_PORT" set "PORTA=%%b"
set "CF=C:\Program Files (x86)\cloudflared\cloudflared.exe"
if not exist "%CF%" set "CF=cloudflared"
"%CF%" tunnel --protocol http2 --url http://localhost:%PORTA% >> logs\tunnel.log 2>&1
