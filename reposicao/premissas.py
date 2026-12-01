# -*- coding: utf-8 -*-
import os
import unicodedata

import pandas as pd

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQ_CATEGORIAS = os.path.join(RAIZ, "config", "premissas_categorias.csv")
ARQ_PRODUTOS = os.path.join(RAIZ, "config", "premissas_produtos.csv")
ARQ_EMBALAGENS = os.path.join(RAIZ, "config", "embalagens_produtos.csv")
PERECIVEIS = {"Hortifruti", "Frios e Laticínios", "Açougue", "Padaria"}

# revisao_dias: de quantos em quantos dias a loja faz pedido (7 = toda segunda;
# 3 = segunda e quinta; 1 = todo dia). prazo_entrega_dias: dias entre o pedido
# e a mercadoria chegar (0 = produz na hora, como o pao). nivel_servico: chance
# desejada de nao faltar o produto ate a proxima entrega. Nos pereciveis o nivel
# e mais baixo: a sobra vira perda da mercadoria inteira, enquanto a falta perde
# so a margem da venda. Os valores foram calibrados no backtest de 2026 para
# reduzir falta e perda ao mesmo tempo em relacao a compra por experiencia.
CATEGORIAS_PADRAO = [
    # categoria,           revisao, prazo, validade, servico, embalagem, custo_pct
    ("Mercearia",               7, 1, 365, 0.95, 1, 0.70),
    ("Bebidas",                 7, 1, 365, 0.95, 6, 0.70),
    ("Limpeza",                 7, 1, 730, 0.95, 1, 0.70),
    ("Higiene e Perfumaria",    7, 1, 730, 0.95, 1, 0.70),
    ("Congelados",              7, 1, 180, 0.95, 1, 0.70),
    ("Bazar",                   7, 1, 3650, 0.95, 1, 0.60),
    ("Pet",                     7, 1, 365, 0.95, 1, 0.70),
    ("Tabacaria",               7, 1, 365, 0.97, 10, 0.85),
    ("Frios e Laticínios",      3, 1, 30, 0.80, 1, 0.72),
    ("Açougue",                 3, 1, 10, 0.70, 1, 0.70),
    ("Hortifruti",              3, 1, 6, 0.70, 1, 0.65),
    ("Padaria",                 1, 0, 2, 0.65, 1, 0.55),
    ("Não identificada",        7, 1, 365, 0.95, 1, 0.70),
]

# fornecedor, dias de pedido (seg, ter, qua, qui, sex, sab, dom) e nome da
# embalagem de compra de cada categoria. Valores iniciais: o dono ajusta no painel.
FORNECEDORES_PADRAO = {
    "Mercearia": ("Distribuidora de mercearia", "seg", "caixa"),
    "Bebidas": ("Distribuidora de bebidas", "ter", "fardo"),
    "Limpeza": ("Distribuidora de limpeza e higiene", "seg", "caixa"),
    "Higiene e Perfumaria": ("Distribuidora de limpeza e higiene", "seg", "caixa"),
    "Congelados": ("Distribuidora de congelados", "qui", "caixa"),
    "Bazar": ("Bazar e utilidades", "seg", "caixa"),
    "Pet": ("Distribuidora pet", "seg", "caixa"),
    "Tabacaria": ("Distribuidora de cigarros", "qua", "pacote"),
    "Frios e Laticínios": ("Laticínios", "seg,qui", "caixa"),
    "Açougue": ("Frigorífico", "seg,qui", "peça"),
    "Hortifruti": ("Ceasa", "ter,sex", "caixa"),
    "Padaria": ("Padaria (produção da casa)", "seg,ter,qua,qui,sex,sab,dom", "fornada"),
    "Não identificada": ("A definir", "seg", "caixa"),
}
DIAS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]


def revisao_de(dias_pedido):
    """Dias entre um pedido e o seguinte, pela quantidade de dias de pedido na semana."""
    n = len([d for d in str(dias_pedido).split(",") if d.strip() in DIAS])
    return max(1, int(7 / n)) if n else 7


# validade por produto (dias), pelo inicio do nome sem acento (vale a primeira
# regra que bater; o PDV abrevia: IOG = iogurte, REQ = requeijao, MANT = manteiga)
VALIDADE_PRODUTO = [
    # padaria
    ("PAO FRANCES", 1), ("PAO DE QUEIJO", 1), ("SALGADO", 1), ("SONHO", 1), ("CROISSANT", 2), ("PAO DOCE", 2),
    ("BOLO CASEIRO", 2), ("BOLO DE", 3), ("ROSCA", 3), ("PAO DE FORMA", 10), ("BISNAGUINHA", 10), ("PAO PARA", 10),
    ("BOLO", 60), ("TORRADA", 180),
    # frios e laticinios
    ("LEITE EM PO", 365), ("LEITE FERMENTADO", 30), ("LEITE", 120), ("BEB LACT", 30), ("IOG", 30), ("PETIT", 30),
    ("REQ", 60), ("MANT", 90), ("MARG", 120), ("QUEIJO PARMESAO", 120), ("QUEIJO COALHO", 60), ("QUEIJO MINAS", 20),
    ("QUEIJO RICOTA", 20), ("QUEIJO", 6), ("PRES", 6), ("MORTADELA", 6), ("PEITO DE", 6), ("APRESUNTADO", 6),
    ("SALAME", 30), ("SALSICHA", 40), ("LINGUICA CALABRESA", 40), ("BACON", 40), ("MASSA", 45),
    # acougue: pecas a vacuo na camara fria, cortadas na hora
    ("FRANGO", 7), ("FILE DE", 7), ("ASA", 7), ("COXA", 7), ("CORACAO", 5), ("MOELA", 5), ("FIGADO", 5),
    ("LINGUICA", 9), ("BISTECA", 9), ("LOMBO", 9), ("PERNIL", 9), ("COSTELINHA", 9),
    # hortifruti
    ("ALFACE", 3), ("RUCULA", 3), ("AGRIAO", 3), ("COENTRO", 3), ("CEBOLINHA", 3), ("SALSINHA", 3), ("COUVE", 3),
    ("BROCOLIS", 3), ("REPOLHO", 4), ("MORANGO", 4), ("BANANA", 5), ("MAMAO", 5), ("UVA", 5), ("ABACAXI", 5),
    ("TOMATE", 6), ("MANGA", 7), ("MELANCIA", 8), ("PEPINO", 8), ("PIMENTAO", 8), ("ABOBRINHA", 8),
    ("CHUCHU", 10), ("LARANJA", 12), ("TANGERINA", 10), ("LIMAO", 12), ("MACA", 15), ("PERA", 12),
    ("CENOURA", 15), ("BETERR", 15), ("MANDIOCA", 4), ("BATATA DOCE", 15), ("BATATA", 20), ("ABOBORA", 20),
    ("CEBOLA", 25), ("ALHO", 40), ("GENGIBRE", 30), ("INHAME", 15),
    ("OVOS", 25),
]


def _sem_acento(s):
    s = unicodedata.normalize("NFKD", str(s).upper())
    return "".join(c for c in s if not unicodedata.combining(c))


def criar_padroes(produtos):
    os.makedirs(os.path.dirname(ARQ_CATEGORIAS), exist_ok=True)
    if not os.path.exists(ARQ_CATEGORIAS):
        pd.DataFrame(CATEGORIAS_PADRAO, columns=["categoria", "revisao_dias", "prazo_entrega_dias", "validade_dias",
                                                 "nivel_servico", "embalagem", "custo_pct_preco"]).to_csv(
            ARQ_CATEGORIAS, index=False, encoding="utf-8-sig")
    # arquivos criados antes de existir o fornecedor ganham as colunas novas (o resto nao muda)
    cat = pd.read_csv(ARQ_CATEGORIAS, encoding="utf-8-sig")
    novas = {"fornecedor": 0, "dias_pedido": 1, "nome_embalagem": 2}
    if any(c not in cat.columns for c in list(novas) + ["whatsapp"]):
        for col, k in novas.items():
            if col not in cat.columns:
                cat[col] = cat["categoria"].map(lambda c: FORNECEDORES_PADRAO.get(c, ("A definir", "seg", "caixa"))[k])
        if "whatsapp" not in cat.columns:
            cat["whatsapp"] = ""
        cat.to_csv(ARQ_CATEGORIAS, index=False, encoding="utf-8-sig")
    if not os.path.exists(ARQ_PRODUTOS):
        linhas = []
        for r in produtos.itertuples():
            nome = _sem_acento(r.produto)
            val = None
            if r.categoria in PERECIVEIS or r.categoria == "Não identificada" or nome.startswith("OVOS"):
                val = next((v for chave, v in VALIDADE_PRODUTO if nome.startswith(chave)), None)
            if val is not None or r.categoria in PERECIVEIS:
                linhas.append({"produto_id": r.produto_id, "produto": r.produto, "categoria": r.categoria,
                               "validade_dias": val if val is not None else ""})
        pd.DataFrame(linhas).to_csv(ARQ_PRODUTOS, index=False, encoding="utf-8-sig")


def mesmo_produto(arquivo, produtos):
    """Linhas de um arquivo por produto que ainda apontam para o mesmo produto.
    O numero do produto (produto_id) pode mudar quando a base e tratada de novo;
    uma linha cujo nome nao bate com o produto daquele numero e ignorada."""
    if "produto" not in arquivo.columns:
        return arquivo
    nomes = produtos.set_index("produto_id")["produto"]
    return arquivo[arquivo["produto_id"].map(nomes) == arquivo["produto"]]


def carregar(produtos):
    """Premissas de cada produto ativo (uma linha por produto)."""
    criar_padroes(produtos)
    cat = pd.read_csv(ARQ_CATEGORIAS, encoding="utf-8-sig", dtype={"whatsapp": str}).fillna({"whatsapp": ""})
    prod = mesmo_produto(pd.read_csv(ARQ_PRODUTOS, encoding="utf-8-sig"), produtos)
    p = produtos[["produto_id", "produto", "categoria", "unidade"]].merge(cat, on="categoria", how="left")
    p = p.merge(prod[["produto_id", "validade_dias"]].rename(columns={"validade_dias": "validade_produto"}),
                on="produto_id", how="left")
    p["validade_dias"] = pd.to_numeric(p["validade_produto"], errors="coerce").fillna(p["validade_dias"]).astype(int)
    p["perecivel"] = p["validade_dias"] <= 45
    p["embalagem_informada"] = False
    if os.path.exists(ARQ_EMBALAGENS):
        emb = pd.read_csv(ARQ_EMBALAGENS, encoding="utf-8-sig")
        emb = mesmo_produto(emb.dropna(subset=["embalagem"]).drop_duplicates("produto_id", keep="last"), produtos)
        p = p.merge(emb[["produto_id", "embalagem"]].rename(columns={"embalagem": "embalagem_produto"}),
                    on="produto_id", how="left")
        p["embalagem_informada"] = pd.to_numeric(p["embalagem_produto"], errors="coerce").notna()
        p["embalagem"] = pd.to_numeric(p["embalagem_produto"], errors="coerce").fillna(p["embalagem"])
        p = p.drop(columns="embalagem_produto")
    p["embalagem"] = p["embalagem"].where(p["unidade"] == "un", 0.5)  # pesaveis: arredonda a meio quilo
    return p.drop(columns="validade_produto")
