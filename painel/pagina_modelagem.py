# -*- coding: utf-8 -*-
import json
import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(RAIZ, "dados", "analises", "eda_modelagem.json")

COR_AZUL = "#2a78d6"
COR_LARANJA = "#eb6834"
COR_AGUA = "#1baf7a"
COR_AMARELO = "#eda100"
COR_MAGENTA = "#e87ba4"
COR_VERMELHO = "#e34948"
COR_CINZA = "#b5b3ab"
CORES_CLASSE = {"Regular": COR_AZUL, "Intermitente": COR_LARANJA, "Irregular": COR_MAGENTA, "Errática": COR_AGUA}


@st.cache_data(ttl=3600)  # o job das 6h atualiza os arquivos; o painel relê a cada hora
def carregar():
    with open(DATA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


d = carregar()

st.title("Preparação para modelagem")
st.markdown(
    "Análises que definem **como** prever: a estrutura da série no tempo, a regularidade da demanda "
    "de cada produto, o efeito das promoções, o peso dos perecíveis e o que o tratamento dos dados "
    "corrigiu antes da modelagem."
)
st.divider()

st.subheader("A série tem ciclo semanal e quinzenal")
acf = pd.DataFrame(d["acf"])
v = dict(zip(acf["lag"], acf["valor"]))
st.caption(
    f"A correlação do volume com ele mesmo sobe em 7 dias ({v[7]:.2f}) e é ainda maior em 14 dias "
    f"({v[14]:.2f}), bem acima dos dias vizinhos (6 dias: {v[6]:.2f}; 13 dias: {v[13]:.2f}). "
    "Há um ciclo semanal (fim de semana) somado a um ciclo quinzenal (pagamentos dos dias 5 e 20)."
)
col1, col2 = st.columns([1.4, 1])
with col1:
    serie = pd.DataFrame(d["serie_diaria"])
    serie["data"] = pd.to_datetime(serie["data"])
    fig = go.Figure(go.Scatter(x=serie["data"], y=serie["itens_media_30d"], mode="lines",
                               line=dict(color=COR_AZUL, width=2), name="Média móvel 30 dias"))
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=30, b=10), plot_bgcolor="white",
                      title=dict(text="Itens vendidos por dia (média móvel de 30 dias)", font=dict(size=13)),
                      yaxis_title="Itens/dia")
    st.plotly_chart(fig, width="stretch")
with col2:
    destaque = {7, 14, 21, 28}
    cores = [COR_AZUL if lag in destaque else COR_CINZA for lag in acf["lag"]]
    fig = go.Figure(go.Bar(x=acf["lag"], y=acf["valor"], marker_color=cores))
    fig.add_hline(y=0, line_color="#999")
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=30, b=10), plot_bgcolor="white",
                      title=dict(text="Autocorrelação (últimos 3 anos, sem tendência)", font=dict(size=13)),
                      xaxis_title="Defasagem (dias)", xaxis=dict(dtick=7))
    st.plotly_chart(fig, width="stretch")

cl = pd.DataFrame(d["classificacao_demanda"])
resumo = {r["classe"]: r["produtos"] for r in d["resumo_classes"]}
total_prod = sum(resumo.values())
n_intermitentes = resumo.get("Intermitente", 0) + resumo.get("Irregular", 0)
pct_intermitentes = 100 * n_intermitentes / total_prod
st.subheader(f"{pct_intermitentes:.0f}% do catálogo tem demanda intermitente")
st.caption(
    f"Dos {total_prod} produtos analisados, {resumo.get('Regular', 0)} vendem praticamente todo dia em volume "
    f"estável e {resumo.get('Errática', 0)} vendem todo dia com volume instável. Outros "
    f"{resumo.get('Intermitente', 0)} são intermitentes (passam dias sem vender) e "
    f"{resumo.get('Irregular', 0)} são irregulares (intermitentes e com volume instável). Classificação de "
    "Syntetos-Boylan: intervalo médio entre vendas (ADI, corte 1,32) e variabilidade do volume (CV², corte 0,49)."
)
col1, col2 = st.columns([1.4, 1])
with col1:
    fig = go.Figure()
    for classe, cor in CORES_CLASSE.items():
        sub = cl[cl["classe"] == classe]
        fig.add_trace(go.Scatter(
            x=sub["adi"], y=sub["cv2"], mode="markers", name=classe,
            marker=dict(color=cor, size=8, line=dict(color="white", width=1)),
            text=sub["produto"], hovertemplate="%{text}<br>ADI %{x:.2f} · CV² %{y:.2f}<extra></extra>",
        ))
    fig.add_vline(x=1.32, line_dash="dot", line_color="#999")
    fig.add_hline(y=0.49, line_dash="dot", line_color="#999")
    fig.update_layout(height=360, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white",
                      xaxis_title="ADI (dias abertos por dia com venda)", yaxis_title="CV² do volume",
                      xaxis_type="log", legend=dict(orientation="h", y=1.08, x=0))
    st.plotly_chart(fig, width="stretch")
with col2:
    exemplos = (cl.sort_values("media_por_dia_aberto", ascending=False)
                  .groupby("classe").head(3)
                  .sort_values(["classe", "media_por_dia_aberto"], ascending=[True, False]))
    st.dataframe(
        exemplos[["produto", "classe", "pct_dias_sem_venda"]].rename(columns={
            "produto": "Produto", "classe": "Classe", "pct_dias_sem_venda": "% dias sem venda"}),
        hide_index=True, width="stretch", height=360,
    )

st.subheader("Efeito das promoções no volume")
promo = pd.DataFrame(d["efeito_promocao"]).sort_values("variacao_volume_pct")
mediana = d["efeito_promocao_mediana_pct"]
desconto_medio = promo["desconto_medio_pct"].mean()
if mediana is not None and abs(mediana) < 5:
    texto_promo = (f"Com desconto médio de {desconto_medio:.0f}%, o volume dos 15 produtos mais vendidos "
                   f"praticamente não muda em promoção (mediana {mediana:+.1f}%). Nesta base, a queda de preço "
                   "não traz sinal útil para prever demanda.")
else:
    texto_promo = (f"Com desconto médio de {desconto_medio:.0f}%, o volume em promoção varia {mediana:+.1f}% "
                   "(mediana dos 15 produtos mais vendidos) — o preço é uma variável relevante para o modelo.")
st.caption(texto_promo)
cores = [COR_AZUL if x >= 0 else COR_VERMELHO for x in promo["variacao_volume_pct"]]
fig = go.Figure(go.Bar(
    x=promo["variacao_volume_pct"], y=promo["produto"], orientation="h", marker_color=cores,
    customdata=promo[["desconto_medio_pct", "dias_em_promocao"]],
    hovertemplate="%{y}<br>Volume: %{x:+.1f}%<br>Desconto médio: %{customdata[0]:.0f}%"
                  "<br>Dias em promoção: %{customdata[1]}<extra></extra>",
))
fig.add_vline(x=0, line_color="#999")
fig.update_layout(height=420, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white",
                  xaxis_title="Variação do volume diário em promoção vs. preço normal (%)")
st.plotly_chart(fig, width="stretch")

st.subheader("Perecíveis")
per = d["pereciveis"]
pc = pd.DataFrame(per["por_categoria"])
st.caption(
    f"Hortifrúti, laticínios, açougue e padaria respondem por {per['pct_receita']:.1f}% da receita. "
    "O coeficiente de variação diário mostra o quanto o volume oscila de um dia para outro: quanto maior, "
    "maior o risco de sobra (perecível) ou de falta."
)
pc["tipo"] = pc["perecivel"].map({True: "Perecível", False: "Não perecível"})
fig = go.Figure()
for tipo, cor in [("Perecível", COR_LARANJA), ("Não perecível", COR_AZUL)]:
    sub = pc[pc["tipo"] == tipo]
    fig.add_trace(go.Bar(x=sub["categoria"], y=sub["cv_diario"], name=tipo, marker_color=cor,
                         customdata=sub["pct_receita"],
                         hovertemplate="%{x}<br>CV diário: %{y:.2f}<br>%{customdata:.1f}% da receita<extra></extra>"))
fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white",
                  yaxis_title="CV do volume diário", legend=dict(orientation="h", y=1.1, x=0),
                  xaxis=dict(categoryorder="total descending"))
st.plotly_chart(fig, width="stretch")

st.subheader("Tratamento dos dados")
q = d["qualidade"]


def n(v):
    return f"{v:,}".replace(",", ".")


def pct(v, casas=1):
    return f"{v:.{casas}f}%".replace(".", ",")


st.caption(
    f"A análise usa os dados já tratados: {n(q['linhas_lidas'])} linhas lidas dos arquivos exportados, "
    f"{n(q['linhas_finais'])} após o tratamento."
)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Linhas identificadas", pct(q["pct_linhas_com_produto"]))
c2.metric("Produtos antigos sem EAN ligados", f"{q['descricoes_sem_codigo_ligadas']} de {q['descricoes_sem_codigo']}")
c3.metric("Linhas canceladas removidas", n(q["cancelamentos_removidos"]))
c4.metric("Dias sem registro", f"{q['dias_fechados']} ({pct(q['pct_dias_fechados'])})")
lig = q["ligacoes_identificacao"]
periodos = "; ".join(q["periodos_sem_registro"]) or "nenhum"
st.markdown(
    f"""
| Problema nos arquivos | O que o tratamento fez |
|---|---|
| Layout, encoding, data e decimal diferentes por sistema; "R$" no valor | Formato único |
| Texto gravado com codificação errada (lotes do sistema antigo) | {n(q['linhas_encoding_corrigidas'])} linhas corrigidas |
| Dias exportados duas vezes no sistema antigo | {n(q['linhas_exportadas_em_dobro'])} linhas repetidas removidas |
| Cupom cancelado e item cancelado no caixa | {n(q['cupons_cancelados'])} cupons e {n(q['itens_cancelados'])} itens fora da base |
| Mesmo produto com vários códigos, EANs e descrições (troca de sistema, EAN novo, cadastro em dobro, código reaproveitado) | Ligado pelo EAN ({n(lig['mesmo_ean'])}), pela sequência do código ({lig['mesmo_codigo']}), por EAN novo da mesma empresa ({lig['ean_novo_outro_codigo']}) e por preço igual no cadastro em dobro ({lig['cadastro_em_dobro']}) |
| Produto sem EAN no sistema antigo | Ligado ao sistema novo por nome, preço e unidade ({q['descricoes_sem_codigo_ligadas']} de {q['descricoes_sem_codigo']}) |
| Departamento vazio ou com grafias diferentes | {q['departamentos_padrao']} departamentos padrão; {q['produtos_sem_categoria']} produtos sem departamento em nenhuma linha ficaram como "Não identificada" |
| Pesável registrado duas vezes com o mesmo peso | Removido ({n(q['pesaveis_repetidos_removidos'])} linhas) |
| Unitário repetido no mesmo cupom | Mantido e sinalizado ({pct(q['pct_unitarios_repetidos_sinalizados'], 2)} das linhas), pode ser compra legítima |
| Item genérico (DIVERSOS, PRODUTO SEM CADASTRO) | Fica na receita, fora da previsão por produto ({pct(q['pct_genericos'])} das linhas) |
| Venda em oferta sem marcação ("leve 3 pague 2" sai como desconto) | Sinalizada pela queda de preço ou pelo desconto ({pct(q['pct_linhas_em_promocao'])} das linhas) |
| Dias sem venda | Marcados no calendário; {q['dias_sem_registro_sem_explicacao']} sem feriado que explique. Períodos seguidos: {periodos} |
"""
)

st.divider()

st.subheader("O que isso define para a modelagem")
recomendacoes = [
    "**Prever por semana e por produto**, que é o horizonte da decisão de compra. A agregação semanal "
    "também reduz a intermitência: um produto que passa dias sem vender costuma ter venda toda semana.",
    "**Variáveis de calendário são obrigatórias:** dia da semana, proximidade dos dias 5 e 20, mês, "
    "feriados e datas comemorativas. A autocorrelação confirma o ciclo semanal e o quinzenal.",
    "**Um modelo global** (um único modelo treinado com todos os produtos, ex.: gradient boosting) "
    "comparado com um baseline sazonal simples (mesma semana do ano anterior / média das últimas semanas). "
    "Para os produtos intermitentes, testar também Croston/TSB.",
    "**Dados já tratados:** cancelamentos e registros em dobro fora, produtos identificados nos dois "
    "sistemas. Na modelagem, dias sem registro entram como ausência de operação (não como demanda zero) "
    "e os itens genéricos ficam fora do nível de produto.",
]
if mediana is not None and abs(mediana) < 5:
    recomendacoes.append("**Preço/promoção não entra como variável** enquanto não mostrar efeito no volume.")
else:
    recomendacoes.append("**Preço/promoção entra como variável** do modelo.")
st.markdown("\n".join(f"- {r}" for r in recomendacoes))
