# -*- coding: utf-8 -*-
import os
import re
import unicodedata
from datetime import date

import pandas as pd

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQ_PEDIDOS = os.path.join(RAIZ, "config", "pedidos.csv")
A_CAMINHO, RECEBIDO, NAO_VEIO = "a caminho", "recebido", "não veio"
COLUNAS = ["pedido", "fornecedor", "produto_id", "produto", "unidade", "quantidade", "texto_qtd",
           "data_pedido", "chegada_prevista", "situacao", "data_recebido", "qtd_recebida"]
DATAS = ["data_pedido", "chegada_prevista", "data_recebido"]


def carregar():
    if not os.path.exists(ARQ_PEDIDOS):
        return pd.DataFrame({c: pd.Series(dtype="datetime64[ns]" if c in DATAS else "object") for c in COLUNAS})
    df = pd.read_csv(ARQ_PEDIDOS, encoding="utf-8-sig", parse_dates=DATAS)
    df["produto_id"] = df["produto_id"].astype(int)
    return df


def salvar(df):
    os.makedirs(os.path.dirname(ARQ_PEDIDOS), exist_ok=True)
    out = df[COLUNAS].copy()
    for c in DATAS:
        out[c] = pd.to_datetime(out[c]).dt.strftime("%Y-%m-%d")
    out.to_csv(ARQ_PEDIDOS, index=False, encoding="utf-8-sig")


def registrar(fornecedor, itens, dia, prazo_dias):
    """itens: DataFrame com produto_id, produto, unidade, quantidade, texto_qtd."""
    df = carregar()
    sem_acento = unicodedata.normalize("NFKD", fornecedor).encode("ascii", "ignore").decode()
    base = f"{dia:%Y-%m-%d} {re.sub(r'[^A-Za-z0-9]+', '-', sem_acento).strip('-')}"
    n = df["pedido"].astype(str).str.startswith(base).sum() if len(df) else 0
    pedido = base if n == 0 else f"{base} ({n + 1})"
    novos = itens[["produto_id", "produto", "unidade", "quantidade", "texto_qtd"]].copy()
    novos = novos.assign(pedido=pedido, fornecedor=fornecedor, data_pedido=pd.Timestamp(dia),
                         chegada_prevista=pd.Timestamp(dia) + pd.Timedelta(days=int(prazo_dias)),
                         situacao=A_CAMINHO, data_recebido=pd.NaT, qtd_recebida=float("nan"))
    salvar(pd.concat([df, novos], ignore_index=True) if len(df) else novos)
    return pedido


def receber(pedido, chegou, dia=None):
    """chegou: {produto_id: quantidade que chegou}. Fecha o pedido inteiro:
    o que chegou com zero fica como "não veio" e volta para a sugestao."""
    dia = pd.Timestamp(dia or date.today())
    df = carregar()
    sel = df["pedido"] == pedido
    for i in df.index[sel]:
        q = float(chegou.get(int(df.at[i, "produto_id"]), df.at[i, "quantidade"]) or 0)
        df.at[i, "qtd_recebida"] = q
        df.at[i, "situacao"] = RECEBIDO if q > 0 else NAO_VEIO
        df.at[i, "data_recebido"] = dia
    salvar(df)


def nao_veio(pedido, dia=None):
    receber(pedido, {pid: 0 for pid in carregar().query("pedido == @pedido")["produto_id"]}, dia)


def desfazer(pedido):
    df = carregar()
    salvar(df[df["pedido"] != pedido])
