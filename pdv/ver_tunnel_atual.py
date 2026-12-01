# -*- coding: utf-8 -*-
import os
import re

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(RAIZ, "logs", "tunnel.log")

if __name__ == "__main__":
    if not os.path.exists(LOG_PATH):
        print("logs/tunnel.log ainda nao existe -- o tunel foi iniciado alguma vez?")
        raise SystemExit(1)

    with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
        conteudo = f.read()

    urls = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", conteudo)
    if not urls:
        print("Nenhuma URL de tunel encontrada no log ainda. Ele pode estar subindo -- tente de novo em alguns segundos.")
    else:
        print(f"URL atual do tunel: {urls[-1]}")
