# -*- coding: utf-8 -*-
import streamlit as st

st.set_page_config(page_title="Raio-X do Mercado MM", page_icon="📊", layout="wide")

paginas = st.navigation([
    st.Page("visao_geral.py", title="Visão geral", default=True),
    st.Page("pagina_modelagem.py", title="Preparação para modelagem"),
    st.Page("pagina_previsao.py", title="Previsão de vendas"),
    st.Page("pagina_reposicao.py", title="Reposição"),
])
paginas.run()
