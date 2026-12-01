# -*- coding: utf-8 -*-
import json
import os
from datetime import date, timedelta

import numpy as np
import pandas as pd

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRATADOS = os.path.join(RAIZ, "dados", "tratados", "vendas_tratadas.parquet")
SAIDA = os.path.join(RAIZ, "dados", "analises", "eda_dados.json")

df = pd.read_parquet(
    TRATADOS,
    columns=["data", "cupom", "forma_pagamento", "quantidade", "preco_unitario", "receita", "categoria", "produto", "produto_id"],
)
for c in ["forma_pagamento", "categoria", "produto"]:
    df[c] = df[c].astype(object)
df = df.rename(columns={"cupom": "numero_cupom", "produto": "nome_canonico"})

df["ano"] = df["data"].dt.year
df["mes"] = df["data"].dt.month
df["dia"] = df["data"].dt.day
df["dow"] = df["data"].dt.dayofweek  # 0=segunda

DOW_NOMES = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
MES_NOMES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

result = {}

# Vendas por dia da semana (media de receita por dia útil daquele tipo)
por_dow = df.groupby("dow").agg(receita=("receita", "sum"), dias=("data", "nunique")).reset_index()
por_dow["receita_media_dia"] = por_dow["receita"] / por_dow["dias"]
result["por_dia_semana"] = [
    {"dia": DOW_NOMES[int(r.dow)], "receita_media": round(r.receita_media_dia, 2)}
    for r in por_dow.itertuples()
]

# Efeito dia de pagamento (distancia ate dia 5 ou 20 mais proximo)
def dist_pagamento(d):
    dist5 = min(abs(d - 5), abs(d - 5 - 30))
    dist20 = min(abs(d - 20), abs(d - 20 - 30))
    return min(dist5, dist20)

df["dist_pagamento"] = df["dia"].apply(dist_pagamento)
por_dist = df.groupby("dist_pagamento").agg(receita=("receita", "sum"), dias=("data", "nunique")).reset_index()
por_dist["receita_media_dia"] = por_dist["receita"] / por_dist["dias"]
por_dist = por_dist[por_dist["dist_pagamento"] <= 10].sort_values("dist_pagamento")
result["efeito_pagamento"] = [
    {"distancia_dias": int(r.dist_pagamento), "receita_media": round(r.receita_media_dia, 2)}
    for r in por_dist.itertuples()
]

# Sazonalidade mensal (media por mes do ano, normalizada pela media geral)
por_mes = df.groupby("mes").agg(receita=("receita", "sum"), dias=("data", "nunique")).reset_index()
por_mes["receita_media_dia"] = por_mes["receita"] / por_mes["dias"]
media_geral = por_mes["receita_media_dia"].mean()
result["sazonalidade_mensal"] = [
    {"mes": MES_NOMES[int(r.mes) - 1], "indice": round(r.receita_media_dia / media_geral, 3)}
    for r in por_mes.itertuples()
]

# Evolucao anual (receita total por ano; 2026 parcial sinalizado)
por_ano = df.groupby("ano").agg(receita=("receita", "sum"), itens=("receita", "size")).reset_index()
result["evolucao_anual"] = [
    {"ano": int(r.ano), "receita_total": round(r.receita, 2), "itens": int(r.itens),
     "parcial": bool(r.ano == df["ano"].max())}
    for r in por_ano.itertuples()
]

# Top produtos por receita e por quantidade (apenas com produto identificado, qty > 0)
df_prod = df[(df["nome_canonico"].notna()) & (df["quantidade"] > 0)]
top_receita = df_prod.groupby("nome_canonico")["receita"].sum().sort_values(ascending=False).head(10)
result["top_produtos_receita"] = [
    {"produto": k, "receita": round(v, 2)} for k, v in top_receita.items()
]
top_qtd = df_prod.groupby("nome_canonico")["quantidade"].sum().sort_values(ascending=False).head(10)
result["top_produtos_quantidade"] = [
    {"produto": k, "quantidade": round(v, 1)} for k, v in top_qtd.items()
]

# Ticket medio por cupom, evolucao anual
por_cupom = df.groupby(["ano", "numero_cupom"])["receita"].sum().reset_index()
ticket_ano = por_cupom.groupby("ano")["receita"].mean().reset_index()
result["ticket_medio_anual"] = [
    {"ano": int(r.ano), "ticket_medio": round(r.receita, 2)} for r in ticket_ano.itertuples()
]

# Mix de formas de pagamento por ano (rotulos ja padronizados no tratamento)
df["forma_norm"] = df["forma_pagamento"]
mix_pgto = df.groupby(["ano", "forma_norm"])["receita"].sum().reset_index()
total_ano = df.groupby("ano")["receita"].sum().reset_index().rename(columns={"receita": "total"})
mix_pgto = mix_pgto.merge(total_ano, on="ano")
mix_pgto["pct"] = mix_pgto["receita"] / mix_pgto["total"]
result["mix_pagamento_anual"] = [
    {"ano": int(r.ano), "forma": r.forma_norm, "pct": round(r.pct, 4)}
    for r in mix_pgto.itertuples()
]

# Mix de categoria (receita total, top 9 + outras)
por_cat = df.groupby("categoria")["receita"].sum().sort_values(ascending=False)
top_cats = por_cat.head(9)
outras = por_cat.iloc[9:].sum()
mix_cat = list(top_cats.items()) + ([("outras", outras)] if outras > 0 else [])
result["mix_categoria"] = [{"categoria": k, "receita": round(v, 2)} for k, v in mix_cat]

# Dias sem venda (gaps no calendario)
todas_datas = pd.date_range(df["data"].min(), df["data"].max(), freq="D")
dias_com_venda = set(df["data"].dt.date)
dias_sem_venda = [d.date().isoformat() for d in todas_datas if d.date() not in dias_com_venda]
result["resumo_cobertura"] = {
    "data_inicio": df["data"].min().date().isoformat(),
    "data_fim": df["data"].max().date().isoformat(),
    "total_dias_periodo": len(todas_datas),
    "dias_sem_venda": len(dias_sem_venda),
    "pct_dias_sem_venda": round(100 * len(dias_sem_venda) / len(todas_datas), 2),
}

# Numeros gerais (para os "stat tiles" do topo do relatorio)
result["numeros_gerais"] = {
    "receita_total": round(df["receita"].sum(), 2),
    "total_cupons": int(df["numero_cupom"].nunique()),
    "total_itens": int(len(df)),
    "ticket_medio_geral": round(df.groupby("numero_cupom")["receita"].sum().mean(), 2),
    "produtos_distintos": int(df["produto_id"].nunique()),
}

with open(SAIDA, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)

print("Analise concluida. Resumo:")
print(json.dumps(result["numeros_gerais"], indent=2, ensure_ascii=False))
print(f"Dias sem venda: {result['resumo_cobertura']['dias_sem_venda']} "
      f"({result['resumo_cobertura']['pct_dias_sem_venda']}% do periodo)")
