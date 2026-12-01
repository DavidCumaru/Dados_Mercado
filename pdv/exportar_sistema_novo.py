# -*- coding: utf-8 -*-
import os
import sqlite3
from datetime import date, timedelta

import pandas as pd

from pdv import pdv_models as models

PASTA = os.path.join(models.RAIZ, "dados", "exportacoes")
NFCE_ITENS_CSV = os.path.join(PASTA, "nfce_itens_2016-06_a_hoje.csv")
NFCE_PAG_CSV = os.path.join(PASTA, "nfce_pagamentos_2016-06_a_hoje.csv")
CADASTRO_CSV = os.path.join(PASTA, "cadastro_produtos.csv")


def _gravar(df, caminho, **kw):
    tmp = caminho + ".tmp"
    df.to_csv(tmp, sep=";", index=False, **kw)
    os.replace(tmp, caminho)  # troca o arquivo de uma vez: quem le nunca pega um arquivo pela metade
    return len(df)


def _num(serie, casas):
    return serie.map(("{:.%df}" % casas).format).str.replace(".", ",", regex=False)


def exportar_nfce(con, ate):
    itens = pd.read_sql_query(
        """
        SELECT c.data, c.hora, c.caixa, c.operador, c.serie, c.numero, c.chave_acesso, c.situacao,
               i.seq, i.codigo, i.ean, i.descricao, i.departamento, i.grupo, i.ncm, i.cfop, i.unidade,
               i.quantidade, i.valor_unitario, i.desconto, i.valor_total, i.cancelado
        FROM itens_venda i JOIN cupons c ON c.id = i.cupom_id
        WHERE c.sistema = 'NFCE' AND c.data <= ?
        ORDER BY c.data, c.hora, c.id, i.seq
        """, con, params=[ate.isoformat()])
    emissao = pd.to_datetime(itens["data"]).dt.strftime("%d/%m/%Y") + " " + itens["hora"]
    out = pd.DataFrame({
        "EMISSAO": emissao, "CAIXA": itens["caixa"].map("{:02d}".format), "OPERADOR": itens["operador"],
        "SERIE": itens["serie"], "NUMERO": itens["numero"], "CHAVE_ACESSO": itens["chave_acesso"],
        "SITUACAO": itens["situacao"], "SEQ": itens["seq"], "CODIGO": itens["codigo"], "EAN": itens["ean"],
        "DESCRICAO": itens["descricao"], "DEPARTAMENTO": itens["departamento"], "GRUPO": itens["grupo"],
        "NCM": itens["ncm"], "CFOP": itens["cfop"], "UNIDADE": itens["unidade"],
        "QUANTIDADE": _num(itens["quantidade"], 3), "VALOR_UNITARIO": _num(itens["valor_unitario"], 2),
        "DESCONTO": _num(itens["desconto"], 2), "VALOR_TOTAL": _num(itens["valor_total"], 2),
        "CANCELADO": itens["cancelado"].map({0: "N", 1: "S"}),
    })
    n_itens = _gravar(out, NFCE_ITENS_CSV, encoding="utf-8-sig")

    pag = pd.read_sql_query(
        """
        SELECT c.data, c.hora, c.caixa, c.serie, c.numero, c.chave_acesso, c.situacao, c.cpf_consumidor,
               p.forma, p.bandeira, p.valor, p.troco
        FROM pagamentos p JOIN cupons c ON c.id = p.cupom_id
        WHERE c.sistema = 'NFCE' AND c.data <= ?
        ORDER BY c.data, c.hora, c.id, p.id
        """, con, params=[ate.isoformat()])
    out = pd.DataFrame({
        "EMISSAO": pd.to_datetime(pag["data"]).dt.strftime("%d/%m/%Y") + " " + pag["hora"],
        "CAIXA": pag["caixa"].map("{:02d}".format), "SERIE": pag["serie"], "NUMERO": pag["numero"],
        "CHAVE_ACESSO": pag["chave_acesso"], "SITUACAO": pag["situacao"], "CPF_CONSUMIDOR": pag["cpf_consumidor"],
        "FORMA_PAGAMENTO": pag["forma"], "BANDEIRA": pag["bandeira"],
        "VALOR": _num(pag["valor"], 2), "TROCO": _num(pag["troco"], 2),
    })
    n_pag = _gravar(out, NFCE_PAG_CSV, encoding="utf-8-sig")
    return n_itens, n_pag


def exportar_cadastro(con):
    cad = pd.read_sql_query("SELECT * FROM produtos", con)
    out = pd.DataFrame({
        "CODIGO": cad["codigo"], "EAN": cad["ean"], "DESCRICAO": cad["descricao"],
        "DEPARTAMENTO": cad["departamento"], "GRUPO": cad["grupo"], "NCM": cad["ncm"], "UNIDADE": cad["unidade"],
        "PRECO_VENDA": cad["preco_venda"].map(lambda v: "" if pd.isna(v) else f"{v:.2f}".replace(".", ",")),
        "ATIVO": cad["ativo"].map({1: "S", 0: "N"}),
    })
    return _gravar(out, CADASTRO_CSV, encoding="utf-8-sig")


def data_fechada(con):
    """Ultimo dia completo: o job roda de manha, entao exporta ate ontem."""
    ultima = date.fromisoformat(models.ultima_data(con))
    return min(ultima, date.today() - timedelta(days=1))


def exportar():
    con = models.conectar()
    ate = data_fechada(con)
    n_itens, n_pag = exportar_nfce(con, ate)
    n_cad = exportar_cadastro(con)
    con.close()
    return n_itens, n_pag, n_cad, ate


if __name__ == "__main__":
    n_itens, n_pag, n_cad, ate = exportar()
    print(f"NFC-e: {n_itens:,} itens e {n_pag:,} pagamentos ate {ate:%d/%m/%Y}; cadastro: {n_cad:,} produtos")
