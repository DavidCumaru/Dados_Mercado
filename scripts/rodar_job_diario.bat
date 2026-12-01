@echo off
rem pasta do projeto = pasta acima de scripts\ (funciona em qualquer PC)
cd /d "%~dp0.."
set "PY=C:\Users\david\AppData\Local\Programs\Python\Python310\python.exe"
if not exist "%PY%" set "PY=python"
if not exist logs mkdir logs
if exist scripts\atualizar_banco.bat call scripts\atualizar_banco.bat
rem depois das vendas do dia: tratamento, previsao e sugestao de compra (painel do dono)
"%PY%" -m pipeline.atualizar_previsoes >> logs\atualizar_previsoes.log 2>&1
