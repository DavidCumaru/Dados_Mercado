# -*- coding: utf-8 -*-
import json
import os
import time
import warnings

import numpy as np
import pandas as pd
import xgboost as xgb
from statsmodels.tsa.ar_model import AutoReg

warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA = os.path.join(RAIZ, "dados", "modelagem")
FIM_TREINO = pd.Timestamp("2024-12-31")
FIM_VALID = pd.Timestamp("2025-12-31")
SEED = 42
N_TOP_ARIMA = 20

t0 = time.time()
base = pd.read_parquet(os.path.join(PASTA, "base_semanal.parquet"))
base["produto_id"] = base["produto_id"].astype(int)
completa = base["dias_no_periodo"] == 7
ultima_completa = base.loc[completa, "semana"].max()
base["periodo"] = np.select(
    [base["semana"] <= FIM_TREINO, base["semana"] <= FIM_VALID, base["semana"] <= ultima_completa],
    ["treino", "validacao", "teste"], default="futuro")
print(f"semanas completas ate {ultima_completa.date()} | linhas por periodo:",
      base[completa].groupby("periodo").size().to_dict())

# classe de demanda (analise exploratoria) e receita, para os recortes
mod_eda = json.load(open(os.path.join(RAIZ, "dados", "analises", "eda_modelagem.json"), encoding="utf-8"))
classe_por_nome = {c["produto"]: c["classe"] for c in mod_eda["classificacao_demanda"]}
base["classe"] = base["produto"].astype(str).map(classe_por_nome).fillna("Sem classe")
receita = (base[base["periodo"] == "treino"].assign(r=lambda d: d["y"] * d["preco_ultimo"].fillna(0))
           .groupby("produto_id")["r"].sum().sort_values(ascending=False))
top_receita = list(receita.head(N_TOP_ARIMA).index)
base["top20"] = base["produto_id"].isin(top_receita).astype(int)

# referencias simples
base["prev_semana_anterior"] = base["lag_1"]
base["prev_media_4"] = base["media_4"]
base["prev_ano_anterior"] = base["lag_52"].fillna(base["media_4"])


# TSB (Croston)
def tsb(y, alfa=0.2, beta=0.1, aquecimento=13):
    """Previsao um passo a frente: probabilidade de vender x tamanho medio da
    venda, cada um suavizado exponencialmente (Teunter-Syntetos-Babai)."""
    y = np.asarray(y, dtype=float)
    prev = np.full(len(y), np.nan)
    ini = y[:aquecimento]
    p = (ini > 0).mean() if len(ini) else 0.5
    z = ini[ini > 0].mean() if (ini > 0).any() else 0.0
    for t in range(len(y)):
        prev[t] = p * z
        if y[t] > 0:
            p += beta * (1 - p)
            z += alfa * (y[t] - z)
        else:
            p += beta * (0 - p)
    return prev


base["prev_tsb"] = np.concatenate([tsb(g["y"].values) for _, g in base.groupby("produto_id", sort=True)])
print(f"TSB pronto ({time.time() - t0:.0f}s)")

# XGBoost
# O codigo do produto NAO entra como variavel: com ~1.900 produtos e lancamentos
# todo mes, produto novo seria uma categoria nunca vista no treino e a previsao
# explode. E o modelo nao preve a venda direto: preve a venda em relacao ao nivel
# do proprio produto (media das ultimas 26 semanas) e o resultado e multiplicado
# de volta. Assim as arvores aprendem fatores que valem para qualquer produto
# (dia de pagamento, dezembro, oferta) e o produto que mais vende nao fica
# limitado aos valores dos outros. Cada linha pesa no treino pelo nivel do
# produto, como no WAPE.
ESCALA = ["lag_1", "lag_2", "lag_3", "lag_4", "lag_52", "media_4", "media_8", "media_13", "media_52", "max_52",
          "desvio_8", "ano_passado_media3"]
nivel_bruto = base["media_26"].fillna(base["media_13"]).fillna(base["media_4"]).fillna(base["lag_1"])
base["nivel"] = nivel_bruto.clip(lower=0.25).fillna(0.25)
base["log_nivel"] = np.log(base["nivel"])
for c in ESCALA:
    base[c + "_rel"] = base[c] / base["nivel"]
base["y_rel"] = base["y"] / base["nivel"]
VAR_BASE = ["categoria", "kg", "perecivel", "dias_pagamento", "dias_perto_pagamento",
            "dias_ate_3_pagamento", "dist_media_pagamento", "feriados",
            "vesperas", "fechados_previstos", "sem_registro_inexplicado", "semana_pascoa", "semana_pre_pascoa",
            "semana_do_ano", "mes", "dezembro_fim", "log_nivel"] + [c + "_rel" for c in ESCALA] + [
            "fracao_zeros_13", "semanas_desde_venda", "idade_semanas", "preco_ultimo", "preco_rel_26"]
VAR_OFERTA = VAR_BASE + ["fracao_oferta"]
PARAMS = dict(objective="reg:tweedie", tweedie_variance_power=1.3, learning_rate=0.05, max_depth=7,
              min_child_weight=5, subsample=0.8, colsample_bytree=0.8, reg_lambda=1.0,
              tree_method="hist", enable_categorical=True, max_cat_to_onehot=1, n_jobs=10,
              random_state=SEED, eval_metric="mae")


def matriz(df, variaveis):
    X = df[variaveis].copy()
    X["categoria"] = pd.Categorical(X["categoria"], categories=sorted(base["categoria"].dropna().unique()))
    return X


def com_teto(df, prev):
    """Trava de seguranca: no maximo 3x a maior venda semanal do produto no
    ultimo ano (minimo 5), para um erro do modelo nao virar uma compra absurda."""
    teto = np.maximum(3 * df["max_52"].fillna(0).to_numpy(), 5)
    return np.minimum(prev, teto)


treino = base[completa & (base["periodo"] == "treino") & base["lag_1"].notna()]
valid = base[completa & (base["periodo"] == "validacao")]
teste = base[completa & (base["periodo"] == "teste")]
modelos_xgb, n_arvores = {}, {}
for nome, variaveis in [("xgb_sem_oferta", VAR_BASE), ("xgb_com_oferta", VAR_OFERTA)]:
    m = xgb.XGBRegressor(n_estimators=4000, early_stopping_rounds=150, **PARAMS)
    m.fit(matriz(treino, variaveis), treino["y_rel"], sample_weight=treino["nivel"],
          eval_set=[(matriz(valid, variaveis), valid["y_rel"])], sample_weight_eval_set=[valid["nivel"]], verbose=False)
    n_arvores[nome] = int(m.best_iteration) + 1
    prev = m.predict(matriz(valid, variaveis), iteration_range=(0, n_arvores[nome])) * valid["nivel"].to_numpy()
    base.loc[valid.index, f"prev_{nome}"] = com_teto(valid, prev)
    # para o teste, retreina com treino + validacao, com o numero de arvores achado na validacao
    tv = base[completa & base["periodo"].isin(["treino", "validacao"]) & base["lag_1"].notna()]
    m2 = xgb.XGBRegressor(n_estimators=int(n_arvores[nome] * 1.1), **PARAMS)
    m2.fit(matriz(tv, variaveis), tv["y_rel"], sample_weight=tv["nivel"], verbose=False)
    base.loc[teste.index, f"prev_{nome}"] = com_teto(teste, m2.predict(matriz(teste, variaveis)) * teste["nivel"].to_numpy())
    modelos_xgb[nome] = (m2, variaveis)
    print(f"{nome}: {n_arvores[nome]} arvores ({time.time() - t0:.0f}s)")

# ARIMA
EXOG = ["dias_pagamento", "dias_ate_3_pagamento", "feriados", "fechados_previstos", "sem_registro_inexplicado", "dezembro_fim",
        "semana_pascoa", "semana_pre_pascoa", "fracao_oferta"]
ORDENS = [((1,), "c"), ((1, 2), "c"), ((1, 2, 3, 4), "c"), ((1, 2, 3, 4, 52), "c"),
          ((1,), "ct"), ((1, 2), "ct"), ((1, 2, 3, 4), "ct"), ((1, 2, 3, 4, 52), "ct")]


def exog_de(g):
    ang = 2 * np.pi * g["semana_do_ano"].values / 52.18
    X = g[EXOG].astype(float).copy()
    for k in (1, 2, 3):
        X[f"sen{k}"], X[f"cos{k}"] = np.sin(k * ang), np.cos(k * ang)
    return X.values


def arima_um_passo(g, fim_ajuste, ordem):
    """Ajusta no periodo ate fim_ajuste e aplica os mesmos parametros na serie
    inteira, fazendo a previsao um passo a frente de cada semana (log1p da venda)."""
    lags, tendencia = ordem
    g = g[g["semana"] <= ultima_completa]
    y = np.log1p(g["y"].values)
    X = exog_de(g)
    n = int((g["semana"] <= fim_ajuste).sum())
    res = AutoReg(y[:n], lags=list(lags), exog=X[:n], trend=tendencia, hold_back=52).fit()
    completo = res.apply(y, exog=X)
    prev = np.full(len(y), np.nan)
    prev[52:] = completo.predict(start=52, end=len(y) - 1, dynamic=False)
    return pd.Series(np.expm1(prev).clip(min=0), index=g.index), res.aic


ordem_escolhida = {}
for pid in top_receita:
    g = base[base["produto_id"] == pid].sort_values("semana")
    aics = {}
    for o in ORDENS:
        try:
            aics[o] = arima_um_passo(g, FIM_TREINO, o)[1]
        except Exception:
            continue
    ordem = min(aics, key=aics.get)
    ordem_escolhida[int(pid)] = {"lags": list(ordem[0]), "tendencia": ordem[1]}
    prev_val, _ = arima_um_passo(g, FIM_TREINO, ordem)
    prev_tst, _ = arima_um_passo(g, FIM_VALID, ordem)
    idx_val = g.index[(g["periodo"] == "validacao").values]
    idx_tst = g.index[(g["periodo"] == "teste").values]
    base.loc[idx_val, "prev_arima"] = prev_val.reindex(idx_val)
    base.loc[idx_tst, "prev_arima"] = prev_tst.reindex(idx_tst)
print(f"Autorregressivo pronto ({time.time() - t0:.0f}s)")

# metricas
MODELOS = {
    "prev_semana_anterior": "Semana anterior",
    "prev_media_4": "Média das últimas 4 semanas",
    "prev_ano_anterior": "Mesma semana do ano anterior",
    "prev_tsb": "TSB (Croston)",
    "prev_arima": "Autorregressivo (AR)",
    "prev_xgb_sem_oferta": "XGBoost sem oferta",
    "prev_xgb_com_oferta": "XGBoost com oferta",
}


def metricas(df, col):
    d = df[["y", col]].dropna()
    if d.empty or d["y"].sum() == 0:
        return None
    e = d[col] - d["y"]
    reg = df.loc[d.index]
    mape_mask = (reg["classe"] == "Regular") & (d["y"] > 0)
    return {
        "linhas": int(len(d)),
        "wape_pct": round(float(100 * e.abs().sum() / d["y"].sum()), 2),
        "mae": round(float(e.abs().mean()), 3),
        "rmse": round(float(np.sqrt((e ** 2).mean())), 3),
        "vies_pct": round(float(100 * e.sum() / d["y"].sum()), 2),
        "mape_regulares_pct": round(float(100 * (e[mape_mask].abs() / d.loc[mape_mask, "y"]).mean()), 2) if mape_mask.any() else None,
    }


avaliacao = base[completa & base["periodo"].isin(["validacao", "teste"]) & (base["semana_valida"] == 1)].copy()
resultado = {"periodos": {"treino": f"até {FIM_TREINO.date()}", "validacao": "2025",
                          "teste": f"01/01/2026 a {(ultima_completa + pd.Timedelta(days=6)).date()}"},
             "arvores_xgb": n_arvores, "ordens_autorregressivo": ordem_escolhida, "produtos_autorregressivo": [int(p) for p in top_receita]}
for periodo in ["validacao", "teste"]:
    dfp = avaliacao[avaliacao["periodo"] == periodo]
    res = {"geral": {}, "top20": {}, "por_classe": {}, "por_categoria": {}, "pereciveis": {}}
    for col, rotulo in MODELOS.items():
        if col != "prev_arima":
            res["geral"][rotulo] = metricas(dfp, col)
            res["pereciveis"][rotulo] = metricas(dfp[dfp["perecivel"] == 1], col)
            res["por_classe"][rotulo] = {c: metricas(dfp[dfp["classe"] == c], col) for c in sorted(dfp["classe"].unique())}
            res["por_categoria"][rotulo] = {c: (metricas(dfp[dfp["categoria"] == c], col) or {}).get("wape_pct")
                                            for c in sorted(dfp["categoria"].dropna().unique())}
        res["top20"][rotulo] = metricas(dfp[dfp["top20"] == 1], col)
    resultado[periodo] = res

# modelo escolhido: menor WAPE na validacao entre os modelos que cobrem todos os produtos
cand = {k: v["wape_pct"] for k, v in resultado["validacao"]["geral"].items() if v}
escolhido = min(cand, key=cand.get)
resultado["modelo_escolhido"] = escolhido
resultado["criterio"] = "menor WAPE na validação (2025) entre os modelos que cobrem todos os produtos"

# importancia das variaveis do modelo escolhido (ou do XGBoost com oferta)
nome_xgb = "xgb_com_oferta" if "com oferta" in escolhido else "xgb_sem_oferta"
m_final, vars_final = modelos_xgb[nome_xgb]
imp = pd.Series(m_final.get_booster().get_score(importance_type="total_gain")).reindex(vars_final).fillna(0)
imp = (100 * imp / imp.sum()).sort_values(ascending=False).round(2)
imp.rename("importancia_pct").to_csv(os.path.join(PASTA, "importancia_variaveis.csv"), index_label="variavel")

# previsao da proxima semana (producao)
# retreina com todas as semanas completas e preve a semana seguinte a ultima completa
tudo = base[completa & (base["periodo"] != "futuro") & base["lag_1"].notna()]
m_prod = xgb.XGBRegressor(n_estimators=int(n_arvores[nome_xgb] * 1.15), **PARAMS)
m_prod.fit(matriz(tudo, vars_final), tudo["y_rel"], sample_weight=tudo["nivel"], verbose=False)
m_prod.save_model(os.path.join(PASTA, "modelo_xgb.json"))
proxima = base[base["semana"] == ultima_completa + pd.Timedelta(days=7)].copy()
proxima["fracao_oferta"] = 0.0          # sem encarte informado: preve sem oferta
proxima["sem_registro_inexplicado"] = 0  # loja aberta normalmente
proxima["previsao"] = com_teto(proxima, m_prod.predict(matriz(proxima, vars_final)) * proxima["nivel"].to_numpy())
saida_prox = proxima[["produto_id", "produto", "categoria", "unidade", "semana", "previsao", "media_4", "lag_52"]].rename(
    columns={"media_4": "media_ultimas_4_semanas", "lag_52": "mesma_semana_ano_anterior"})
saida_prox["previsao"] = saida_prox["previsao"].round(1)
saida_prox.sort_values("previsao", ascending=False).to_csv(
    os.path.join(PASTA, "previsao_proxima_semana.csv"), index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
resultado["proxima_semana"] = {"inicio": str((ultima_completa + pd.Timedelta(days=7)).date()),
                               "produtos": int(len(proxima)), "modelo": nome_xgb}

cols = ["produto_id", "produto", "categoria", "classe", "perecivel", "top20", "semana", "periodo", "y"] + list(MODELOS)
avaliacao[cols].to_parquet(os.path.join(PASTA, "previsoes_validacao_teste.parquet"), index=False)
# todas as semanas completas de validacao e teste (inclusive as fora da avaliacao), usadas
# pelo backtest da reposicao
todas = base[completa & base["periodo"].isin(["validacao", "teste"])]
todas[cols + ["semana_valida"]].to_parquet(os.path.join(PASTA, "previsoes_semanais.parquet"), index=False)
json.dump(resultado, open(os.path.join(PASTA, "metricas.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

print(f"\nModelo escolhido: {escolhido}  ({time.time() - t0:.0f}s)")
for periodo in ["validacao", "teste"]:
    print(f"\n== {periodo.upper()} (todos os produtos)")
    for rot, mt in resultado[periodo]["geral"].items():
        if mt:
            print(f"  {rot:<30} WAPE {mt['wape_pct']:6.2f}%  MAE {mt['mae']:7.2f}  RMSE {mt['rmse']:7.2f}  viés {mt['vies_pct']:+6.2f}%  MAPE reg {mt['mape_regulares_pct']}")
    print(f"== {periodo.upper()} (20 produtos de maior receita)")
    for rot, mt in resultado[periodo]["top20"].items():
        if mt:
            print(f"  {rot:<30} WAPE {mt['wape_pct']:6.2f}%  MAE {mt['mae']:7.2f}  viés {mt['vies_pct']:+6.2f}%")
print("\nImportância (top 10):", imp.head(10).to_dict())
