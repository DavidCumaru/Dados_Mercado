# -*- coding: utf-8 -*-
import json
import os

import numpy as np
import pandas as pd

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRATADOS = os.path.join(RAIZ, "dados", "tratados")
SAIDA = os.path.join(RAIZ, "dados", "analises", "eda_modelagem.json")
PERECIVEIS = {"Hortifruti", "Frios e Laticínios", "Açougue", "Padaria"}

vendas = pd.read_parquet(
    os.path.join(TRATADOS, "vendas_tratadas.parquet"),
    columns=["data", "produto_id", "quantidade", "preco_unitario", "receita"],
)

# Cadastro reconstruido no tratamento: entrada = primeira venda; saida = dia
# seguinte a ultima venda, para produtos que deixaram de vender
produtos = pd.read_csv(os.path.join(TRATADOS, "produtos.csv"), parse_dates=["primeira_venda", "ultima_venda"])
produtos = produtos.rename(columns={"produto_id": "id", "produto": "nome_canonico", "primeira_venda": "entrada"})
produtos["saida"] = produtos["ultima_venda"].where(~produtos["ativo"]) + pd.Timedelta(days=1)

diario_prod = (
    vendas[vendas["produto_id"].notna()]
    .groupby(["data", "produto_id"])
    .agg(qtd=("quantidade", "sum"), preco=("preco_unitario", "mean"))
    .reset_index()
)
diario_prod["produto_id"] = diario_prod["produto_id"].astype(int)

diario_loja = vendas.groupby("data").agg(itens=("quantidade", "size"), receita=("receita", "sum")).reset_index()

with open(os.path.join(TRATADOS, "relatorio_tratamento.json"), encoding="utf-8") as f:
    tratamento = json.load(f)
del vendas

result = {}

# Serie diaria da loja + autocorrelacao
calendario = pd.date_range(diario_loja["data"].min(), diario_loja["data"].max(), freq="D")
serie = diario_loja.set_index("data").reindex(calendario)
dias_abertos = serie["itens"].notna()
serie["itens_media_30d"] = serie["itens"].rolling(30, min_periods=15).mean()
serie["receita_media_30d"] = serie["receita"].rolling(30, min_periods=15).mean()

result["serie_diaria"] = [
    {
        "data": d.strftime("%Y-%m-%d"),
        "itens": None if pd.isna(r.itens) else int(r.itens),
        "itens_media_30d": None if pd.isna(r.itens_media_30d) else round(r.itens_media_30d, 1),
        "receita_media_30d": None if pd.isna(r.receita_media_30d) else round(r.receita_media_30d, 2),
    }
    for d, r in serie.iterrows()
]

# ACF nos ultimos 3 anos, removendo a tendencia (razao sobre media movel de 91 dias)
recente = serie.loc[serie.index >= serie.index.max() - pd.Timedelta(days=3 * 365), "itens"]
tendencia = recente.rolling(91, center=True, min_periods=30).mean()
sem_tendencia = recente / tendencia
result["acf"] = [
    {"lag": lag, "valor": round(float(sem_tendencia.autocorr(lag)), 3)}
    for lag in range(1, 29)
]

# Classificacao de demanda por produto (Syntetos-Boylan)
dias_abertos_idx = pd.DatetimeIndex(serie.index[dias_abertos])
fim_serie = serie.index.max()
linhas_class = []
vendas_por_produto = {pid: g for pid, g in diario_prod[diario_prod["qtd"] > 0].groupby("produto_id")}
vazio = diario_prod.iloc[:0]
for prod in produtos.itertuples():
    ini = prod.entrada
    fim = prod.saida if pd.notna(prod.saida) else fim_serie
    dias_ativos = dias_abertos_idx[(dias_abertos_idx >= ini) & (dias_abertos_idx < fim)]
    if len(dias_ativos) < 60:
        continue
    vendas = vendas_por_produto.get(prod.id, vazio)
    vendas = vendas[vendas["data"].isin(dias_ativos)]
    n_dias_venda = len(vendas)
    if n_dias_venda == 0:
        continue
    adi = len(dias_ativos) / n_dias_venda
    tamanhos = vendas["qtd"]
    cv2 = float((tamanhos.std() / tamanhos.mean()) ** 2) if n_dias_venda > 1 else 0.0
    if adi < 1.32 and cv2 < 0.49:
        classe = "Regular"
    elif adi < 1.32:
        classe = "Errática"
    elif cv2 < 0.49:
        classe = "Intermitente"
    else:
        classe = "Irregular"
    linhas_class.append({
        "produto": prod.nome_canonico,
        "categoria": prod.categoria,
        "adi": round(adi, 2),
        "cv2": round(cv2, 3),
        "classe": classe,
        "pct_dias_sem_venda": round(100 * (1 - n_dias_venda / len(dias_ativos)), 1),
        "media_por_dia_aberto": round(float(tamanhos.sum() / len(dias_ativos)), 2),
        "perecivel": prod.categoria in PERECIVEIS,
    })

class_df = pd.DataFrame(linhas_class)
result["classificacao_demanda"] = linhas_class
result["resumo_classes"] = [
    {"classe": c, "produtos": int(n)} for c, n in class_df["classe"].value_counts().items()
]

# Efeito da promocao (queda de preco) no volume
top_ids = (diario_prod.groupby("produto_id")["qtd"].sum().sort_values(ascending=False).head(15).index)
nome_por_id = dict(zip(produtos["id"], produtos["nome_canonico"]))
efeitos = []
for pid in top_ids:
    s = diario_prod[diario_prod["produto_id"] == pid].sort_values("data").set_index("data")
    ref = s["preco"].rolling(60, min_periods=20).median()
    em_promo = s["preco"] < 0.88 * ref
    base = s.loc[~em_promo & ref.notna(), "qtd"].mean()
    promo = s.loc[em_promo, "qtd"].mean()
    if pd.isna(base) or pd.isna(promo) or em_promo.sum() < 10:
        continue
    efeitos.append({
        "produto": nome_por_id[pid],
        "dias_em_promocao": int(em_promo.sum()),
        "desconto_medio_pct": round(float(100 * (1 - (s.loc[em_promo, "preco"] / ref[em_promo]).mean())), 1),
        "variacao_volume_pct": round(float(100 * (promo / base - 1)), 1),
    })
result["efeito_promocao"] = efeitos
result["efeito_promocao_mediana_pct"] = (
    round(float(np.median([e["variacao_volume_pct"] for e in efeitos])), 1) if efeitos else None
)

# Pereciveis
diario_cat = diario_prod.merge(produtos[["id", "categoria"]], left_on="produto_id", right_on="id")
diario_cat["receita"] = diario_cat["qtd"] * diario_cat["preco"]
por_cat_dia = diario_cat.groupby(["categoria", "data"])["qtd"].sum().reset_index()
volat = por_cat_dia.groupby("categoria")["qtd"].agg(["mean", "std"]).reset_index()
volat["cv_diario"] = volat["std"] / volat["mean"]
receita_cat = diario_cat.groupby("categoria")["receita"].sum()
result["pereciveis"] = {
    "pct_receita": round(float(100 * receita_cat[receita_cat.index.isin(PERECIVEIS)].sum() / receita_cat.sum()), 1),
    "por_categoria": [
        {
            "categoria": r.categoria,
            "perecivel": r.categoria in PERECIVEIS,
            "cv_diario": round(float(r.cv_diario), 3),
            "pct_receita": round(float(100 * receita_cat[r.categoria] / receita_cat.sum()), 1),
        }
        for r in volat.sort_values("cv_diario", ascending=False).itertuples()
    ],
}

# Qualidade dos dados para modelagem
t = tratamento
result["qualidade"] = {
    "linhas_lidas": t["conferencia"]["linhas_lidas"],
    "linhas_finais": t["conferencia"]["linhas_finais"],
    "pct_linhas_com_produto": t["conferencia"]["pct_linhas_com_produto"],
    "produtos_identificados": t["cadastro"]["produtos"],
    "produtos_sem_categoria": t["cadastro"]["sem_categoria"],
    "descricoes_sem_codigo": t["identificacao"]["descricoes_sem_codigo"],
    "descricoes_sem_codigo_ligadas": t["identificacao"]["descricoes_ligadas_ao_sistema_novo"],
    "linhas_encoding_corrigidas": t["encoding"]["descricao_linhas_corrigidas"] + t["encoding"]["departamento_txt_linhas_corrigidas"],
    "linhas_exportadas_em_dobro": t["exportacao_em_dobro"]["linhas_removidas"],
    "cupons_cancelados": t["cancelamentos"]["cupons_cancelados"],
    "itens_cancelados": t["cancelamentos"]["itens_cancelados"],
    "cancelamentos_removidos": t["cancelamentos"]["itens_cancelados"] + t["cancelamentos"]["linhas_de_cupons_cancelados"],
    "produtos_com_mais_de_um_ean": t["cadastro"]["com_mais_de_um_ean"],
    "ligacoes_identificacao": t["identificacao"]["ligacoes"],
    "departamentos_padrao": len([c for c in t["cadastro"]["por_categoria"] if c != "Não identificada"]),
    "periodos_sem_registro": t["calendario"]["periodos_seguidos_sem_registro"],
    "pesaveis_repetidos_removidos": t["repetidos"]["pesaveis_mesmo_peso_removidos"],
    "pct_unitarios_repetidos_sinalizados": t["repetidos"]["pct_linhas_unitarios_sinalizados"],
    "pct_genericos": t["genericos"]["pct_linhas"],
    "pct_linhas_em_promocao": t["promocao"]["pct_linhas"],
    "dias_fechados": int((~dias_abertos).sum()),
    "pct_dias_fechados": round(100 * (~dias_abertos).sum() / len(dias_abertos), 2),
    "dias_sem_registro_sem_explicacao": t["calendario"]["sem_registro_sem_explicacao"],
}

with open(SAIDA, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)

print("Classes de demanda:", result["resumo_classes"])
print("ACF lag 1 / 7 / 14:", result["acf"][0]["valor"], result["acf"][6]["valor"], result["acf"][13]["valor"])
print("Efeito promocao (mediana, % volume):", result["efeito_promocao_mediana_pct"])
print("Pereciveis (% receita):", result["pereciveis"]["pct_receita"])
print("Qualidade:", result["qualidade"])
