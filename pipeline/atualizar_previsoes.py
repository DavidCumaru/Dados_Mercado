# -*- coding: utf-8 -*-
import json
import os
import subprocess
import sys
import time
from datetime import datetime

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATUS = os.path.join(RAIZ, "dados", "status_atualizacao.json")
PASSOS = [
    ("Exportar vendas do PDV", "pdv.exportar_sistema_novo"),
    ("Tratar os dados", "tratamento.tratar_exportacoes"),
    ("Análise exploratória", "analise.analise_exploratoria"),
    ("Análise para modelagem", "analise.analise_exploratoria_modelagem"),
    ("Base semanal", "modelagem.base_semanal"),
    ("Treinar e avaliar o modelo", "modelagem.treinar_avaliar"),
    ("Reposição e sugestão de compra", "reposicao.reposicao"),
    ("Resumo do mercado para o dono", "analise.meu_mercado"),
]


def main():
    inicio = time.time()
    status = {"inicio": datetime.now().isoformat(timespec="seconds"), "passos": [], "ok": False}
    ambiente = dict(os.environ, PYTHONIOENCODING="utf-8")
    for nome, modulo in PASSOS:
        t0 = time.time()
        print(f"[{datetime.now():%H:%M:%S}] {nome} ...", flush=True)
        proc = subprocess.run([sys.executable, "-m", modulo], cwd=RAIZ, env=ambiente,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        passo = {"passo": nome, "segundos": round(time.time() - t0, 1), "ok": proc.returncode == 0}
        status["passos"].append(passo)
        if proc.returncode != 0:
            passo["erro"] = (proc.stderr or proc.stdout)[-2000:]
            print(f"   FALHOU em {passo['segundos']}s:\n{passo['erro']}", flush=True)
            break
        print(f"   ok ({passo['segundos']}s)", flush=True)
    else:
        status["ok"] = True
    status["fim"] = datetime.now().isoformat(timespec="seconds")
    status["segundos"] = round(time.time() - inicio, 1)
    os.makedirs(os.path.dirname(STATUS), exist_ok=True)
    json.dump(status, open(STATUS, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"Atualização {'concluída' if status['ok'] else 'interrompida'} em {status['segundos']}s.")
    return 0 if status["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
