# -*- coding: utf-8 -*-
import json
import os
import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher

import numpy as np
import pandas as pd

from tratamento.feriados import feriados

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTRADA = os.path.join(RAIZ, "dados", "exportacoes")
SAIDA = os.path.join(RAIZ, "dados", "tratados")
ARQ_LEGADO = "vendas_2011_a_2016-05_sistema_legado.csv"
ARQ_ITENS = "nfce_itens_2016-06_a_hoje.csv"
ARQ_PAG = "nfce_pagamentos_2016-06_a_hoje.csv"

LIMIAR_NOME = 0.75          # semelhanca minima de nome para ligar descricao sem EAN
RAZAO_PRECO_MAX = 1.6       # preco deflacionado pode diferir no maximo 60%
JANELA_PROMO = 14           # oferta: preco cai e volta ao patamar anterior em ate 14 dias
QUEDA_PROMO = 0.03          # queda minima para contar como oferta
QUEDA_PROMO_HORTI = 0.10    # hortifruti oscila toda semana: exige queda maior
ATIVA = pd.Timedelta(days=30)

SEM_CATEGORIA = "Não identificada"
REGRAS_DEPARTAMENTO = [  # prefixo da grafia (sem acento e sem espaco) -> departamento padrao
    ("MERC", "Mercearia"), ("BEB", "Bebidas"), ("FRIOS", "Frios e Laticínios"), ("LATIC", "Frios e Laticínios"),
    ("ACOUG", "Açougue"), ("CARNE", "Açougue"), ("HORTI", "Hortifruti"), ("FLV", "Hortifruti"),
    ("PADAR", "Padaria"), ("PAES", "Padaria"), ("CONGEL", "Congelados"), ("LIMPEZ", "Limpeza"),
    ("PRODLIMPEZ", "Limpeza"), ("HIGIEN", "Higiene e Perfumaria"), ("PERFUM", "Higiene e Perfumaria"),
    ("BAZAR", "Bazar"), ("UTILIDADE", "Bazar"), ("PET", "Pet"), ("RACAO", "Pet"), ("CIGAR", "Tabacaria"),
    ("TABAC", "Tabacaria"),
]

rel = {}


def secao(titulo):
    print(f"\n== {titulo}")


# Funcoes de texto
def corrigir_encoding(s):
    """Desfaz texto UTF-8 que foi lido como Windows-1252 ("AÃ§ougue" -> "Açougue").
    Bytes que nao existem no Windows-1252 viraram "?" ao gravar; em portugues
    o unico caso e o "Á" (C3 81), entao "Ã?" volta a ser "Á"."""
    if "Ã" not in s and "Â" not in s:
        return s
    try:
        s = s.replace("Ã?", "Ã\x81").replace("Ã�", "Ã\x81")
        b = b"".join(b"\x81" if c == "\x81" else c.encode("cp1252") for c in s)
        return b.decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def chave(s):
    """Forma normalizada para comparar descricoes: maiusculas, sem acento,
    so letras, numeros, virgula e %."""
    s = unicodedata.normalize("NFKD", str(s).upper())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^A-Z0-9,%]+", " ", s)
    return " ".join(s.split())


RE_TAMANHO = re.compile(r"^\d+([,.]\d+)?(KG|G|ML|L|UN|M)?$")


def sim_nome(a, b, a_truncada):
    """Semelhanca entre duas descricoes ja normalizadas. Se `a` pode estar
    cortada no limite de caracteres, compara so o inicio de `b`."""
    return SequenceMatcher(None, a, b[:len(a)] if a_truncada else b).ratio()


def mesma_familia(a, b):
    """Mesma primeira palavra (ou uma comeca pela outra) e tamanho compativel
    quando as duas descricoes informam tamanho."""
    ta, tb = a.split(), b.split()
    if not ta or not tb:
        return False
    f1, f2 = ta[0], tb[0]
    if not (f1 == f2 or f1.startswith(f2) or f2.startswith(f1) or SequenceMatcher(None, f1, f2).ratio() >= 0.85):
        return False
    sa = next((w for w in reversed(ta) if RE_TAMANHO.match(w) and not w.isdigit()), None)
    sb = next((w for w in reversed(tb) if RE_TAMANHO.match(w) and not w.isdigit()), None)
    return not (sa and sb and sa != sb)


def para_numero(s):
    s = s.str.replace("R$", "", regex=False).str.strip()
    virgula = s.str.contains(",", regex=False)
    s = s.where(~virgula, s.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    return pd.to_numeric(s, errors="coerce")


def padronizar_pagamento(s):
    k = chave(s)
    if "PRAZO" in k or "LOJA" in k or "CONVENIO" in k or "FIADO" in k:
        return "Fiado"  # credito da propria loja ("A PRAZO" no sistema antigo, tPag 05 na NFC-e)
    if "VALE" in k or "TICKET" in k:
        return "Vale-alimentação"
    if "PIX" in k or "INSTANTANEO" in k:
        return "Pix"
    if "CRED" in k:
        return "Cartão crédito"
    if "DEB" in k:
        return "Cartão débito"
    if "CHEQ" in k:
        return "Cheque"
    if "DINH" in k:
        return "Dinheiro"
    return None


def padronizar_departamento(s):
    k = chave(s).replace(" ", "")
    if not k:
        return None
    for prefixo, dep in REGRAS_DEPARTAMENTO:
        if k.startswith(prefixo):
            return dep
    return None


# Abreviacoes comuns nas descricoes de PDV e palavras gravadas sem acento. A
# troca e feita palavra por palavra, so no nome de exibicao do produto.
PALAVRAS = {
    "IOG": "Iogurte", "REQ": "Requeijão", "MANT": "Manteiga", "MARG": "Margarina", "LTE": "Leite",
    "DESN": "Desnatado", "SEMIDESN": "Semidesnatado", "INTEG": "Integral", "TRAD": "Tradicional",
    "CERV": "Cerveja", "REFRI": "Refrigerante", "REFRIG": "Refrigerante", "BISC": "Biscoito", "BISCT": "Biscoito",
    "SH": "Shampoo", "SHAMP": "Shampoo", "COND": "Condicionador", "CONDIC": "Condicionador", "SAB": "Sabonete",
    "SABON": "Sabonete", "DET": "Detergente", "DESOD": "Desodorante", "AMAC": "Amaciante", "CR": "Creme",
    "CHOC": "Chocolate", "ACHOC": "Achocolatado", "MAC": "Macarrão", "MACARR": "Macarrão", "ESPAG": "Espaguete",
    "MIST": "Mistura", "CONG": "Congelado", "FGO": "Frango", "FAT": "Fatiado", "PRES": "Presunto",
    "MUSS": "Mussarela", "LIQ": "Líquido", "INST": "Instantâneo", "HIG": "Higiênico", "SANIT": "Sanitária",
    "LT": "Lata", "RL": "Rolos", "VDE": "Verde", "PLAST": "Plástico", "BDJ": "Bandeja", "SCH": "Sachê",
    "CIG": "Cigarro", "VERM": "Vermelho", "PCT": "Pacote", "CX": "Caixa", "GARR": "Garrafa", "AMANTDO": "Amanteigado",
    "REC": "Recheado", "RECH": "Recheado", "BEB": "Bebida", "LACT": "Láctea", "EXT": "Extrato", "P/": "para",
    "PAO": "Pão", "PAES": "Pães", "ACUCAR": "Açúcar", "FEIJAO": "Feijão", "LIMAO": "Limão", "MAMAO": "Mamão",
    "MACA": "Maçã", "SABAO": "Sabão", "RACAO": "Ração", "CAES": "Cães", "AGUA": "Água", "OLEO": "Óleo",
    "CAFE": "Café", "ACAI": "Açaí", "LIQUIDO": "Líquido", "HIDRATACAO": "Hidratação", "FRANCES": "Francês",
    "FILE": "Filé", "COXAO": "Coxão", "MUSCULO": "Músculo", "ACEM": "Acém", "SUINO": "Suíno", "SUINA": "Suína",
    "CORACAO": "Coração", "FIGADO": "Fígado", "LINGUICA": "Linguiça", "LACTEA": "Láctea", "CHA": "Chá",
    "PURE": "Purê", "GRAO": "Grão", "ALGODAO": "Algodão", "HIGIENICO": "Higiênico", "SANITARIA": "Sanitária",
    "SACHE": "Sachê", "MAIONESE": "Maionese", "PO": "Pó", "MOIDO": "Moído", "LAMPADA": "Lâmpada",
    "CAMARAO": "Camarão", "PRESUNTO": "Presunto", "QUEIJO": "Queijo", "PATE": "Patê", "CHAMPIGNON": "Champignon",
    "PEPINO": "Pepino", "MELAO": "Melão", "MARACUJA": "Maracujá", "BROCOLIS": "Brócolis", "RUCULA": "Rúcula",
    "AGRIAO": "Agrião", "PIMENTAO": "Pimentão", "ABOBORA": "Abóbora", "FRUTAS": "Frutas", "MAO": "Mão",
    "CONDICIONADOR": "Condicionador", "LIMPADOR": "Limpador", "VEGETAL": "Vegetal", "CARVAO": "Carvão",
    "PICOLE": "Picolé", "SORVETE": "Sorvete", "ENERGETICO": "Energético", "CACHACA": "Cachaça", "TONICA": "Tônica",
    "AVELA": "Avelã", "COCO": "Coco", "LAMEN": "Lámen", "GELEIA": "Geleia", "HAMBURGUER": "Hambúrguer",
    "CEREAL": "Cereal", "PAPEL": "Papel", "SACO": "Saco", "LIXO": "Lixo", "PANO": "Pano", "CHAO": "Chão",
    "CARIOC": "Carioca", "TP1": "Tipo 1", "PARAF": "Parafuso", "MC": "Maço", "ACO": "Aço", "JOAO": "João",
    "CORACOES": "Corações", "SAO": "São", "LIMAO": "Limão", "ORIG": "Original", "TRADIC": "Tradicional",
}


def nome_exibicao(desc):
    """"ARROZ TIO JOAO 5KG" -> "Arroz Tio Joao 5kg"; "IOG NESTLE NATURAL" -> "Iogurte Nestle Natural"."""
    minusculas = {"DE", "DA", "DO", "DAS", "DOS", "E", "EM", "AO", "C", "COM", "PARA", "SEM"}
    unidades = {"KG": "kg", "G": "g", "ML": "ml", "L": "L", "UN": "un"}
    partes = []
    for i, w in enumerate(desc.split()):
        m = re.match(r"^(\d+(?:[,.]\d+)?)([A-Za-zÀ-ÿ]+)$", w)
        troca = PALAVRAS.get("P/" if w.upper() == "P/" else chave(w)) if not re.search(r"\d", w) else None
        if troca and (i > 0 or troca != "para"):
            partes.append(troca)
        elif m and m.group(2).upper() in unidades:
            partes.append(m.group(1) + unidades[m.group(2).upper()])
        elif i > 0 and w.upper() in minusculas:
            partes.append(w.lower())
        elif re.search(r"\d", w):
            partes.append(w.upper())
        else:
            partes.append("-".join(p.capitalize() for p in w.split("-")))
    return " ".join(partes)


# Leitura e formato
secao("Leitura")
leg = pd.read_csv(os.path.join(ENTRADA, ARQ_LEGADO), sep=";", dtype=str, keep_default_na=False, encoding="cp1252")
nov = pd.read_csv(os.path.join(ENTRADA, ARQ_ITENS), sep=";", dtype=str, keep_default_na=False, encoding="utf-8-sig")
pag = pd.read_csv(os.path.join(ENTRADA, ARQ_PAG), sep=";", dtype=str, keep_default_na=False, encoding="utf-8-sig")

a = pd.DataFrame({
    "sistema": "antigo", "data": pd.to_datetime(leg["DATA"], format="%d/%m/%y", errors="coerce"), "hora": leg["HORA"],
    "cupom": "E" + leg["ECF"] + "-" + leg["COO"], "caixa": leg["ECF"], "operador": leg["OPERADOR"], "item": leg["ITEM"],
    "codigo": leg["CODIGO"], "ean": leg["COD_BARRAS"].str.strip(), "descricao": leg["DESCRICAO"],
    "departamento_txt": leg["CATEGORIA"], "unidade_txt": leg["UN"], "quantidade": leg["QTDE"],
    "preco_unitario": leg["VL_UNIT"], "desconto": leg["VL_DESC"], "valor_total": leg["VL_TOTAL"],
    "item_cancelado": leg["SITUACAO"] == "ITEM CANCELADO", "cupom_cancelado": leg["SITUACAO"] == "CUPOM CANCELADO",
    "forma_txt": leg["FINALIZADORA"].str.split("+").str[0],
})
rel["leitura"] = {"linhas_sistema_antigo": int(len(leg)), "linhas_sistema_novo": int(len(nov)),
                  "linhas_total": int(len(leg) + len(nov)),
                  "valores_com_R$": int(leg["VL_UNIT"].str.contains("R$", regex=False).sum())}
del leg
# pagamento principal de cada nota (maior valor liquido)
pag["liquido"] = para_numero(pag["VALOR"]) - para_numero(pag["TROCO"]).fillna(0)
pag["cupom"] = "N" + pag["SERIE"] + "-" + pag["NUMERO"]
principal = pag.sort_values("liquido", ascending=False).drop_duplicates("cupom").set_index("cupom")["FORMA_PAGAMENTO"]
rel["leitura"]["notas_com_mais_de_uma_forma_pagamento"] = int(pag["cupom"].duplicated().sum())
n = pd.DataFrame({
    "sistema": "novo", "data": pd.to_datetime(nov["EMISSAO"].str[:10], format="%d/%m/%Y", errors="coerce"),
    "hora": nov["EMISSAO"].str[11:], "cupom": "N" + nov["SERIE"] + "-" + nov["NUMERO"], "caixa": nov["CAIXA"],
    "operador": nov["OPERADOR"], "item": nov["SEQ"], "codigo": nov["CODIGO"], "ean": nov["EAN"].str.strip(),
    "descricao": nov["DESCRICAO"], "departamento_txt": nov["DEPARTAMENTO"], "unidade_txt": nov["UNIDADE"],
    "quantidade": nov["QUANTIDADE"], "preco_unitario": nov["VALOR_UNITARIO"], "desconto": nov["DESCONTO"],
    "valor_total": nov["VALOR_TOTAL"], "item_cancelado": nov["CANCELADO"] == "S",
    "cupom_cancelado": nov["SITUACAO"] == "CANCELADA",
})
n["forma_txt"] = n["cupom"].map(principal).fillna("")
del nov, pag
df = pd.concat([a, n], ignore_index=True)
del a, n
df["linha_origem"] = np.arange(len(df), dtype=np.int32)
for col in ["quantidade", "preco_unitario", "desconto", "valor_total"]:
    df[col] = para_numero(df[col])
df["item"] = pd.to_numeric(df["item"], errors="coerce")
for col in ["sistema", "caixa", "operador", "codigo", "ean", "descricao", "departamento_txt", "unidade_txt", "forma_txt"]:
    df[col] = df[col].astype("category")
print(f"linhas lidas: {len(df):,}")

invalidas = df[["data", "quantidade", "preco_unitario", "valor_total"]].isna().any(axis=1) \
    | ~df["hora"].str.match(r"^\d{2}:\d{2}:\d{2}$") | (df["preco_unitario"] <= 0) | (df["quantidade"] <= 0)
rel["leitura"]["linhas_invalidas_removidas"] = int(invalidas.sum())
df = df[~invalidas].reset_index(drop=True)
print(f"linhas com data/hora/numero invalido: {int(invalidas.sum())}")

# Encoding
secao("Encoding")
rel["encoding"] = {}
for col in ["descricao", "departamento_txt", "operador"]:
    cats = df[col].cat.categories
    mapa = {s: corrigir_encoding(s) for s in cats}
    alterados = {k for k, v in mapa.items() if k != v}
    rel["encoding"][f"{col}_linhas_corrigidas"] = int(df[col].isin(alterados).sum())
    df[col] = df[col].cat.rename_categories(lambda s: mapa[s]) if len(set(mapa.values())) == len(mapa) \
        else df[col].astype(str).map(mapa).astype("category")
restante = df["descricao"].astype(str).str.contains("Ã[-¿Œ-™]", regex=True)
rel["encoding"]["linhas_ainda_com_erro"] = int(restante.sum())
print(rel["encoding"])

# Linhas exportadas em dobro
secao("Linhas exportadas em dobro")
dup_export = df.duplicated(["sistema", "data", "cupom", "item"], keep="first")
rel["exportacao_em_dobro"] = {
    "linhas_removidas": int(dup_export.sum()),
    "dias_afetados": sorted(df.loc[dup_export, "data"].dt.date.astype(str).unique().tolist()),
}
df = df[~dup_export].reset_index(drop=True)
print(rel["exportacao_em_dobro"])

# Cancelamentos
secao("Cancelamentos")
canc_cupom = df["cupom_cancelado"]
canc_item = df["item_cancelado"] & ~canc_cupom
rel["cancelamentos"] = {
    "cupons_cancelados": int(df.loc[canc_cupom, ["data", "cupom"]].drop_duplicates().shape[0]),
    "linhas_de_cupons_cancelados": int(canc_cupom.sum()),
    "itens_cancelados": int(canc_item.sum()),
    "pares_item_estorno_removidos": int(canc_item.sum()),
}
df = df[~(canc_cupom | canc_item)].drop(columns=["cupom_cancelado", "item_cancelado"]).reset_index(drop=True)
print(rel["cancelamentos"])

# Pagamento e departamento
secao("Pagamento e departamento")
mapa_pg = {s: padronizar_pagamento(s) for s in df["forma_txt"].cat.categories}
df["forma_pagamento"] = df["forma_txt"].map(mapa_pg).astype("category")
rel["pagamento"] = {"rotulos_originais": len(mapa_pg), "rotulos_padrao": sorted({v for v in mapa_pg.values() if v}),
                    "linhas_sem_forma_reconhecida": int(df["forma_pagamento"].isna().sum())}
mapa_dep = {s: padronizar_departamento(s) for s in df["departamento_txt"].cat.categories}
df["departamento_linha"] = df["departamento_txt"].map(mapa_dep).astype("category")
rel["categoria"] = {
    "grafias_originais": int(sum(1 for k in mapa_dep if k.strip())),
    "linhas_departamento_vazio": int((df["departamento_txt"].astype(str).str.strip() == "").sum()),
    "grafias_nao_reconhecidas": sorted(k for k, v in mapa_dep.items() if v is None and k.strip()),
}
print(rel["pagamento"], rel["categoria"])

# Itens genericos
secao("Itens genéricos")
mapa_chave = {s: chave(s) for s in df["descricao"].cat.categories}
df["chave_desc"] = df["descricao"].map(mapa_chave).astype("category")
gen_desc = {k for k in df["chave_desc"].cat.categories if re.search(r"\bDIVERSOS\b|\bSEM CADASTRO\b", k)}
df["item_generico"] = df["chave_desc"].isin(gen_desc)
cods_gen = set(df.loc[df["item_generico"], "codigo"].astype(str))
# um codigo que so aparece com descricao generica tambem e generico
df.loc[df["codigo"].astype(str).isin(cods_gen), "item_generico"] = True
rel["genericos"] = {"linhas": int(df["item_generico"].sum()), "codigos": sorted(cods_gen),
                    "pct_linhas": round(100 * df["item_generico"].mean(), 2)}
print(rel["genericos"])

# Identificacao do produto
secao("Identificação do produto")
df["mes_num"] = (df["data"].dt.year * 12 + df["data"].dt.month - 1).astype(np.int32)
df["pesavel_linha"] = df["unidade_txt"].astype(str).eq("KG")
ok = ~df["item_generico"]
df["no"] = (df["sistema"].astype(str) + "|" + df["codigo"].astype(str) + "|" + df["ean"].astype(str)).astype("category")

# Indice interno de precos da loja (variacao mensal media dos produtos), para
# comparar precos de epocas diferentes.
mp = df[ok].groupby(["no", "mes_num"], observed=True)["preco_unitario"].median().reset_index()
mp = mp.sort_values(["no", "mes_num"])
mp["dlog"] = np.log(mp["preco_unitario"]).groupby(mp["no"], observed=True).diff()
mp["gap"] = mp.groupby("no", observed=True)["mes_num"].diff()
variacao = mp[mp["gap"] == 1].groupby("mes_num")["dlog"].agg(lambda x: x.clip(-0.3, 0.3).mean())
meses = np.arange(df["mes_num"].min(), df["mes_num"].max() + 1)
indice = pd.Series(np.exp(variacao.reindex(meses).fillna(0).cumsum()), index=meses)
df["preco_defl"] = df["preco_unitario"] / df["mes_num"].map(indice).astype(float)
rel["indice_precos"] = {"variacao_acumulada_pct": round(float(100 * (indice.iloc[-1] / indice.iloc[0] - 1)), 1)}
print(f"índice interno de preços: +{rel['indice_precos']['variacao_acumulada_pct']}% no período")

LIMITE_DESC = int(df.loc[df["sistema"] == "antigo", "descricao"].astype(str).str.len().max())
MIGRACAO = df.loc[df["sistema"] == "novo", "data"].min()
print(f"limite de caracteres da descrição no sistema antigo: {LIMITE_DESC}; troca de sistema em {MIGRACAO:%d/%m/%Y}")

# Perfil de cada "no" (sistema, codigo, EAN)
base_ok = df.loc[ok, ["no", "data", "pesavel_linha", "preco_defl", "chave_desc"]].copy()
base_ok["no"] = base_ok["no"].astype(str)
g = base_ok.groupby("no")
nos = pd.DataFrame({
    "ini": g["data"].min(), "fim": g["data"].max(), "linhas": g.size(),
    "pesavel": g["pesavel_linha"].mean() > 0.5, "preco": g["preco_defl"].median(),
})
partes_no = nos.index.to_series().str.split("|")
nos["sistema"], nos["codigo"], nos["ean"] = partes_no.str[0], partes_no.str[1], partes_no.str[2]
base_ok["ini"] = base_ok["no"].map(nos["ini"])
base_ok["fim"] = base_ok["no"].map(nos["fim"])
nos["preco_ini"] = base_ok[base_ok["data"] < base_ok["ini"] + pd.Timedelta(days=120)].groupby("no")["preco_defl"].median()
nos["preco_fim"] = base_ok[base_ok["data"] > base_ok["fim"] - pd.Timedelta(days=120)].groupby("no")["preco_defl"].median()
base_ok["chave_desc"] = base_ok["chave_desc"].astype(str)
desc_no = base_ok.groupby(["no", "chave_desc"]).size().rename("n").reset_index()
nos["desc"] = desc_no.sort_values("n", ascending=False).drop_duplicates("no").set_index("no")["chave_desc"]
nos["descs"] = desc_no.groupby("no")["chave_desc"].agg(lambda s: sorted(set(s)))
nos["truncada"] = nos["sistema"].eq("antigo") & nos["desc"].str.len().ge(LIMITE_DESC - 1)
print(f"combinações sistema/código/EAN: {len(nos):,}")

pai = {k: k for k in nos.index}
metodo = {}


def raiz(k):
    while pai[k] != k:
        pai[k] = pai[pai[k]]
        k = pai[k]
    return k


def unir(a, b, como):
    ra, rb = raiz(a), raiz(b)
    if ra != rb:
        pai[rb] = ra
        metodo.setdefault(b, como)
        return True
    return False


def compativel(a, b, razao_max):
    """Mesmo tipo de unidade e preco deflacionado parecido (fim de um x inicio
    do outro quando um sucede o outro)."""
    if a["pesavel"] != b["pesavel"]:
        return False
    seguidos = a["fim"] <= b["ini"]
    r = (b["preco_ini"] if seguidos else b["preco"]) / (a["preco_fim"] if seguidos else a["preco"])
    return bool(1 / razao_max <= r <= razao_max)


def semelhanca(a, b):
    return max(sim_nome(x, y, a["truncada"]) for x in a["descs"] for y in b["descs"])


def familia(a, b):
    return any(mesma_familia(x, y) for x in a["descs"] for y in b["descs"])


def precos_diarios(no, ini, fim):
    s = base_ok.loc[(base_ok["no"] == no) & base_ok["data"].between(ini, fim)]
    return s.groupby("data")["preco_defl"].median()


def preco_igual_ao_vigente(pd_d, pd_m):
    """Fracao dos dias de venda de um codigo em que o preco era igual ao do
    outro codigo no mesmo dia ou na venda mais recente dele (ate 10 dias antes):
    preco de prateleira muda pouco, entao o ultimo preco visto vale."""
    if pd_d.empty or pd_m.empty:
        return 0.0, 0
    a = pd_d.rename("p_d").reset_index()
    b = pd_m.rename("p_m").reset_index()
    j = pd.merge_asof(a.sort_values("data"), b.sort_values("data"), on="data",
                      tolerance=pd.Timedelta(days=10), direction="backward").dropna()
    if j.empty:
        return 0.0, 0
    return float((np.abs(j["p_d"] / j["p_m"] - 1) < 0.005).mean()), len(j)


cont = {"mesmo_ean": 0, "mesmo_codigo": 0, "ean_novo_outro_codigo": 0, "cadastro_em_dobro": 0,
        "sistema_antigo_sem_ean": 0}
# (a) mesmo EAN = mesmo produto
for ean, grupo in nos[nos["ean"] != ""].groupby("ean"):
    idx = list(grupo.sort_values("ini").index)
    for k in idx[1:]:
        cont["mesmo_ean"] += unir(idx[0], k, "mesmo EAN")
# (b) mesmo codigo no mesmo sistema. No sistema antigo o codigo nunca foi
# reaproveitado (EAN cadastrado depois). No novo, so liga em sequencia, com
# preco e nome compativeis: codigo que volta depois de meses parado e outro produto.
for (sist, cod), grupo in nos.groupby(["sistema", "codigo"]):
    if len(grupo) < 2:
        continue
    seq = list(grupo.sort_values("ini").iterrows())
    for (ka, ra), (kb, rb) in zip(seq, seq[1:]):
        intervalo = (rb["ini"] - ra["fim"]).days
        if sist == "antigo" or (intervalo <= 60 and compativel(ra, rb, 1.4)
                                and (semelhanca(ra, rb) >= 0.6 or familia(ra, rb))):
            cont["mesmo_codigo"] += unir(ka, kb, "mesmo código, EAN trocado")
# (c) embalagem nova cadastrada com outro codigo: EAN da mesma empresa, comeca
# quando o outro termina, preco e nome praticamente iguais
novos = nos[(nos["sistema"] == "novo") & (nos["ean"].str.len() == 13)]
for kb, rb in novos[novos["ini"] > MIGRACAO + ATIVA].iterrows():
    cands = novos[(novos["ean"].str[:7] == rb["ean"][:7]) & (novos.index != kb)
                  & (rb["ini"] - novos["fim"]).dt.days.between(-7, 60)]
    for ka, ra in cands.sort_values("fim", ascending=False).iterrows():
        perto = (rb["ini"] - ra["fim"]).days <= 14
        if raiz(ka) != raiz(kb) and compativel(ra, rb, 1.2) and semelhanca(ra, rb) >= (0.8 if perto else 0.88):
            cont["ean_novo_outro_codigo"] += unir(ka, kb, "EAN novo com outro código (mesma empresa)")
            break
# (d) cadastro em dobro sem EAN: codigo de vida curta, vendido ao mesmo tempo
# que outro produto, com exatamente o mesmo preco nos mesmos dias
for kd, rd in nos[(nos["sistema"] == "novo") & (nos["ean"] == "")].iterrows():
    if (rd["fim"] - rd["ini"]).days > 450 or rd["ini"] < MIGRACAO + ATIVA:
        continue
    cands = nos[(nos["sistema"] == "novo") & (nos.index != kd) & (nos["ini"] < rd["ini"]) & (nos["fim"] > rd["fim"])
                & (nos["pesavel"] == rd["pesavel"]) & (nos["linhas"] > rd["linhas"])
                & (nos["preco"] / rd["preco"]).between(0.85, 1.18)]
    pd_d = precos_diarios(kd, rd["ini"], rd["fim"])
    melhor, nota = None, 0.0
    for km, rm in cands.iterrows():
        s = semelhanca(rd, rm)
        if s < 0.5:
            continue
        pd_m = precos_diarios(km, rd["ini"] - pd.Timedelta(days=10), rd["fim"])
        iguais, n_dias = preco_igual_ao_vigente(pd_d, pd_m)
        if n_dias < 3:
            continue
        if iguais >= 0.8 and s + iguais > nota:
            melhor, nota = km, s + iguais
    if melhor is not None:
        cont["cadastro_em_dobro"] += unir(melhor, kd, "cadastro em dobro (mesmo preço nos mesmos dias)")


# (e) sistema antigo sem EAN -> produto do sistema novo
def componentes():
    comp_ = {}
    for k in nos.index:
        comp_.setdefault(raiz(k), []).append(k)
    return comp_


comp = componentes()
tem_antigo = {r for r, m in comp.items() if (nos.loc[m, "sistema"] == "antigo").any()}
tem_ean = {r for r, m in comp.items() if (nos.loc[m, "ean"] != "").any()}


def perfil_comp(m):
    sub = nos.loc[m]
    return {"ini": sub["ini"].min(), "fim": sub["fim"].max(), "pesavel": sub["pesavel"].mean() > 0.5,
            "preco_ini": sub.sort_values("ini")["preco_ini"].iloc[0],
            "preco_fim": sub.sort_values("fim")["preco_fim"].iloc[-1],
            "descs": sorted({d for x in sub["descs"] for d in x}), "truncada": bool(sub["truncada"].any())}


# produtos que so existem no sistema antigo e nunca tiveram EAN. Os que ainda
# vendiam perto da troca podem continuar no sistema novo; os que sairam de
# linha antes ficam como estao.
JANELA_TROCA = pd.Timedelta(days=120)
orfaos = {r: perfil_comp(m) for r, m in comp.items()
          if r in tem_antigo and r not in tem_ean and (nos.loc[m, "sistema"] == "antigo").all()}
candidatos = {r: perfil_comp(m) for r, m in comp.items() if r not in tem_antigo}
print(f"produtos do sistema antigo sem EAN: {len(orfaos)} | candidatos no sistema novo: {len(candidatos)}")
pares = []
for ro, d in orfaos.items():
    if d["fim"] < MIGRACAO - JANELA_TROCA:
        continue
    for rc, c in candidatos.items():
        if c["pesavel"] != d["pesavel"] or c["ini"] > MIGRACAO + JANELA_TROCA:
            continue
        razao = d["preco_fim"] / c["preco_ini"]
        if not (1 / RAZAO_PRECO_MAX <= razao <= RAZAO_PRECO_MAX):
            continue
        nome = max(sim_nome(x, y, d["truncada"]) for x in d["descs"] for y in c["descs"])
        como = "nome + preço + unidade"
        if nome < LIMIAR_NOME and 1 / 1.25 <= razao <= 1.25 \
                and any(mesma_familia(x, y) for x in d["descs"] for y in c["descs"]):
            nome, como = 0.8, "continuidade na troca de sistema + preço + unidade"
        if nome < LIMIAR_NOME:
            continue
        pares.append((nome - 0.3 * abs(np.log(razao)), ro, rc, como))
# na troca cada produto tinha um unico cadastro: um produto do sistema novo
# recebe no maximo um produto antigo
usados_o, usados_c = set(), set()
for nota, ro, rc, como in sorted(pares, key=lambda x: -x[0]):
    if ro in usados_o or rc in usados_c:
        continue
    usados_o.add(ro)
    usados_c.add(rc)
    cont["sistema_antigo_sem_ean"] += unir(rc, ro, como)
rel["identificacao"] = {
    "combinacoes_sistema_codigo_ean": int(len(nos)),
    "ligacoes": cont,
    "descricoes_sem_codigo": int(len(orfaos)),
    "descricoes_ligadas_ao_sistema_novo": int(len(usados_o)),
    "produtos_so_do_sistema_antigo_sem_ean": int(len(orfaos) - len(usados_o)),
}
print(rel["identificacao"])

comp = componentes()
no_para_comp = {k: r for r, membros in comp.items() for k in membros}
df["produto_chave"] = df["no"].astype(str).map(no_para_comp)
df.loc[df["item_generico"], "produto_chave"] = None

# Cadastro reconstruido
secao("Cadastro de produtos")
ident = df[df["produto_chave"].notna()]
cad = ident.groupby("produto_chave").agg(
    primeira_venda=("data", "min"), ultima_venda=("data", "max"), linhas=("data", "size"),
    pesavel=("pesavel_linha", "mean"), descricoes=("chave_desc", "nunique"),
    codigos=("codigo", "nunique"), eans=("ean", "nunique"),
).reset_index()
cad["unidade"] = np.where(cad["pesavel"] > 0.5, "kg", "un")
# departamento: o mais frequente, dando preferencia ao campo padrao do sistema novo
dep_ = (ident.dropna(subset=["departamento_linha"])
        .assign(peso=lambda x: np.where(x["sistema"] == "novo", 3, 1))
        .groupby(["produto_chave", "departamento_linha"], observed=True)["peso"].sum().reset_index()
        .sort_values("peso", ascending=False).drop_duplicates("produto_chave")
        .set_index("produto_chave")["departamento_linha"])
cad["categoria"] = cad["produto_chave"].map(dep_).astype(object).fillna(SEM_CATEGORIA)

# Nome: descricao do sistema novo (mais completa) entre as que tem pelo menos 10%
# das linhas do produto no sistema novo; produto so do sistema antigo usa a
# descricao antiga mais completa (cortada no limite perde a ultima palavra).
contagem = (ident.groupby(["produto_chave", "sistema", "descricao"], observed=True)
            .agg(n=("data", "size"), ultima=("data", "max")).reset_index())
contagem["share"] = contagem["n"] / contagem.groupby(["produto_chave", "sistema"], observed=True)["n"].transform("sum")
contagem["descricao"] = contagem["descricao"].astype(str)
contagem["base"] = [" ".join(d.split()[:-1]) if s == "antigo" and len(d) >= LIMITE_DESC and len(d.split()) > 2 else d
                    for d, s in zip(contagem["descricao"], contagem["sistema"])]
contagem["acento"] = contagem["base"].map(lambda s: s != chave(s) and not s.isascii())
contagem["novo"] = contagem["sistema"] == "novo"
contagem["tam"] = contagem["base"].str.len()
eleg = contagem[contagem["share"] >= 0.10]
melhor = (eleg.sort_values(["novo", "tam", "acento", "ultima"], ascending=False)
          .drop_duplicates("produto_chave").set_index("produto_chave")["base"])
cad["produto"] = cad["produto_chave"].map(melhor).map(nome_exibicao)
cad = cad.sort_values(["primeira_venda", "produto_chave"]).reset_index(drop=True)
cad["produto_id"] = np.arange(1, len(cad) + 1)
dup_nome = cad["produto"].duplicated(keep=False)
cad.loc[dup_nome, "produto"] = cad.loc[dup_nome].apply(lambda r: f"{r['produto']} (#{r['produto_id']})", axis=1)
# codigo e EAN mais recentes
ult = ident.sort_values("data").drop_duplicates("produto_chave", keep="last").set_index("produto_chave")
cad["codigo_atual"] = cad["produto_chave"].map(ult["codigo"].astype(str))
cad["cod_barras"] = cad["produto_chave"].map(ult["ean"].astype(str))
membros = {r: m for r, m in comp.items()}
cad["origem_identificacao"] = [
    "só sistema antigo, sem EAN" if all(nos.loc[x, "sistema"] == "antigo" for x in membros[r]) and r not in tem_ean
    else ("vários códigos/EANs ligados" if len(membros[r]) > 1 else "código + EAN")
    for r in cad["produto_chave"]]
fim_periodo = df["data"].max()
cad["ativo"] = cad["ultima_venda"] >= fim_periodo - pd.Timedelta(days=60)
rel["cadastro"] = {
    "produtos": int(len(cad)), "ativos_no_fim": int(cad["ativo"].sum()),
    "por_categoria": cad["categoria"].value_counts().to_dict(),
    "pesaveis": int((cad["unidade"] == "kg").sum()),
    "sem_categoria": int((cad["categoria"] == SEM_CATEGORIA).sum()),
    "com_mais_de_um_codigo": int((cad["codigos"] > 1).sum()),
    "com_mais_de_um_ean": int((cad["eans"] > 1).sum()),
}
print(rel["cadastro"])

df = df.merge(cad[["produto_chave", "produto_id", "produto", "categoria", "unidade"]], on="produto_chave", how="left")
gen_cat = {k: padronizar_departamento(k.replace("DIVERSOS", "").strip()) for k in gen_desc}
df.loc[df["item_generico"], "categoria"] = df.loc[df["item_generico"], "chave_desc"].astype(str).map(gen_cat)
df["categoria"] = df["categoria"].fillna(SEM_CATEGORIA)
df = df.sort_values("linha_origem").reset_index(drop=True)

# Itens repetidos no cupom
secao("Itens repetidos")
df["ident"] = df["produto_chave"].fillna("GEN:" + df["chave_desc"].astype(str))
k2 = ["data", "cupom", "ident", "quantidade", "preco_unitario"]
repetida = df.groupby(k2, observed=True).cumcount() > 0
repet_pesavel = repetida & df["pesavel_linha"]
repet_unit = repetida & ~df["pesavel_linha"]
rel["repetidos"] = {
    "pesaveis_mesmo_peso_removidos": int(repet_pesavel.sum()),
    "unitarios_sinalizados": int(repet_unit.sum()),
    "pct_linhas_unitarios_sinalizados": round(100 * repet_unit.mean(), 2),
    "cupons_com_repeticao": int(df.loc[repetida, ["data", "cupom"]].drop_duplicates().shape[0]),
}
df["possivel_duplicidade"] = repet_unit
df = df[~repet_pesavel].copy()
print(rel["repetidos"])

# Oferta
secao("Oferta")
# Oferta = queda temporaria: existe preco mais alto nos 14 dias antes E nos 14
# dias depois. Remarcacao para baixo (permanente) nao tem preco mais alto
# depois; remarcacao para cima nao tem antes. "Leve 3 pague 2" sai como
# desconto no item (o arredondamento de centavos no dinheiro e menor).
pdia = (df[df["produto_id"].notna()].groupby(["produto_id", "data"])["preco_unitario"].median()
        .rename("preco_dia").reset_index())
serie = pdia.pivot(index="data", columns="produto_id", values="preco_dia")
serie = serie.reindex(pd.date_range(serie.index.min(), serie.index.max(), freq="D"))
antes = serie.shift(1).rolling(JANELA_PROMO, min_periods=1).max()
depois = serie[::-1].shift(1).rolling(JANELA_PROMO, min_periods=1).max()[::-1]
cheio = np.fmin(antes, depois).where(antes.notna() & depois.notna())
cheio = cheio.stack().rename("preco_cheio").reset_index().rename(columns={"level_0": "data"})
df = df.merge(cheio, on=["produto_id", "data"], how="left")
queda = np.where(df["categoria"] == "Hortifruti", QUEDA_PROMO_HORTI, QUEDA_PROMO)
por_preco = (df["preco_unitario"] < (1 - queda) * df["preco_cheio"]).fillna(False)
por_desconto = df["desconto"] >= 0.5 * df["preco_unitario"]
df["em_promocao"] = por_preco | por_desconto
rel["promocao"] = {"linhas_em_promocao": int(df["em_promocao"].sum()),
                   "pct_linhas": round(100 * df["em_promocao"].mean(), 2),
                   "linhas_leve_3_pague_2": int(por_desconto.sum()),
                   "regra": f"preço abaixo do preço cheio dos {JANELA_PROMO} dias anteriores e dos {JANELA_PROMO} "
                            f"seguintes (queda mínima {int(QUEDA_PROMO * 100)}%; hortifrúti {int(QUEDA_PROMO_HORTI * 100)}%), "
                            "ou desconto de pelo menos meia unidade no item"}
print(rel["promocao"])

# Calendario
secao("Calendário")
df["receita"] = df["valor_total"]
por_dia = df.groupby("data").agg(cupons=("cupom", "nunique"), itens=("cupom", "size"), receita=("receita", "sum"))
cal = pd.DataFrame({"data": pd.date_range(df["data"].min(), df["data"].max(), freq="D")})
fer = {}
for ano in range(cal["data"].dt.year.min(), cal["data"].dt.year.max() + 1):
    fer.update(feriados(ano))
cal["dia_semana"] = cal["data"].dt.dayofweek.map(dict(enumerate(["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"])))
cal["feriado"] = cal["data"].dt.date.map(fer).fillna("")
md = cal["data"].dt.strftime("%m-%d")
cal["vespera"] = np.where(md == "12-24", "Véspera de Natal", np.where(md == "12-31", "Véspera de Ano-Novo", ""))
cal = cal.merge(por_dia, left_on="data", right_index=True, how="left").fillna({"cupons": 0, "itens": 0, "receita": 0})
cal["com_registro"] = cal["itens"] > 0
cal["status"] = np.where(cal["com_registro"], "com venda",
                         np.where(md.isin(["12-25", "01-01"]), "fechado (feriado)", "sem registro"))
sem = cal[~cal["com_registro"]]
rel["calendario"] = {
    "dias_periodo": int(len(cal)), "dias_sem_registro": int(len(sem)),
    "pct_dias_sem_registro": round(100 * len(sem) / len(cal), 2),
    "sem_registro_natal_ano_novo": int((sem["status"] == "fechado (feriado)").sum()),
    "sem_registro_outros_feriados": int(((sem["status"] == "sem registro") & (sem["feriado"] != "")).sum()),
    "sem_registro_sem_explicacao": int(((sem["status"] == "sem registro") & (sem["feriado"] == "")).sum()),
    "periodos_seguidos_sem_registro": [
        f"{g_.min():%d/%m/%Y} a {g_.max():%d/%m/%Y}" for _, g_ in
        sem["data"].groupby((sem["data"].diff().dt.days != 1).cumsum()) if len(g_) >= 3],
}
print(rel["calendario"])

# Conferencia e gravacao
secao("Conferência")
n_lidas = rel["leitura"]["linhas_total"]
n_removidas = (rel["leitura"]["linhas_invalidas_removidas"] + rel["exportacao_em_dobro"]["linhas_removidas"]
               + rel["cancelamentos"]["linhas_de_cupons_cancelados"] + rel["cancelamentos"]["itens_cancelados"]
               + rel["repetidos"]["pesaveis_mesmo_peso_removidos"])
assert n_lidas - n_removidas == len(df), "contagem de linhas nao fecha"
rel["conferencia"] = {
    "linhas_lidas": n_lidas, "linhas_removidas": int(n_removidas), "linhas_finais": int(len(df)),
    "pct_linhas_com_produto": round(100 * df["produto_id"].notna().mean(), 2),
    "receita_final": round(float(df["receita"].sum()), 2),
    "cupons_finais": int(df[["data", "cupom"]].drop_duplicates().shape[0]),
    "periodo": [df["data"].min().date().isoformat(), df["data"].max().date().isoformat()],
}
print(rel["conferencia"])

os.makedirs(SAIDA, exist_ok=True)
saida = df[["linha_origem", "data", "hora", "cupom", "item", "sistema", "caixa", "produto_id", "produto", "categoria",
            "unidade", "quantidade", "preco_unitario", "desconto", "receita", "forma_pagamento", "item_generico",
            "em_promocao", "possivel_duplicidade", "codigo", "ean", "descricao"]].rename(
    columns={"ean": "cod_barras", "descricao": "descricao_original"})
saida["produto_id"] = saida["produto_id"].astype("Int16")
saida["item"] = saida["item"].astype("Int16")
for c in ["cupom", "sistema", "caixa", "produto", "categoria", "unidade", "forma_pagamento", "codigo", "cod_barras",
          "descricao_original"]:
    saida[c] = saida[c].astype(str).astype("category")
saida.to_parquet(os.path.join(SAIDA, "vendas_tratadas.parquet"), index=False)

cad_out = cad[["produto_id", "produto", "categoria", "unidade", "codigo_atual", "cod_barras", "origem_identificacao",
               "primeira_venda", "ultima_venda", "ativo", "linhas", "descricoes", "codigos", "eans", "produto_chave"]].rename(
    columns={"descricoes": "variacoes_de_descricao", "codigos": "codigos_usados", "eans": "eans_usados"})
cad_out.to_csv(os.path.join(SAIDA, "produtos.csv"), index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")

mapa = (df.groupby(["sistema", "codigo", "ean", "descricao"], observed=True)
        .agg(produto_id=("produto_id", "first"), produto=("produto", "first"), linhas=("data", "size"),
             primeira=("data", "min"), ultima=("data", "max")).reset_index())
mapa["no"] = mapa["sistema"].astype(str) + "|" + mapa["codigo"].astype(str) + "|" + mapa["ean"].astype(str)
mapa["metodo"] = np.where(mapa["produto_id"].isna(), "item genérico", mapa["no"].map(metodo).fillna("código + EAN"))
mapa = mapa.drop(columns="no")
mapa["produto_id"] = mapa["produto_id"].astype("Int16")
mapa.sort_values(["produto_id", "sistema", "primeira"]).to_csv(
    os.path.join(SAIDA, "mapa_descricoes.csv"), index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")

cal.to_csv(os.path.join(SAIDA, "calendario.csv"), index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")


def conv(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, date)):
        return o.isoformat()[:10]
    raise TypeError(type(o))


with open(os.path.join(SAIDA, "relatorio_tratamento.json"), "w", encoding="utf-8") as f:
    json.dump(rel, f, ensure_ascii=False, indent=2, default=conv)

linhas_txt = ["RELATÓRIO DO TRATAMENTO DOS DADOS DE VENDA", "=" * 60]
for etapa, conteudo in rel.items():
    linhas_txt.append(f"\n[{etapa}]")
    for chave_, valor in conteudo.items():
        linhas_txt.append(f"  {chave_}: {valor}")
with open(os.path.join(SAIDA, "relatorio_tratamento.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(linhas_txt) + "\n")

print(f"\nArquivos gravados em {SAIDA}")
