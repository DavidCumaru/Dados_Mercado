# -*- coding: utf-8 -*-
import json
import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(RAIZ, "dados", "analises", "eda_dados.json")

COR_AZUL = "#2a78d6"
COR_LARANJA = "#eb6834"
COR_AGUA = "#1baf7a"
COR_AMARELO = "#eda100"
COR_MAGENTA = "#e87ba4"
COR_VERMELHO = "#e34948"
COR_VERDE_MARCA = "#1f5c43"


@st.cache_data(ttl=3600)  # o job das 6h atualiza os arquivos; o painel relê a cada hora
def carregar_dados():
    with open(DATA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def fmt_brl(v):
    return "R$ " + f"{v:,.0f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_brl_cents(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


data = carregar_dados()

st.markdown(
    """
    <style>
      .eyebrow { color: #1f5c43; font-weight: 600; font-size: 0.8rem;
                 letter-spacing: .06em; text-transform: uppercase; margin-bottom: -0.6rem; }
      .lede { color: #555; font-size: 1.02rem; max-width: 70ch; }
      div[data-testid="stMetricValue"] { font-size: 1.4rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown("<p class='eyebrow'>Análise exploratória</p>", unsafe_allow_html=True)
st.title("Raio-X do Mercado MM")
st.markdown(
    "<p class='lede'>Panorama do histórico de vendas: quando o movimento é mais forte, quais produtos "
    "puxam a receita e como o comportamento de compra mudou ao longo dos anos — a base para decidir "
    "como montar o modelo de previsão.</p>",
    unsafe_allow_html=True,
)
cob = data["resumo_cobertura"]
di = "/".join(reversed(cob["data_inicio"].split("-")))
df_ = "/".join(reversed(cob["data_fim"].split("-")))
st.caption(
    f"Período analisado: **{di}** a **{df_}** · {cob['dias_sem_venda']} dias sem venda "
    f"registrados ({cob['pct_dias_sem_venda']}% do período)"
)

g = data["numeros_gerais"]
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Receita total do período", fmt_brl(g["receita_total"]))
c2.metric("Ticket médio", fmt_brl_cents(g["ticket_medio_geral"]))
c3.metric("Cupons emitidos", f"{g['total_cupons']:,}".replace(",", "."))
c4.metric("Itens vendidos", f"{g['total_itens']:,}".replace(",", "."))
c5.metric("Produtos no catálogo", g["produtos_distintos"])

st.divider()

# Sazonalidade semanal
st.subheader("O movimento varia forte pelo dia da semana")
dow = pd.DataFrame(data["por_dia_semana"])
max_row = dow.loc[dow["receita_media"].idxmax()]
min_row = dow.loc[dow["receita_media"].idxmin()]
st.caption(
    f"{max_row['dia']} é o dia de maior movimento ({fmt_brl(max_row['receita_media'])} em média) — "
    f"{round((max_row['receita_media'] / min_row['receita_media'] - 1) * 100)}% a mais que "
    f"{min_row['dia'].lower()}, o dia mais fraco."
)
fig = go.Figure(go.Bar(x=dow["dia"], y=dow["receita_media"], marker_color=COR_AZUL))
fig.update_layout(
    height=320, margin=dict(l=10, r=10, t=10, b=10),
    yaxis_title="Receita média por dia", yaxis_tickprefix="R$ ",
    plot_bgcolor="white",
)
st.plotly_chart(fig, width="stretch")

# Efeito dia de pagamento
st.subheader("Dia de pagamento puxa as vendas pra cima")
pay = pd.DataFrame(data["efeito_pagamento"])
pay["rotulo"] = pay["distancia_dias"].apply(lambda d: "dia 5/20" if d == 0 else f"{d}d depois")
peak = pay.iloc[0]
farthest = pay.iloc[-1]
st.caption(
    f"Vendas no dia do pagamento (5 ou 20) são {round((peak['receita_media'] / farthest['receita_media'] - 1) * 100)}% "
    "maiores que dez dias depois — um sinalizador forte de quando repor estoque de giro rápido."
)
fig = go.Figure(go.Bar(x=pay["rotulo"], y=pay["receita_media"], marker_color=COR_AGUA))
fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), yaxis_tickprefix="R$ ", plot_bgcolor="white")
st.plotly_chart(fig, width="stretch")

# Sazonalidade mensal
st.subheader("Dezembro dispara, janeiro esfria")
month = pd.DataFrame(data["sazonalidade_mensal"])
month["desvio"] = month["indice"] - 1
dec = month[month["mes"] == "Dez"].iloc[0]
jan = month[month["mes"] == "Jan"].iloc[0]
st.caption(
    f"Dezembro vende {round(dec['desvio'] * 100)}% acima da média do ano; janeiro cai "
    f"{round(-jan['desvio'] * 100)}% abaixo — o padrão de festas de fim de ano e ressaca "
    "pós-Natal aparece nítido nos dados."
)
cores_mes = [COR_AZUL if v >= 0 else COR_VERMELHO for v in month["desvio"]]
fig = go.Figure(go.Bar(x=month["mes"], y=month["desvio"], marker_color=cores_mes))
fig.update_layout(
    height=320, margin=dict(l=10, r=10, t=10, b=10),
    yaxis_title="Desvio vs. média do ano", yaxis_tickformat=".0%", plot_bgcolor="white",
)
fig.add_hline(y=0, line_color="#999")
st.plotly_chart(fig, width="stretch")

# Evolucao anual
st.subheader("Receita ao longo dos anos")
anos = pd.DataFrame(data["evolucao_anual"])
primeiro = anos.iloc[0]
ultimo_completo = anos[~anos["parcial"]].iloc[-1]
parcial_row = anos[anos["parcial"]]
sufixo = f" ({int(parcial_row.iloc[0]['ano'])} ainda está em andamento)" if len(parcial_row) else ""
st.caption(
    f"Receita cresceu de {fmt_brl(primeiro['receita_total'])} em {int(primeiro['ano'])} para "
    f"{fmt_brl(ultimo_completo['receita_total'])} em {int(ultimo_completo['ano'])}{sufixo}."
)
fig = go.Figure(go.Scatter(
    x=anos["ano"], y=anos["receita_total"], mode="lines+markers",
    line=dict(color=COR_AZUL, width=3), fill="tozeroy", fillcolor="rgba(42,120,214,0.10)",
    marker=dict(size=7),
))
fig.update_layout(height=340, margin=dict(l=10, r=10, t=10, b=10), yaxis_tickprefix="R$ ", plot_bgcolor="white")
st.plotly_chart(fig, width="stretch")

# Mix de pagamento
st.subheader("Forma de pagamento mudou completamente")
mix = pd.DataFrame(data["mix_pagamento_anual"])
_ini, _fim = mix["ano"].min(), mix["ano"].max()
_pct = lambda ano, forma: 100 * mix[(mix["ano"] == ano) & (mix["forma"] == forma)]["pct"].sum()
st.caption(
    f"Dinheiro caiu de {_pct(_ini, 'Dinheiro'):.0f}% da receita em {_ini} para {_pct(_fim, 'Dinheiro'):.0f}% "
    f"em {_fim}. O Pix não existia antes de novembro/2020 e já responde por {_pct(_fim, 'Pix'):.0f}% da receita; "
    f"o crédito ({_pct(_fim, 'Cartão crédito'):.0f}%) fica com as compras maiores."
)
pivot = mix.pivot(index="ano", columns="forma", values="pct").fillna(0)
ordem = ["Dinheiro", "Cartão débito", "Cartão crédito", "Cheque", "Pix", "Vale-alimentação", "Fiado"]
cores = {"Dinheiro": COR_AZUL, "Cartão débito": COR_LARANJA, "Cartão crédito": COR_AGUA,
         "Cheque": COR_AMARELO, "Pix": COR_MAGENTA, "Vale-alimentação": "#7a6ff0", "Fiado": "#8a6d3b"}
fig = go.Figure()
for forma in ordem:
    if forma in pivot.columns:
        fig.add_trace(go.Bar(x=pivot.index, y=pivot[forma], name=forma, marker_color=cores[forma]))
fig.update_layout(
    barmode="stack", height=340, margin=dict(l=10, r=10, t=10, b=10),
    yaxis_tickformat=".0%", plot_bgcolor="white",
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
)
st.plotly_chart(fig, width="stretch")

# Produtos e categoria
col_a, col_b = st.columns([1.3, 1])
with col_a:
    st.subheader("O que mais traz receita")
    top = pd.DataFrame(data["top_produtos_receita"]).sort_values("receita")
    st.caption(
        f"{top.iloc[-1]['produto']} lidera a receita — os itens de maior giro concentram boa parte "
        "do faturamento e merecem atenção prioritária no modelo de reposição."
    )
    fig = go.Figure(go.Bar(x=top["receita"], y=top["produto"], orientation="h", marker_color=COR_AZUL))
    fig.update_layout(height=380, margin=dict(l=10, r=10, t=10, b=10), xaxis_tickprefix="R$ ", plot_bgcolor="white")
    st.plotly_chart(fig, width="stretch")

with col_b:
    st.subheader("Por categoria")
    cat = pd.DataFrame(data["mix_categoria"])
    cat["receita_fmt"] = cat["receita"].apply(fmt_brl)
    st.dataframe(
        cat[["categoria", "receita_fmt"]].rename(columns={"categoria": "Categoria", "receita_fmt": "Receita"}),
        hide_index=True, width="stretch", height=380,
    )

st.divider()

# Conclusoes
st.subheader("O que isso significa para a previsão")
st.markdown(
    f"""
- **Sazonalidade semanal, mensal e de calendário de pagamento são fortes e consistentes** — um modelo
  que ignore essas features (dia da semana, proximidade do dia 5/20, mês) vai errar sistematicamente.
- **Dezembro e o período pré-Carnaval concentram picos** que precisam de tratamento sazonal explícito,
  não só uma média móvel simples.
- **Poucos produtos concentram grande parte da receita** — faz sentido priorizar a previsão nesses itens
  antes de tentar cobrir o catálogo inteiro.
- **{cob['pct_dias_sem_venda']}% dos dias não têm venda registrada** — o modelo precisa tratar esses gaps
  como ausência de operação, não como demanda zero.
"""
)

st.caption(f"Histórico de vendas do Mercado MM · {di} – {df_} · projeto de previsão de vendas e reposição")
