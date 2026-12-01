# -*- coding: utf-8 -*-
import json
import os

import numpy as np
import pandas as pd

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRATADOS = os.path.join(RAIZ, "dados", "tratados")
SAIDA = os.path.join(RAIZ, "dados", "analises")
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro"]
SEM_CATEGORIA = "Não identificada"
DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def r2(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 2)


def pct(a, b):
    return r2(100 * (a / b - 1)) if b else None


def mesmo_dia(ano, mes, dia):
    """Dia equivalente em outro mes (31/10 -> 30/11)."""
    ult = pd.Timestamp(ano, mes, 1) + pd.offsets.MonthEnd(0)
    return pd.Timestamp(ano, mes, min(dia, ult.day))


def main():
    v = pd.read_parquet(os.path.join(TRATADOS, "vendas_tratadas.parquet"),
                        columns=["data", "cupom", "produto_id", "produto", "categoria", "unidade",
                                 "quantidade", "receita", "forma_pagamento", "item_generico"])
    for c in ("categoria", "forma_pagamento", "unidade", "produto"):
        v[c] = v[c].astype(str)
    D = v["data"].max()
    diario = v.groupby("data").agg(receita=("receita", "sum"), cupons=("cupom", "nunique"))
    out = {"vendas_ate": str(D.date())}

    # resumo do mes
    def periodo(ini, fim):
        p = diario.loc[ini:fim]
        rec, cup = float(p["receita"].sum()), int(p["cupons"].sum())
        return {"de": str(ini.date()), "ate": str(fim.date()), "receita": r2(rec), "vendas": cup,
                "ticket": r2(rec / cup) if cup else None, "dias_abertos": int(len(p))}

    ini = D.replace(day=1)
    ant = (ini - pd.offsets.MonthBegin(1))
    atual = periodo(ini, D)
    mes_ant = periodo(ant, mesmo_dia(ant.year, ant.month, D.day))
    ano_ant = periodo(pd.Timestamp(D.year - 1, D.month, 1), mesmo_dia(D.year - 1, D.month, D.day))
    mesmo_dow = diario[(diario.index < D) & (diario.index >= D - pd.Timedelta(days=56)) &
                       (diario.index.dayofweek == D.dayofweek)]["receita"]
    out["resumo_mes"] = {
        "mes": MESES[D.month - 1], "atual": atual, "mes_anterior": mes_ant, "ano_anterior": ano_ant,
        "mes_anterior_nome": MESES[ant.month - 1],
        "var_mes_anterior_pct": pct(atual["receita"], mes_ant["receita"]),
        "var_ano_anterior_pct": pct(atual["receita"], ano_ant["receita"]),
        "ontem": {"data": str(D.date()), "dia": DIAS[D.dayofweek], "receita": r2(diario.at[D, "receita"]),
                  "vendas": int(diario.at[D, "cupons"]), "media_mesmo_dia": r2(mesmo_dow.mean()),
                  "var_pct": pct(diario.at[D, "receita"], mesmo_dow.mean())},
    }

    # dias da semana e dias de pagamento
    ano = diario.loc[D - pd.Timedelta(days=364):D].copy()
    media = ano["receita"].mean()
    por_dia = ano.groupby(ano.index.dayofweek)["receita"].mean()
    out["dias_semana"] = [{"dia": DIAS[d], "receita_media": r2(por_dia.get(d)), "vs_media_pct": pct(por_dia.get(d), media)}
                          for d in range(7) if d in por_dia.index]
    dia_mes = ano.index.day
    janela = ((dia_mes >= 5) & (dia_mes <= 9)) | ((dia_mes >= 20) & (dia_mes <= 24))
    out["pagamento"] = {"receita_media_janela": r2(ano.loc[janela, "receita"].mean()),
                        "receita_media_outros": r2(ano.loc[~janela, "receita"].mean()),
                        "var_pct": pct(ano.loc[janela, "receita"].mean(), ano.loc[~janela, "receita"].mean())}

    # produtos e categorias
    u90 = v[v["data"] > D - pd.Timedelta(days=90)]
    ident = u90[~u90["item_generico"] & u90["produto_id"].notna()]
    prod = (ident.groupby(["produto_id", "produto", "categoria", "unidade"])
            .agg(receita=("receita", "sum"), quantidade=("quantidade", "sum")).reset_index()
            .sort_values("receita", ascending=False))
    total_ident = prod["receita"].sum()
    acum = prod["receita"].cumsum() / total_ident
    out["top_produtos"] = {
        "periodo_dias": 90, "produtos_vendidos": int(len(prod)),
        "produtos_metade_receita": int((acum < 0.5).sum() + 1), "produtos_80pct_receita": int((acum < 0.8).sum() + 1),
        "lista": [{"produto_id": int(r.produto_id), "produto": r.produto, "categoria": r.categoria, "unidade": r.unidade,
                   "receita": r2(r.receita), "quantidade": r2(r.quantidade), "pct": r2(100 * r.receita / total_ident)}
                  for r in prod.head(20).itertuples()],
    }
    antes = v[(v["data"] > D - pd.Timedelta(days=455)) & (v["data"] <= D - pd.Timedelta(days=365))]
    cat_now, cat_antes = u90.groupby("categoria")["receita"].sum(), antes.groupby("categoria")["receita"].sum()
    out["categorias"] = [{"categoria": "Sem categoria" if c == SEM_CATEGORIA else c, "receita": r2(x), "pct": r2(100 * x / cat_now.sum()), "var_ano_pct": pct(x, cat_antes.get(c, 0))}
                         for c, x in cat_now.sort_values(ascending=False).items()]

    # pagamentos
    def mix(ini_, fim_):
        p = v[v["data"].between(ini_, fim_)].groupby("forma_pagamento")["receita"].sum()
        return {f: {"receita": r2(x), "pct": r2(100 * x / p.sum())} for f, x in p.sort_values(ascending=False).items()}

    ini_ano = pd.Timestamp(D.year - 1, D.month, 1)
    out["pagamentos"] = {"atual": mix(ini, D), "ano_anterior": mix(ini_ano, mesmo_dia(D.year - 1, D.month, D.day)),
                         "fiado_mes": r2(v[v["data"].between(ini, D) & (v["forma_pagamento"] == "Fiado")]["receita"].sum()),
                         "fiado_mes_anterior": r2(v[v["data"].between(ant, mesmo_dia(ant.year, ant.month, D.day)) &
                                                    (v["forma_pagamento"] == "Fiado")]["receita"].sum())}

    # ofertas
    bs = pd.read_parquet(os.path.join(RAIZ, "dados", "modelagem", "base_semanal.parquet"),
                         columns=["produto_id", "produto", "categoria", "unidade", "semana", "y", "fracao_oferta", "semana_valida"])
    bs = bs[(bs["semana_valida"] == 1) & (bs["semana"] > D - pd.Timedelta(days=728)) & bs["y"].notna()]
    g = bs.assign(oferta=bs["fracao_oferta"] >= 0.5, normal=bs["fracao_oferta"] == 0)
    efeito = []
    for (pid, nome, cat, un), p in g.groupby(["produto_id", "produto", "categoria", "unidade"], observed=True):
        o, n = p.loc[p["oferta"], "y"], p.loc[p["normal"], "y"]
        if len(o) >= 2 and len(n) >= 8 and n.mean() > 0:
            efeito.append({"produto_id": int(pid), "produto": str(nome), "categoria": str(cat), "unidade": str(un),
                           "semanas_oferta": int(len(o)), "venda_normal": r2(n.mean()), "venda_oferta": r2(o.mean()),
                           "var_pct": pct(o.mean(), n.mean())})
    ef = pd.DataFrame(efeito)
    por_cat = (ef.groupby("categoria").agg(var_pct=("var_pct", "median"), produtos=("produto_id", "size"))
               .reset_index().sort_values("var_pct", ascending=False)) if len(ef) else pd.DataFrame()
    if len(por_cat):  # categoria com pelo menos 3 produtos em oferta; sem a "Nao identificada"
        por_cat = por_cat[(por_cat["produtos"] >= 3) & (por_cat["categoria"] != SEM_CATEGORIA)]
    fortes = ef[ef["venda_normal"] >= 3].sort_values("var_pct", ascending=False).head(10) if len(ef) else ef
    out["ofertas"] = {"semanas_analisadas": 104, "produtos_com_oferta": int(len(ef)),
                      "mediana_pct": r2(ef["var_pct"].median()) if len(ef) else None,
                      "por_categoria": [{"categoria": r.categoria, "var_pct": r2(r.var_pct), "produtos": int(r.produtos)}
                                        for r in por_cat.itertuples()],
                      "melhores_produtos": fortes.to_dict("records") if len(fortes) else []}

    # proximo mes
    mensal = v.assign(mes=v["data"].dt.to_period("M")).groupby(["mes", "categoria"])["receita"].sum().unstack(fill_value=0)
    dias_mes = diario.assign(mes=diario.index.to_period("M")).groupby("mes").size()
    mes_atual = D.to_period("M")
    prox = mes_atual + 1
    razoes, razoes_cat = [], []
    for k in (1, 2, 3):
        a, b = mes_atual - 12 * k, prox - 12 * k
        if a in mensal.index and b in mensal.index:
            da, db = mensal.loc[a] / dias_mes[a], mensal.loc[b] / dias_mes[b]
            razoes.append(db.sum() / da.sum())
            razoes_cat.append(db / da.replace(0, np.nan))
    if razoes:
        rc = pd.concat(razoes_cat, axis=1).median(axis=1).dropna()
        rc = rc[cat_now.reindex(rc.index).fillna(0) > 0.01 * cat_now.sum()]  # so categorias com peso
        rc = rc.drop(SEM_CATEGORIA, errors="ignore")
        out["proximo_mes"] = {"mes": MESES[prox.month - 1], "anos": len(razoes),
                              "var_pct": r2(100 * (np.median(razoes) - 1)),
                              "categorias": [{"categoria": c, "var_pct": r2(100 * (x - 1))} for c, x in rc.sort_values(ascending=False).items()]}

    # vendas semanais por produto
    inicio_sem = D - pd.Timedelta(days=D.dayofweek) - pd.Timedelta(weeks=52)  # 52 semanas inteiras + a atual
    sem = v[v["produto_id"].notna() & ~v["item_generico"] & (v["data"] >= inicio_sem)]
    sem = sem.assign(semana=sem["data"] - pd.to_timedelta(sem["data"].dt.dayofweek, unit="D"))
    semanal = sem.groupby(["produto_id", "semana"]).agg(quantidade=("quantidade", "sum"), receita=("receita", "sum")).reset_index()
    semanas = pd.date_range(semanal["semana"].min(), D - pd.Timedelta(days=D.dayofweek), freq="7D")
    grade = pd.MultiIndex.from_product([semanal["produto_id"].unique(), semanas], names=["produto_id", "semana"])
    semanal = semanal.set_index(["produto_id", "semana"]).reindex(grade, fill_value=0).reset_index()
    semanal["produto_id"] = semanal["produto_id"].astype(int)
    semanal["parcial"] = semanal["semana"] == semanas[-1] if D.dayofweek < 6 else False
    ultima = sem.groupby("produto_id")["data"].max()
    out["ultima_venda"] = {str(int(k)): str(d.date()) for k, d in ultima.items()}

    os.makedirs(SAIDA, exist_ok=True)
    semanal.to_parquet(os.path.join(SAIDA, "vendas_semanais_produto.parquet"), index=False)
    json.dump(out, open(os.path.join(SAIDA, "meu_mercado.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    rm = out["resumo_mes"]
    print(f"Meu mercado: vendas até {D:%d/%m/%Y} | {rm['mes']} R$ {rm['atual']['receita']:,.0f} "
          f"({rm['var_ano_anterior_pct']:+.1f}% vs ano passado) | ofertas em {len(ef)} produtos | "
          f"próximo mês {out.get('proximo_mes', {}).get('var_pct')}%")


if __name__ == "__main__":
    main()
