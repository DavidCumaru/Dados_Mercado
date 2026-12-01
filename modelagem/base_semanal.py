# -*- coding: utf-8 -*-
import os

import numpy as np
import pandas as pd

from tratamento.feriados import feriados

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRATADOS = os.path.join(RAIZ, "dados", "tratados")
SAIDA = os.path.join(RAIZ, "dados", "modelagem")
PERECIVEIS = {"Hortifruti", "Frios e Laticínios", "Açougue", "Padaria"}


def inicio_semana(datas):
    return (datas - pd.to_timedelta(datas.dt.dayofweek, unit="D")).dt.normalize()


def calendario_semanal():
    """Calendario por semana. Os dias depois do fim dos dados (ate o domingo da
    ultima semana) entram com os feriados calculados, para a semana que vai ser
    prevista ter o calendario completo; 'dias_no_periodo' conta so dias com dados."""
    cal = pd.read_csv(os.path.join(TRATADOS, "calendario.csv"), parse_dates=["data"])
    cal["com_dados"] = 1
    ultimo = cal["data"].max()
    # dados ate domingo: a semana prevista e a seguinte, inteira sem dados
    fim_semana = ultimo + pd.Timedelta(days=6 - ultimo.dayofweek if ultimo.dayofweek < 6 else 7)
    if fim_semana > ultimo:
        extra = pd.DataFrame({"data": pd.date_range(ultimo + pd.Timedelta(days=1), fim_semana, freq="D")})
        fer = {}
        for ano in extra["data"].dt.year.unique():
            fer.update(feriados(int(ano)))
        md = extra["data"].dt.strftime("%m-%d")
        extra["feriado"] = extra["data"].dt.date.map(fer)
        extra["vespera"] = np.where(md == "12-24", "Véspera de Natal", np.where(md == "12-31", "Véspera de Ano-Novo", None))
        extra["status"] = np.where(md.isin(["12-25", "01-01"]), "fechado (feriado)", "futuro")
        extra["com_dados"] = 0
        cal = pd.concat([cal, extra], ignore_index=True)
    cal["semana"] = inicio_semana(cal["data"])
    dia = cal["data"].dt.day
    cal["dia_pagamento"] = dia.isin([5, 20]).astype(int)
    cal["perto_pagamento"] = dia.isin([4, 5, 6, 7, 19, 20, 21, 22]).astype(int)
    # distancia (em dias) ate o dia de pagamento mais proximo: 5 ou 20 do mes,
    # contando a virada do mes (dia 30 fica a 5 dias do dia 5 seguinte)
    pagamentos = []
    for desloc in (-1, 0, 1):
        ref = cal["data"].dt.to_period("M") + desloc
        for d_pg in (5, 20):
            pagamentos.append((ref.dt.to_timestamp() + pd.Timedelta(days=d_pg - 1) - cal["data"]).dt.days.abs())
    cal["dist_pagamento"] = pd.concat(pagamentos, axis=1).min(axis=1)
    cal["ate_3_dias_pagamento"] = (cal["dist_pagamento"] <= 3).astype(int)
    cal["feriado_flag"] = cal["feriado"].notna().astype(int)
    cal["vespera_flag"] = cal["vespera"].notna().astype(int)
    cal["fechado_previsto"] = (cal["status"] == "fechado (feriado)").astype(int)
    cal["sem_registro_inexplicado"] = ((cal["status"] == "sem registro") & cal["feriado"].isna()).astype(int)
    cal["pascoa"] = (cal["feriado"] == "Sexta-feira Santa").astype(int)
    sem = cal.groupby("semana").agg(
        dias_no_periodo=("com_dados", "sum"),
        dias_pagamento=("dia_pagamento", "sum"),
        dias_perto_pagamento=("perto_pagamento", "sum"),
        dias_ate_3_pagamento=("ate_3_dias_pagamento", "sum"),
        dist_media_pagamento=("dist_pagamento", "mean"),
        feriados=("feriado_flag", "sum"),
        vesperas=("vespera_flag", "sum"),
        fechados_previstos=("fechado_previsto", "sum"),
        sem_registro_inexplicado=("sem_registro_inexplicado", "sum"),
        semana_pascoa=("pascoa", "max"),
    ).reset_index()
    # semana anterior a Pascoa tambem vende chocolate
    sem["semana_pre_pascoa"] = sem["semana_pascoa"].shift(-1).fillna(0).astype(int)
    quinta = sem["semana"] + pd.Timedelta(days=3)
    sem["semana_do_ano"] = quinta.dt.isocalendar().week.astype(int)
    sem["mes"] = quinta.dt.month
    sem["dezembro_fim"] = ((quinta.dt.month == 12) & (quinta.dt.day >= 15)).astype(int)
    return sem


def montar_base():
    vendas = pd.read_parquet(os.path.join(TRATADOS, "vendas_tratadas.parquet"),
                             columns=["data", "produto_id", "quantidade", "preco_unitario", "em_promocao"])
    vendas = vendas[vendas["produto_id"].notna()].copy()
    vendas["produto_id"] = vendas["produto_id"].astype(int)
    vendas["semana"] = inicio_semana(vendas["data"])

    # oferta: fracao dos dias com venda em que o produto estava em oferta
    dia = vendas.groupby(["produto_id", "semana", "data"]).agg(promo=("em_promocao", "max"))
    dia_cheio = (vendas[~vendas["em_promocao"]].groupby(["produto_id", "semana"])["preco_unitario"].median()
                 .rename("preco_cheio"))
    sem_vendas = vendas.groupby(["produto_id", "semana"]).agg(y=("quantidade", "sum")).join(
        dia.groupby(level=[0, 1])["promo"].mean().rename("fracao_oferta")).join(dia_cheio)

    produtos = pd.read_csv(os.path.join(TRATADOS, "produtos.csv"), parse_dates=["primeira_venda", "ultima_venda"])
    cal = calendario_semanal()
    primeira_sem, ultima_sem = cal["semana"].min(), cal["semana"].max()

    linhas = []
    for p in produtos.itertuples():
        ini = max(inicio_semana(pd.Series([p.primeira_venda]))[0], primeira_sem)
        fim = inicio_semana(pd.Series([p.ultima_venda]))[0] if not p.ativo else ultima_sem
        semanas = pd.date_range(ini, fim, freq="7D")
        linhas.append(pd.DataFrame({"produto_id": p.produto_id, "semana": semanas}))
    base = pd.concat(linhas, ignore_index=True)
    base = base.merge(sem_vendas.reset_index(), on=["produto_id", "semana"], how="left")
    base["y"] = base["y"].fillna(0.0)
    base = base.merge(produtos[["produto_id", "produto", "categoria", "unidade"]], on="produto_id", how="left")
    base["perecivel"] = base["categoria"].isin(PERECIVEIS).astype(int)
    base["kg"] = (base["unidade"] == "kg").astype(int)
    base = base.merge(cal, on="semana", how="left").sort_values(["produto_id", "semana"]).reset_index(drop=True)

    # historico (tudo defasado)
    g = base.groupby("produto_id")
    y_ant = g["y"].shift(1)
    base["lag_1"] = y_ant
    for k in (2, 3, 4, 52):
        base[f"lag_{k}"] = g["y"].shift(k)
    gy = y_ant.groupby(base["produto_id"])
    for w in (4, 8, 13, 26, 52):
        base[f"media_{w}"] = gy.transform(lambda s: s.rolling(w, min_periods=1).mean())
    base["max_52"] = gy.transform(lambda s: s.rolling(52, min_periods=1).max())
    base["desvio_8"] = gy.transform(lambda s: s.rolling(8, min_periods=2).std())
    base["fracao_zeros_13"] = gy.transform(lambda s: (s == 0).astype(float).rolling(13, min_periods=1).mean())
    base["ano_passado_media3"] = (g["y"].shift(51) + g["y"].shift(52) + g["y"].shift(53)) / 3
    vendeu = (base["y"] > 0)
    ultima_venda = base["semana"].where(vendeu).groupby(base["produto_id"]).transform(lambda s: s.ffill().shift(1))
    base["semanas_desde_venda"] = ((base["semana"] - ultima_venda).dt.days / 7).fillna(999)
    base["idade_semanas"] = g.cumcount()

    # preco: ultimo preco cheio observado antes da semana e relacao com a media de 26 semanas
    preco_ant = g["preco_cheio"].transform(lambda s: s.ffill().shift(1))
    base["preco_ultimo"] = preco_ant
    base["preco_rel_26"] = preco_ant / preco_ant.groupby(base["produto_id"]).transform(
        lambda s: s.rolling(26, min_periods=1).mean())
    base["fracao_oferta"] = base["fracao_oferta"].fillna(0.0)

    # semanas validas para treino e avaliacao
    base["semana_valida"] = ((base["sem_registro_inexplicado"] == 0) & (base["dias_no_periodo"] == 7)).astype(int)
    return base


if __name__ == "__main__":
    os.makedirs(SAIDA, exist_ok=True)
    b = montar_base()
    b.to_parquet(os.path.join(SAIDA, "base_semanal.parquet"), index=False)
    print(f"base semanal: {len(b):,} linhas, {b['produto_id'].nunique()} produtos, "
          f"{b['semana'].min().date()} a {b['semana'].max().date()}")
    print(f"semanas validas: {b['semana_valida'].mean():.1%} | semanas com venda zero: {(b['y'] == 0).mean():.1%}")
