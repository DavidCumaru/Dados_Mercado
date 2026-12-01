# -*- coding: utf-8 -*-
import os
import secrets
import sqlite3
from datetime import date, datetime
from typing import Optional

from dotenv import load_dotenv, set_key
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse, RedirectResponse

from pdv import pdv_models as models

_ENV_PATH = os.path.join(models.RAIZ, ".env")


def _load_or_create_api_key():
    """A chave nao fica no codigo-fonte (evita vazar se o projeto for
    compartilhado/publicado): fica no arquivo .env da raiz do projeto, que
    nao e versionado. Se faltar, uma chave nova e criada e gravada la."""
    load_dotenv(_ENV_PATH)
    key = os.environ.get("MERCADINHO_API_KEY", "").strip()
    if key:
        return key
    key = secrets.token_urlsafe(32)
    set_key(_ENV_PATH, "MERCADINHO_API_KEY", key, quote_mode="never")
    return key


API_KEY = _load_or_create_api_key()

app = FastAPI(
    title="PDV Mercado MM",
    description="API de consulta das vendas, pagamentos e cadastro do PDV.",
    version="2.0.0",
)


@app.get("/", include_in_schema=False)
def raiz():
    """Endereco raiz leva para a documentacao interativa da API."""
    return RedirectResponse(url="/docs")


def checar_api_key(x_api_key: Optional[str]):
    if not x_api_key or not secrets.compare_digest(x_api_key, API_KEY):
        raise HTTPException(status_code=401, detail="X-API-Key ausente ou invalida")


def _consulta(sql, params=()):
    con = sqlite3.connect(f"file:{models.DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _ate_agora():
    agora = datetime.now()
    return "(c.data < ? OR (c.data = ? AND c.hora <= ?))", [agora.date().isoformat()] * 2 + [agora.strftime("%H:%M:%S")]


@app.get("/health")
def health():
    return {"status": "ok", "servidor_em": datetime.now().isoformat()}


@app.get("/produtos")
def listar_produtos(x_api_key: Optional[str] = Header(None)):
    """Cadastro atual de produtos do sistema."""
    checar_api_key(x_api_key)
    return _consulta("SELECT codigo, ean, descricao, departamento, grupo, ncm, unidade, preco_venda, "
                     "CASE ativo WHEN 1 THEN 'S' ELSE 'N' END AS ativo FROM produtos ORDER BY length(codigo), codigo")


@app.get("/vendas")
def listar_vendas(
    data_inicio: Optional[date] = Query(None, description="AAAA-MM-DD, padrao: hoje"),
    data_fim: Optional[date] = Query(None, description="AAAA-MM-DD, padrao: igual a data_inicio"),
    limit: int = Query(500, le=5000),
    offset: int = Query(0, ge=0),
    x_api_key: Optional[str] = Header(None),
):
    """Itens vendidos no periodo, como foram registrados no caixa (sem limpeza)."""
    checar_api_key(x_api_key)
    di = data_inicio or date.today()
    df = data_fim or di
    filtro, params = _ate_agora()
    return _consulta(
        f"""
        SELECT c.data, c.hora, c.sistema, c.caixa, c.operador, c.ecf, c.coo, c.serie, c.numero,
               c.chave_acesso, c.situacao, i.seq, i.codigo, i.ean, i.descricao, i.categoria, i.departamento,
               i.grupo, i.ncm, i.cfop, i.unidade, i.quantidade, i.valor_unitario, i.desconto, i.valor_total,
               CASE i.cancelado WHEN 1 THEN 'S' ELSE 'N' END AS cancelado
        FROM itens_venda i JOIN cupons c ON c.id = i.cupom_id
        WHERE c.data BETWEEN ? AND ? AND {filtro}
        ORDER BY c.data, c.hora, c.id, i.seq LIMIT ? OFFSET ?
        """, [di.isoformat(), df.isoformat()] + params + [limit, offset])


@app.get("/vendas/hoje")
def vendas_hoje(x_api_key: Optional[str] = Header(None)):
    return listar_vendas(data_inicio=date.today(), data_fim=date.today(), limit=5000, offset=0, x_api_key=x_api_key)


@app.get("/pagamentos")
def listar_pagamentos(
    data_inicio: Optional[date] = Query(None, description="AAAA-MM-DD, padrao: hoje"),
    data_fim: Optional[date] = Query(None, description="AAAA-MM-DD, padrao: igual a data_inicio"),
    limit: int = Query(500, le=5000),
    offset: int = Query(0, ge=0),
    x_api_key: Optional[str] = Header(None),
):
    """Formas de pagamento de cada cupom (uma linha por finalizadora)."""
    checar_api_key(x_api_key)
    di = data_inicio or date.today()
    df = data_fim or di
    filtro, params = _ate_agora()
    return _consulta(
        f"""
        SELECT c.data, c.hora, c.sistema, c.caixa, c.ecf, c.coo, c.serie, c.numero, c.chave_acesso, c.situacao,
               c.cpf_consumidor, p.forma, p.bandeira, p.valor, p.troco
        FROM pagamentos p JOIN cupons c ON c.id = p.cupom_id
        WHERE c.data BETWEEN ? AND ? AND {filtro}
        ORDER BY c.data, c.hora, c.id, p.id LIMIT ? OFFSET ?
        """, [di.isoformat(), df.isoformat()] + params + [limit, offset])


@app.get("/vendas/resumo")
def resumo_periodo(
    data_inicio: date = Query(...),
    data_fim: date = Query(...),
    x_api_key: Optional[str] = Header(None),
):
    """Numeros agregados rapidos do periodo (notas autorizadas, itens nao cancelados)."""
    checar_api_key(x_api_key)
    filtro, params = _ate_agora()
    r = _consulta(
        f"""
        SELECT COUNT(DISTINCT c.id) AS cupons, COUNT(i.id) AS itens, COALESCE(SUM(i.valor_total), 0) AS faturamento
        FROM cupons c JOIN itens_venda i ON i.cupom_id = c.id
        WHERE c.data BETWEEN ? AND ? AND c.situacao = 'AUTORIZADA' AND i.cancelado = 0 AND {filtro}
        """, [data_inicio.isoformat(), data_fim.isoformat()] + params)[0]
    return {"data_inicio": data_inicio.isoformat(), "data_fim": data_fim.isoformat(),
            "cupons": r["cupons"], "itens": r["itens"], "faturamento": round(r["faturamento"], 2)}


@app.get("/export/csv", response_class=PlainTextResponse)
def exportar_csv(
    data_inicio: date = Query(...),
    data_fim: date = Query(...),
    x_api_key: Optional[str] = Header(None),
):
    """Export batch em CSV no layout de itens da NFC-e (o mesmo arquivo que a
    loja manda para o contador)."""
    checar_api_key(x_api_key)
    filtro, params = _ate_agora()
    rows = _consulta(
        f"""
        SELECT c.data, c.hora, c.caixa, c.operador, c.serie, c.numero, c.chave_acesso, c.situacao, i.seq, i.codigo,
               i.ean, i.descricao, i.departamento, i.grupo, i.ncm, i.cfop, i.unidade, i.quantidade,
               i.valor_unitario, i.desconto, i.valor_total, i.cancelado
        FROM itens_venda i JOIN cupons c ON c.id = i.cupom_id
        WHERE c.sistema = 'NFCE' AND c.data BETWEEN ? AND ? AND {filtro}
        ORDER BY c.data, c.hora, c.id, i.seq
        """, [data_inicio.isoformat(), data_fim.isoformat()] + params)

    def num(v, casas):
        return f"{v:.{casas}f}".replace(".", ",")

    linhas = ["EMISSAO;CAIXA;OPERADOR;SERIE;NUMERO;CHAVE_ACESSO;SITUACAO;SEQ;CODIGO;EAN;DESCRICAO;DEPARTAMENTO;"
              "GRUPO;NCM;CFOP;UNIDADE;QUANTIDADE;VALOR_UNITARIO;DESCONTO;VALOR_TOTAL;CANCELADO"]
    for r in rows:
        emissao = datetime.strptime(r["data"], "%Y-%m-%d").strftime("%d/%m/%Y") + " " + r["hora"]
        linhas.append(";".join([
            emissao, f"{r['caixa']:02d}", r["operador"] or "", r["serie"] or "", r["numero"] or "",
            r["chave_acesso"] or "", r["situacao"], str(r["seq"]), r["codigo"], r["ean"] or "", r["descricao"],
            r["departamento"] or "", r["grupo"] or "", r["ncm"] or "", r["cfop"] or "", r["unidade"],
            num(r["quantidade"], 3), num(r["valor_unitario"], 2), num(r["desconto"], 2), num(r["valor_total"], 2),
            "S" if r["cancelado"] else "N"]))
    return "\n".join(linhas)
