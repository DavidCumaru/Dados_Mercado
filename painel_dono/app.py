# -*- coding: utf-8 -*-
import hashlib
import hmac
import io
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta

import pandas as pd
import segno
import streamlit as st
from dotenv import dotenv_values

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
from reposicao import pedidos, premissas  # noqa: E402

SUGESTAO = os.path.join(RAIZ, "dados", "reposicao", "sugestao_compra.csv")
RESUMO = os.path.join(RAIZ, "dados", "reposicao", "backtest.json")
STATUS = os.path.join(RAIZ, "dados", "status_atualizacao.json")
ESTOQUE_INFORMADO = os.path.join(RAIZ, "config", "estoque_atual.csv")
URGENTE, REPOR, VENCER, OK = "Repor com urgência", "Repor", "Risco de vencer", "Estoque suficiente"
DIAS = premissas.DIAS
NOME_DIA = {"seg": "segunda", "ter": "terça", "qua": "quarta", "qui": "quinta", "sex": "sexta", "sab": "sábado", "dom": "domingo"}
NOME_LOJA = "Mercado MM"

st.set_page_config(page_title="Painel do Dono", page_icon="🛒", layout="centered")
st.markdown("""
<style>
  .topo { color:#1f5c43; font-weight:700; font-size:.8rem; letter-spacing:.08em; text-transform:uppercase; margin-bottom:-.4rem; }
  .sub { color:#5b6b62; font-size:.95rem; margin-top:-.6rem; }
  .selo { display:inline-block; padding:.05rem .5rem; border-radius:.6rem; font-size:.72rem; font-weight:700; margin-left:.4rem; }
  .urgente { background:#fde2e1; color:#a1201c; }
  .vencer { background:#fff1cc; color:#7a5300; }
  .blocos { display:grid; grid-template-columns:repeat(4, 1fr); gap:.6rem; margin:.4rem 0 .8rem 0; }
  @media (max-width: 640px) { .blocos { grid-template-columns:repeat(2, 1fr); } }
  .bloco { border-radius:.7rem; padding:.7rem .9rem; }
  .bloco .n { font-size:1.7rem; font-weight:700; line-height:1.15; }
  .bloco .r { font-size:.82rem; font-weight:600; }
  .b-hoje { background:#e3f4ec; color:#1b5e3f; } .b-urg { background:#fde2e1; color:#a1201c; }
  .b-ven { background:#fff1cc; color:#7a5300; } .b-sem { background:#e6effa; color:#1d4f91; }
  .forn { font-size:1.08rem; font-weight:700; margin:0; }
  .forn-sub { color:#5b6b62; font-size:.88rem; margin:.1rem 0 .5rem 0; }
  .item { display:flex; justify-content:space-between; gap:.8rem; padding:.32rem 0; border-bottom:1px solid rgba(128,128,128,.18); font-size:.93rem; }
  .item .q { font-weight:700; white-space:nowrap; text-align:right; }
  .item .det { color:#7b8a82; font-size:.8rem; }
  .dia { font-weight:700; margin:.6rem 0 .1rem 0; }
</style>
""", unsafe_allow_html=True)


# acesso
# No computador da loja (localhost) abre direto. Pelo tunel da Cloudflare (celular,
# fora da loja) pede a senha PAINEL_DONO_SENHA do .env. Depois de entrar, o endereco
# ganha ?k=<codigo>: salvo nos favoritos do celular, ja abre sem pedir a senha.
SENHA = (dotenv_values(os.path.join(RAIZ, ".env")).get("PAINEL_DONO_SENHA") or "").strip()
LOG_TUNEL = os.path.join(RAIZ, "logs", "tunnel_dono.log")


def codigo_acesso():
    return hmac.new(SENHA.encode(), b"painel-do-dono", hashlib.sha256).hexdigest()[:24]


def igual(a, b):
    return hmac.compare_digest(str(a).encode(), str(b).encode())


REMOTO = bool({k.lower() for k in st.context.headers.keys()} & {"cf-ray", "cf-connecting-ip"})
if REMOTO and not st.session_state.get("logado"):
    if not SENHA:
        st.error("O acesso de fora da loja está desligado: falta a senha do painel no computador da loja.")
        st.stop()
    if igual(st.query_params.get("k", ""), codigo_acesso()):
        st.session_state["logado"] = True
    else:
        st.markdown("<p class='topo'>Mercado MM · Painel do dono</p>", unsafe_allow_html=True)
        st.title("Entrar")
        with st.form("login"):
            senha_digitada = st.text_input("Senha do painel", type="password")
            entrar = st.form_submit_button("Entrar", type="primary", width="stretch")
        if entrar:
            if igual(senha_digitada.strip(), SENHA):
                st.session_state["logado"] = True
                st.query_params["k"] = codigo_acesso()
                st.rerun()
            st.error("Senha errada.")
        st.caption("Depois de entrar, salve a página nos favoritos ou na tela inicial do celular: ela já abre sem pedir a senha.")
        st.stop()


def endereco_externo():
    """Endereco atual do tunel do painel (logs/tunnel_dono.log), ou None."""
    try:
        txt = open(LOG_TUNEL, encoding="utf-8", errors="ignore").read()
    except OSError:
        return None
    achados = re.findall(r"https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com", txt)
    return achados[-1] if achados else None


@st.cache_data(ttl=60)
def no_ar(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


def qr_png(texto):
    buf = io.BytesIO()
    segno.make(texto, error="m").save(buf, kind="png", scale=6, border=2, dark="#1b4332")
    return buf.getvalue()


# dados
def versao_arquivos():
    arquivos = (SUGESTAO, RESUMO, STATUS, ESTOQUE_INFORMADO, premissas.ARQ_CATEGORIAS, premissas.ARQ_EMBALAGENS,
                pedidos.ARQ_PEDIDOS)
    return tuple(os.path.getmtime(p) if os.path.exists(p) else 0 for p in arquivos)


@st.cache_data
def carregar(versao):  # versao = datas dos arquivos; sem "_" no nome, senao o Streamlit nao usa no cache
    sug = pd.read_csv(SUGESTAO, dtype={"whatsapp": str})
    resumo = json.load(open(RESUMO, encoding="utf-8")).get("sugestao", {})
    status = json.load(open(STATUS, encoding="utf-8")) if os.path.exists(STATUS) else {}
    return sug, resumo, status


def recalcular(mensagem):
    with st.spinner("Recalculando a sugestão de compra..."):
        proc = subprocess.run([sys.executable, "-m", "reposicao.reposicao", "--so-sugestao"], cwd=RAIZ,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if proc.returncode == 0:
        st.cache_data.clear()
        st.toast(mensagem)
        st.rerun()
    else:
        st.error("Não foi possível recalcular a sugestão.")
        st.code(proc.stderr[-1500:])


# formatos
def num(v, casas=0):
    if pd.isna(v):
        return "—"
    s = f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s.rstrip("0").rstrip(",") if casas else s


def brl(v):
    return "R$ " + num(v, 0)


def nome(produto):
    return re.sub(r"\s*\(#\d+\)$", "", str(produto))


def plural(palavra, n):
    if n == 1:
        return palavra
    return palavra[:-1] + "ões" if palavra.endswith("ão") else palavra + "s"


def qtd_compra(r):
    """'3 fardos de 6 (18 un)', '24 un' ou '4,5 kg'."""
    q = float(r.compra_sugerida)
    if r.unidade == "kg":
        return f"{num(q, 1)} kg"
    emb = float(r.embalagem) if pd.notna(r.embalagem) else 1.0
    if emb > 1:
        n = round(q / emb)
        return f"{n} {plural(r.nome_embalagem, n)} de {int(emb)} ({int(q)} un)"
    return f"{int(q)} un"


def qtd_un(v, un):
    return f"{num(v, 1)} {'kg' if un == 'kg' else 'un'}"


def detalhe(r):
    """'tem 12 un · vende 30 un/semana · chegando 24 un'."""
    txt = f"tem {qtd_un(r.estoque_atual, r.unidade)} · vende {qtd_un(r.previsao_semana, r.unidade)}/semana"
    if getattr(r, "em_transito", 0) and r.em_transito > 0:
        txt += f" · chegando {qtd_un(r.em_transito, r.unidade)}"
    return txt


NOMES_DIAS = {"segunda": "seg", "terça": "ter", "terca": "ter", "quarta": "qua", "quinta": "qui", "sexta": "sex",
              "sábado": "sab", "sabado": "sab", "sáb": "sab", "domingo": "dom"}


def dias_de(texto):
    """'seg,qui', 'Segunda, Quinta' ou 'segunda-feira; sábado' -> ['seg', 'qui'] (sem repetir)."""
    saida = []
    for d in re.split(r"[,;/]| e ", str(texto)):
        d = d.strip().lower().replace("-feira", "")
        d = NOMES_DIAS.get(d, d)
        if d in DIAS and d not in saida:
            saida.append(d)
    return saida


def proximo_dia(dias, a_partir):
    for k in range(7):
        d = a_partir + timedelta(days=k)
        if DIAS[d.weekday()] in dias:
            return d
    return None


def dia_txt(d):
    return f"{NOME_DIA[DIAS[d.weekday()]]} {d:%d/%m}"


# carga
if not os.path.exists(SUGESTAO):
    st.error("A sugestão de compra ainda não foi calculada. Rode a atualização (pipeline/atualizar_previsoes.py).")
    st.stop()
sug, resumo, status = carregar(versao_arquivos())
if "fornecedor" not in sug.columns:
    st.warning("A sugestão de compra é de uma versão antiga. Rode a atualização para ver os pedidos por fornecedor.")
    st.stop()
sug["fornecedor"] = sug["fornecedor"].fillna("A definir")
sug["produto_nome"] = sug["produto"].map(nome)
for col, padrao in (("em_transito", 0.0), ("parou_de_vender", False), ("dias_sem_venda", None), ("vende_em_pct_dias", None)):
    if col not in sug.columns:
        sug[col] = padrao
hoje = date.today()
comprar = sug[sug["alerta"].isin([URGENTE, REPOR]) & (sug["compra_sugerida"] > 0)].copy()
comprar["ordem"] = (comprar["alerta"] != URGENTE).astype(int)

# pedidos registrados pelo dono
ped = pedidos.carregar()
abertos = ped[ped["situacao"] == pedidos.A_CAMINHO]
HOJE_TS = pd.Timestamp(hoje)
atrasados = abertos[abertos["chegada_prevista"] < HOJE_TS]
feitos_hoje = ped[ped["data_pedido"] == HOJE_TS]

# um pedido = um fornecedor com seus dias de pedido (pode juntar varias categorias)
grupos = (sug.groupby("fornecedor").agg(dias_pedido=("dias_pedido", "first"),
                                        prazo=("prazo_entrega_dias", "max"), categorias=("categoria", lambda s: sorted(set(s))))
          .reset_index())
grupos["dias"] = grupos["dias_pedido"].map(dias_de)
grupos["proximo"] = grupos["dias"].map(lambda d: proximo_dia(d, hoje))
resumo_forn = comprar.groupby("fornecedor").agg(itens=("produto", "size"), valor=("custo_estimado", "sum"),
                                                urgentes=("alerta", lambda s: int((s == URGENTE).sum())))
grupos = grupos.join(resumo_forn, on="fornecedor").fillna({"itens": 0, "valor": 0.0, "urgentes": 0})
pedidos_hoje = grupos[(grupos["proximo"] == hoje) & ((grupos["itens"] > 0) | grupos["fornecedor"].isin(feitos_hoje["fornecedor"]))
                      ].sort_values("valor", ascending=False)


def texto_pedido(itens, fornecedor, entrega):
    linhas = [f"Olá! Pedido do {NOME_LOJA} para {fornecedor}, entrega {dia_txt(entrega)}:", ""]
    linhas += [f"- {qtd_compra(r)} {r.produto_nome}" for r in itens.itertuples()]
    linhas += ["", f"Total: {len(itens)} itens. Obrigado!"]
    return "\n".join(linhas)


def mostrar_pedido(g, chave, data_pedido):
    """Cartao de um fornecedor: resumo, itens e envio."""
    itens = comprar[comprar["fornecedor"] == g.fornecedor].sort_values(["ordem", "custo_estimado"], ascending=[True, False])
    entrega = data_pedido + timedelta(days=int(g.prazo))
    with st.container(border=True):
        feito = feitos_hoje[feitos_hoje["fornecedor"] == g.fornecedor]
        if not feito.empty:  # o dono ja marcou o pedido de hoje
            st.markdown(f"<p class='forn'>{g.fornecedor} ✓</p><p class='forn-sub'>Pedido feito hoje · {len(feito)} itens · "
                        f"chega {dia_txt(feito['chegada_prevista'].iloc[0].date())}</p>", unsafe_allow_html=True)
            st.caption("Quando a mercadoria chegar, confirme na aba **A caminho**. Só o que você confirmar entra no estoque.")
            for pid_ped in feito["pedido"].unique():
                if st.button("Desfazer (marquei sem querer)", key=f"desf_{chave}_{pid_ped}"):
                    pedidos.desfazer(pid_ped)
                    recalcular("Pedido desmarcado.")
            if itens.empty:
                return
            st.markdown("<p class='forn-sub'><b>Ainda falta pedir:</b></p>", unsafe_allow_html=True)
        quando = "chega no mesmo dia" if int(g.prazo) == 0 else f"entrega {dia_txt(entrega)}"
        urg = f" · <b style='color:#a1201c'>{int(g.urgentes)} urgente{'s' if g.urgentes != 1 else ''}</b>" if g.urgentes else ""
        if feito.empty:
            st.markdown(f"<p class='forn'>{g.fornecedor}</p><p class='forn-sub'>{', '.join(g.categorias)} · "
                        f"{len(itens)} itens · ≈ {brl(itens['custo_estimado'].sum())} · {quando}{urg}</p>", unsafe_allow_html=True)
        if itens.empty:
            st.write("Nada para pedir.")
            return

        def selo(r):
            return "<span class='selo urgente'>urgente</span>" if r.alerta == URGENTE else ""

        def linhas_html(df):
            return "".join(
                f"<div class='item'><div>{r.produto_nome}{selo(r)}"
                f"<div class='det'>{detalhe(r)}</div></div>"
                f"<div class='q'>{qtd_compra(r)}</div></div>" for r in df.itertuples())

        st.markdown(linhas_html(itens.head(10)), unsafe_allow_html=True)
        if len(itens) > 10:
            with st.expander(f"Ver os outros {len(itens) - 10} itens"):
                st.markdown(linhas_html(itens.iloc[10:]), unsafe_allow_html=True)
        texto = texto_pedido(itens, g.fornecedor, entrega)
        col1, col2 = st.columns(2)
        xlsx = io.BytesIO()
        pd.DataFrame({"Produto": itens["produto_nome"], "Quantidade": [qtd_compra(r) for r in itens.itertuples()],
                      "Custo estimado (R$)": itens["custo_estimado"].round(2),
                      "Urgente": (itens["alerta"] == URGENTE).map({True: "sim", False: ""})}).to_excel(
            xlsx, index=False, sheet_name="Pedido")
        col1.download_button("Baixar em Excel", xlsx.getvalue(), width="stretch", key=f"xlsx_{chave}",
                             file_name=f"pedido_{re.sub(r'[^a-z0-9]+', '_', g.fornecedor.lower())}_{data_pedido:%Y-%m-%d}.xlsx",
                             mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        pedi = col2.button("Já fiz este pedido", key=f"pedi_{chave}_{g.fornecedor}", type="primary", width="stretch",
                           help="Marca o pedido como feito hoje. Na entrega, confirme na aba A caminho o que chegou.")
        with st.expander("Texto do pedido (para copiar)"):
            st.code(texto, language=None)
        if pedi and g.fornecedor not in set(feitos_hoje["fornecedor"]):
            pedidos.registrar(g.fornecedor, pd.DataFrame({
                "produto_id": itens["produto_id"], "produto": itens["produto"], "unidade": itens["unidade"],
                "quantidade": itens["compra_sugerida"], "texto_qtd": [qtd_compra(r) for r in itens.itertuples()]}),
                hoje, int(g.prazo))
            recalcular(f"Pedido de {g.fornecedor} marcado como feito.")


# topo
st.markdown("<p class='topo'>Mercado MM · Painel do dono</p>", unsafe_allow_html=True)
st.title(f"Pedidos de {NOME_DIA[DIAS[hoje.weekday()]]}, {hoje:%d/%m}")
quando = ""
if status.get("fim"):
    fim = datetime.fromisoformat(status["fim"])
    quando = f"Atualizado {'hoje' if fim.date() == hoje else 'em ' + fim.strftime('%d/%m')} às {fim:%H:%M}"
if resumo.get("vendas_ate"):
    ate = date.fromisoformat(resumo["vendas_ate"])
    quando += (" · " if quando else "") + ("vendas até ontem" if ate == hoje - timedelta(days=1) else f"vendas até {ate:%d/%m}")
st.markdown(f"<p class='sub'>{quando}</p>", unsafe_allow_html=True)
if status and not status.get("ok", True):
    st.error("A última atualização automática não terminou. Os números abaixo são da atualização anterior.")
elif status.get("fim") and datetime.fromisoformat(status["fim"]).date() < hoje - timedelta(days=1):
    st.warning("Os números não são atualizados há mais de um dia. Confira se o computador da loja ficou ligado.")
if not atrasados.empty:
    n_atr = atrasados["pedido"].nunique()
    st.warning(f"{n_atr} pedido{'s' if n_atr > 1 else ''} atrasado{'s' if n_atr > 1 else ''} "
               f"({', '.join(sorted(atrasados['fornecedor'].unique()))}). Veja em **A caminho**.")

blocos = [("b-hoje", len(pedidos_hoje), "pedidos para hoje"),
          ("b-urg", int((comprar["alerta"] == URGENTE).sum()), "acabam antes da entrega"),
          ("b-ven", int((sug["alerta"] == VENCER).sum()), "podem vencer"),
          ("b-sem", brl(comprar["custo_estimado"].sum()), "compra da semana")]
st.markdown("<div class='blocos'>" + "".join(
    f"<div class='bloco {cls}'><div class='n'>{n}</div><div class='r'>{rot}</div></div>" for cls, n, rot in blocos)
    + "</div>", unsafe_allow_html=True)

aba_hoje, aba_caminho, aba_semana, aba_atencao, aba_mercado, aba_estoque, aba_ajustes = st.tabs(
    ["Hoje", f"A caminho ({abertos['pedido'].nunique()})" if not abertos.empty else "A caminho",
     "Semana", "Atenção", "Meu mercado", "Estoque", "Ajustes"])

# hoje
with aba_hoje:
    if pedidos_hoje.empty:
        prox = grupos[grupos["itens"] > 0].dropna(subset=["proximo"]).sort_values("proximo")
        st.success("Hoje não tem pedido programado.")
        if not prox.empty:
            d = prox["proximo"].iloc[0]
            st.write(f"Próximo pedido: **{dia_txt(d)}** ({', '.join(prox[prox['proximo'] == d]['fornecedor'])}).")
    else:
        st.write(f"Hoje é dia de pedir para **{len(pedidos_hoje)} fornecedor{'es' if len(pedidos_hoje) > 1 else ''}**. "
                 "Os urgentes aparecem primeiro em cada lista.")
        for g in pedidos_hoje.itertuples():
            mostrar_pedido(g, f"hoje_{g.Index}", hoje)

# a caminho
with aba_caminho:
    if abertos.empty:
        st.info("Nenhum pedido a caminho. Depois de mandar um pedido, toque em **Já fiz este pedido** na aba Hoje: "
                "assim o sistema sabe o que vai chegar e não sugere comprar de novo.")
    else:
        st.write("Quando a mercadoria chegar, confira e confirme aqui. **Só o que você confirmar entra no estoque.** "
                 "Se veio menos, corrija a quantidade; o que ficar com 0 conta como não entregue e volta para a sugestão.")
        for pid_ped, parte in abertos.sort_values("chegada_prevista").groupby("pedido", sort=False):
            prev = parte["chegada_prevista"].iloc[0].date()
            feito_em = parte["data_pedido"].iloc[0].date()
            if prev < hoje:
                situ = f"<b style='color:#a1201c'>atrasado: devia chegar {dia_txt(prev)}</b>"
            else:
                situ = "chega hoje" if prev == hoje else f"chega {dia_txt(prev)}"
            with st.container(border=True):
                st.markdown(f"<p class='forn'>{parte['fornecedor'].iloc[0]}</p><p class='forn-sub'>pedido em {feito_em:%d/%m} · "
                            f"{len(parte)} itens · {situ}</p>", unsafe_allow_html=True)
                ed_rec = st.data_editor(
                    pd.DataFrame({"produto_id": parte["produto_id"].values, "Produto": parte["produto"].map(nome).values,
                                  "Pedido": parte["texto_qtd"].values, "Chegou": parte["quantidade"].astype(float).values,
                                  "Unid.": parte["unidade"].values}),
                    column_config={"produto_id": None,
                                   "Chegou": st.column_config.NumberColumn(min_value=0.0, step=0.1, format="localized",
                                                                           help="Quantidade que chegou, em unidades ou kg")},
                    disabled=["Produto", "Pedido", "Unid."], hide_index=True, width="stretch", key=f"rec_{pid_ped}")
                c1, c2, c3 = st.columns(3)
                if c1.button("Confirmar o que chegou", type="primary", width="stretch", key=f"ok_{pid_ped}"):
                    pedidos.receber(pid_ped, dict(zip(ed_rec["produto_id"].astype(int), ed_rec["Chegou"].fillna(0))), hoje)
                    recalcular("Recebimento confirmado e estoque atualizado.")
                with c2.popover("Não veio nada", width="stretch"):
                    st.write("O pedido inteiro vai ser fechado como **não entregue** e os itens voltam para a sugestão.")
                    if st.button("Sim, não veio nada", type="primary", width="stretch", key=f"nv_{pid_ped}"):
                        pedidos.nao_veio(pid_ped, hoje)
                        recalcular("Pedido marcado como não entregue; os itens voltam para a sugestão.")
                with c3.popover("Apagar pedido", width="stretch"):
                    st.write("Use só para pedido marcado **por engano**. Se o fornecedor não entregou, use *Não veio nada*.")
                    if st.button("Sim, apagar o pedido", width="stretch", key=f"ap_{pid_ped}"):
                        pedidos.desfazer(pid_ped)
                        recalcular("Pedido apagado.")
    fechados = ped[(ped["situacao"] != pedidos.A_CAMINHO) & (ped["data_recebido"] >= HOJE_TS - pd.Timedelta(days=7))]
    if not fechados.empty:
        with st.expander(f"Entregas dos últimos 7 dias ({fechados['pedido'].nunique()})"):
            st.dataframe(pd.DataFrame({
                "Entrega": fechados["data_recebido"].dt.strftime("%d/%m"), "Fornecedor": fechados["fornecedor"],
                "Produto": fechados["produto"].map(nome), "Pedido": fechados["texto_qtd"],
                "Chegou": [qtd_un(q, u) for q, u in zip(fechados["qtd_recebida"], fechados["unidade"])],
                "Situação": fechados["situacao"]}).sort_values("Entrega", ascending=False),
                hide_index=True, width="stretch")

# semana
with aba_semana:
    st.write("Quem recebe pedido em cada dia dos próximos 7 dias.")
    for k in range(7):
        d = hoje + timedelta(days=k)
        do_dia = grupos[grupos["dias"].map(lambda ds: DIAS[d.weekday()] in ds) & (grupos["itens"] > 0)]
        if do_dia.empty:
            continue
        st.markdown(f"<p class='dia'>{'Hoje' if k == 0 else dia_txt(d).capitalize()}</p>", unsafe_allow_html=True)
        for g in do_dia.itertuples():
            st.markdown(f"- {g.fornecedor}: {int(g.itens)} itens · ≈ {brl(g.valor)}")
    st.caption("A lista de cada dia é recalculada toda manhã com a venda até a véspera; as quantidades dos próximos "
               "dias são uma prévia.")
    opcoes = grupos[grupos["itens"] > 0].sort_values("proximo")
    if not opcoes.empty:
        escolha = st.selectbox("Ver o pedido de", opcoes["fornecedor"], key="forn_semana")
        g = next(opcoes[opcoes["fornecedor"] == escolha].itertuples())
        mostrar_pedido(g, "semana", g.proximo or hoje)

# atencao
with aba_atencao:
    if not atrasados.empty:
        st.subheader(f"Pedidos atrasados ({atrasados['pedido'].nunique()})")
        for pid_ped, parte in atrasados.groupby("pedido"):
            st.markdown(f"- **{parte['fornecedor'].iloc[0]}**: {len(parte)} itens, devia chegar "
                        f"{dia_txt(parte['chegada_prevista'].iloc[0].date())}.")
        st.caption("Fale com o fornecedor. Se não vier, marque **Não veio nada** em A caminho para os itens voltarem à sugestão.")
    parou = sug[sug["parou_de_vender"].fillna(False).astype(bool)].sort_values("previsao_semana", ascending=False)
    st.subheader(f"Pararam de vender ({len(parou)})")
    if parou.empty:
        st.success("Nenhum produto de venda diária parou de vender de repente.")
    else:
        st.write("Costumam vender quase todo dia e estão há alguns dias sem nenhuma venda, mas o sistema acha que "
                 "ainda têm estoque. **Pode estar faltando na gôndola** ou ter acabado. Confira; se acabou, informe "
                 "a contagem na aba Estoque.")
        st.markdown("".join(
            f"<div class='item'><div>{r.produto_nome}"
            f"<div class='det'>vende em {num(r.vende_em_pct_dias / 10)} de cada 10 dias · "
            f"{int(r.dias_sem_venda)} dias sem vender</div></div>"
            f"<div class='q'>sistema: {qtd_un(r.estoque_atual, r.unidade)}</div></div>" for r in parou.itertuples()),
            unsafe_allow_html=True)
    urg = comprar[comprar["alerta"] == URGENTE].merge(grupos[["fornecedor", "proximo", "prazo"]], on="fornecedor")
    st.subheader(f"Acabam antes da entrega ({len(urg)})")
    if urg.empty:
        st.success("Nenhum produto deve acabar antes da próxima entrega.")
    else:
        st.write("Se o fornecedor não recebe pedido hoje, vale pedir fora do dia ou comprar no atacarejo.")
        for forn, parte in urg.sort_values(["proximo", "custo_estimado"], ascending=[True, False]).groupby("fornecedor", sort=False):
            entrega = parte["proximo"].iloc[0] + timedelta(days=int(parte["prazo"].iloc[0]))
            with st.expander(f"{forn} · {len(parte)} itens · próxima entrega {dia_txt(entrega)}"):
                st.markdown("".join(
                    f"<div class='item'><div>{r.produto_nome}<div class='det'>{detalhe(r)}</div></div>"
                    f"<div class='q'>{qtd_compra(r)}</div></div>"
                    for r in parte.itertuples()), unsafe_allow_html=True)
    venc = sug[sug["alerta"] == VENCER].sort_values("pode_vencer", ascending=False)
    st.subheader(f"Podem vencer ({len(venc)})")
    if venc.empty:
        st.success("Nenhum perecível com risco de vencer.")
    else:
        st.write("Têm mais estoque do que deve ser vendido antes de vencer. **Não compre agora** e, se der, coloque em oferta.")
        st.markdown("".join(
            f"<div class='item'><div>{r.produto_nome}<span class='selo vencer'>pode vencer</span>"
            f"<div class='det'>{detalhe(r)}</div></div>"
            f"<div class='q'>≈ {qtd_un(r.pode_vencer, r.unidade)}</div></div>" for r in venc.itertuples()), unsafe_allow_html=True)

# meu mercado
def brl2(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def rs(v, centavos=False):
    """Valor em R$ para st.markdown: o "$" vira entidade, senao dois valores na frase viram formula."""
    return (brl2(v) if centavos else brl(v)).replace("$", "&#36;")


def var_txt(p, contra=""):
    """'▲ 14,5% acima de ...' em verde ou '▼ 3,2% abaixo de ...' em vermelho (seta + palavra, nao so cor)."""
    if p is None:
        return ""
    cima = p >= 0
    return (f"<span style='color:{'#1b5e3f' if cima else '#a1201c'};font-weight:600'>{'▲' if cima else '▼'} "
            f"{num(abs(p), 1)}% {'acima' if cima else 'abaixo'}</span>{' ' + contra if contra else ''}")


def grafico_barras(df, x, y, rotulo_y, horizontal=False, ordem=None, dicas=()):
    """Barras de uma serie so, na cor do painel, com dica ao tocar. dicas: [(coluna, titulo)]."""
    import altair as alt
    cat_kw = dict(sort=ordem, title=None, axis=alt.Axis(labelLimit=160, labelAngle=0))
    val_kw = dict(title=rotulo_y, axis=alt.Axis(gridOpacity=0.25, tickCount=4, labelExpr=NUMERO_BR))
    marca = alt.Chart(df).mark_bar(color=VERDE_GRAFICO, cornerRadiusEnd=4)
    if horizontal:
        enc = dict(y=alt.Y(f"{x}:N", **cat_kw), x=alt.X(f"{y}:Q", **val_kw))
        altura = max(180, 34 * len(df))
    else:
        enc = dict(x=alt.X(f"{x}:N", **cat_kw), y=alt.Y(f"{y}:Q", **val_kw))
        altura = 230
    dica = [alt.Tooltip(f"{c}:N", title=t) for c, t in dicas] or [x, y]
    st.altair_chart(marca.encode(**enc, tooltip=dica).properties(height=altura), width="stretch")


MEU_MERCADO = os.path.join(RAIZ, "dados", "analises", "meu_mercado.json")
SEMANAIS = os.path.join(RAIZ, "dados", "analises", "vendas_semanais_produto.parquet")
VERDE_GRAFICO = "#2a8a57"
NUMERO_BR = "replace(format(datum.value, ',.0f'), ',', '.')"   # 12.000 em vez de 12,000
MES_BR = ("['jan','fev','mar','abr','mai','jun','jul','ago','set','out','nov','dez'][month(datum.value)]"
          " + '/' + timeFormat(datum.value, '%y')")   # validado (croma e contraste) nos temas claro e escuro


@st.cache_data
def carregar_mercado(versao):
    return json.load(open(MEU_MERCADO, encoding="utf-8")), pd.read_parquet(SEMANAIS)


with aba_mercado:
    if not (os.path.exists(MEU_MERCADO) and os.path.exists(SEMANAIS)):
        st.info("O resumo do mercado ainda não foi calculado. Ele sai na próxima atualização automática (06:00).")
    else:
        mm, semanais = carregar_mercado(tuple(os.path.getmtime(p) for p in (MEU_MERCADO, SEMANAIS)))
        partes = ["Resumo", "Quando vende mais", "Não pode faltar", "Pagamentos", "Ofertas", "Próximo mês", "Consultar produto"]
        parte = st.pills("Ver", partes, default="Resumo", key="parte_mercado", label_visibility="collapsed") or "Resumo"
        ate = date.fromisoformat(mm["vendas_ate"])

        if parte == "Resumo":
            rm = mm["resumo_mes"]
            a, ma, aa = rm["atual"], rm["mes_anterior"], rm["ano_anterior"]
            dias_txt = f"1 a {ate.day}"
            st.markdown(f"**{rm['mes'].capitalize()} até ontem** ({dias_txt}), comparado com os mesmos dias de "
                        f"{rm['mes_anterior_nome']} e de {rm['mes']} do ano passado.")

            def bloco(titulo, valor, atual_v, ant_v, ano_v):
                c_ano = var_txt(100 * (atual_v / ano_v - 1) if ano_v else None, "do ano passado")
                c_mes = var_txt(100 * (atual_v / ant_v - 1) if ant_v else None, f"de {rm['mes_anterior_nome']}")
                return (f"<div class='bloco b-sem' style='background:rgba(42,138,87,.10);color:inherit'>"
                        f"<div class='r'>{titulo}</div><div class='n'>{valor}</div>"
                        f"<div class='cmp'>{c_ano}</div><div class='cmp'>{c_mes}</div></div>")

            st.markdown("<style>.cmp{font-size:.78rem;margin-top:.15rem}</style><div class='blocos' style='grid-template-columns:repeat(auto-fit,minmax(170px,1fr))'>"
                        + bloco("Faturamento", rs(a["receita"]), a["receita"], ma["receita"], aa["receita"])
                        + bloco("Vendas (cupons)", num(a["vendas"]), a["vendas"], ma["vendas"], aa["vendas"])
                        + bloco("Ticket médio", rs(a["ticket"], centavos=True), a["ticket"], ma["ticket"], aa["ticket"])
                        + "</div>", unsafe_allow_html=True)
            o = rm["ontem"]
            st.markdown(f"**Ontem** ({o['dia'].lower()}, {date.fromisoformat(o['data']):%d/%m}): {rs(o['receita'])} em "
                        f"{num(o['vendas'])} vendas, {var_txt(o['var_pct'], 'de uma ' + o['dia'].lower() + ' normal')} "
                        f"(média das últimas 8: {rs(o['media_mesmo_dia'])}).", unsafe_allow_html=True)

        elif parte == "Quando vende mais":
            ds = pd.DataFrame(mm["dias_semana"])
            maior, menor = ds.loc[ds["receita_media"].idxmax()], ds.loc[ds["receita_media"].idxmin()]
            st.markdown(f"Venda média por dia nos últimos 12 meses. **{maior['dia']}** vende {num(maior['vs_media_pct'], 0)}% acima "
                        f"da média; **{menor['dia'].lower()}**, {num(abs(menor['vs_media_pct']), 0)}% abaixo.")
            ds["Venda média"] = ds["receita_media"].map(brl)
            ds["curto"] = ds["dia"].str[:3]
            grafico_barras(ds, "curto", "receita_media", "R$ por dia", ordem=list(ds["curto"]),
                           dicas=[("dia", "Dia"), ("Venda média", "Venda média")])
            pg = mm["pagamento"]
            st.markdown(f"**Dias de pagamento:** do dia 5 ao 9 e do dia 20 ao 24 (salário e vale), a loja vende "
                        f"{var_txt(pg['var_pct'], 'dos outros dias')}: {rs(pg['receita_media_janela'])} por dia, contra "
                        f"{rs(pg['receita_media_outros'])}.", unsafe_allow_html=True)
            st.caption(f"Vale reforçar estoque, troco e gente no caixa às {maior['dia'].lower()}s e nesses dias. "
                       "A sugestão de compra já leva isso em conta.")

        elif parte == "Não pode faltar":
            tp = mm["top_produtos"]
            st.markdown(f"Nos últimos 90 dias, **{tp['produtos_metade_receita']} produtos fizeram metade do faturamento** e "
                        f"{tp['produtos_80pct_receita']} fizeram 80% (de {num(tp['produtos_vendidos'])} vendidos). "
                        "Estes são os que mais pesam: faltar um deles é venda perdida certa.")
            alerta_de = sug.set_index("produto_id")["alerta"].to_dict()

            def selo_top(pid):
                al = alerta_de.get(pid)
                if al == URGENTE:
                    return "<span class='selo urgente'>pode faltar</span>"
                if pid in set(sug.loc[sug["parou_de_vender"].fillna(False).astype(bool), "produto_id"]):
                    return "<span class='selo urgente'>parou de vender</span>"
                return ""
            st.markdown("".join(
                f"<div class='item'><div>{k}. {nome(r['produto'])}{selo_top(r['produto_id'])}"
                f"<div class='det'>{r['categoria']} · vendeu {qtd_un(r['quantidade'], r['unidade'])}</div></div>"
                f"<div class='q'>{rs(r['receita'])}<div class='det'>{num(r['pct'], 1)}%</div></div></div>"
                for k, r in enumerate(tp["lista"], start=1)), unsafe_allow_html=True)
            st.subheader("Por categoria")
            st.markdown("".join(
                f"<div class='item'><div>{c['categoria']}<div class='det'>{var_txt(c['var_ano_pct'], 'de um ano antes')}</div></div>"
                f"<div class='q'>{num(c['pct'], 1)}%<div class='det'>{rs(c['receita'])}</div></div></div>"
                for c in mm["categorias"]), unsafe_allow_html=True)
            st.caption("Participação no faturamento dos últimos 90 dias e variação contra os mesmos 90 dias do ano passado.")

        elif parte == "Pagamentos":
            pgt = mm["pagamentos"]
            df_p = pd.DataFrame([{"forma": f, "pct": x["pct"], "receita": x["receita"],
                                  "ano_passado": pgt["ano_anterior"].get(f, {}).get("pct")} for f, x in pgt["atual"].items()])
            st.markdown(f"Como os clientes pagaram em **{mm['resumo_mes']['mes']}** (até ontem).")
            df_p["Participação"] = df_p["pct"].map(lambda v: f"{num(v, 1)}%")
            df_p["Valor"] = df_p["receita"].map(brl)
            df_p["Mesmo mês, ano passado"] = df_p["ano_passado"].map(lambda v: f"{num(v, 1)}%" if pd.notna(v) else "—")
            grafico_barras(df_p, "forma", "pct", "% do faturamento", horizontal=True, ordem=list(df_p["forma"]),
                           dicas=[("forma", "Forma"), ("Participação", "Participação"), ("Valor", "Valor"),
                                  ("Mesmo mês, ano passado", "Mesmo mês, ano passado")])
            st.dataframe(df_p[["forma", "Participação", "Valor", "Mesmo mês, ano passado"]].rename(columns={"forma": "Forma"}),
                         hide_index=True, width="stretch")
            if pgt.get("fiado_mes") is not None:
                st.markdown(f"**Fiado:** {rs(pgt['fiado_mes'])} vendidos no fiado este mês "
                            f"(nos mesmos dias de {mm['resumo_mes']['mes_anterior_nome']}: {rs(pgt['fiado_mes_anterior'])}).")
                st.caption("O caixa registra o que foi vendido no fiado, não o que os clientes já pagaram.")

        elif parte == "Ofertas":
            of = mm["ofertas"]
            st.markdown(f"Na semana em que o produto está no encarte, ele vende em média **{num(of['mediana_pct'], 0)}% a mais** "
                        f"({of['produtos_com_oferta']} produtos com oferta nos últimos 2 anos).")
            st.markdown("".join(
                f"<div class='item'><div>{c['categoria']}<div class='det'>{c['produtos']} produtos com oferta</div></div>"
                f"<div class='q'>+{num(c['var_pct'], 0)}%</div></div>" for c in of["por_categoria"]), unsafe_allow_html=True)
            if of["melhores_produtos"]:
                st.subheader("Os que mais respondem à oferta")
                st.caption("Bons candidatos para o próximo encarte (venda por semana, sem e com oferta).")
                st.markdown("".join(
                    f"<div class='item'><div>{nome(r['produto'])}<div class='det'>{r['categoria']} · "
                    f"{qtd_un(r['venda_normal'], r['unidade'])} → {qtd_un(r['venda_oferta'], r['unidade'])} por semana</div></div>"
                    f"<div class='q'>+{num(r['var_pct'], 0)}%</div></div>" for r in of["melhores_produtos"]), unsafe_allow_html=True)
            st.caption("A sugestão de compra considera a semana sem oferta: produto que entrar no encarte precisa de pedido maior.")

        elif parte == "Próximo mês":
            pm = mm.get("proximo_mes")
            if not pm:
                st.info("Ainda não há histórico suficiente para comparar os meses.")
            else:
                st.markdown(f"Nos últimos {pm['anos']} anos, **{pm['mes']}** vendeu, por dia, "
                            f"{var_txt(pm['var_pct'], 'de ' + mm['resumo_mes']['mes'])}.", unsafe_allow_html=True)
                st.markdown("".join(
                    f"<div class='item'><div>{c['categoria']}</div><div class='q'>{var_txt(c['var_pct'])}</div></div>"
                    for c in pm["categorias"]), unsafe_allow_html=True)
                st.caption("A previsão de compra já considera a época do ano. Isto serve para planejar caixa, espaço no "
                           "depósito e negociação com os fornecedores.")

        else:  # consultar produto
            opcoes = sug.sort_values("produto_nome")
            escolha = st.selectbox("Produto", opcoes["produto_id"], index=None, placeholder="Digite o nome do produto",
                                   format_func=lambda pid: opcoes.set_index("produto_id").at[pid, "produto_nome"], key="prod_consulta")
            if escolha is not None:
                r = opcoes.set_index("produto_id").loc[escolha]
                ult = mm.get("ultima_venda", {}).get(str(int(escolha)))
                c1, c2, c3 = st.columns(3)
                c1.metric("Deve vender por semana", qtd_un(r["previsao_semana"], r["unidade"]))
                c2.metric("Tem na loja (estimado)", qtd_un(r["estoque_atual"], r["unidade"]))
                c3.metric("Chegando", qtd_un(r["em_transito"], r["unidade"]) if r["em_transito"] > 0 else "—")
                st.markdown(f"**Situação:** {r['alerta']}. {r['acao']}"
                            + (f" Última venda: {date.fromisoformat(ult):%d/%m}." if ult else " Sem venda nos últimos 12 meses."))
                hist = semanais[semanais["produto_id"] == int(escolha)].copy()
                if not hist.empty:
                    hist["Semana"] = hist["semana"].dt.strftime("%d/%m/%y")
                    hist["Vendeu"] = [qtd_un(q, r["unidade"]) + (" (semana em andamento)" if p else "")
                                      for q, p in zip(hist["quantidade"], hist["parcial"])]
                    import altair as alt
                    ch = (alt.Chart(hist).mark_bar(color=VERDE_GRAFICO, cornerRadiusEnd=3)
                          .encode(x=alt.X("semana:T", title=None, axis=alt.Axis(labelExpr=MES_BR, tickCount=6)),
                                  y=alt.Y("quantidade:Q", title=f"{'kg' if r['unidade'] == 'kg' else 'un'} por semana",
                                          axis=alt.Axis(gridOpacity=0.25, tickCount=4, labelExpr=NUMERO_BR)),
                                  opacity=alt.condition(alt.datum.parcial, alt.value(0.4), alt.value(1.0)),
                                  tooltip=[alt.Tooltip("Semana:N"), alt.Tooltip("Vendeu:N")])
                          .properties(height=230))
                    st.altair_chart(ch, width="stretch")
                    completas = hist[~hist["parcial"]]
                    st.caption(f"Vendas por semana nos últimos 12 meses (a barra clara é a semana em andamento). "
                               f"Média das últimas 4 semanas: {qtd_un(completas['quantidade'].tail(4).mean(), r['unidade'])}.")

# estoque
with aba_estoque:
    st.write("Conte o que tem na loja e anote aqui. Pode informar só alguns produtos. Depois toque em **Salvar e recalcular**.")
    st.caption("Produto contado passa a ser acompanhado: o sistema desconta a venda de cada dia e soma só o que você "
               "confirmar em **A caminho**. Produto sem contagem e sem pedido marcado continua estimado, como se as "
               "compras sugeridas tivessem sido feitas e entregues.")
    if not resumo.get("acompanhados", 0):
        st.info("Hoje o estoque é **estimado pelo sistema**. Com a contagem da loja, a sugestão fica mais certa.")
    base = sug[["produto_id", "produto_nome", "categoria", "unidade", "estoque_atual"]].sort_values(["categoria", "produto_nome"])
    informado = pd.read_csv(ESTOQUE_INFORMADO) if os.path.exists(ESTOQUE_INFORMADO) else pd.DataFrame(columns=["produto_id", "quantidade"])
    if "data" not in informado.columns:
        informado["data"] = None
    base = base.merge(informado[["produto_id", "quantidade"]], on="produto_id", how="left")
    base["quantidade"] = pd.to_numeric(base["quantidade"], errors="coerce").astype(float)
    quando_contou = st.radio("Quando você contou?", ["Hoje, antes de abrir a loja", "Hoje, depois de fechar a loja"],
                             horizontal=True, key="quando_contou",
                             help="Se contou no meio do dia, escolha o mais perto. Antes de abrir = estoque do fechamento de ontem.")
    data_contagem = hoje - timedelta(days=1) if quando_contou.startswith("Hoje, antes") else hoje
    cat = st.selectbox("Categoria", sorted(base["categoria"].unique()), key="cat_estoque")
    parte = base[base["categoria"] == cat]
    editado = st.data_editor(
        pd.DataFrame({"produto_id": parte["produto_id"], "Produto": parte["produto_nome"], "Unidade": parte["unidade"],
                      "Estimado pelo sistema": parte["estoque_atual"],
                      "Contei na loja": [num(q, 1) if pd.notna(q) else "" for q in parte["quantidade"]]}),
        column_config={"produto_id": None,
                       # texto: fica em branco quando nao contou (numero vazio aparece "None") e aceita virgula
                       "Contei na loja": st.column_config.TextColumn(help="Quantidade contada, por exemplo 12 ou 3,5"),
                       "Estimado pelo sistema": st.column_config.NumberColumn(format="localized")},
        disabled=["Produto", "Unidade", "Estimado pelo sistema"], hide_index=True, width="stretch", key=f"editor_{cat}")
    col1, col2 = st.columns(2)
    if col1.button("Salvar e recalcular", type="primary", width="stretch"):
        novos = editado[["produto_id", "Contei na loja"]].rename(columns={"Contei na loja": "texto"})
        txt = novos["texto"].fillna("").astype(str).str.strip().str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
        novos["quantidade"] = pd.to_numeric(txt.where(txt != ""), errors="coerce")
        ruins = novos.loc[(txt != "") & (novos["quantidade"].isna() | (novos["quantidade"] < 0)), "produto_id"]
        if len(ruins):
            st.error("Quantidade inválida em: " + ", ".join(sug.set_index("produto_id").loc[ruins, "produto_nome"]) +
                     ". Use só números, por exemplo 12 ou 3,5.")
            st.stop()
        novos["produto"] = novos["produto_id"].map(sug.set_index("produto_id")["produto"])
        # so as quantidades que mudaram ganham a data desta contagem
        antes = informado.set_index("produto_id")
        mudou = [pid not in antes.index or antes.at[pid, "quantidade"] != q
                 for pid, q in zip(novos["produto_id"], novos["quantidade"])]
        novos["data"] = [str(data_contagem) if m else antes.at[pid, "data"]
                         for pid, m in zip(novos["produto_id"], mudou)]
        todos = pd.concat([informado[~informado["produto_id"].isin(novos["produto_id"])], novos.dropna(subset=["quantidade"])])
        os.makedirs(os.path.dirname(ESTOQUE_INFORMADO), exist_ok=True)
        todos[["produto_id", "produto", "quantidade", "data"]].to_csv(ESTOQUE_INFORMADO, index=False)
        recalcular("Estoque salvo e sugestão recalculada.")
    if os.path.exists(ESTOQUE_INFORMADO) and col2.button("Voltar ao estoque estimado", width="stretch"):
        os.remove(ESTOQUE_INFORMADO)
        recalcular("Voltou ao estoque estimado pelo sistema.")

# ajustes
with aba_ajustes:
    if not REMOTO:  # so no computador da loja: o QR code ja leva o codigo de acesso
        st.subheader("Abrir no celular, fora da loja")
        url_ext = endereco_externo()
        if not SENHA:
            st.warning("Falta a senha do painel: coloque uma linha PAINEL_DONO_SENHA=... no arquivo .env do projeto.")
        elif not url_ext:
            st.info("O acesso de fora da loja não está ligado. Dê dois cliques em "
                    "`scripts\\iniciar_tunnel_dono_oculto.vbs` (ele também liga sozinho com o computador), "
                    "espere uns 15 segundos e recarregue esta página.")
        elif not no_ar(url_ext):
            st.warning("O endereço de fora não respondeu: o acesso pode ter caído. Rode "
                       "`scripts\\iniciar_tunnel_dono_oculto.vbs` de novo e recarregue esta página em 15 segundos.")
        else:
            col_qr, col_txt = st.columns([1, 2])
            col_qr.image(qr_png(f"{url_ext}/?k={codigo_acesso()}"), width=190)
            with col_txt:
                st.write("Aponte a câmera do celular para o código: o painel abre já liberado. "
                         "Depois salve na tela inicial (no navegador: **Adicionar à tela inicial**).")
                st.write("Para abrir em outro aparelho, use o endereço e a senha:")
                st.code(url_ext, language=None, wrap_lines=True)
                st.text_input("Senha do painel", value=SENHA, type="password", disabled=True, key="senha_ver",
                              help="Para trocar, edite PAINEL_DONO_SENHA no arquivo .env do projeto.")
            st.caption("Não mande o código QR para ninguém: ele dá acesso sem senha. O endereço é gratuito e "
                       "provisório e muda quando o computador reinicia; se o atalho do celular parar de abrir, "
                       "escaneie o código de novo. O computador da loja precisa estar ligado.")
        st.divider()
    st.subheader("Fornecedores")
    st.write("Quem fornece cada categoria, em que dias da semana a loja faz o pedido "
             "(por exemplo \"seg, qui\" ou \"segunda, quinta\") e em quantos dias ele entrega.")
    cat_df = pd.read_csv(premissas.ARQ_CATEGORIAS, encoding="utf-8-sig", dtype={"whatsapp": str}).fillna({"whatsapp": ""})
    ed = st.data_editor(
        cat_df[["categoria", "fornecedor", "dias_pedido", "prazo_entrega_dias"]],
        column_config={"categoria": "Categoria", "fornecedor": "Fornecedor", "dias_pedido": "Dias de pedido",
                       "prazo_entrega_dias": st.column_config.NumberColumn("Dias até entregar", min_value=0, max_value=10, step=1)},
        disabled=["categoria"], hide_index=True, width="stretch", key="ed_fornecedores")
    if st.button("Salvar fornecedores e recalcular", type="primary"):
        ruins = [r.categoria for r in ed.itertuples() if not dias_de(r.dias_pedido)]
        if ruins:
            st.error(f"Informe pelo menos um dia válido (seg, ter, qua, qui, sex, sab, dom) em: {', '.join(ruins)}.")
        else:
            for col in ["fornecedor", "dias_pedido", "prazo_entrega_dias"]:
                cat_df[col] = ed[col].values
            cat_df["dias_pedido"] = cat_df["dias_pedido"].map(lambda t: ",".join(dias_de(t)))
            cat_df["revisao_dias"] = cat_df["dias_pedido"].map(premissas.revisao_de)
            cat_df.to_csv(premissas.ARQ_CATEGORIAS, index=False, encoding="utf-8-sig")
            recalcular("Fornecedores salvos e sugestão recalculada.")

    st.subheader("Embalagem de compra")
    st.write("Quantas unidades vêm na caixa ou fardo que o fornecedor vende. A sugestão é arredondada para "
             "embalagens inteiras (vale só para produtos vendidos por unidade).")
    un = sug[sug["unidade"] == "un"][["produto_id", "produto_nome", "categoria", "embalagem", "nome_embalagem"]]
    cat_emb = st.selectbox("Categoria", sorted(un["categoria"].unique()), key="cat_emb")
    parte = un[un["categoria"] == cat_emb].sort_values("produto_nome")
    ed_emb = st.data_editor(
        pd.DataFrame({"produto_id": parte["produto_id"], "Produto": parte["produto_nome"],
                      "Unidades por embalagem": parte["embalagem"].astype(int)}),
        column_config={"produto_id": None,
                       "Unidades por embalagem": st.column_config.NumberColumn(min_value=1, max_value=200, step=1)},
        disabled=["Produto"], hide_index=True, width="stretch", key=f"ed_emb_{cat_emb}")
    if st.button("Salvar embalagens e recalcular", type="primary"):
        novos = ed_emb[["produto_id", "Unidades por embalagem"]].rename(columns={"Unidades por embalagem": "embalagem"})
        novos["produto"] = novos["produto_id"].map(sug.set_index("produto_id")["produto"])
        if os.path.exists(premissas.ARQ_EMBALAGENS):
            antigos = pd.read_csv(premissas.ARQ_EMBALAGENS, encoding="utf-8-sig")
            novos = pd.concat([antigos[~antigos["produto_id"].isin(novos["produto_id"])], novos])
        novos.to_csv(premissas.ARQ_EMBALAGENS, index=False, encoding="utf-8-sig")
        recalcular("Embalagens salvas e sugestão recalculada.")

with st.expander("Como a sugestão é feita"):
    st.markdown(
        "- O sistema prevê quanto cada produto deve vender, olhando as vendas passadas, a época do ano, "
        "os dias de pagamento e os feriados.\n"
        "- O pedido de cada fornecedor cobre a venda prevista até o próximo pedido dele chegar, mais uma pequena "
        "reserva para os dias de movimento acima do esperado.\n"
        "- **Urgente**: o produto deve acabar antes de a próxima entrega chegar.\n"
        "- O estoque é calculado toda manhã com as vendas até ontem. O que você marca como pedido e confirma "
        "como recebido entra na conta; nos produtos sem contagem e sem pedido marcado, o sistema supõe que as "
        "compras sugeridas foram feitas e entregues.\n"
        "- **Parou de vender**: produto que vende quase todo dia e está há dias sem venda. Costuma ser falta na "
        "gôndola ou estoque que acabou sem o sistema saber.\n"
        "- Nos perecíveis, o sistema não pede mais do que deve ser vendido antes de vencer.\n"
        "- A previsão considera a semana **sem ofertas**. Produto que entrar no encarte tende a vender mais.\n"
        "- Fornecedores, dias de pedido, prazos e embalagens são ajustados na aba **Ajustes**."
    )
