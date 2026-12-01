@echo off
rem pasta do projeto = pasta acima de scripts\ (funciona em qualquer PC)
cd /d "%~dp0.."
set "PY=C:\Users\david\AppData\Local\Programs\Python\Python310\python.exe"
if not exist "%PY%" set "PY=python"
if not exist logs mkdir logs
"%PY%" -m streamlit run painel_dono\app.py --server.headless true --server.port 8502 --client.toolbarMode viewer --theme.base light >> logs\painel_dono.log 2>&1
