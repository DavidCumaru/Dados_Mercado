# -*- coding: utf-8 -*-
import argparse
import json
import math
import os
import sqlite3
from statistics import NormalDist

import numpy as np
import pandas as pd

from reposicao import pedidos, premissas

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRATADOS = os.path.join(RAIZ, "dados", "tratados")
MODELAGEM = os.path.join(RAIZ, "dados", "modelagem")
SAIDA = os.path.join(RAIZ, "dados", "reposicao")
ESTOQUE_INFORMADO = os.path.join(RAIZ, "config", "estoque_atual.csv")
MARGEM_DONO = 1.2
AQUECIMENTO = 35  # dias antes do inicio, para a media de 4 semanas da compra por experiencia
EPS = 1e-9

# dados
_args = argparse.ArgumentParser()
_args.add_argument("--periodo", choices=["teste", "validacao"], default="teste")
_args.add_argument("--so-sugestao", action="store_true",
                   help="recalcula so a sugestao de compra (usado pelo painel do dono ao informar o estoque)")
_a = _args.parse_args()
PERIODO, SO_SUGESTAO = _a.periodo, _a.so_sugestao
produtos = pd.read_csv(os.path.join(TRATADOS, "produtos.csv"), parse_dates=["primeira_venda", "ultima_venda"])
prev_sem = pd.read_parquet(os.path.join(MODELAGEM, "previsoes_semanais.parquet"))
prox = pd.read_csv(os.path.join(MODELAGEM, "previsao_proxima_semana.csv"), parse_dates=["semana"])
teste = prev_sem[prev_sem["periodo"] == PERIODO]
INICIO = teste["semana"].min()
FIM = teste["semana"].max() + pd.Timedelta(days=6)
PROXIMA = prox["semana"].iloc[0]
prev_map = prox.set_index("produto_id")["previsao"]
ativos = produtos[produtos["ativo"] & produtos["produto_id"].isin(prox["produto_id"])].copy()
prem = premissas.carregar(ativos).set_index("produto_id")

vendas = pd.read_parquet(os.path.join(TRATADOS, "vendas_tratadas.parquet"),
                         columns=["data", "produto_id", "quantidade", "preco_unitario", "em_promocao"])
vendas = vendas[vendas["produto_id"].notna()]
vendas["produto_id"] = vendas["produto_id"].astype(int)
# ultimo dia com venda tratada (o job das 06:00 trata ate ontem): o estoque da sugestao
# vai ate ele; a comparacao das politicas (backtest) fica nas semanas completas
FIM_DADOS = max(FIM, vendas["data"].max()) if PERIODO == "teste" else FIM
HOJE = FIM_DADOS + pd.Timedelta(days=1)
N_BT = (FIM - INICIO).days + 1
dias = pd.date_range(INICIO - pd.Timedelta(days=AQUECIMENTO), FIM_DADOS, freq="D")
demanda = (vendas[vendas["data"].between(dias[0], FIM_DADOS)].groupby(["produto_id", "data"])["quantidade"].sum()
           .unstack(fill_value=0.0).reindex(columns=dias, fill_value=0.0))
preco = (vendas[(~vendas["em_promocao"]) & (vendas["data"] >= INICIO)].groupby("produto_id")["preco_unitario"].median())

# perfil de venda por dia da semana (2025) e erro tipico da previsao semanal (validacao 2025)
v25 = vendas[vendas["data"].dt.year == INICIO.year - 1]  # perfil do ano anterior ao backtest
perfil = (v25.assign(dow=v25["data"].dt.dayofweek).groupby(["produto_id", "dow"])["quantidade"].sum()
          .unstack(fill_value=0.0).reindex(columns=range(7), fill_value=0.0))
perfil = perfil.div(perfil.sum(axis=1).replace(0, np.nan), axis=0).fillna(1 / 7)
val = prev_sem[(prev_sem["periodo"] == "validacao") & (prev_sem["semana_valida"] == 1)]
# erro tipico da previsao; venda atipica (encomenda de festa, compra de lanchonete) fica de
# fora: cada erro e limitado a 4x o erro medio do produto antes de calcular o desvio
erro = val["y"] - val["prev_xgb_com_oferta"]
teto_erro = np.maximum(4 * erro.abs().groupby(val["produto_id"]).transform("mean"), 2.0)
sigma = erro.clip(-teto_erro, teto_erro).groupby(val["produto_id"]).std()
sigma = sigma.reindex(ativos["produto_id"])
sigma = sigma.fillna(sigma.groupby(ativos.set_index("produto_id")["categoria"]).transform("median")).fillna(sigma.median())
prev_xgb = teste.pivot_table(index="produto_id", columns="semana", values="prev_xgb_com_oferta")


def dias_de_pedido(revisao, datas):
    dow = datas.dayofweek
    if revisao >= 7:
        return dow == 0
    if revisao >= 3:
        return np.isin(dow, [0, 3])
    return np.ones(len(datas), dtype=bool)


def arredonda(q, emb):
    return 0.0 if q <= EPS else math.ceil(q / emb - 1e-9) * emb


COBERTURA_MAX_SEMANAS = 8   # ninguem guarda mais de 2 meses de venda de um produto


def emb_compra(p, semanal):
    """Embalagem do pedido. Produto de pouca saida, cuja caixa fechada nao vende em
    metade da validade, e comprado por unidade (atacarejo), a nao ser que o dono
    tenha informado a embalagem no painel."""
    emb = float(p["embalagem"])
    if emb > 1 and p["unidade"] == "un" and not p.get("embalagem_informada", False) \
            and semanal / 7 * float(p["validade_dias"]) * 0.5 < emb:
        return 1.0
    return emb


# backtest do estoque
def projetar(pid, datas, venda_dia, prev_semanal, politica, estado=None, margem=MARGEM_DONO, servico=None,
            historico_media=None, guardar_diario=False):
    """Projeta o estoque de um produto dia a dia.
    venda_dia: venda de cada dia (a demanda que chega ao caixa).
    prev_semanal: previsao da semana a que cada dia pertence (politica 'sistema').
    historico_media: venda dos 28 dias anteriores ao primeiro dia (politica 'experiencia').
    estado: lotes [(quantidade, ultimo_dia_de_venda)] e pedidos [(dia_chegada, quantidade)] de partida.
    politica 'dono': nenhuma compra automatica; so chegam os pedidos do estado."""
    p = prem.loc[pid]
    R, L, V = int(p["revisao_dias"]), int(p["prazo_entrega_dias"]), int(p["validade_dias"])
    emb = float(p["embalagem"])
    z = NormalDist().inv_cdf(servico if servico else float(p["nivel_servico"]))
    sig = float(sigma.get(pid, 0.0))
    perf = perfil.loc[pid].values if pid in perfil.index else np.full(7, 1 / 7)
    pedido = dias_de_pedido(R, datas)
    dow = datas.dayofweek.values
    n = len(datas)
    hist = list(historico_media) if historico_media is not None else []
    lotes = [list(x) for x in estado["lotes"]] if estado else []
    a_chegar = [list(x) for x in estado["a_chegar"]] if estado else []
    r = dict(demanda=0.0, atendida=0.0, perda=0.0, comprado=0.0, estoque_medio=0.0, dias_ruptura=0, dias=n)
    diario = []

    def nivel_alvo(t):
        P = R + L
        if politica == "sistema":
            semanal = prev_semanal[t]
            fator = lambda k: perf[(dow[t] + k) % 7]
            alvo = semanal * sum(fator(k) for k in range(P)) + z * sig * math.sqrt(P / 7)
            W = L + V
            if V < 45 and W < P + 7:  # perecivel: nao passa do que vende antes de vencer
                limite = semanal * sum(fator(k) for k in range(W)) + z * sig * math.sqrt(min(P, W) / 7)
                alvo = min(alvo, limite)
            alvo = min(alvo, semanal * COBERTURA_MAX_SEMANAS)
            return max(alvo, 0.0)
        media = np.mean(hist[-28:]) if hist else 0.0
        return media * P * margem

    for t in range(n):
        for item in [x for x in a_chegar if x[0] == t]:
            lotes.append([item[1], t + V - 1])
            a_chegar.remove(item)
        if pedido[t] and politica != "dono":
            alvo = nivel_alvo(t)
            posicao = sum(l[0] for l in lotes) + sum(x[1] for x in a_chegar)
            ref = prev_semanal[t] if politica == "sistema" else (np.mean(hist[-28:]) * 7 if hist else 0.0)
            q = arredonda(alvo - posicao, emb_compra(p, ref))
            if q > 0:
                r["comprado"] += q
                if L == 0:
                    lotes.append([q, t + V - 1])
                else:
                    a_chegar.append([t + L, q])
        d = float(venda_dia[t])
        r["demanda"] += d
        falta = d
        while falta > EPS and lotes:
            usa = min(lotes[0][0], falta)
            lotes[0][0] -= usa
            falta -= usa
            if lotes[0][0] <= EPS:
                lotes.pop(0)
        r["atendida"] += d - falta
        if falta > 1e-6:
            r["dias_ruptura"] += 1
        vencidos = [l for l in lotes if l[1] <= t]
        r["perda"] += sum(l[0] for l in vencidos)
        lotes = [l for l in lotes if l[1] > t]
        estoque = sum(l[0] for l in lotes)
        r["estoque_medio"] += estoque / n
        hist.append(d)
        if guardar_diario:
            diario.append((datas[t], d, d - falta, estoque))
    # estado final com dias relativos ao dia seguinte ao ultimo dia projetado
    r["estado"] = {"lotes": [[q, ult - n] for q, ult in lotes], "a_chegar": [[c - n, q] for c, q in a_chegar]}
    r["diario"] = diario
    return r


def preparar(pid):
    venda_serie = demanda.loc[pid].values if pid in demanda.index else np.zeros(len(dias))
    semanas = dias - pd.to_timedelta(dias.dayofweek, unit="D")
    if pid in prev_xgb.index:
        mapa = prev_xgb.loc[pid]
        ps = np.array([mapa.get(s, np.nan) for s in semanas], dtype=float)
    else:
        ps = np.full(len(dias), np.nan)
    ps[semanas == PROXIMA] = float(prev_map.get(pid, np.nan))  # dias ja vendidos da semana prevista
    ps = pd.Series(ps).ffill().bfill().fillna(0).values
    return venda_serie, ps


def estado_inicial(pid, politica, venda_serie, ps, servico=None, margem=MARGEM_DONO):
    """Comeca o periodo com o estoque no nivel-alvo da propria politica, em lote novo."""
    p = prem.loc[pid]
    P = int(p["revisao_dias"]) + int(p["prazo_entrega_dias"])
    if politica == "sistema":
        alvo = ps[AQUECIMENTO] * P / 7
    else:
        alvo = np.mean(venda_serie[AQUECIMENTO - 28:AQUECIMENTO]) * P * margem
    return {"lotes": [[alvo, int(p["validade_dias"]) - 1]], "a_chegar": []}


def rodar(politica, servico=None, margem=MARGEM_DONO, guardar_diario=False):
    linhas, diarios, estados = [], [], {}
    fim_bt = AQUECIMENTO + N_BT
    datas_bt = dias[AQUECIMENTO:fim_bt]
    for pid in ativos["produto_id"]:
        venda_serie, ps = preparar(pid)
        est = estado_inicial(pid, politica, venda_serie, ps, servico, margem)
        r = projetar(pid, datas_bt, venda_serie[AQUECIMENTO:fim_bt], ps[AQUECIMENTO:fim_bt], politica, est, margem, servico,
                    historico_media=venda_serie[:AQUECIMENTO], guardar_diario=guardar_diario)
        custo = float(preco.get(pid, np.nan)) * float(prem.loc[pid, "custo_pct_preco"])
        linhas.append({"produto_id": pid, **{k: v for k, v in r.items() if k not in ("estado", "diario")},
                       "custo_unitario": custo, "preco": float(preco.get(pid, np.nan))})
        estados[pid] = r["estado"]
        if guardar_diario:
            diarios.append(pd.DataFrame(r["diario"], columns=["data", "venda", "atendida", "estoque"]).assign(produto_id=pid))
    df = pd.DataFrame(linhas).merge(ativos[["produto_id", "produto", "categoria"]], on="produto_id")
    df = df.merge(prem[["perecivel"]], left_on="produto_id", right_index=True)
    return df, (pd.concat(diarios) if diarios else None), estados


def resumo(df):
    c = df["custo_unitario"].fillna(0)
    dem = df["demanda"].sum()
    comprado_rs = (df["comprado"] * c).sum()
    return {
        "atendimento_pct": round(100 * df["atendida"].sum() / dem, 2) if dem else None,
        "venda_perdida_rs": round(float(((df["demanda"] - df["atendida"]) * df["preco"].fillna(0)).sum()), 2),
        "produto_dias_com_falta_pct": round(100 * df["dias_ruptura"].sum() / df["dias"].sum(), 2),
        "perda_vencimento_rs": round(float((df["perda"] * c).sum()), 2),
        "perda_pct_compras": round(100 * float((df["perda"] * c).sum()) / comprado_rs, 2) if comprado_rs else None,
        "estoque_medio_rs": round(float((df["estoque_medio"] * c).sum()), 2),
        "compras_rs": round(float(comprado_rs), 2),
    }


def resumos(df):
    return {"geral": resumo(df), "pereciveis": resumo(df[df["perecivel"]]), "nao_pereciveis": resumo(df[~df["perecivel"]]),
            "por_categoria": {c: resumo(g) for c, g in df.groupby("categoria")}}


# backtest
if SO_SUGESTAO:
    # so o estoque atual estimado e a sugestao; mantem os resultados do backtest ja gravados
    _, _, estados_sis = rodar("sistema")
    arq_bt = os.path.join(SAIDA, "backtest.json")
    resultado = json.load(open(arq_bt, encoding="utf-8")) if os.path.exists(arq_bt) else {}
    sens = []
else:
    print(f"Backtest de {INICIO.date()} a {FIM.date()} ({len(ativos)} produtos)")
    exp_df, exp_dia, estados_exp = rodar("experiencia", guardar_diario=True)
    sis_df, sis_dia, estados_sis = rodar("sistema", guardar_diario=True)
    resultado = {
        "periodo": [str(INICIO.date()), str(FIM.date())], "margem_dono": MARGEM_DONO,
        "experiencia": resumos(exp_df), "sistema": resumos(sis_df),
    }
    # sensibilidade: margens do dono e niveis de servico do sistema
    sens = []
    for m in (1.0, 1.1, 1.2, 1.4, 1.6):
        d, _, _ = rodar("experiencia", margem=m)
        sens.append({"politica": "Compra por experiência", "parametro": f"margem {m:.1f}", **resumo(d)})
    for s in (0.80, 0.90, None, 0.98):
        d, _, _ = rodar("sistema", servico=s)
        sens.append({"politica": "Compra pelo sistema", "parametro": "nível padrão" if s is None else f"nível {s:.0%}", **resumo(d)})
    resultado["sensibilidade"] = sens
    print("backtest pronto")

os.makedirs(SAIDA, exist_ok=True)
if PERIODO == "validacao":
    json.dump(resultado, open(os.path.join(SAIDA, "backtest_validacao.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    for recorte in ("geral", "pereciveis", "nao_pereciveis"):
        e, si = resultado["experiencia"][recorte], resultado["sistema"][recorte]
        print(f"{recorte:<15} atendimento {e['atendimento_pct']:.2f}% -> {si['atendimento_pct']:.2f}% | "
              f"perda R$ {e['perda_vencimento_rs']:,.0f} -> {si['perda_vencimento_rs']:,.0f} | "
              f"venda perdida R$ {e['venda_perdida_rs']:,.0f} -> {si['venda_perdida_rs']:,.0f} | "
              f"estoque R$ {e['estoque_medio_rs']:,.0f} -> {si['estoque_medio_rs']:,.0f}")
    raise SystemExit(0)
if not SO_SUGESTAO:
    prod_bt = exp_df.merge(sis_df[["produto_id", "atendida", "perda", "comprado", "estoque_medio", "dias_ruptura"]],
                           on="produto_id", suffixes=("_experiencia", "_sistema"))
    prod_bt.to_csv(os.path.join(SAIDA, "backtest_produtos.csv"), index=False, encoding="utf-8-sig")
    pd.concat([exp_dia.assign(politica="experiencia"), sis_dia.assign(politica="sistema")]).to_parquet(
        os.path.join(SAIDA, "estoque_diario.parquet"), index=False)

# sugestao de compra
def trecho(pid, ini, fim, estado, politica="sistema"):
    """Projeta o produto de ini a fim (inclusive), partindo do estado do fim de ini - 1."""
    if fim < ini:
        return estado
    venda_serie, ps = preparar(pid)
    a, b = dias.get_loc(ini), dias.get_loc(fim) + 1
    return projetar(pid, dias[a:b], venda_serie[a:b], ps[a:b], politica, estado)["estado"]


def estado_sistema_no_fim_de(pid, dia):
    """Estoque estimado (loja comprando pela sugestao) no fim de um dia."""
    dia = min(max(dia, INICIO - pd.Timedelta(days=1)), FIM_DADOS)
    if dia >= FIM:
        return trecho(pid, FIM + pd.Timedelta(days=1), dia, estados_sis[pid])
    venda_serie, ps = preparar(pid)
    return trecho(pid, INICIO, dia, estado_inicial(pid, "sistema", venda_serie, ps))


# sem nada informado: estoque estimado com a loja comprando pela sugestao, ate o ultimo dia com venda
estoque_atual = {pid: trecho(pid, FIM + pd.Timedelta(days=1), FIM_DADOS, est) for pid, est in estados_sis.items()}

# contagem do dono e pedidos registrados no painel
contagem = pd.DataFrame(columns=["produto_id", "quantidade", "data"])
if os.path.exists(ESTOQUE_INFORMADO):
    contagem = premissas.mesmo_produto(pd.read_csv(ESTOQUE_INFORMADO).dropna(subset=["quantidade"]), produtos)
    if "data" not in contagem.columns:  # arquivo antigo, sem a data: vale como contagem de ontem
        contagem["data"] = FIM_DADOS
    contagem["data"] = pd.to_datetime(contagem["data"]).fillna(FIM_DADOS)
contagem = contagem[contagem["produto_id"].isin(prem.index)].drop_duplicates("produto_id", keep="last").set_index("produto_id")
ped = pedidos.carregar()
ped = premissas.mesmo_produto(ped, produtos) if len(ped) else ped
ped = ped[ped["produto_id"].isin(prem.index)]
acompanhados = sorted(set(contagem.index) | set(ped["produto_id"]))
chegada_prevista = {}
for pid in acompanhados:
    V = int(prem.loc[pid, "validade_dias"])
    linhas_p = ped[ped["produto_id"] == pid]
    # Ponto de partida: a contagem (fechamento do dia informado) ou o estimado na vespera do
    # primeiro pedido registrado. As compras que o sistema supos ate ali e que ainda nao
    # chegaram continuam a caminho: o que o dono nao registrou, supoe-se comprado como sugerido.
    if pid in contagem.index:
        ini = contagem.at[pid, "data"] + pd.Timedelta(days=1)
        lotes_ini = [[float(contagem.at[pid, "quantidade"]), V - 1]]
    else:
        ini = max(linhas_p["data_pedido"].min(), INICIO)
        lotes_ini = None
    estado_est = estado_sistema_no_fim_de(pid, ini - pd.Timedelta(days=1))
    base = {"lotes": lotes_ini if lotes_ini is not None else estado_est["lotes"], "a_chegar": list(estado_est["a_chegar"])}
    rec = linhas_p[(linhas_p["situacao"] == pedidos.RECEBIDO) & (linhas_p["data_recebido"] >= ini)]
    # chegou ate o ultimo dia com venda: entra no dia da entrega e a venda desconta
    base["a_chegar"] += [[(r.data_recebido - ini).days, float(r.qtd_recebida)]
                         for r in rec[rec["data_recebido"] <= FIM_DADOS].itertuples()]
    est = trecho(pid, ini, FIM_DADOS, base, politica="dono") if ini <= FIM_DADOS else base
    # chegou hoje (a venda de hoje ainda nao foi tratada): ja esta na loja
    est["lotes"] += [[float(r.qtd_recebida), V - 1] for r in rec[rec["data_recebido"] > FIM_DADOS].itertuples()]
    abertos = linhas_p[linhas_p["situacao"] == pedidos.A_CAMINHO]
    est["a_chegar"] = [list(x) for x in est["a_chegar"]] +         [[max((r.chegada_prevista - HOJE).days, 0), float(r.quantidade)] for r in abertos.itertuples()]
    if len(abertos):
        chegada_prevista[pid] = abertos["chegada_prevista"].min()
    estoque_atual[pid] = est
n_cont, n_ped = len(contagem), len(set(ped["produto_id"]) - set(contagem.index))
partes = []
if n_cont:
    partes.append(f"contado pelo dono em {n_cont} produto{'s' if n_cont > 1 else ''}")
if n_ped:
    partes.append(f"acompanhado pelos pedidos em {n_ped} produto{'s' if n_ped > 1 else ''}")
fonte_estoque = ("; ".join(partes) + "; estimado pelas vendas nos demais") if partes else \
    "estimado pelas vendas (supondo a compra pela sugestão do sistema)"
fonte_estoque += f"; vendas até {FIM_DADOS:%d/%m/%Y}"

# parou de vender: vende quase todo dia e esta ha dias sem venda (loja aberta)
recentes = vendas[vendas["data"].between(FIM_DADOS - pd.Timedelta(days=120), FIM_DADOS)]
dias_abertos = pd.DatetimeIndex(sorted(recentes["data"].unique()))[-56:]
vendeu = (recentes[recentes["data"].isin(dias_abertos)].groupby(["produto_id", "data"]).size()
          .unstack().reindex(columns=dias_abertos).notna())
sem_venda = {}
for pid, seq in vendeu.iterrows():
    v = seq.values
    k = int(len(v) - (np.flatnonzero(v)[-1] + 1)) if v.any() else len(v)
    antes = v[:len(v) - k][-28:]
    f = float(antes.mean()) if len(antes) >= 14 else 0.0
    sem_venda[pid] = (k, f, k >= 2 and f >= 0.5 and (1 - f) ** k < 0.02)

datas_sem = pd.date_range(HOJE, periods=14, freq="D")
linhas = []
for pid in ativos["produto_id"]:
    p = prem.loc[pid]
    R, L, V = int(p["revisao_dias"]), int(p["prazo_entrega_dias"]), int(p["validade_dias"])
    semanal = float(prev_map.get(pid, 0.0))
    perf = perfil.loc[pid].values if pid in perfil.index else np.full(7, 1 / 7)
    diaria = np.array([semanal * perf[d.dayofweek] for d in datas_sem])
    est = estoque_atual[pid]
    lotes = sorted([list(l) for l in est["lotes"]], key=lambda l: l[1])
    em_transito = sum(q for _, q in est["a_chegar"])
    estoque = sum(l[0] for l in lotes)
    z = NormalDist().inv_cdf(float(p["nivel_servico"]))
    sig = float(sigma.get(pid, 0.0))
    P = R + L
    seguranca = z * sig * math.sqrt(P / 7)
    alvo = diaria[:P].sum() + seguranca
    if V < 45:
        W = L + V
        alvo = min(alvo, diaria[:W].sum() + z * sig * math.sqrt(min(P, W) / 7))
    alvo = min(alvo, semanal * COBERTURA_MAX_SEMANAS)
    emb_pedido = emb_compra(p, semanal)
    compra = arredonda(alvo - estoque - em_transito, emb_pedido)
    # quando acaba sem novo pedido (consumo previsto, lotes vencendo)
    sim = [list(l) for l in lotes]
    acaba_em, sobra, sobra_ate = None, 0.0, None
    for k, dprev in enumerate(diaria):
        falta = dprev
        while falta > EPS and sim:
            usa = min(sim[0][0], falta)
            sim[0][0] -= usa
            falta -= usa
            if sim[0][0] <= EPS:
                sim.pop(0)
        if falta > 1e-6 and acaba_em is None:
            acaba_em = k
        venc = [l for l in sim if l[1] <= k]
        if venc:
            sobra += sum(l[0] for l in venc)
            sobra_ate = sobra_ate or datas_sem[k]
        sim = [l for l in sim if l[1] > k]
    custo = float(preco.get(pid, np.nan)) * float(p["custo_pct_preco"])
    if V < 45 and sobra >= max(1.0 if p["unidade"] == "un" else 0.3, 0.1 * max(estoque, EPS)):
        alerta, acao = "Risco de vencer", f"Não comprar; cerca de {sobra:.0f} {p['unidade']} podem vencer até {sobra_ate:%d/%m}. Avaliar oferta."
        compra = 0.0
    elif compra > 0 and acaba_em is not None and acaba_em < L:
        alerta, acao = "Repor com urgência", f"Estoque deve acabar antes da entrega; comprar {compra:g} {p['unidade']} e conferir a gôndola."
    elif compra > 0:
        alerta, acao = "Repor", f"Comprar {compra:g} {p['unidade']}."
    else:
        alerta, acao = "Estoque suficiente", "Não precisa comprar agora."
    linhas.append({
        "produto_id": pid, "produto": p["produto"], "categoria": p["categoria"], "unidade": p["unidade"],
        "estoque_atual": round(estoque, 1), "em_transito": round(em_transito, 1),
        "previsao_semana": round(semanal, 1), "dias_de_cobertura": round(estoque / max(semanal / 7, EPS), 1) if semanal > 0 else None,
        "acaba_em_dias": acaba_em, "estoque_seguranca": round(seguranca, 1), "nivel_alvo": round(alvo, 1),
        "compra_sugerida": round(compra, 1), "custo_estimado": round(compra * custo, 2) if not np.isnan(custo) else None,
        "pode_vencer": round(sobra, 1), "alerta": alerta, "acao": acao,
        "proximo_pedido_em_dias": R, "prazo_entrega_dias": L, "validade_dias": V,
        "fornecedor": p["fornecedor"], "dias_pedido": p["dias_pedido"], "whatsapp": p["whatsapp"],
        "embalagem": emb_pedido, "nome_embalagem": p["nome_embalagem"],
        "acompanhado": pid in acompanhados,
        "chegada_prevista": chegada_prevista[pid].date() if pid in chegada_prevista else None,
        "dias_sem_venda": sem_venda.get(pid, (None,))[0], "vende_em_pct_dias": round(100 * sem_venda[pid][1]) if pid in sem_venda else None,
        "parou_de_vender": bool(sem_venda.get(pid, (0, 0, False))[2]) and estoque > EPS,
    })
sug = pd.DataFrame(linhas)
ordem_alerta = {"Repor com urgência": 0, "Risco de vencer": 1, "Repor": 2, "Estoque suficiente": 3}
sug = sug.sort_values(["alerta", "custo_estimado"], key=lambda s: s.map(ordem_alerta) if s.name == "alerta" else -s.fillna(0))
sug.to_csv(os.path.join(SAIDA, "sugestao_compra.csv"), index=False, encoding="utf-8-sig")
resultado["sugestao"] = {"semana": str(PROXIMA.date()), "dia": str(HOJE.date()), "vendas_ate": str(FIM_DADOS.date()),
                         "fonte_estoque": fonte_estoque, "acompanhados": len(acompanhados),
                         "parou_de_vender": int(sug["parou_de_vender"].sum()),
                         "alertas": sug["alerta"].value_counts().to_dict(),
                         "compra_total_rs": round(float(sug["custo_estimado"].fillna(0).sum()), 2)}

# semana seguinte: sugestao x venda do banco
# A semana prevista ja aconteceu no banco do PDV (atualizacao diaria). Projeta a
# semana a partir do estoque atual, com a venda do banco, nas duas formas de comprar.
try:
    if SO_SUGESTAO:
        raise StopIteration  # mantem a conferencia gravada no ultimo backtest completo
    con = sqlite3.connect(os.path.join(RAIZ, "dados", "mercadinho.db"))
    # venda da semana direto do PDV (notas autorizadas, itens nao cancelados), ligada aos
    # produtos do tratamento pelo codigo + EAN do sistema novo (mapa_descricoes.csv)
    vendas_db = pd.read_sql_query(
        "SELECT c.data, i.codigo, COALESCE(i.ean, '') AS ean, SUM(i.quantidade) AS qtd FROM itens_venda i "
        "JOIN cupons c ON c.id = i.cupom_id WHERE c.data BETWEEN ? AND ? AND c.situacao = 'AUTORIZADA' "
        "AND i.cancelado = 0 GROUP BY c.data, i.codigo, COALESCE(i.ean, '')",
        con, params=[str(PROXIMA.date()), str((PROXIMA + pd.Timedelta(days=6)).date())], parse_dates=["data"])
    con.close()
    mapa = pd.read_csv(os.path.join(TRATADOS, "mapa_descricoes.csv"), dtype={"codigo": str, "ean": str})
    mapa = mapa[(mapa["sistema"] == "novo") & mapa["produto_id"].notna()].fillna({"ean": ""})
    mapa = mapa.drop_duplicates(["codigo", "ean"], keep="last")[["codigo", "ean", "produto_id"]]
    vendas_db = vendas_db.merge(mapa, on=["codigo", "ean"])
    vendas_db["produto_id"] = vendas_db["produto_id"].astype(int)
    semana7 = pd.date_range(PROXIMA, periods=7, freq="D")
    vendas_sem = vendas_db.pivot_table(index="produto_id", columns="data", values="qtd", aggfunc="sum").reindex(columns=semana7, fill_value=0).fillna(0)
    if vendas_db["data"].nunique() == 7:
        res_sem = {}
        for politica in ("experiencia", "sistema"):
            lin = []
            for pid in ativos["produto_id"]:
                serie_hist, _ = preparar(pid)
                rv = vendas_sem.loc[pid].values if pid in vendas_sem.index else np.zeros(7)
                ps = np.full(7, float(prev_map.get(pid, 0.0)))
                r = projetar(pid, semana7, rv, ps, politica, estados_sis[pid], historico_media=serie_hist[:AQUECIMENTO + N_BT][-28:])
                custo = float(preco.get(pid, np.nan)) * float(prem.loc[pid, "custo_pct_preco"])
                lin.append({"produto_id": pid, **{k: v for k, v in r.items() if k not in ("estado", "diario")},
                            "custo_unitario": custo, "preco": float(preco.get(pid, np.nan))})
            d = pd.DataFrame(lin).merge(prem[["perecivel", "categoria"]], left_on="produto_id", right_index=True)
            res_sem[politica] = {"geral": resumo(d), "pereciveis": resumo(d[d["perecivel"]])}
        resultado["semana_conferida"] = {"semana": [str(semana7[0].date()), str(semana7[-1].date())], **res_sem}
except StopIteration:
    pass
except Exception as e:  # o banco pode nao ter a semana ainda
    resultado["semana_conferida"] = {"erro": str(e)}

json.dump(resultado, open(os.path.join(SAIDA, "backtest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

# resumo
def linha(nome, r):
    return (f"  {nome:<24} atendimento {r['atendimento_pct']:6.2f}%  produto-dias c/ falta {r['produto_dias_com_falta_pct']:5.2f}%  "
            f"venda perdida R$ {r['venda_perdida_rs']:>9,.0f}  perda R$ {r['perda_vencimento_rs']:>9,.0f} ({r['perda_pct_compras']:.2f}% das compras)  estoque médio R$ {r['estoque_medio_rs']:>8,.0f}")


for recorte in ("geral", "pereciveis", "nao_pereciveis"):
    print(f"\n== {recorte}")
    print(linha("Compra por experiência", resultado["experiencia"][recorte]))
    print(linha("Compra pelo sistema", resultado["sistema"][recorte]))
print("\n== sensibilidade")
for s in sens:
    print(f"  {s['politica']:<24} {s['parametro']:<13} atend. {s['atendimento_pct']:6.2f}%  perda R$ {s['perda_vencimento_rs']:>9,.0f}  estoque R$ {s['estoque_medio_rs']:>8,.0f}")
if "experiencia" in resultado.get("semana_conferida", {}):
    print("\n== semana conferida", resultado["semana_conferida"]["semana"])
    for pol in ("experiencia", "sistema"):
        print(linha(pol, resultado["semana_conferida"][pol]["geral"]))
print("\nSugestão:", resultado["sugestao"])
