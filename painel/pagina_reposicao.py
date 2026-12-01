# -*- coding: utf-8 -*-
import json
import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA = os.path.join(RAIZ, "dados", "reposicao")
COR_SIS = "#2a78d6"
COR_EXP = "#eb6834"
COR_VENDA = "#1f2a24"
CORES_ALERTA = {"Repor com urgência": "#e34948", "Risco de vencer": "#eda100", "Repor": "#2a78d6", "Estoque suficiente": "#1baf7a"}


@st.cache_data(ttl=3600)  # o job das 6h atualiza os arquivos; o painel relê a cada hora
def carregar():
    bt = json.load(open(os.path.join(PASTA, "backtest.json"), encoding="utf-8"))
    sug = pd.read_csv(os.path.join(PASTA, "sugestao_compra.csv"))
    diario = pd.read_parquet(os.path.join(PASTA, "estoque_diario.parquet"))
    prod = pd.read_csv(os.path.join(PASTA, "backtest_produtos.csv"))
    cat = pd.read_csv(os.path.join(RAIZ, "config", "premissas_categorias.csv"), encoding="utf-8-sig")
    return bt, sug, diario, prod, cat


def brl(v):
    return "R$ " + f"{v:,.0f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct(v, casas=1):
    return f"{v:.{casas}f}%".replace(".", ",")


def data_br(iso):
    return "/".join(reversed(iso.split("-")))


bt, sug, diario, prod, cat = carregar()
exp, sis = bt["experiencia"]["geral"], bt["sistema"]["geral"]

st.markdown("<p style='color:#1f5c43;font-weight:600;font-size:.8rem;letter-spacing:.06em;text-transform:uppercase;"
            "margin-bottom:-.6rem'>Lógica de reposição</p>", unsafe_allow_html=True)
st.title("Quanto e quando comprar")
st.markdown(
    "A cada dia de pedido, o sistema compra o que falta para cobrir a **venda prevista até a próxima entrega** mais um "
    "**estoque de segurança** do tamanho do erro da previsão. Nos perecíveis, não compra mais do que deve ser vendido "
    "antes de vencer. A compra é arredondada para a embalagem."
)
st.info("A base de vendas não tem estoque: o estoque usado aqui é **estimado** a partir das vendas. Prazos, validades, "
        "embalagens e níveis de serviço são **premissas** editáveis em `config/premissas_categorias.csv` e "
        "`config/premissas_produtos.csv`. Com o estoque contado em `config/estoque_atual.csv`, a sugestão passa a usá-lo.")
st.divider()

# comparacao
ini, fim = bt["periodo"]
st.subheader("Compra pelo sistema × compra por experiência")
st.caption(f"Backtest dia a dia de {data_br(ini)} a {data_br(fim)}, com a venda de cada dia, nas semanas que o modelo "
           f"de previsão não viu. A compra por experiência repõe a venda média das últimas 4 semanas com margem de "
           f"{str(bt['margem_dono']).replace('.', ',')}× — o jeito de comprar de hoje. As duas usam os mesmos dias de pedido, prazos e validades.")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Demanda atendida", pct(sis["atendimento_pct"]), f"{(sis['atendimento_pct'] - exp['atendimento_pct']):+.1f}".replace(".", ",") + " p.p.")
c2.metric("Perda por vencimento", brl(sis["perda_vencimento_rs"]),
          f"{100 * (sis['perda_vencimento_rs'] / exp['perda_vencimento_rs'] - 1):+.0f}%", delta_color="inverse")
c3.metric("Venda perdida por falta", brl(sis["venda_perdida_rs"]),
          f"{100 * (sis['venda_perdida_rs'] / exp['venda_perdida_rs'] - 1):+.0f}%", delta_color="inverse")
c4.metric("Estoque médio (a custo)", brl(sis["estoque_medio_rs"]),
          f"{100 * (sis['estoque_medio_rs'] / exp['estoque_medio_rs'] - 1):+.0f}%", delta_color="inverse")
st.caption("Valores do sistema; a variação é em relação à compra por experiência.")

linhas = []
for rec, nome in [("geral", "Todos"), ("pereciveis", "Perecíveis"), ("nao_pereciveis", "Não perecíveis")]:
    for pol, rot in [("experiencia", "Experiência"), ("sistema", "Sistema")]:
        r = bt[pol][rec]
        linhas.append({"Produtos": nome, "Compra": rot, "Demanda atendida": pct(r["atendimento_pct"]),
                       "Produto-dias com falta": pct(r["produto_dias_com_falta_pct"]), "Venda perdida": brl(r["venda_perdida_rs"]),
                       "Perda por vencimento": brl(r["perda_vencimento_rs"]),
                       "Perda (% das compras)": pct(r["perda_pct_compras"]) if r["perda_pct_compras"] is not None else "—",
                       "Estoque médio": brl(r["estoque_medio_rs"])})
st.dataframe(pd.DataFrame(linhas), hide_index=True, width="stretch")
st.divider()

# fronteira
st.subheader("Mais atendimento com menos perda")
sens = pd.DataFrame(bt["sensibilidade"])
fig = go.Figure()
d = sens[sens["politica"] == "Compra por experiência"]
fig.add_trace(go.Scatter(
    x=d["perda_vencimento_rs"], y=d["atendimento_pct"], mode="lines+markers+text", name="Compra por experiência",
    line=dict(color=COR_EXP, width=2), marker=dict(size=9, color=COR_EXP), text=d["parametro"], textposition="top center",
    textfont=dict(size=10, color="#555"),
    hovertemplate="Compra por experiência<br>%{text}<br>Atendimento %{y:.1f}%<br>Perda R$ %{x:,.0f}<extra></extra>"))
d = sens[sens["politica"] == "Compra pelo sistema"]
padrao = d["parametro"] == "nível padrão"
fig.add_trace(go.Scatter(
    x=d["perda_vencimento_rs"], y=d["atendimento_pct"], mode="markers+text", name="Compra pelo sistema",
    marker=dict(size=[16 if x else 9 for x in padrao], color=COR_SIS, line=dict(color="white", width=2)),
    text=["nível adotado" if x else t for x, t in zip(padrao, d["parametro"])], textposition="top center",
    textfont=dict(size=10, color="#555"),
    hovertemplate="Compra pelo sistema<br>%{text}<br>Atendimento %{y:.1f}%<br>Perda R$ %{x:,.0f}<extra></extra>"))
fig.update_layout(height=380, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white", separators=",.",
                  xaxis=dict(title="Perda por vencimento no período (a custo)", gridcolor="#eee", tickprefix="R$ ", tickformat=",.0f"),
                  yaxis=dict(title="Demanda atendida (%)", gridcolor="#eee"), legend=dict(orientation="h", y=1.08, x=0))
st.plotly_chart(fig, width="stretch")
st.caption("Cada ponto é uma forma de calibrar a compra. Na compra por experiência, comprar com mais margem atende mais, "
           "mas a perda cresce rápido. Os pontos do sistema ficam acima e à esquerda: para o mesmo atendimento, perdem menos. "
           "O nível adotado usa nível de serviço menor nos perecíveis (65% a 80%) e 95% nos demais.")
st.divider()

# estoque de um produto
st.subheader("Estoque de um produto ao longo do período")
ordem_prod = prod.sort_values("demanda", ascending=False)["produto"].tolist()
escolha = st.selectbox("Produto", ordem_prod, index=0)
pid = int(prod.loc[prod["produto"] == escolha, "produto_id"].iloc[0])
d = diario[diario["produto_id"] == pid]
fig = go.Figure()
for pol, cor, nome in [("experiencia", COR_EXP, "Estoque — compra por experiência"), ("sistema", COR_SIS, "Estoque — compra pelo sistema")]:
    x = d[d["politica"] == pol]
    fig.add_trace(go.Scatter(x=x["data"], y=x["estoque"], name=nome, mode="lines", line=dict(color=cor, width=1.8),
                             hovertemplate="%{x|%d/%m}<br>" + nome + ": %{y:.1f}<extra></extra>"))
v = d[d["politica"] == "sistema"]
fig.add_trace(go.Bar(x=v["data"], y=v["venda"], name="Venda do dia", marker_color="#c9cec9",
                     hovertemplate="%{x|%d/%m}<br>Venda: %{y:.1f}<extra></extra>"))
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
marcas = pd.date_range(d["data"].min(), d["data"].max(), freq="MS")
fig.update_xaxes(tickvals=marcas, ticktext=[f"{MESES[m.month - 1]}/{m:%y}" for m in marcas])
fig.update_layout(height=360, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white", hovermode="x unified", separators=",.",
                  yaxis=dict(title="Quantidade", gridcolor="#eee", rangemode="tozero"), legend=dict(orientation="h", y=1.1, x=0))
st.plotly_chart(fig, width="stretch")
p = prod[prod["produto_id"] == pid].iloc[0]
st.caption(
    f"No período: demanda atendida {pct(100 * p['atendida_experiencia'] / p['demanda'])} na compra por experiência e "
    f"{pct(100 * p['atendida_sistema'] / p['demanda'])} pelo sistema; vencido {p['perda_experiencia']:.0f} × {p['perda_sistema']:.0f}."
)
st.divider()

# sugestao
semana = pd.Timestamp(bt["sugestao"]["semana"])
st.subheader(f"Sugestão de compra para a semana de {semana:%d/%m/%Y}")
st.caption(f"Estoque {bt['sugestao']['fonte_estoque']}. Previsão sem oferta do encarte.")
cont = sug["alerta"].value_counts()
cols = st.columns(5)
for col, alerta in zip(cols, ["Repor com urgência", "Risco de vencer", "Repor", "Estoque suficiente"]):
    col.metric(alerta, int(cont.get(alerta, 0)))
cols[4].metric("Compra sugerida (a custo)", brl(bt["sugestao"]["compra_total_rs"]))
filtro = st.multiselect("Mostrar", list(CORES_ALERTA), default=["Repor com urgência", "Risco de vencer", "Repor"])
busca = st.text_input("Buscar produto", "")
t = sug[sug["alerta"].isin(filtro)]
if busca:
    t = t[t["produto"].str.contains(busca, case=False, na=False)]
tab = pd.DataFrame({
    "Alerta": t["alerta"], "Produto": t["produto"], "Categoria": t["categoria"], "Un.": t["unidade"],
    "Estoque": t["estoque_atual"], "Previsão da semana": t["previsao_semana"],
    "Comprar": t["compra_sugerida"], "Custo estimado": t["custo_estimado"].map(lambda v: brl(v) if pd.notna(v) else "—"),
    "O que fazer": t["acao"],
})
st.dataframe(tab, hide_index=True, width="stretch", height=420)
st.caption("Repor com urgência: o estoque deve acabar antes de o pedido chegar. Risco de vencer: parte do estoque perecível "
           "deve vencer antes de ser vendida — não comprar e avaliar oferta.")

sr = bt.get("semana_conferida", {})
if "sistema" in sr:
    a, b = sr["experiencia"]["geral"], sr["sistema"]["geral"]
    st.caption(
        f"Conferência com a semana seguinte ({data_br(sr['semana'][0])} a {data_br(sr['semana'][1])}, vendas do banco do PDV): "
        f"seguindo a sugestão, a demanda atendida seria {pct(b['atendimento_pct'])} (compra por experiência: {pct(a['atendimento_pct'])}) "
        f"e a perda por vencimento {brl(b['perda_vencimento_rs'])} (experiência: {brl(a['perda_vencimento_rs'])})."
        .replace("$", "\$")
    )

with st.expander("Premissas por categoria"):
    st.dataframe(cat.rename(columns={
        "categoria": "Categoria", "revisao_dias": "Pedido a cada (dias)", "prazo_entrega_dias": "Prazo de entrega (dias)",
        "validade_dias": "Validade padrão (dias)", "nivel_servico": "Nível de serviço", "embalagem": "Embalagem",
        "custo_pct_preco": "Custo (% do preço)"}), hide_index=True, width="stretch")
