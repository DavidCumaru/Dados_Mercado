# -*- coding: utf-8 -*-
import json
import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA = os.path.join(RAIZ, "dados", "modelagem")

COR_DESTAQUE = "#2a78d6"
COR_BASE = "#eb6834"
COR_VENDA = "#1f2a24"
COR_CINZA = "#b5b3ab"
ESCOLHIDO = "XGBoost com oferta"
REFERENCIA = "Média das últimas 4 semanas"
NOMES_VARIAVEIS = {
    "produto_id": "Produto", "media_26": "Média das últimas 26 semanas", "media_13": "Média das últimas 13 semanas",
    "media_8": "Média das últimas 8 semanas", "media_4": "Média das últimas 4 semanas", "lag_1": "Venda da semana anterior",
    "lag_2": "Venda de 2 semanas atrás", "lag_52": "Mesma semana do ano anterior", "ano_passado_media3": "Semanas vizinhas do ano anterior",
    "semana_do_ano": "Semana do ano", "mes": "Mês", "semanas_desde_venda": "Semanas desde a última venda",
    "fracao_oferta": "Oferta do encarte", "dias_ate_3_pagamento": "Dias perto do pagamento", "dist_media_pagamento": "Distância do pagamento",
    "dias_pagamento": "Dias 5 e 20 na semana", "preco_rel_26": "Preço vs. média recente", "preco_ultimo": "Preço atual",
    "desvio_8": "Oscilação recente", "fracao_zeros_13": "Semanas sem venda (13 sem.)", "idade_semanas": "Tempo no catálogo",
    "dezembro_fim": "Fim de dezembro", "feriados": "Feriados na semana", "categoria": "Categoria",
}


@st.cache_data(ttl=3600)  # o job das 6h atualiza os arquivos; o painel relê a cada hora
def carregar():
    metr = json.load(open(os.path.join(PASTA, "metricas.json"), encoding="utf-8"))
    prev = pd.read_parquet(os.path.join(PASTA, "previsoes_validacao_teste.parquet"))
    prox = pd.read_csv(os.path.join(PASTA, "previsao_proxima_semana.csv"), parse_dates=["semana"])
    imp = pd.read_csv(os.path.join(PASTA, "importancia_variaveis.csv"))
    return metr, prev, prox, imp


def data_br(texto):
    """'01/01/2026 a 2026-09-27' -> '01/01/2026 a 27/09/2026'."""
    return " ".join("/".join(reversed(t.split("-"))) if t.count("-") == 2 else t for t in texto.split())


def pct(v, casas=1):
    return f"{v:.{casas}f}%".replace(".", ",")


def num(v, casas=1):
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


metr, prev, prox, imp = carregar()
teste = metr["teste"]
geral = teste["geral"]
ganho = 100 * (1 - geral[ESCOLHIDO]["wape_pct"] / geral[REFERENCIA]["wape_pct"])

st.markdown("<p style='color:#1f5c43;font-weight:600;font-size:.8rem;letter-spacing:.06em;text-transform:uppercase;"
            "margin-bottom:-.6rem'>Modelagem preditiva</p>", unsafe_allow_html=True)
st.title("Previsão de vendas da próxima semana")
st.markdown(
    f"Um modelo único (XGBoost) prevê a venda de cada produto na semana seguinte. Ele foi treinado até 2024, "
    f"ajustado em 2025 e testado em semanas de 2026 que nunca viu ({data_br(metr['periodos']['teste'])})."
)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Erro do modelo (WAPE, teste)", pct(geral[ESCOLHIDO]["wape_pct"]))
c2.metric("Erro da média de 4 semanas", pct(geral[REFERENCIA]["wape_pct"]))
c3.metric("Redução do erro", pct(ganho, 0))
c4.metric("Erro nos 20 maiores produtos", pct(teste["top20"][ESCOLHIDO]["wape_pct"]))
st.caption("WAPE = soma dos erros absolutos ÷ venda total. Um WAPE de 20% quer dizer que, somando todos os produtos, "
           "a previsão errou o equivalente a 20% do que foi vendido.")
st.divider()

# comparacao
st.subheader("O XGBoost erra menos que todas as alternativas")
periodo = st.radio("Período", ["teste", "validacao"], horizontal=True,
                   format_func=lambda p: "Teste (2026)" if p == "teste" else "Validação (2025)")
g = {k: v for k, v in metr[periodo]["geral"].items() if v}
ordem = sorted(g, key=lambda k: g[k]["wape_pct"], reverse=True)
fig = go.Figure(go.Bar(
    x=[g[k]["wape_pct"] for k in ordem], y=ordem, orientation="h",
    marker_color=[COR_DESTAQUE if k == ESCOLHIDO else COR_CINZA for k in ordem],
    text=[pct(g[k]["wape_pct"]) for k in ordem], textposition="outside",
    hovertemplate="%{y}<br>WAPE %{x:.1f}%<extra></extra>"))
fig.update_layout(height=320, margin=dict(l=10, r=40, t=10, b=10), plot_bgcolor="white",
                  xaxis=dict(title="WAPE (%) — todos os produtos", gridcolor="#eee",
                             range=[0, max(v["wape_pct"] for v in g.values()) * 1.15]))
st.plotly_chart(fig, width="stretch")
tab = pd.DataFrame([
    {"Modelo": k, "WAPE": pct(v["wape_pct"]), "MAE": num(v["mae"], 2), "RMSE": num(v["rmse"], 2),
     "Viés": pct(v["vies_pct"]), "MAPE (regulares)": pct(v["mape_regulares_pct"]) if v["mape_regulares_pct"] else "—"}
    for k, v in sorted(g.items(), key=lambda kv: kv[1]["wape_pct"])])
st.dataframe(tab, hide_index=True, width="stretch")
t20 = metr[periodo]["top20"]
st.caption(
    f"Nos 20 produtos de maior receita entra também o modelo autorregressivo (série temporal, família ARIMA): "
    f"WAPE {pct(t20['Autorregressivo (AR)']['wape_pct'])}, contra {pct(t20[ESCOLHIDO]['wape_pct'])} do XGBoost. "
    "O ARIMA completo não pôde ser usado porque a política de controle de aplicativos do Windows bloqueia a biblioteca dele."
)
st.divider()

# previsto x realizado
st.subheader("Previsto × realizado por produto")
volume = prev.groupby("produto")["y"].sum().sort_values(ascending=False)
produto = st.selectbox("Produto", list(volume.index), index=0)
d = prev[prev["produto"] == produto].sort_values("semana")
fig = go.Figure()
fig.add_trace(go.Scatter(x=d["semana"], y=d["y"], name="Vendido", mode="lines", line=dict(color=COR_VENDA, width=2.5),
                         hovertemplate="%{x|%d/%m/%Y}<br>Vendido: %{y:.1f}<extra></extra>"))
fig.add_trace(go.Scatter(x=d["semana"], y=d["prev_xgb_com_oferta"], name="Previsão XGBoost", mode="lines",
                         line=dict(color=COR_DESTAQUE, width=2), hovertemplate="Previsão: %{y:.1f}<extra></extra>"))
fig.add_trace(go.Scatter(x=d["semana"], y=d["prev_media_4"], name="Média de 4 semanas", mode="lines",
                         line=dict(color=COR_BASE, width=1.5, dash="dot"), hovertemplate="Média 4 sem.: %{y:.1f}<extra></extra>"))
inicio_teste = d.loc[d["periodo"] == "teste", "semana"].min()
if pd.notna(inicio_teste):
    fig.add_vline(x=inicio_teste, line=dict(color="#999", dash="dash", width=1))
    fig.add_annotation(x=inicio_teste, y=1.06, yref="paper", text="início do teste", showarrow=False, font=dict(size=11, color="#666"))
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
marcas = pd.date_range(d["semana"].min().to_period("Q").to_timestamp(), d["semana"].max(), freq="QS")
fig.update_xaxes(tickvals=marcas, ticktext=[f"{MESES[m.month - 1]}/{m:%y}" for m in marcas])
fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), plot_bgcolor="white", hovermode="x unified",
                  yaxis=dict(title="Quantidade por semana", gridcolor="#eee", rangemode="tozero"),
                  legend=dict(orientation="h", y=1.12, x=0))
st.plotly_chart(fig, width="stretch")
dt = d[d["periodo"] == "teste"]
if len(dt) and dt["y"].sum() > 0:
    e1 = (dt["prev_xgb_com_oferta"] - dt["y"]).abs().sum() / dt["y"].sum()
    e2 = (dt["prev_media_4"] - dt["y"]).abs().sum() / dt["y"].sum()
    st.caption(f"Erro deste produto no teste: XGBoost {pct(100 * e1)} · média de 4 semanas {pct(100 * e2)}.")
st.divider()

# por tipo
st.subheader("Onde o modelo acerta mais e menos")
col1, col2 = st.columns(2)
with col1:
    pc = teste["por_classe"]
    classes = [c for c in ["Regular", "Errática", "Intermitente", "Irregular"] if pc[ESCOLHIDO].get(c)]
    fig = go.Figure()
    for nome, cor in [(REFERENCIA, COR_BASE), (ESCOLHIDO, COR_DESTAQUE)]:
        fig.add_trace(go.Bar(x=classes, y=[pc[nome][c]["wape_pct"] for c in classes], name=nome, marker_color=cor,
                             hovertemplate="%{x}<br>WAPE %{y:.1f}%<extra>" + nome + "</extra>"))
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="white", barmode="group",
                      title=dict(text="Erro por tipo de demanda (teste)", font=dict(size=13)),
                      yaxis=dict(title="WAPE (%)", gridcolor="#eee"), legend=dict(orientation="h", y=-0.15))
    st.plotly_chart(fig, width="stretch")
with col2:
    cat = teste["por_categoria"]
    cats = sorted(cat[ESCOLHIDO], key=lambda c: cat[ESCOLHIDO][c] or 0)
    fig = go.Figure()
    for nome, cor in [(REFERENCIA, COR_BASE), (ESCOLHIDO, COR_DESTAQUE)]:
        fig.add_trace(go.Bar(y=cats, x=[cat[nome][c] for c in cats], name=nome, marker_color=cor, orientation="h",
                             hovertemplate="%{y}<br>WAPE %{x:.1f}%<extra>" + nome + "</extra>"))
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="white", barmode="group",
                      title=dict(text="Erro por categoria (teste)", font=dict(size=13)),
                      xaxis=dict(title="WAPE (%)", gridcolor="#eee"), showlegend=False)
    st.plotly_chart(fig, width="stretch")
st.caption(
    f"Produtos regulares têm erro de {pct(pc[ESCOLHIDO]['Regular']['wape_pct'])}; os intermitentes, que vendem pouco e de forma "
    f"espaçada, {pct(pc[ESCOLHIDO]['Intermitente']['wape_pct'])}. Nos perecíveis o erro é de "
    f"{pct(teste['pereciveis'][ESCOLHIDO]['wape_pct'])}."
)
st.divider()

# proxima semana
inicio = prox["semana"].iloc[0]
st.subheader(f"Previsão da semana de {inicio:%d/%m} a {(inicio + pd.Timedelta(days=6)):%d/%m/%Y}")
st.caption("Previsão sem oferta do encarte (o encarte da semana ainda não foi informado). Produtos que entrarem em oferta "
           "tendem a vender mais do que o previsto.")
busca = st.text_input("Buscar produto", "")
p = prox.copy()
if busca:
    p = p[p["produto"].str.contains(busca, case=False, na=False)]
p = p.assign(
    Previsão=p["previsao"].map(lambda v: num(v)),
    **{"Média 4 semanas": p["media_ultimas_4_semanas"].map(lambda v: num(v) if pd.notna(v) else "—"),
       "Mesma semana ano anterior": p["mesma_semana_ano_anterior"].map(lambda v: num(v) if pd.notna(v) else "—")},
).rename(columns={"produto": "Produto", "categoria": "Categoria", "unidade": "Unidade"})
st.dataframe(p[["Produto", "Categoria", "Unidade", "Previsão", "Média 4 semanas", "Mesma semana ano anterior"]],
             hide_index=True, width="stretch", height=380)
st.divider()

# importancia
st.subheader("O que mais pesa na previsão")
top = imp.head(10).iloc[::-1]
fig = go.Figure(go.Bar(x=top["importancia_pct"], y=top["variavel"].map(lambda v: NOMES_VARIAVEIS.get(v, v)),
                       orientation="h", marker_color=COR_DESTAQUE, text=top["importancia_pct"].map(lambda v: pct(v)),
                       textposition="outside", hovertemplate="%{y}<br>%{x:.1f}% do ganho<extra></extra>"))
fig.update_layout(height=360, margin=dict(l=10, r=40, t=10, b=10), plot_bgcolor="white",
                  xaxis=dict(title="Participação no ganho do modelo (%)", gridcolor="#eee",
                             range=[0, top["importancia_pct"].max() * 1.15]))
st.plotly_chart(fig, width="stretch")
st.caption("O modelo se apoia principalmente no nível de venda de cada produto (médias recentes) e ajusta pela época do ano, "
           "dias de pagamento, feriados, preço e oferta.")
