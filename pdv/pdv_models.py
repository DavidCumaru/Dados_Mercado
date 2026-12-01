# -*- coding: utf-8 -*-
import os
import sqlite3

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(RAIZ, "dados", "mercadinho.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cupons (
    id INTEGER PRIMARY KEY,
    sistema TEXT NOT NULL,
    data TEXT NOT NULL,
    hora TEXT NOT NULL,
    caixa INTEGER NOT NULL,
    operador TEXT,
    ecf TEXT, coo TEXT,
    serie TEXT, numero TEXT, chave_acesso TEXT,
    situacao TEXT NOT NULL,
    cpf_consumidor TEXT,
    valor_total REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_cupons_data ON cupons(data);

CREATE TABLE IF NOT EXISTS itens_venda (
    id INTEGER PRIMARY KEY,
    cupom_id INTEGER NOT NULL REFERENCES cupons(id),
    seq INTEGER NOT NULL,
    codigo TEXT NOT NULL,
    ean TEXT,
    descricao TEXT NOT NULL,
    categoria TEXT,
    departamento TEXT,
    grupo TEXT,
    ncm TEXT,
    cfop TEXT,
    unidade TEXT NOT NULL,
    quantidade REAL NOT NULL,
    valor_unitario REAL NOT NULL,
    desconto REAL NOT NULL,
    valor_total REAL NOT NULL,
    cancelado INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_itens_cupom ON itens_venda(cupom_id);

CREATE TABLE IF NOT EXISTS pagamentos (
    id INTEGER PRIMARY KEY,
    cupom_id INTEGER NOT NULL REFERENCES cupons(id),
    forma TEXT NOT NULL,
    bandeira TEXT,
    valor REAL NOT NULL,
    troco REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_pagamentos_cupom ON pagamentos(cupom_id);

CREATE TABLE IF NOT EXISTS produtos (
    codigo TEXT PRIMARY KEY,
    ean TEXT,
    descricao TEXT NOT NULL,
    departamento TEXT,
    grupo TEXT,
    ncm TEXT,
    unidade TEXT NOT NULL,
    preco_venda REAL,
    ativo INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS controle_importacao (
    id INTEGER PRIMARY KEY,
    ultima_data_processada TEXT NOT NULL
);

"""


def conectar(caminho=DB_PATH):
    con = sqlite3.connect(caminho)
    con.execute("PRAGMA foreign_keys = OFF")
    return con


def init_db(con):
    con.executescript(SCHEMA)
    con.commit()


def ultima_data(con):
    cur = con.cursor()
    cur.execute("SELECT ultima_data_processada FROM controle_importacao ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    return row[0] if row else None


def marcar_data(con, d):
    con.execute("DELETE FROM controle_importacao")
    con.execute("INSERT INTO controle_importacao (ultima_data_processada) VALUES (?)", (d.isoformat(),))
