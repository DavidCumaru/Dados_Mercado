@echo off
rem Tunel da Cloudflare para o painel do dono (porta 8502): acesso pelo celular fora da loja.
rem Endereco gratuito e provisorio (*.trycloudflare.com): muda quando o tunel reinicia.
rem O painel le o endereco atual deste log e mostra o QR code em Ajustes (aberto no PC).
cd /d "%~dp0.."
if not exist logs mkdir logs
set "CF=C:\Program Files (x86)\cloudflared\cloudflared.exe"
if not exist "%CF%" set "CF=cloudflared"
"%CF%" tunnel --protocol http2 --url http://localhost:8502 > logs\tunnel_dono.log 2>&1
