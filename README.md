# Previsão de Vendas e Reposição Inteligente — Mercado MM

Projeto de Data Science (Infnet): prevê a venda semanal de cada produto do
Mercado MM, um mercado de bairro, e transforma a previsão no pedido de cada fornecedor,
mostrado num painel de celular para o dono.

As vendas vêm do PDV da loja (`pdv/`): cupom fiscal até mai/2016 e NFC-e
depois. Os dados completos não ficam no repositório, que traz só uma amostra (veja abaixo).

## Por que o projeto guarda uma cópia das vendas

O sistema não consulta o PDV o tempo todo. Ele trabalha sobre uma cópia das vendas, atualizada uma vez por dia:

- **Não pesar no caixa:** a cópia recebe só as vendas do dia anterior, às 06:00, fora do horário de venda.
- **Histórico completo:** o modelo usa 15 anos de vendas semanais. Com a cópia, o treino e as análises rodam
  rápido, sem buscar tudo de novo no PDV.
- **Resultados conferíveis:** o tratamento lê os arquivos exportados e grava a base tratada, então qualquer
  resultado pode ser refeito e conferido.
- **Painel rápido:** o painel do dono lê só os resultados prontos, que são arquivos pequenos.
- **Privacidade:** os dados completos ficam no computador do dono do Mercado MM, onde o sistema roda. No repositório vai só uma
  amostra, com o CPF dos clientes ocultado.

## Dados no repositório

Os dados completos de vendas do Mercado MM, de 2011 até hoje, passam de 480 MB e foram usados inteiros
no desenvolvimento, nas análises e nos resultados do projeto. O GitHub não comporta esse volume, então o
repositório traz só uma pequena amostra, apenas para consulta do professor:

- `dados/amostra_pdv/`: os arquivos exportados do PDV nos últimos 12 meses (de 03/12/2025 a 02/12/2026),
  com os itens vendidos, os pagamentos e o cadastro de produtos.
- `dados/analises/`, `dados/modelagem/` e `dados/reposicao/`: os resultados até 02/12/2026, que permitem
  abrir os dois painéis (seção 4) sem rodar o pipeline.

Os arquivos do PDV têm dados sensíveis de clientes, como o CPF informado na nota. Na amostra, o CPF foi
ocultado.

O sistema está instalado e roda no computador do dono do Mercado MM, ligado ao PDV da loja, com todas as
vendas e a atualização diária às 06:00. A amostra não é atualizada.

## Estrutura

| Pasta | O que tem |
|---|---|
| `pdv/` | Cópia das vendas do PDV (tabelas do banco), exportação NFC-e e API de consulta |
| `tratamento/` | Tratamento dos arquivos exportados e identificação do produto |
| `analise/` | Análise exploratória (produz `dados/analises/*.json` para o painel) |
| `modelagem/` | Base semanal e modelos de previsão (XGBoost, Croston/TSB, AR e referências) |
| `reposicao/` | Regra de compra, backtest do estoque e sugestão de compra, com as premissas de `config/` |
| `pipeline/` | Roda tudo em sequência: exportar, tratar, analisar, prever e repor |
| `painel/` | Painel de análise (Streamlit, porta 8501) |
| `painel_dono/` | Painel do dono para celular (Streamlit, porta 8502) |
| `scripts/` | Iniciar API, painéis, túnel e o job diário (Windows) |
| `config/` | Premissas de compra: fornecedor, dia de pedido, prazo, validade, embalagem |
| `documentos/` | Documentos do projeto, em PDF |
| `slide/` | Apresentação do projeto |
| `dados/` | Dados e resultados. No repositório, só a amostra do PDV e os resultados dos painéis |

## 1. Instalar

Precisa de **Python 3.10** (64 bits). No terminal, na pasta do projeto:

```
python -m pip install -r requirements.txt
```

## 2. Rodar a análise

O pipeline trabalha sobre a cópia completa das vendas do PDV do Mercado MM, que fica no computador do
projeto, em `dados/` (banco e arquivos exportados). Para só consultar, a amostra do repositório basta
(veja "Dados no repositório").

```
python -m pipeline.atualizar_previsoes                   # ~6 min: tratamento, análise, modelo e reposição
python -m reposicao.reposicao --periodo validacao        # ~1 min: backtest da reposição de 2025 (painel)
```

O histórico vai de 2011 até ontem. Com as versões do `requirements.txt`, o resultado é o mesmo
em qualquer máquina.

## 3. Onde estão os dados

No computador do dono, os dados completos ficam assim (no repositório, só a amostra e os resultados):

| Arquivo | Conteúdo |
|---|---|
| `dados/mercadinho.db` | Cópia das vendas do PDV do Mercado MM: `cupons`, `itens_venda`, `pagamentos` e `produtos` |
| `dados/exportacoes/` | Arquivos como o caixa exporta: sistema antigo (`vendas_2011_a_2016-05_sistema_legado.csv`, Windows-1252) e NFC-e (`nfce_itens_*.csv`, `nfce_pagamentos_*.csv`, `cadastro_produtos.csv`) |
| `dados/tratados/` | Base tratada (`vendas_tratadas.parquet`), cadastro reconstruído, calendário e relatório do tratamento |
| `dados/modelagem/` | Base semanal, métricas, previsões e a previsão da próxima semana |
| `dados/reposicao/` | Backtest do estoque (`backtest*.json`) e `sugestao_compra.csv` |

Exemplo em Python:

```python
import pandas as pd
pd.read_parquet("dados/tratados/vendas_tratadas.parquet")
```

### API do PDV

```
scripts\iniciar_pdv_api.bat        (ou: python -m uvicorn pdv.pdv_api:app --host 0.0.0.0 --port 8010)
```

A chave fica no arquivo `.env` da raiz (fora do git). Se ele não existir, a API
cria uma chave nova ao iniciar. Variáveis: `MERCADINHO_API_KEY`,
`MERCADINHO_API_URL`, `MERCADINHO_API_PORT`. Documentação interativa em
`http://127.0.0.1:8010/docs`. Envie a chave no cabeçalho `X-API-Key`.
Endpoints: `/vendas`, `/vendas/hoje`, `/vendas/resumo`, `/pagamentos`,
`/produtos`, `/export/csv`.

## 4. Rodar os painéis

```
scripts\iniciar_painel.bat         abre http://localhost:8501  (análise)
scripts\iniciar_painel_dono.bat    abre http://localhost:8502  (dono)
```

No celular, na mesma rede Wi-Fi: `http://<IP do PC>:8502`. Fora da loja, pelo túnel da Cloudflare
(`scripts\iniciar_tunnel_dono.bat`), o painel pede a senha `PAINEL_DONO_SENHA` do `.env`, e o QR code
da aba Ajustes abre o painel já liberado.

### Aba "Meu mercado" (painel do dono)

As análises do painel de análise que ajudam o dono no dia a dia, em linguagem simples:
resumo do mês (faturamento, vendas e ticket contra o mês passado e o ano passado),
quando vende mais (dias da semana e dias de pagamento), produtos que não podem faltar,
pagamentos e fiado, efeito das ofertas, próximo mês e consulta de um produto.
O resumo é atualizado todo dia pelo pipeline (`python -m analise.meu_mercado`).

### Como o painel do dono sabe o estoque

- O estoque é recalculado toda manhã com as vendas **até ontem** (o job das 06:00
  grava e trata só os dias que já terminaram).
- **Já fiz este pedido** (aba Hoje) registra o pedido do fornecedor em
  `config/pedidos.csv`. Os itens passam a contar como "chegando" e saem da sugestão.
- **A caminho**: na entrega, o dono confirma o que chegou (pode corrigir a
  quantidade ou marcar "Não veio nada"). Só o que foi confirmado entra no estoque.
  O que não veio volta para a sugestão. Pedido que passou do prazo aparece como atrasado.
- **Estoque**: a contagem da loja (`config/estoque_atual.csv`, com a data do fechamento
  da contagem) vira o ponto de partida. Dali em diante desconta a venda de cada dia.
- Produto sem contagem e sem pedido registrado continua **estimado**, supondo que as
  compras sugeridas foram feitas e entregues.
- **Pararam de vender** (aba Atenção): produto que vende quase todo dia e está há dias
  sem venda, com o sistema achando que ainda tem estoque, o que pode indicar falta na gôndola.

## 5. Atualização automática (Windows)

O job diário grava no banco as vendas do dia anterior e refaz todo o pipeline:

```
schtasks /Create /TN Mercadinho_JobDiario /SC DAILY /ST 06:00 /TR "\"C:\caminho\do\projeto\scripts\rodar_job_diario.bat\""
```

Para a API, o painel do dono e o túnel subirem com o Windows, crie atalhos
para `scripts\*_oculto.vbs` na pasta de inicialização (`Win+R` e digite `shell:startup`).
Os scripts acham a pasta do projeto sozinhos.

## 6. Documentos e apresentação

Os documentos do projeto ficam em `documentos/`, em PDF: o relatório final do projeto
(`David_Cumaru_PSE.pdf`), o documento final, o levantamento de requisitos, a base de dados e
infraestrutura, a análise exploratória, a organização e o tratamento dos dados e o manual do dono.
A apresentação fica em `slide/Projeto_Infnet_Apresentacao.pptx`.
