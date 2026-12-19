#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Interface web (Streamlit) para o script conciliacao_bancaria.py

Rodar:
    streamlit run app_conciliacao.py

Permite:
  - Upload direto dos 3 arquivos (extrato, razao, balancete), OU
  - Informar o caminho de uma pasta no disco e o app identifica os
    arquivos automaticamente pelo nome (extrato/fluxo, razao, balancete).
  - Informar codigo da empresa no Dominio + demais parametros.
  - Ver o espelho de conciliacao na tela e baixar os 3 entregaveis
    (espelho .md, memoria .csv, importacao Dominio .txt).
"""

from __future__ import annotations

import html
import io
import os
import re
import shutil
import tempfile
import unicodedata
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import streamlit as st

import admissoes
import admissoes_canais
import calculadora_rtc
import calculadora_rtc_sn
import gerador_danfse
import gestao_obrigacoes
import obrigacoes
import tela_obrigacoes
import tela_nfse_adn
import financeiro
import tela_financeiro
from rpa.nfse_adn import banco as nfse_banco
import soc_acompanhamento
import societario
import tela_societario
import json
import auth
import clientes
import historico
import conciliacao_bancaria as cb
from rpa import core as rpa_core
from rpa import registry as rpa_registry
from rpa.sefazgo_nfe import arquivos as nfgo_arquivos
from rpa.sefazgo_nfe import planilha as nfgo_planilha

# "Hub RedeG7" + ícone do Hub em todas as telas (o carregamento usa o index.html
# do pacote, trocado no build por marcar_streamlit.py)
_ICONE_HUB = Path(__file__).resolve().parent / "attended_worker" / "icon_hub.png"
st.set_page_config(page_title="Hub RedeG7", page_icon=str(_ICONE_HUB) if _ICONE_HUB.exists() else "🧩", layout="wide")

# O menu "⋮" (tema/Print/Record screen) e o botao "Deploy" no canto
# superior direito sao texto fixo em ingles, sem suporte a traducao -
# escondidos por isso. IMPORTANTE: nao esconder [data-testid='stToolbar']
# inteiro - o botao de EXPANDIR a sidebar quando ela esta minimizada
# (stExpandSidebarButton) mora dentro desse mesmo container, e escondendo
# o pai ele some junto, prendendo o usuario com a sidebar fechada sem
# jeito de reabrir.
st.markdown(
    "<style>#MainMenu, [data-testid='stMainMenu'], [data-testid='stMainMenuButton'],"
    "[data-testid='stBaseButton-header']"
    "{visibility:hidden; display:none;}"
    # o aviso "Press Enter to submit form"/"Press Enter to apply" que o
    # Streamlit mostra ao digitar num campo tambem e texto fixo em ingles,
    # sem opcao de traducao - escondido pelo mesmo motivo.
    "[data-testid='InputInstructions']{visibility:hidden; display:none;}"
    # a barra do topo do Streamlit e transparente mas fica por cima de tudo
    # (z-index alto): em tela cheia de uma tabela, ela cobria o botao de
    # sair da tela cheia. Cliques passam pela barra; os botoes dela (ex.:
    # expandir a sidebar) continuam clicaveis.
    "header[data-testid='stHeader'], header[data-testid='stHeader'] [data-testid='stToolbar']"
    "{pointer-events:none;}"
    "header[data-testid='stHeader'] button, header[data-testid='stHeader'] a{pointer-events:auto;}</style>",
    unsafe_allow_html=True,
)

# Usuarios/escritorios/clientes/historico ficam no Postgres (DATABASE_URL) -
# ver auth.py. Isso evita corrida de escrita entre admins de escritorios
# diferentes mexendo ao mesmo tempo (cada operacao e uma transacao atomica
# no banco).

if "DATABASE_URL" not in os.environ:
    # roda esse arquivo direto (sem docker compose) sem apontar pra um
    # Postgres - o mais comum e alguem tentando ACESSAR o sistema em vez de
    # rodar em modo desenvolvedor: o site de producao ja fica no ar em
    # https://hub.redeg7.com, nao precisa (nem deveria) rodar isso localmente
    # pra usar o sistema.
    st.error(
        "⚠️ **Este app não está configurado com um banco de dados** "
        "(variável de ambiente `DATABASE_URL` não definida)."
    )
    st.info(
        "**Se você quer só usar o sistema:** acesse "
        "[hub.redeg7.com](https://hub.redeg7.com) — não precisa rodar nada "
        "no seu computador.\n\n"
        "**Se você é desenvolvedor e quer testar localmente:** defina a "
        "variável `DATABASE_URL` apontando pra um Postgres (local ou via "
        "túnel) antes de rodar `streamlit run app_conciliacao.py`, ex.:\n\n"
        "```\nDATABASE_URL=postgresql://usuario:senha@localhost:5432/conciliacao "
        "streamlit run app_conciliacao.py\n```"
    )
    st.stop()


@st.cache_resource
def _garantir_schema_extra() -> bool:
    # auth primeiro: clientes/historico tem FK pra escritorios(id).
    auth.garantir_schema()
    clientes.garantir_schema()
    historico.garantir_schema()
    rpa_core.garantir_schema()
    admissoes.garantir_schema()
    admissoes_canais.garantir_schema()
    obrigacoes.garantir_schema()
    gestao_obrigacoes.garantir_schema()
    societario.garantir_schema()
    soc_acompanhamento.garantir_schema()
    nfse_banco.garantir_schema()
    financeiro.garantir_schema()
    return True


try:
    _garantir_schema_extra()
except Exception as exc:
    st.error(
        f"⚠️ **Não consegui conectar ao banco de dados configurado.** "
        f"Confira se o Postgres em `DATABASE_URL` está no ar e acessível.\n\n"
        f"Detalhe técnico: `{exc}`"
    )
    st.stop()

# ---------------------------------------------------------------------------
# Login / autenticacao multi-escritorio - nada do app roda sem sessao
# autenticada. Varios escritorios de contabilidade usam o mesmo app ao
# mesmo tempo, cada um enxergando so os proprios usuarios (isolamento por
# escritorio_id). Ha sempre um super_admin_global (bootstrap "admin"/
# "admin123" no primeiro uso, escritorio "redeg7") que enxerga todos os
# escritorios; cada escritorio tambem tem seu proprio admin_escritorio,
# capaz de redefinir a senha de quem esqueceu sem depender do global.
# ---------------------------------------------------------------------------

_CHAVES_SESSAO_LOGIN = (
    "usuario_logado", "papel_usuario", "nome_usuario", "escritorio_id",
    "escritorio_nome", "deve_trocar_senha", "mostrar_trocar_senha",
)


_COOKIE_SESSAO = "sessao_token"


def _https_ativo() -> bool:
    try:
        return str(st.context.url or "").startswith("https://")
    except Exception:
        return False


def _definir_cookie_sessao(token: str, dias: int) -> None:
    """Grava o token de sessao persistente no cookie do navegador (via um
    scriptzinho injetado - o Streamlit nao expoe um jeito nativo de setar
    cookie a partir do Python). Nao e HttpOnly (o Streamlit nao da controle
    sobre os headers HTTP de resposta pra isso) - fica no mesmo nivel de
    protecao de localStorage, aceitavel aqui porque o app nao renderiza
    HTML/JS vindo de outro usuario (sem superficie de XSS entre tenants)."""
    seguro = "; Secure" if _https_ativo() else ""
    st.components.v1.html(
        f"<script>document.cookie = "
        f"'{_COOKIE_SESSAO}={token}; path=/; max-age={dias * 86400}; SameSite=Lax{seguro}';</script>",
        height=0,
    )


def _limpar_cookie_sessao() -> None:
    st.components.v1.html(
        f"<script>document.cookie = '{_COOKIE_SESSAO}=; path=/; max-age=0; SameSite=Lax';</script>",
        height=0,
    )


def _agendar_cookie_sessao(acao: str, valor: str = "") -> None:
    """`st.rerun()` interrompe a execucao do script na hora - se o
    componente que grava/apaga o cookie fosse renderizado bem antes de um
    rerun(), o navegador nunca chegaria a rodar aquele JS (a tela e trocada
    antes). Por isso o pedido de gravar/apagar cookie fica "agendado" no
    session_state e so e efetivamente renderizado no INICIO do proximo
    script run (via `_renderizar_cookie_pendente`), depois que o rerun ja
    aconteceu - mesmo motivo/padrao do `_flash()` pra mensagens de sucesso."""
    st.session_state["_cookie_pendente"] = (acao, valor)


def _renderizar_cookie_pendente() -> None:
    pendente = st.session_state.pop("_cookie_pendente", None)
    if not pendente:
        return
    acao, valor = pendente
    if acao == "set":
        _definir_cookie_sessao(valor, auth.DURACAO_SESSAO_DIAS)
    elif acao == "clear":
        _limpar_cookie_sessao()


def _popular_sessao(dados: dict, token: Optional[str] = None) -> None:
    escritorios = auth.carregar_escritorios()
    eid = dados.get("escritorio_id", "")
    st.session_state["usuario_logado"] = dados["usuario"]
    st.session_state["papel_usuario"] = dados.get("papel", auth.PAPEL_USUARIO)
    st.session_state["nome_usuario"] = dados.get("nome", dados["usuario"])
    st.session_state["escritorio_id"] = eid
    st.session_state["escritorio_nome"] = escritorios.get(eid, {}).get("nome", eid)
    st.session_state["deve_trocar_senha"] = bool(dados.get("deve_trocar_senha"))
    if token:
        st.session_state[_COOKIE_SESSAO] = token


def _resetar_estado_nao_login() -> None:
    """Limpa TUDO do session_state exceto as chaves de login/cookie (ver
    _CHAVES_SESSAO_LOGIN) - em especial apaga do disco a pasta temporaria
    de uploads (tmpdir) e limpa o @st.cache_data de processamento.

    CAUSA RAIZ de um bug de vazamento entre escritorios confirmado pelo
    usuario: st.session_state sobrevive a troca de usuario quando a MESMA
    aba do navegador faz logout de um escritorio e login de outro (nao e
    uma conexao nova) - sem essa limpeza, o extrato/razao/balancete que o
    escritorio A tinha enviado (pasta e nomes fixos: extrato.*, razao.*,
    balancete.* dentro de st.session_state.tmpdir) continuava no disco e
    podia ser reaproveitado pelo proximo login naquela aba, fazendo o
    escritorio B "ler" arquivo/resultado de outro escritorio mesmo depois
    de enviar a propria planilha. Chamada tanto no logout quanto logo
    antes de popular uma sessao nova por login, como cinto-e-suspensorio."""
    tmpdir = st.session_state.get("tmpdir")
    if tmpdir:
        shutil.rmtree(tmpdir, ignore_errors=True)
    for chave in list(st.session_state.keys()):
        if chave not in _CHAVES_SESSAO_LOGIN and chave != _COOKIE_SESSAO:
            st.session_state.pop(chave, None)
    st.cache_data.clear()


def _fazer_logout() -> None:
    auth.remover_sessao(st.session_state.get(_COOKIE_SESSAO, ""))
    _resetar_estado_nao_login()
    for chave in _CHAVES_SESSAO_LOGIN:
        st.session_state.pop(chave, None)
    st.session_state.pop(_COOKIE_SESSAO, None)
    _agendar_cookie_sessao("clear")
    st.rerun()


def _estilo_hub_app() -> None:
    """CSS + fundo decorativo compartilhados pelas telas de autenticacao
    (login e trocar senha) - a identidade visual do Hub App (fundo escuro,
    ondas e icone de quebra-cabeca em degrade verde). Cada tela monta seu
    proprio cabecalho/conteudo em cima disso com as classes happ-*."""
    st.markdown(
        """
        <style>
        #MainMenu, header[data-testid="stHeader"], footer {visibility:hidden; height:0;}
        .block-container {padding-top:1.5rem !important; padding-bottom:2rem !important; max-width:1400px !important;}
        .stApp {
            background:
                radial-gradient(1100px 600px at 85% -10%, rgba(34,224,138,0.16), transparent 60%),
                radial-gradient(900px 500px at -10% 110%, rgba(34,224,138,0.10), transparent 60%),
                linear-gradient(160deg, #070b14 0%, #0b1220 55%, #060a12 100%);
        }
        .happ-bg-decor {position:fixed; inset:0; z-index:0; overflow:hidden; pointer-events:none;}
        .happ-header, .happ-dept-list, .happ-side-tagline, .happ-features, .happ-footer,
        div[data-testid="stForm"] {position:relative; z-index:1;}
        .happ-bg-decor .puzzle {
            position:absolute; top:-40px; right:-40px; font-size:420px; line-height:1;
            opacity:0.10; transform:rotate(8deg); filter:hue-rotate(70deg) saturate(1.6) grayscale(0.15);
        }
        .happ-bg-decor svg {position:absolute; left:0; bottom:-40px; width:100%; opacity:0.55;}

        .happ-header {text-align:center; margin-bottom:0.2rem;}
        .happ-logo-row {display:flex; align-items:center; justify-content:center; gap:14px; margin-bottom:2px;}
        .happ-logo-icon {
            font-size:44px; line-height:1;
            filter:hue-rotate(70deg) saturate(1.6) brightness(1.15) drop-shadow(0 0 12px rgba(34,224,138,.5));
        }
        .happ-logo-text {font-size:42px; font-weight:800; letter-spacing:-1px; color:#f5f7fa;}
        .happ-logo-text .happ-app {
            background:linear-gradient(90deg,#22e08a,#a8e63d);
            -webkit-background-clip:text; background-clip:text; color:transparent;
        }
        .happ-welcome {font-size:26px; font-weight:800; margin:10px 0 4px; color:#f5f7fa;}
        .happ-subtitle {font-size:15.5px; color:#93a1b7; margin:0 0 8px;}
        .happ-tagline {font-size:13px; color:#6f7f97;}
        .happ-tagline b {color:#9fb0c8; font-weight:600;}

        .happ-dept-list {display:flex; flex-direction:column; gap:18px; padding-top:26px;}
        .happ-dept-item {display:flex; align-items:center; gap:12px;}
        .happ-dept-icon {
            width:42px; height:42px; border-radius:11px; flex:none;
            display:flex; align-items:center; justify-content:center;
            background:rgba(255,255,255,0.035); border:1px solid rgba(255,255,255,0.09); font-size:18px;
        }
        .happ-dept-name {font-weight:700; font-size:14px; color:#f5f7fa;}
        .happ-dept-desc {font-size:11.5px; color:#93a1b7;}

        div[data-testid="stForm"] {
            background:rgba(255,255,255,0.035); border:1px solid rgba(255,255,255,0.09);
            border-radius:18px; padding:1.8rem 2rem 1.4rem;
        }
        div[data-testid="stForm"] label p {font-weight:700; color:#f5f7fa; font-size:14px;}
        div[data-testid="stTextInput"] {position:relative;}
        div[data-testid="stTextInput"] input {
            background:#111a2c !important; border:1px solid rgba(255,255,255,0.10) !important;
            border-radius:10px !important; color:#f5f7fa !important; padding-left:42px !important;
        }
        div[data-testid="stTextInput"]:has(input[aria-label="Usuário"])::before {
            content:"👤"; position:absolute; left:14px; top:41px; font-size:14px; opacity:.6; z-index:5;
        }
        div[data-testid="stTextInput"]:has(input[type="password"])::before {
            content:"🔒"; position:absolute; left:14px; top:41px; font-size:14px; opacity:.6; z-index:5;
        }
        .happ-remember-row {
            display:flex; align-items:center; justify-content:space-between;
            margin:2px 0 18px; font-size:12.5px; color:#93a1b7;
        }
        .happ-remember-row span.happ-forgot {color:#22e08a; font-weight:600;}
        div[data-testid="stFormSubmitButton"] button {
            width:100%; background:linear-gradient(90deg,#22e08a,#a8e63d) !important; color:#06210f !important;
            font-weight:800 !important; border:none !important; border-radius:10px !important; padding:0.75rem !important;
        }
        div[data-testid="stButton"] button {
            background:transparent !important; color:#93a1b7 !important;
            border:1px solid rgba(255,255,255,0.14) !important;
        }

        .happ-side-tagline {padding-top:70px;}
        .happ-side-tagline p {font-style:italic; font-size:19px; line-height:1.35; color:#dfe6ef; font-weight:500; margin:0 0 12px;}
        .happ-underline {width:60px; height:4px; border-radius:4px; background:linear-gradient(90deg,#22e08a,#a8e63d);}

        .happ-features {display:flex; justify-content:center; gap:70px; margin-top:44px; flex-wrap:wrap;}
        .happ-feature {display:flex; align-items:center; gap:12px;}
        .happ-feature .ficon {font-size:20px; color:#22e08a;}
        .happ-feature .ftitle {font-weight:700; font-size:13.5px; color:#f5f7fa;}
        .happ-feature .fdesc {font-size:11.5px; color:#93a1b7;}

        .happ-footer {text-align:center; margin-top:26px; font-size:11px; letter-spacing:2px; color:#4a5773;}
        </style>

        <div class="happ-bg-decor">
            <div class="puzzle">🧩</div>
            <svg viewBox="0 0 1600 260" preserveAspectRatio="none">
                <path d="M0,140 C300,220 500,60 850,120 C1150,175 1350,80 1600,140 L1600,260 L0,260 Z" fill="rgba(34,224,138,0.10)"/>
                <path d="M0,180 C320,240 620,120 900,160 C1200,200 1380,140 1600,190 L1600,260 L0,260 Z" fill="rgba(34,224,138,0.16)"/>
            </svg>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _tela_login() -> None:
    """Tela de login com a identidade visual do Hub App: lista decorativa
    de departamentos e cartao de login. "Lembrar de mim" e "Esqueceu a
    senha?" sao so visuais - o sistema ainda nao tem essas funcoes (a
    sessao ja fica lembrada via cookie, e reset de senha e feito por um
    admin em Gerenciar Usuarios)."""
    _estilo_hub_app()
    st.markdown(
        """
        <div class="happ-header">
            <div class="happ-logo-row">
                <div class="happ-logo-icon">🧩</div>
                <div class="happ-logo-text">Hub <span class="happ-app">APP</span></div>
            </div>
            <div class="happ-welcome">Bem-vindo!</div>
            <div class="happ-subtitle">Sua central de automação contábil para todos os departamentos.</div>
            <div class="happ-tagline"><b>Mais eficiência</b> &nbsp;|&nbsp; <b>Mais integração</b> &nbsp;|&nbsp; <b>Mais resultados</b></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_esq, col_meio, col_dir = st.columns([1, 1.3, 1])

    with col_esq:
        st.markdown(
            """
            <div class="happ-dept-list">
                <div class="happ-dept-item"><div class="happ-dept-icon">👥</div>
                    <div><div class="happ-dept-name">DP</div><div class="happ-dept-desc">Gestão de Pessoas</div></div></div>
                <div class="happ-dept-item"><div class="happ-dept-icon">📄</div>
                    <div><div class="happ-dept-name">Fiscal</div><div class="happ-dept-desc">Apuração e Obrigações</div></div></div>
                <div class="happ-dept-item"><div class="happ-dept-icon">📈</div>
                    <div><div class="happ-dept-name">Contábil</div><div class="happ-dept-desc">Demonstrativos e Relatórios</div></div></div>
                <div class="happ-dept-item"><div class="happ-dept-icon">⚙️</div>
                    <div><div class="happ-dept-name">Societário</div><div class="happ-dept-desc">Processos e Documentos</div></div></div>
                <div class="happ-dept-item"><div class="happ-dept-icon">☁️</div>
                    <div><div class="happ-dept-name">TI</div><div class="happ-dept-desc">Integrações e Automação</div></div></div>
                <div class="happ-dept-item"><div class="happ-dept-icon">💬</div>
                    <div><div class="happ-dept-name">Atendimento</div><div class="happ-dept-desc">Gestão de atendimento (IA)</div></div></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_meio:
        with st.form("login_form"):
            usuario = st.text_input("Usuário", placeholder="Digite seu usuário")
            senha = st.text_input("Senha", type="password", placeholder="Digite sua senha")
            st.markdown(
                '<div class="happ-remember-row">'
                '<span>☐ Lembrar de mim</span>'
                '<span class="happ-forgot">Esqueceu a senha?</span>'
                '</div>',
                unsafe_allow_html=True,
            )
            entrar = st.form_submit_button("Entrar →", type="primary", use_container_width=True)
        if entrar:
            auth.garantir_bootstrap()
            usuario = usuario.strip()
            dados = auth.autenticar(usuario, senha)
            if not dados:
                st.error("Usuário ou senha inválidos.")
            elif not auth.usuario_esta_ativo(dados):
                st.error("Este usuário está inativo. Fale com o administrador do seu escritório.")
            else:
                token = auth.criar_sessao(usuario)
                auth.registrar_acesso(usuario, dados.get("escritorio_id"), "Login no Hub")
                # limpa qualquer resto de sessao anterior (outro usuario/
                # escritorio) ANTES de popular a nova - ver
                # _resetar_estado_nao_login pro bug que isso evita.
                _resetar_estado_nao_login()
                _popular_sessao(dados, token=token)
                # todo login abre no Início (todos os aplicativos), mesmo que a
                # URL ainda tenha ?tela= da última tela antes do logout. F5 e a
                # reconexão (sem passar por aqui) continuam na tela da URL.
                st.session_state["tela"] = "home"
                st.session_state["home_filtro"] = "todos"
                st.query_params["tela"] = "home"
                _agendar_cookie_sessao("set", token)
                st.rerun()

    with col_dir:
        st.markdown(
            """
            <div class="happ-side-tagline">
                <p>Conectando<br/>pessoas, processos<br/>e resultados.</p>
                <div class="happ-underline"></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(
        """
        <div class="happ-features">
            <div class="happ-feature"><span class="ficon">⚡</span>
                <div><div class="ftitle">Automatize</div><div class="fdesc">tarefas repetitivas</div></div></div>
            <div class="happ-feature"><span class="ficon">🚀</span>
                <div><div class="ftitle">Ganhe tempo</div><div class="fdesc">para o que importa</div></div></div>
            <div class="happ-feature"><span class="ficon">📊</span>
                <div><div class="ftitle">Tenha mais</div><div class="fdesc">produtividade</div></div></div>
        </div>
        <div class="happ-footer">HUB APP&nbsp;&nbsp;|&nbsp;&nbsp;A CONTABILIDADE MAIS INTELIGENTE</div>
        """,
        unsafe_allow_html=True,
    )


def _tela_trocar_senha(obrigatoria: bool) -> None:
    """Tela de troca de senha com a mesma identidade visual do login
    (_estilo_hub_app) - aparece tanto no primeiro acesso (senha
    temporaria, obrigatoria=True) quanto acionada pelo botao "Trocar
    senha" da sidebar (obrigatoria=False, com opcao de cancelar)."""
    _estilo_hub_app()
    subtitulo = (
        "Por segurança, defina uma nova senha antes de continuar "
        "(esta conta ainda está com a senha padrão/temporária)."
        if obrigatoria else
        "Atualize a senha da sua conta."
    )
    st.markdown(
        f"""
        <div class="happ-header">
            <div class="happ-logo-row">
                <div class="happ-logo-icon">🧩</div>
                <div class="happ-logo-text">Hub <span class="happ-app">APP</span></div>
            </div>
            <div class="happ-welcome">🔑 Trocar senha</div>
            <div class="happ-subtitle">{subtitulo}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _esq, meio, _dir = st.columns([1, 1.3, 1])
    with meio:
        with st.form("trocar_senha_form"):
            senha_atual = st.text_input("Senha atual", type="password", placeholder="Digite sua senha atual")
            nova = st.text_input("Nova senha (mín. 6 caracteres)", type="password", placeholder="Digite a nova senha")
            confirmar = st.text_input("Confirmar nova senha", type="password", placeholder="Repita a nova senha")
            enviar = st.form_submit_button("Salvar nova senha →", type="primary", use_container_width=True)
        if enviar:
            usuario = st.session_state["usuario_logado"]
            if not auth.autenticar(usuario, senha_atual):
                st.error("Senha atual incorreta.")
            elif len(nova) < 6:
                st.error("A nova senha precisa ter pelo menos 6 caracteres.")
            elif nova != confirmar:
                st.error("As senhas digitadas não coincidem.")
            else:
                auth.redefinir_senha(usuario, nova, forcar_troca=False)
                st.session_state["deve_trocar_senha"] = False
                st.session_state["mostrar_trocar_senha"] = False
                st.success("Senha atualizada.")
                st.rerun()
        if not obrigatoria and st.button("Cancelar", use_container_width=True):
            st.session_state["mostrar_trocar_senha"] = False
            st.rerun()


def _flash(chave: str, texto: Optional[str] = None) -> None:
    """Guarda uma mensagem de sucesso para sobreviver a um st.rerun()
    (sem isso, a mensagem e substituida pela proxima renderizacao antes do
    usuario conseguir ve-la). Chame com `texto` para guardar, e sem `texto`
    no topo do bloco seguinte para exibir e limpar a mensagem pendente."""
    if texto is not None:
        st.session_state[chave] = texto
        return
    msg = st.session_state.pop(chave, None)
    if msg:
        st.success(msg)


def _tela_gerenciar_escritorios() -> None:
    """Tela dedicada (só super_admin_global) para gerenciar os escritórios
    cadastrados: criar, renomear, ver quantos usuários cada um tem, e
    excluir. Fica separada do painel de usuários porque mexe no tenant em
    si, não em quem tem acesso a ele."""
    _cabecalho_app("🌐", "Gerenciar Escritórios", "Escritórios clientes do Hub, apps liberados e licenças.")
    st.caption("Cada escritório é isolado: usuários de um não enxergam nem gerenciam os de outro.")
    st.divider()

    escritorios = auth.carregar_escritorios()
    usuarios = auth.carregar_usuarios()

    st.subheader("Criar novo escritório")
    _flash("flash_novo_escritorio")
    with st.form("novo_escritorio_form", clear_on_submit=True):
        nome_escritorio = st.text_input("Nome do escritório")
        st.caption("Primeiro usuário desse escritório (será admin_escritorio dele):")
        adm_usuario = st.text_input("Usuário do admin do escritório")
        adm_nome = st.text_input("Nome completo do admin (opcional)")
        adm_senha = st.text_input("Senha inicial (mín. 6 caracteres)", type="password")
        criar = st.form_submit_button("Criar escritório", type="primary")
    if criar:
        if not nome_escritorio.strip() or not adm_usuario.strip():
            st.error("Informe o nome do escritório e o usuário do admin.")
        elif len(adm_senha) < 6:
            st.error("A senha precisa ter pelo menos 6 caracteres.")
        elif adm_usuario.strip() in usuarios:
            st.error("Esse nome de usuário já existe — escolha outro.")
        else:
            novo_eid = auth.criar_escritorio(nome_escritorio.strip())
            auth.criar_ou_atualizar_usuario(
                adm_usuario.strip(), adm_senha, escritorio_id=novo_eid,
                papel=auth.PAPEL_ADMIN_ESCRITORIO, nome=adm_nome.strip(), deve_trocar_senha=True,
            )
            _flash("flash_novo_escritorio",
                   f"✅ Escritório '{nome_escritorio.strip()}' criado com sucesso (id: {novo_eid}), "
                   f"com admin '{adm_usuario.strip()}'.")
            st.rerun()

    st.divider()
    st.subheader(f"Escritórios cadastrados ({len(escritorios)})")
    _flash("flash_escritorio_renomeado")
    _flash("flash_escritorio_removido")

    if not escritorios:
        st.info("Nenhum escritório cadastrado ainda.")
        return

    def _sem_acento_minusculo(texto: str) -> str:
        return "".join(c for c in unicodedata.normalize("NFD", texto or "")
                       if unicodedata.category(c) != "Mn").lower()

    busca_esc = st.text_input("Pesquisar escritório", key="busca_escritorio",
                              placeholder="🔍  Pesquisar escritório pelo nome...", label_visibility="collapsed")
    termo_esc = _sem_acento_minusculo(busca_esc.strip())
    encontrados = [
        (eid, edados) for eid, edados in escritorios.items()
        if not termo_esc or termo_esc in _sem_acento_minusculo(f"{edados.get('nome', '')} {eid}")
    ]
    if termo_esc:
        st.caption(f"{len(encontrados)} de {len(escritorios)} escritório(s)")
        if not encontrados:
            st.info("Nenhum escritório encontrado com esse nome.")
            return

    for eid, edados in sorted(encontrados, key=lambda kv: kv[1].get("nome", kv[0]).lower()):
        usuarios_do = auth.usuarios_do_escritorio(usuarios, eid)
        # mantem o expander aberto entre reruns enquanto os checkboxes de
        # exclusao estiverem marcados - sem isso, cada clique dentro dele
        # fecha o painel de novo (expander sem `expanded` volta a False a
        # cada rerun) e o usuario precisa reabrir a cada passo.
        aberto = bool(
            st.session_state.get(f"forcar_excluir_{eid}") or st.session_state.get(f"confirmar_excluir_{eid}")
        )
        with st.expander(f"🏢 {edados.get('nome', eid)}  ·  {len(usuarios_do)} usuário(s)", expanded=aberto):
            st.caption(f"id: `{eid}` · criado em {edados.get('criado_em', '—')}")

            with st.form(f"renomear_{eid}_form"):
                novo_nome = st.text_input("Nome", value=edados.get("nome", eid), key=f"nome_input_{eid}")
                salvar_nome = st.form_submit_button("Salvar nome")
            if salvar_nome:
                if not novo_nome.strip():
                    st.error("O nome não pode ficar em branco.")
                else:
                    auth.renomear_escritorio(eid, novo_nome.strip())
                    if st.session_state.get("escritorio_id") == eid:
                        st.session_state["escritorio_nome"] = novo_nome.strip()
                    _flash("flash_escritorio_renomeado", f"✅ Escritório renomeado para '{novo_nome.strip()}'.")
                    st.rerun()

            st.markdown("**Aplicativos permitidos**")
            st.caption("Nenhum marcado = sem restrição (vê todos). Isso é o teto: cada usuário do "
                       "escritório pode ainda ser restrito mais em Gerenciar Usuários, mas nunca além disso.")
            _ids_apps = [a["id"] for a in _APPS_HOME]
            _apps_atuais_escritorio = [a for a in edados.get("apps_permitidos") or [] if a in _ids_apps]
            _apps_escolhidos_escritorio = st.multiselect(
                "Apps", options=_ids_apps,
                format_func=lambda aid: next((a["titulo"] for a in _APPS_HOME if a["id"] == aid), aid),
                default=_apps_atuais_escritorio, key=f"apps_escritorio_{eid}", label_visibility="collapsed",
            )
            if st.button("Salvar apps permitidos", key=f"salvar_apps_escritorio_{eid}"):
                auth.definir_apps_escritorio(eid, _apps_escolhidos_escritorio)
                _flash("flash_escritorio_renomeado", "✅ Apps permitidos do escritório atualizados.")
                st.rerun()

            st.markdown("**Licença do script local (ISS Net Online attended)**")
            st.caption("Se desmarcar, o script `attended_worker/issnet_attended.py` recusa a rodar "
                       "pra este escritório na próxima vez que for usado.")
            _liberado_atual = edados.get("issnet_attended_liberado", True)
            _liberado_novo = st.checkbox(
                "Liberado pra usar o script attended", value=_liberado_atual, key=f"licenca_attended_{eid}",
            )
            if _liberado_novo != _liberado_atual:
                auth.definir_issnet_attended_liberado(eid, _liberado_novo)
                _flash(
                    "flash_escritorio_renomeado",
                    "✅ Licença do script attended " + ("liberada." if _liberado_novo else "bloqueada."),
                )
                st.rerun()

            st.markdown("**Usuários deste escritório**")
            if usuarios_do:
                for uname, udados in usuarios_do.items():
                    st.write(f"- **{uname}** — {udados.get('nome', uname)} · {_ROTULO_PAPEL.get(udados.get('papel'), udados.get('papel'))}")
            else:
                st.caption("Nenhum usuário cadastrado neste escritório.")

            st.markdown("**Excluir escritório**")
            forcar = False
            if usuarios_do:
                st.warning(f"Este escritório tem {len(usuarios_do)} usuário(s) cadastrado(s).")
                forcar = st.checkbox(
                    "Excluir também todos os usuários deste escritório", key=f"forcar_excluir_{eid}"
                )
            confirmar = st.checkbox(f"Confirmo que quero excluir \"{edados.get('nome', eid)}\"", key=f"confirmar_excluir_{eid}")
            if st.button("Excluir escritório", key=f"btn_excluir_{eid}", disabled=not confirmar):
                ok, msg = auth.remover_escritorio(eid, forcar=forcar)
                if ok:
                    _flash("flash_escritorio_removido", f"✅ {msg}")
                    st.rerun()
                else:
                    st.error(msg)


_ROTULO_PAPEL = {
    auth.PAPEL_USUARIO: "Usuário",
    auth.PAPEL_ADMIN_ESCRITORIO: "Admin do escritório",
    auth.PAPEL_SUPER_GLOBAL: "Super admin (RedeG7)",
}

_AJUDA_PAPEL = (
    "**Usuário**: faz todas as atividades dos aplicativos liberados, sem ver a área de Administração.  \n"
    "**Admin do escritório**: faz as atividades e gerencia o escritório (usuários, permissões, logs e "
    "configurações/integrações dos aplicativos).  \n"
    "**Super admin (RedeG7)**: acesso a tudo, em todos os escritórios."
)


def _manter_aberto(uname: str) -> None:
    st.session_state[f"aberto_{uname}"] = True


def _tela_gerenciar_usuarios() -> None:
    """Tela dedicada para gerenciar os usuários cadastrados: cadastrar,
    inativar/ativar (bloqueia o login sem apagar o cadastro) e remover
    definitivamente. super_admin_global enxerga e gerencia usuários de
    TODOS os escritórios (escolhendo qual ver); admin_escritorio só
    enxerga/gerencia o próprio (isolamento entre escritórios-cliente)."""
    _cabecalho_app("👥", "Gerenciar Usuários", "Usuários, papéis e aplicativos permitidos (permissões).")
    st.divider()

    eh_global = st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL
    usuarios_todos = auth.carregar_usuarios()
    escritorios = auth.carregar_escritorios()

    if eh_global:
        if not escritorios:
            st.info("Nenhum escritório cadastrado ainda — crie um em "
                     "\"🌐 Gerenciar Escritórios\" antes de cadastrar usuários.")
            return
        escritorio_visto = st.selectbox(
            "Escritório",
            list(escritorios.keys()),
            format_func=lambda eid: escritorios.get(eid, {}).get("nome", eid),
            index=list(escritorios.keys()).index(st.session_state.get("escritorio_id"))
            if st.session_state.get("escritorio_id") in escritorios else 0,
        )
        papeis_disponiveis = [auth.PAPEL_USUARIO, auth.PAPEL_ADMIN_ESCRITORIO, auth.PAPEL_SUPER_GLOBAL]
    else:
        escritorio_visto = st.session_state.get("escritorio_id")
        papeis_disponiveis = [auth.PAPEL_USUARIO, auth.PAPEL_ADMIN_ESCRITORIO]
        st.caption(f"Escritório: **{st.session_state.get('escritorio_nome')}**")

    usuarios_escopo = auth.usuarios_do_escritorio(usuarios_todos, escritorio_visto)

    st.subheader("Cadastrar usuário / redefinir senha")
    _flash("flash_usuario_salvo")
    with st.form("gerenciar_usuario_form", clear_on_submit=True):
        alvo = st.text_input("Usuário (novo ou existente)")
        nome_completo = st.text_input("Nome completo (opcional)")
        papel = st.selectbox("Permissão", papeis_disponiveis, format_func=lambda p: _ROTULO_PAPEL.get(p, p),
                             help=_AJUDA_PAPEL)
        nova_senha = st.text_input("Senha (mín. 6 caracteres)", type="password")
        salvar = st.form_submit_button("Salvar", type="primary")
    if salvar:
        alvo = alvo.strip()
        ja_existe = alvo in usuarios_todos
        if not alvo:
            st.error("Informe o nome de usuário.")
        elif len(nova_senha) < 6:
            st.error("A senha precisa ter pelo menos 6 caracteres.")
        elif ja_existe and not eh_global and usuarios_todos[alvo].get("escritorio_id") != escritorio_visto:
            st.error("Esse usuário pertence a outro escritório — você só gerencia o seu.")
        else:
            auth.criar_ou_atualizar_usuario(
                alvo, nova_senha, escritorio_id=escritorio_visto, papel=papel,
                nome=nome_completo.strip(), deve_trocar_senha=True,
            )
            _flash("flash_usuario_salvo",
                   f"✅ Usuário '{alvo}' salvo com sucesso — vai precisar trocar a senha no próximo login.")
            st.rerun()

    st.divider()
    st.subheader(f"Usuários cadastrados ({len(usuarios_escopo)})")
    _flash("flash_usuario_status")
    _flash("flash_usuario_removido")

    if not usuarios_escopo:
        st.info("Nenhum usuário cadastrado neste escritório ainda.")
        return

    for uname, dados in sorted(usuarios_escopo.items()):
        ativo = auth.usuario_esta_ativo(dados)
        voce = uname == st.session_state.get("usuario_logado")
        status_txt = "🟢 Ativo" if ativo else "🔴 Inativo"
        # mantem aberto entre reruns enquanto houver uma acao pendente
        # marcada neste usuario (mesmo motivo do fix nos escritorios).
        aberto = bool(
            st.session_state.get(f"confirmar_remover_{uname}")
            or st.session_state.get(f"aberto_{uname}")
        )
        papel_txt = _ROTULO_PAPEL.get(dados.get("papel"), dados.get("papel"))
        rotulo = f"{dados.get('nome', uname)} (`{uname}`) · {papel_txt} · {status_txt}"
        with st.expander(rotulo, expanded=aberto):
            st.caption(f"Permissão: {papel_txt}" + (" · (você)" if voce else ""))

            if voce:
                st.caption("Você não pode alterar a própria permissão.")
            elif dados.get("papel") == auth.PAPEL_SUPER_GLOBAL and not eh_global:
                st.caption("Só um super admin pode alterar a permissão deste usuário.")
            else:
                _papel_atual = dados.get("papel")
                _opcoes_papel = list(papeis_disponiveis)
                if _papel_atual not in _opcoes_papel:
                    _opcoes_papel.append(_papel_atual)
                _papel_novo = st.selectbox(
                    "Permissão do usuário", _opcoes_papel, index=_opcoes_papel.index(_papel_atual),
                    format_func=lambda p: _ROTULO_PAPEL.get(p, p), key=f"papel_usuario_{uname}", help=_AJUDA_PAPEL,
                    on_change=_manter_aberto, args=(uname,),
                )
                if st.button("Salvar permissão", key=f"salvar_papel_{uname}", disabled=_papel_novo == _papel_atual):
                    ok, msg = auth.definir_papel_usuario(uname, _papel_novo)
                    if ok:
                        st.session_state[f"aberto_{uname}"] = False
                        _flash("flash_usuario_status", f"✅ {uname}: {msg} Vale a partir do próximo login dele.")
                        st.rerun()
                    else:
                        st.session_state[f"aberto_{uname}"] = True
                        st.error(msg)

            c1, c2 = st.columns(2)
            with c1:
                if ativo:
                    if voce:
                        st.caption("Você não pode inativar a própria conta.")
                    elif st.button("🔴 Inativar", key=f"inativar_{uname}"):
                        ok, msg = auth.definir_status_usuario(uname, ativo=False)
                        if ok:
                            _flash("flash_usuario_status", f"✅ {msg}")
                            st.rerun()
                        else:
                            st.error(msg)
                else:
                    if st.button("🟢 Ativar", key=f"ativar_{uname}", type="primary"):
                        ok, msg = auth.definir_status_usuario(uname, ativo=True)
                        if ok:
                            _flash("flash_usuario_status", f"✅ {msg}")
                            st.rerun()
                        else:
                            st.error(msg)
            with c2:
                if voce:
                    st.caption("Você não pode remover a própria conta.")
                else:
                    confirmar = st.checkbox("Confirmar remoção definitiva", key=f"confirmar_remover_{uname}")
                    if st.button("🗑️ Remover definitivamente", key=f"remover_{uname}", disabled=not confirmar):
                        if auth.remover_usuario(uname):
                            _flash("flash_usuario_removido", f"✅ Usuário '{uname}' removido definitivamente.")
                            st.rerun()
                        else:
                            st.error("Não foi possível remover: precisa sobrar pelo menos 1 admin para este escritório.")

            st.divider()
            st.markdown("**Aplicativos permitidos**")
            _ids_apps_escritorio_do_user = (
                escritorios.get(dados.get("escritorio_id"), {}).get("apps_permitidos")
                or [a["id"] for a in _APPS_HOME]
            )
            st.caption("Nenhum marcado = vê tudo que o escritório permite. As opções aqui já respeitam "
                       "o teto definido em Gerenciar Escritórios.")
            _apps_atuais_user = [a for a in dados.get("apps_permitidos") or [] if a in _ids_apps_escritorio_do_user]
            _apps_escolhidos_user = st.multiselect(
                "Apps", options=_ids_apps_escritorio_do_user,
                format_func=lambda aid: next((a["titulo"] for a in _APPS_HOME if a["id"] == aid), aid),
                default=_apps_atuais_user, key=f"apps_usuario_{uname}", label_visibility="collapsed",
                on_change=_manter_aberto, args=(uname,),
            )
            if st.button("Salvar apps permitidos", key=f"salvar_apps_usuario_{uname}"):
                auth.definir_apps_usuario(uname, _apps_escolhidos_user)
                st.session_state[f"aberto_{uname}"] = False
                _flash("flash_usuario_status", "✅ Apps permitidos do usuário atualizados.")
                st.rerun()

            st.divider()
            st.markdown("**Redefinir senha**")
            with st.form(f"redefinir_senha_{uname}_form", clear_on_submit=True):
                nova_senha_user = st.text_input(
                    "Nova senha (mín. 6 caracteres)", type="password", key=f"nova_senha_{uname}"
                )
                redefinir = st.form_submit_button("🔑 Redefinir senha")
            if redefinir:
                if len(nova_senha_user) < 6:
                    st.error("A senha precisa ter pelo menos 6 caracteres.")
                    st.session_state[f"aberto_{uname}"] = True
                else:
                    auth.redefinir_senha(uname, nova_senha_user, forcar_troca=True)
                    st.session_state[f"aberto_{uname}"] = False
                    _flash("flash_usuario_status",
                           f"✅ Senha de '{uname}' redefinida — vai precisar trocar no próximo login.")
                    st.rerun()


def _tela_historico() -> None:
    """Tela de historico dos lancamentos (conciliacoes) rodados por cada
    usuario - qualquer usuario logado enxerga (inclusive usuario comum),
    sempre restrito ao PROPRIO escritorio (historico.listar ja filtra por
    escritorio_id); so super_admin_global tem o seletor pra escolher
    QUALQUER escritorio, por ser quem administra o hub inteiro."""
    _cabecalho_app("📜", "Histórico de Lançamentos", "Conciliações já geradas pelo escritório.")
    st.divider()

    eh_global = st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL
    if eh_global:
        escritorios = auth.carregar_escritorios()
        if not escritorios:
            st.info("Nenhum escritório cadastrado ainda.")
            return
        escritorio_visto = st.selectbox(
            "Escritório",
            list(escritorios.keys()),
            format_func=lambda eid: escritorios.get(eid, {}).get("nome", eid),
            index=list(escritorios.keys()).index(st.session_state.get("escritorio_id"))
            if st.session_state.get("escritorio_id") in escritorios else 0,
        )
    else:
        escritorio_visto = st.session_state.get("escritorio_id")
        st.caption(f"Escritório: **{st.session_state.get('escritorio_nome')}**")

    registros = historico.listar(escritorio_visto)
    if not registros:
        st.info("Nenhum lançamento registrado ainda neste escritório.")
        return

    st.caption(f"{len(registros)} lançamento(s) mais recente(s) primeiro:")
    for r in registros:
        dt = r["criado_em"]
        empresa = r.get("empresa_nome") or r["empresa_codigo"]
        st.write(
            f"👤 **{r['usuario']}** — Lançamento {empresa} "
            f"dia {dt.strftime('%d/%m/%Y')} hora {dt.strftime('%H:%M')}"
        )


_FUSO_SP = ZoneInfo("America/Sao_Paulo")

# estados que ainda pedem alguém do DP (filtro padrão da tela Admissões)
_ADM_PENDENTES = [
    admissoes.AWAITING_APPROVAL, admissoes.AWAITING_DOCUMENTS, admissoes.BLOCKED,
    admissoes.FAILED, admissoes.QUEUED, admissoes.CLAIMED, admissoes.APPROVED,
]


def _adm_quando(valor) -> str:
    return valor.astimezone(_FUSO_SP).strftime("%d/%m/%Y %H:%M") if valor else "—"


def _adm_rotulo_cliente(lista_clientes: list, codigo: str) -> str:
    return next((f"{c['codigo_dominio']} - {c['nome']}" for c in lista_clientes if c["codigo_dominio"] == codigo), codigo)


_ADM_INTERVALO_S = 10


def _adm_estado(escritorio_id: str) -> dict:
    """Assinatura da lista (id -> situação, última alteração) para saber se algo mudou."""
    return {l["id"]: (l["status"], str(l["atualizado_em"])) for l in admissoes.listar(escritorio_id, limite=200)}


@st.dialog("Admissão aguardando aprovação")
def _adm_dialogo_aprovar(escritorio_id: str, ids: list) -> None:
    linhas = {l["id"]: l for l in admissoes.listar(escritorio_id, [admissoes.AWAITING_APPROVAL])}
    mostradas = [linhas[i] for i in ids if i in linhas]
    if not mostradas:
        st.write("Essa solicitação já foi decidida.")
        return
    st.write("O agente montou a prévia. Confira e aprove para ele preencher no Domínio.")
    for l in mostradas:
        st.markdown(f"**Nº {l['id']}** · {l['cliente_nome'] or l.get('empresa_nome') or l['empresa_ref']}"
                    + (f"  \n{l['resumo']}" if l.get("resumo") else ""))
        if st.button("Abrir para conferir e aprovar", type="primary", key=f"adm_pop_{l['id']}"):
            st.session_state["adm_abrir"] = l["id"]
            st.rerun()


def _adm_vigiar(escritorio_id: str, pode_aprovar: bool) -> None:
    """Atualiza a tela sozinha quando alguma solicitação muda de situação
    (confere a cada _ADM_INTERVALO_S s sem refazer a tela), avisa com um
    toast e abre um pop-up quando chega prévia para aprovar."""
    chave = f"adm_estado_{escritorio_id}"
    avisadas = st.session_state.setdefault("adm_avisadas", set())
    if chave not in st.session_state:
        st.session_state[chave] = _adm_estado(escritorio_id)

    @st.fragment(run_every=_ADM_INTERVALO_S)
    def _vigia() -> None:
        atual = _adm_estado(escritorio_id)
        antes = st.session_state.get(chave, {})
        if atual == antes:
            return
        st.session_state[chave] = atual
        st.session_state["adm_toasts"] = [
            f"Nº {i}: {admissoes.STATUS_ROTULO.get(atual[i][0], atual[i][0])}"
            for i, v in atual.items() if antes.get(i) != v]
        st.rerun()

    _vigia()
    for msg in st.session_state.pop("adm_toasts", []):
        st.toast(msg, icon="🔔")
    if pode_aprovar:
        estado = st.session_state[chave]
        novas = [i for i, (status, _) in estado.items()
                 if status == admissoes.AWAITING_APPROVAL and i not in avisadas]
        if novas:
            avisadas.update(novas)
            _adm_dialogo_aprovar(escritorio_id, novas)


def _tela_admissoes() -> None:
    """Admissões: solicitações que chegam dos canais (Acessórias, ONVIO,
    WhatsApp) pela API (api.py, /api/admissoes/eventos), fila do agente da
    sessão RDS e aprovação do DP. Regras em admissoes.py - a tela só mostra
    e chama as funções de lá. Aprovar/rejeitar: só admin do escritório ou
    super admin, e nunca a conta que montou a prévia. Escritório: cada um só
    vê o próprio; super_admin_global escolhe (mesmo padrão das outras telas)."""
    _cabecalho_app("🧑‍💼", "Admissões",
                   "Solicitações de admissão, fila do agente e aprovação do DP antes de salvar no Domínio.",
                   pai=_PAI_RPA_FOLHA)
    _agente_v = _adm_versao_agente()
    with st.expander(f"Versão {admissoes.VERSAO}" + (f" · agente v{_agente_v}" if _agente_v else "") + " — novidades"):
        for versao, data, itens in admissoes.NOVIDADES:
            st.markdown(f"**{versao}** ({data})" + chr(10) + chr(10).join(f"- {i}" for i in itens))

    papel = st.session_state.get("papel_usuario")
    usuario = st.session_state.get("usuario_logado")
    escritorio_id = st.session_state.get("escritorio_id")
    if papel == auth.PAPEL_SUPER_GLOBAL:
        escritorios = auth.carregar_escritorios()
        ids = list(escritorios.keys())
        escritorio_id = st.selectbox(
            "Escritório", ids, format_func=lambda eid: escritorios.get(eid, {}).get("nome", eid),
            index=ids.index(escritorio_id) if escritorio_id in ids else 0, key="adm_escritorio",
        )
    pode_aprovar = admissoes.pode_aprovar(papel)
    pode_configurar = papel in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO)
    _adm_vigiar(escritorio_id, pode_aprovar)

    contagem = admissoes.contagem_por_status(escritorio_id)
    cols = st.columns(6)
    for col, status in zip(cols, [admissoes.AWAITING_APPROVAL, admissoes.AWAITING_DOCUMENTS,
                                  admissoes.BLOCKED, admissoes.FAILED, admissoes.QUEUED, admissoes.CLAIMED]):
        col.metric(admissoes.STATUS_ROTULO[status], contagem.get(status, 0))

    if pode_configurar:
        # canais, chave e programa do agente ficam em Administração › Integrações (valem para o Hub todo)
        c_txt, c_bt = st.columns([4, 1], vertical_alignment="center")
        c_txt.caption("Integrações (Acessórias, ONVIO, WhatsApp, IA), chave dos canais e programa do agente: "
                      "em Administração › Integrações.")
        c_bt.button("Abrir Integrações", key="adm_ir_integracoes", icon=":material/hub:",
                    on_click=_ir_tela, args=("integracoes",), use_container_width=True)
    aba_lista, aba_nova, aba_empresas = st.tabs(["Solicitações", "Registrar solicitação", "Empresas"])
    lista_clientes = clientes.listar_clientes(escritorio_id)

    with aba_lista:
        abrir = st.session_state.pop("adm_abrir", None)
        if abrir:  # veio do pop-up: limpa os filtros e abre a solicitação
            for k in ("adm_f_status", "adm_f_canal", "adm_f_cliente"):
                st.session_state.pop(k, None)  # volta ao padrão (pendentes, todos, todas)
            st.session_state["adm_escolhida"] = abrir
        f1, f2, f3 = st.columns([2, 1, 1.4])
        filtro_status = f1.multiselect(
            "Situação", list(admissoes.STATUS_ROTULO), default=_ADM_PENDENTES,
            format_func=admissoes.STATUS_ROTULO.get, key="adm_f_status",
        )
        filtro_canal = f2.selectbox(
            "Canal", [""] + list(admissoes.CANAIS),
            format_func=lambda c: admissoes.CANAL_ROTULO.get(c, "Todos"), key="adm_f_canal",
        )
        ids_clientes = [None] + [c["id"] for c in lista_clientes]
        nomes_clientes = {c["id"]: f"{c['codigo_dominio']} - {c['nome']}" for c in lista_clientes}
        filtro_cliente = f3.selectbox(
            "Empresa", ids_clientes, format_func=lambda cid: nomes_clientes.get(cid, "Todas"), key="adm_f_cliente",
        )
        linhas = admissoes.listar(escritorio_id, filtro_status or None, filtro_canal or None, filtro_cliente)
        if not linhas:
            st.info("Nenhuma solicitação com esses filtros.")
        else:
            st.dataframe(
                [{
                    "Nº": l["id"],
                    "Situação": admissoes.STATUS_ROTULO.get(l["status"], l["status"]),
                    "Canal": admissoes.CANAL_ROTULO.get(l["canal"], l["canal"]),
                    "Nº no canal": l["id_externo"],
                    "Assunto": l.get("resumo") or "",
                    "Empresa": l["cliente_nome"] or f"{l.get('empresa_nome') or l['empresa_ref']} (não cadastrada)",
                    "Motivo": l["motivo"] or "",
                    "Atualizada": _adm_quando(l["atualizado_em"]),
                } for l in linhas],
                hide_index=True, use_container_width=True,
            )
            rotulos = {
                l["id"]: f"Nº {l['id']} · {admissoes.STATUS_ROTULO.get(l['status'])} · "
                         f"{l['cliente_nome'] or l.get('empresa_nome') or l['empresa_ref']}"
                for l in linhas
            }
            escolhida = st.selectbox("Abrir solicitação", list(rotulos), format_func=rotulos.get, key="adm_escolhida")
            _detalhe_admissao(escolhida, escritorio_id, usuario, papel, pode_aprovar)

    with aba_nova:
        st.caption("Para pedidos que chegaram por um canal ainda sem integração automática (ex.: WhatsApp). "
                   "Mesma regra dos canais: o mesmo canal com o mesmo número não cria outra solicitação.")
        if not lista_clientes:
            st.info("Cadastre a empresa em Gerenciar Clientes primeiro.")
        else:
            with st.form("adm_nova", clear_on_submit=True):
                n_canal = st.selectbox("Canal", list(admissoes.CANAIS), format_func=admissoes.CANAL_ROTULO.get)
                n_id = st.text_input("Nº no canal (nº da solicitação, protocolo ou id da mensagem)")
                n_empresa = st.selectbox(
                    "Empresa", [c["codigo_dominio"] for c in lista_clientes],
                    format_func=lambda cod: _adm_rotulo_cliente(lista_clientes, cod),
                )
                n_docs = st.text_area(
                    "Referências dos documentos (uma por linha, opcional)",
                    help="Link ou identificador da ficha de admissão e do ASO no canal - não cole dados pessoais aqui.",
                )
                if st.form_submit_button("Registrar", type="primary"):
                    try:
                        linha, dup = admissoes.registrar_manual(
                            escritorio_id, usuario, n_canal, n_id, n_empresa,
                            [d for d in n_docs.splitlines() if d.strip()],
                        )
                    except admissoes.TransicaoInvalida as exc:
                        st.error(str(exc))
                    else:
                        if dup:
                            st.warning(f"Já existia a solicitação Nº {linha['id']} para esse canal e ID.")
                        else:
                            st.success(f"Solicitação Nº {linha['id']} registrada e enviada para a fila do agente.")

    with aba_empresas:
        _adm_empresas(escritorio_id, lista_clientes)



def _ir_tela(tela: str) -> None:
    st.session_state["tela"] = tela


def _tela_integracoes() -> None:
    """Administração › Integrações: acessos aos sistemas de fora (Acessórias,
    ONVIO, WhatsApp, IA), por escritório, usados por todos os módulos do Hub
    (Admissões, Obrigações, Societário...). Também a chave dos canais e o
    programa do agente das Admissões. Só admin do escritório / super admin."""
    _cabecalho_app("🔌", "Integrações",
                   "Acessos ao Acessórias, ONVIO, WhatsApp e IA, usados por todos os módulos do Hub.")
    st.divider()
    usuario = st.session_state.get("usuario_logado")
    escritorio_id = st.session_state.get("escritorio_id")
    if st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL:
        escritorios = auth.carregar_escritorios()
        ids = list(escritorios.keys())
        escritorio_id = st.selectbox(
            "Escritório", ids, format_func=lambda eid: escritorios.get(eid, {}).get("nome", eid),
            index=ids.index(escritorio_id) if escritorio_id in ids else 0, key="int_escritorio",
        )
    else:
        st.caption(f"Escritório: **{st.session_state.get('escritorio_nome')}**")
    st.caption("Uma integração configurada aqui vale para o Hub todo: o token do Acessórias é usado nas "
               "Admissões, no Controle de Obrigações e na busca de empresas do Hub Societário; a chave da "
               "Claude, na leitura das admissões e na revisão de minutas do Hub Societário.")
    _adm_integracoes(escritorio_id, usuario, True)
    st.divider()
    st.markdown("#### Admissões: chave dos canais e programa do agente")
    _adm_chave_canais(escritorio_id, usuario)
    _adm_download_agente()


def _adm_chave_canais(escritorio_id: str, usuario: str) -> None:
    """Chave que os conectores usam para mandar solicitações de admissão
    (só aparece na tela de Integrações, que é só de administrador)."""
    st.markdown("**Chave dos canais**")
    st.caption("Os conectores de Acessórias, ONVIO e WhatsApp enviam as solicitações para "
               "`POST /api/admissoes/eventos` com o cabeçalho `X-API-Key`.")
    info = admissoes.info_chave_canal(escritorio_id)
    if info:
        st.write(f"Chave ativa `{info['prefixo']}…`, gerada por {info['criada_por']} em {_adm_quando(info['criada_em'])}.")
    else:
        st.write("Nenhuma chave gerada - os canais ainda não conseguem enviar solicitações.")
    c1, c2 = st.columns(2)
    if c1.button("Gerar nova chave" if info else "Gerar chave", key="adm_gerar_chave"):
        st.session_state["adm_chave_nova"] = admissoes.gerar_chave_canal(escritorio_id, usuario)
        st.rerun()
    if info and c2.button("Revogar chave", key="adm_revogar_chave"):
        admissoes.revogar_chave_canal(escritorio_id)
        st.session_state.pop("adm_chave_nova", None)
        st.rerun()
    if st.session_state.get("adm_chave_nova"):
        st.warning("Copie agora: a chave não aparece de novo. Gerar outra invalida esta.")
        st.code(st.session_state["adm_chave_nova"], language=None)


def _adm_versao_agente() -> str:
    arq = Path(__file__).parent / "attended_worker" / "VERSION_ADMISSOES"
    return arq.read_text(encoding="utf-8").strip() if arq.exists() else ""


def _adm_download_agente() -> None:
    """Download e instalação do programa do agente (admissoes_agente.exe,
    montado no deploy e servido pela api.py em /api/attended-admissoes/*)."""
    st.markdown("**Programa do agente**")
    st.caption("Instale onde o Domínio é usado: numa sessão RDS do servidor ou num computador local "
               "(escolha na janela do programa, em \"Onde o Domínio está\").")
    c1, c2 = st.columns(2)
    v = _adm_versao_agente()
    c1.link_button(f"⬇ Baixar agente{f' v{v}' if v else ''} (.zip)", "/api/attended-admissoes/download-zip",
                   use_container_width=True)
    c2.link_button(f"Baixar só o .exe{f' v{v}' if v else ''}", "/api/attended-admissoes/download",
                   use_container_width=True)
    with st.expander("Como instalar"):
        st.markdown(
            "1. Em **Gerenciar Usuários**, crie uma conta só para o agente: papel **Usuário**, com o app "
            "**Admissões** liberado. Essa conta não aprova o que ela mesma preparou.\n"
            "2. Na **sessão RDS** (ou no **computador local**) onde o Domínio é usado, baixe o .zip acima e "
            "extraia numa pasta fixa, por exemplo `C:\\AgenteAdmissoes`.\n"
            "3. Abra o `admissoes_agente.exe`. Se o Windows avisar (SmartScreen), clique em **Mais informações › "
            "Executar assim mesmo**.\n"
            "4. Entre com a conta do agente, escolha **Onde o Domínio está** (Sessão RDS ou Este computador), "
            "confira a pasta de trabalho (`C:\\Dominio`) e clique em **Iniciar**.\n"
            "5. Deixe o Domínio aberto no módulo Folha. Na RDS, não minimize nem desconecte a sessão; no "
            "computador local, não bloqueie a tela. O programa se atualiza sozinho quando sai versão nova.\n\n"
            "A leitura dos documentos (formulário ou IA) é escolhida aqui no Hub, em Integrações › **IA**."
        )


def _adm_integracoes(escritorio_id: str, usuario: str, pode_configurar: bool) -> None:
    """Campos de integração de cada canal, por escritório (regras e cifra em
    admissoes_canais.py). Só admin do escritório / super admin altera; os
    tokens nunca voltam para a tela."""
    st.markdown("**Integrações dos canais**")
    st.caption("Cada escritório informa os próprios acessos. Tokens ficam cifrados no Hub e não aparecem de novo.")
    abas = st.tabs([admissoes_canais.ROTULO[c] for c in admissoes_canais.CAMPOS])
    for aba, canal in zip(abas, admissoes_canais.CAMPOS):
        with aba:
            cfg = admissoes_canais.obter_config(escritorio_id, canal)
            disponivel = admissoes_canais.DISPONIVEL[canal]
            if canal == admissoes_canais.IA:
                st.caption("Desligada, o agente monta a prévia com os campos do formulário do Acessórias "
                           "(Nome, CPF, Cargo, Salário...) e o DP confere o ASO nos anexos. Ligada, a IA "
                           "escolhida lê a ficha e o ASO. A troca vale a partir da próxima admissão.")
                if cfg["ativo"]:
                    st.success("Leitura com IA: " + admissoes_canais.CAMPOS[canal][0]["opcoes"].get(
                        cfg["parametros"].get("provedor"), ""))
                else:
                    st.caption("IA desligada: leitura pelo formulário do Acessórias.")
            elif not disponivel:
                st.info("Integração em desenvolvimento: já dá para guardar os dados, "
                        "mas o Hub ainda não busca nada neste canal.")
            elif cfg["ativo"]:
                st.success("Integração ativa.")
            else:
                st.caption("Integração desligada.")
            if cfg["ultima_sinc_em"]:
                texto = f"Última sincronização {_adm_quando(cfg['ultima_sinc_em'])}: {cfg['ultima_sinc_msg'] or ''}"
                (st.caption if cfg["ultima_sinc_ok"] else st.error)(texto)
            if not pode_configurar:
                st.caption("Só administradores do escritório alteram as integrações.")
                continue
            with st.form(f"adm_int_{canal}_{escritorio_id}"):
                valores = {}
                limpar = []
                for campo in admissoes_canais.CAMPOS[canal]:
                    chave = campo["chave"]
                    if campo.get("segredo"):
                        salvo = chave in cfg["segredos_salvos"]
                        valores[chave] = st.text_input(
                            campo["rotulo"] + (" (salvo - deixe em branco para manter)" if salvo else ""),
                            type="password", help=campo.get("ajuda"), key=f"adm_int_{escritorio_id}_{canal}_{chave}",
                        )
                        if salvo and st.checkbox(f"Apagar {campo['rotulo']} salvo", key=f"adm_int_{escritorio_id}_{canal}_{chave}_del"):
                            limpar.append(chave)
                    elif campo.get("opcoes"):
                        opcoes = list(campo["opcoes"])
                        atual = cfg["parametros"].get(chave)
                        valores[chave] = st.selectbox(
                            campo["rotulo"], opcoes, index=opcoes.index(atual) if atual in opcoes else 0,
                            format_func=campo["opcoes"].get, help=campo.get("ajuda"),
                            key=f"adm_int_{escritorio_id}_{canal}_{chave}",
                        )
                    else:
                        valores[chave] = st.text_input(
                            campo["rotulo"], value=str(cfg["parametros"].get(chave, "")),
                            help=campo.get("ajuda"), key=f"adm_int_{escritorio_id}_{canal}_{chave}",
                        )
                ativo = st.checkbox("Ler os documentos com IA" if canal == admissoes_canais.IA else "Integração ativa",
                                    value=cfg["ativo"], disabled=not disponivel,
                                    key=f"adm_int_{escritorio_id}_{canal}_ativo")
                salvar = st.form_submit_button("Salvar", type="primary")
            if salvar:
                try:
                    admissoes_canais.salvar_config(escritorio_id, canal, usuario, ativo, valores, tuple(limpar))
                except admissoes_canais.ConfigInvalida as exc:
                    st.error(str(exc))
                else:
                    st.toast("Integração salva.")
                    st.rerun()
            if canal == admissoes_canais.ACESSORIAS:
                c1, c2 = st.columns(2)
                if c1.button("Testar conexão", key="adm_int_acessorias_testar",
                             disabled=admissoes_canais.CAMPOS[canal][0]["chave"] not in cfg["segredos_salvos"]):
                    try:
                        dptos = admissoes_canais.testar_acessorias(escritorio_id)
                    except admissoes_canais.ErroCanal as exc:
                        st.error(str(exc))
                    else:
                        st.success("Conexão OK. Departamentos no Acessórias: " + (", ".join(dptos) or "nenhum"))
                if c2.button("Sincronizar agora", key="adm_int_acessorias_sinc", disabled=not cfg["ativo"]):
                    try:
                        r = admissoes_canais.sincronizar_acessorias(escritorio_id, autor=usuario)
                    except (admissoes_canais.ErroCanal, admissoes_canais.ConfigInvalida) as exc:
                        st.error(str(exc))
                    else:
                        if r.get("em_andamento"):
                            st.info("Já existe uma sincronização em andamento - tente em instantes.")
                        else:
                            st.toast(f"{r['novas']} solicitação(ões) nova(s) do Acessórias.")
                            st.rerun()
                st.caption("O Hub também busca sozinho a cada poucos minutos enquanto a integração estiver ativa. "
                           "A empresa é encontrada pelo CNPJ cadastrado em Gerenciar Clientes.")
                st.markdown("**Empresas do Acessórias**")
                st.caption("Traz as empresas ativas do Acessórias (razão social e CNPJ) para Gerenciar Clientes, "
                           "para o Hub reconhecer quem abriu cada solicitação e o agente saber qual empresa abrir "
                           "no Domínio. Empresas já cadastradas sem CNPJ e com o mesmo nome ganham o CNPJ.")
                id_codigo = st.checkbox(
                    "O ID da empresa no Acessórias é o mesmo código dela no Domínio",
                    key=f"adm_int_{escritorio_id}_id_codigo",
                    help="Marque só se no Acessórias vocês usam o mesmo número da empresa no Domínio. "
                         "Sem isso, empresas novas não são criadas (o código no Domínio é obrigatório).",
                )
                if st.button("Importar empresas do Acessórias", key="adm_int_acessorias_importar",
                             disabled="token" not in cfg["segredos_salvos"]):
                    try:
                        r = admissoes_canais.importar_empresas_acessorias(escritorio_id, usuario, id_codigo)
                    except admissoes_canais.ErroCanal as exc:
                        st.error(str(exc))
                    else:
                        st.success(
                            f"{r['lidas']} empresa(s) lida(s): {r['criadas']} cadastrada(s), "
                            f"{r['cnpj_preenchido']} ganharam o CNPJ, {r['ja_cadastradas']} já estavam cadastradas."
                            + (f" {r['religadas']} solicitação(ões) bloqueada(s) foram ligadas à empresa." if r["religadas"] else "")
                        )
                        if r["sem_codigo"]:
                            st.warning(f"{r['sem_codigo']} empresa(s) não foram cadastradas por falta do código no "
                                       "Domínio - cadastre em Gerenciar Clientes ou marque a opção acima.")
                        if r["codigo_em_uso"]:
                            st.warning(f"{r['codigo_em_uso']} empresa(s) não foram cadastradas porque o código "
                                       "já é de outra empresa no cadastro.")


def _adm_form_empresa(empresa: dict | None, escritorio_id: str, prefixo: str) -> None:
    """Formulário de cadastro/edição da empresa (mesmo cadastro de Gerenciar
    Clientes). Ao salvar, solicitações bloqueadas por falta da empresa são
    religadas."""
    novo = empresa is None
    with st.form(f"adm_emp_{prefixo}_{escritorio_id}", clear_on_submit=novo):
        nome = st.text_input("Razão social", value="" if novo else empresa["nome"])
        c1, c2 = st.columns(2)
        codigo = c1.text_input("Código no Domínio", value="" if novo else str(empresa["codigo_dominio"]),
                               help="Número da empresa no Domínio - é a empresa que o agente abre para cadastrar.")
        cnpj = c2.text_input("CNPJ/CPF", value="" if novo else (empresa.get("cnpj") or ""),
                             help="É por ele que o Hub reconhece a empresa que abriu a solicitação no Acessórias.")
        enviar = st.form_submit_button("Cadastrar empresa" if novo else "Salvar alterações", type="primary")
    if enviar:
        if not nome.strip() or not codigo.strip():
            st.error("Informe a razão social e o código no Domínio.")
            return
        if novo:
            ok, msg = clientes.criar_cliente(escritorio_id, nome.strip(), codigo.strip(), cnpj)
        else:
            ok, msg = clientes.atualizar_cliente(empresa["id"], escritorio_id, nome.strip(), codigo.strip(), cnpj)
        if not ok:
            st.error(msg)
            return
        religadas = admissoes.religar_empresas(escritorio_id, st.session_state.get("usuario_logado") or "sistema")
        st.toast(msg + (f" {religadas} solicitação(ões) liberada(s)." if religadas else ""))
        st.rerun()


def _adm_empresas(escritorio_id: str, lista: list) -> None:
    """Empresas do escritório (o mesmo cadastro de Gerenciar Clientes), com
    busca e edição - para conferir código no Domínio e CNPJ."""
    st.caption("O mesmo cadastro de Gerenciar Clientes. Para trazer as empresas do Acessórias de uma vez, "
               "use Administração › Integrações › Acessórias › Importar empresas.")
    with st.expander("Cadastrar empresa"):
        _adm_form_empresa(None, escritorio_id, "nova")
    busca = st.text_input("Buscar por nome, código ou CNPJ", key=f"adm_emp_busca_{escritorio_id}")
    termo = busca.strip().casefold()
    termo_dig = clientes.so_digitos(busca)
    achadas = [c for c in lista if not termo or termo in c["nome"].casefold()
               or termo == str(c["codigo_dominio"]).casefold()
               or (termo_dig and termo_dig in (c.get("cnpj") or ""))]
    sem_cnpj = sum(1 for c in lista if not c.get("cnpj"))
    if sem_cnpj:
        st.warning(f"{sem_cnpj} empresa(s) sem CNPJ: solicitações delas vindas do Acessórias não serão reconhecidas.")
    with st.expander(f"Empresas ({len(achadas)} de {len(lista)})", expanded=True):
        st.dataframe(
            [{"Código no Domínio": c["codigo_dominio"], "Razão social": c["nome"], "CNPJ/CPF": c.get("cnpj") or "—"}
             for c in achadas],
            hide_index=True, use_container_width=True,
        )
    if achadas:
        ids = [c["id"] for c in achadas]
        rotulo = {c["id"]: f"{c['codigo_dominio']} - {c['nome']}" for c in achadas}
        escolhida = st.selectbox("Editar empresa", ids, format_func=rotulo.get, key=f"adm_emp_sel_{escritorio_id}")
        _adm_form_empresa(next(c for c in achadas if c["id"] == escolhida), escritorio_id, f"ed{escolhida}")


def _adm_vincular_empresa(a: dict, escritorio_id: str, usuario: str) -> None:
    """Escolher a empresa do cadastro quando o Hub não reconheceu (ou para
    corrigir antes de o agente começar)."""
    lista = clientes.listar_clientes(escritorio_id)
    if not lista:
        st.caption("Cadastre a empresa em Gerenciar Clientes para vincular.")
        return
    ids = [c["id"] for c in lista]
    rotulo = {c["id"]: f"{c['codigo_dominio']} - {c['nome']}" + (f" (CNPJ {c['cnpj']})" if c.get("cnpj") else "")
              for c in lista}
    with st.expander("Vincular empresa" if not a["cliente_id"] else "Trocar empresa", expanded=not a["cliente_id"]):
        escolhido = st.selectbox("Empresa no cadastro (código no Domínio)", ids, format_func=rotulo.get,
                                 index=ids.index(a["cliente_id"]) if a["cliente_id"] in ids else 0,
                                 key=f"adm_vinc_{a['id']}")
        if st.button("Vincular", key=f"adm_vinc_btn_{a['id']}"):
            _adm_acao(lambda: admissoes.vincular_empresa(a["id"], escritorio_id, escolhido, usuario),
                      "Empresa vinculada.")


def _detalhe_admissao(admissao_id: int, escritorio_id: str, usuario: str, papel: str, pode_aprovar: bool) -> None:
    a = admissoes.obter(admissao_id, escritorio_id)
    if not a:
        st.error("Solicitação não encontrada.")
        return
    # hash da prévia mostrada na renderização ANTERIOR: é a que a pessoa viu
    # quando clicou em Aprovar (o clique roda a tela de novo, já com o banco
    # atual) - se a prévia mudou nesse meio tempo, aprovar() recusa
    chave_visto = f"adm_visto_{admissao_id}"
    hash_visto = st.session_state.get(chave_visto)
    st.session_state[chave_visto] = a["previa_hash"]

    with st.container(border=True):
        st.markdown(f"#### Nº {a['id']} · {admissoes.STATUS_ROTULO.get(a['status'], a['status'])}")
        c1, c2, c3 = st.columns(3)
        c1.write(f"**Canal:** {admissoes.CANAL_ROTULO.get(a['canal'], a['canal'])}")
        c1.markdown(f"**Nº no canal:** {a['id_externo']}",
                 help="Número da solicitação no canal de origem (ex.: nº da solicitação no Acessórias). "
                      "É por ele que o Hub sabe que um pedido repetido é o mesmo.")
        if a["cliente_nome"]:
            c2.write(f"**Empresa:** {a['cliente_nome']}")
        else:
            c2.write(f"**Empresa:** {a.get('empresa_nome') or '—'} (não cadastrada)")
        c2.write(f"**Ref. no canal:** {a['empresa_ref']}")
        c2.write(f"**Recebida em:** {_adm_quando(a['criado_em'])}")
        c3.write(f"**Agente:** {a['reservado_por'] or '—'}")
        if a["decidido_por"]:
            c3.write(f"**Decisão:** {a['decidido_por']} em {_adm_quando(a['decidido_em'])}")
        if a.get("resumo"):
            st.write(f"**Assunto no canal:** {a['resumo']}")
        if a["fase"] is None and a["status"] in (admissoes.BLOCKED, admissoes.QUEUED, admissoes.AWAITING_DOCUMENTS):
            _adm_vincular_empresa(a, escritorio_id, usuario)
        if a["cliente_id"]:
            empresa = next((c for c in clientes.listar_clientes(escritorio_id) if c["id"] == a["cliente_id"]), None)
            if empresa:
                with st.expander("Editar cadastro da empresa"):
                    _adm_form_empresa(empresa, escritorio_id, f"det{a['id']}")
        if a["protocolo"]:
            st.success(f"Protocolo: {a['protocolo']}")
        if a["motivo"]:
            st.warning(a["motivo"])
        if a["documentos"]:
            st.write("**Documentos:**")
            for d in a["documentos"]:
                st.write(f"- {d}")

        if a["previa"]:
            st.markdown("**Prévia do cadastro (o que o agente vai salvar no Domínio)**")
            st.dataframe(
                # tudo como texto: coluna com tipos misturados quebra o Arrow do st.dataframe
                [{"Campo": k, "Valor": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}
                 for k, v in a["previa"].items()],
                hide_index=True, use_container_width=True,
            )

        if a["status"] == admissoes.AWAITING_APPROVAL:
            if not pode_aprovar:
                st.info("Aguardando alguém do escritório aprovar ou rejeitar.")
            elif usuario == a["reservado_por"]:
                st.info("Foi esta conta que preparou a prévia - outra pessoa precisa aprovar.")
            else:
                conferi = st.checkbox("Conferi a prévia com a ficha de admissão e o ASO", key=f"adm_conferi_{a['id']}")
                obs = st.text_input("Observação (opcional)", key=f"adm_obs_{a['id']}")
                if st.button("Aprovar e liberar para salvar", type="primary", disabled=not conferi,
                             key=f"adm_ok_{a['id']}"):
                    _adm_acao(lambda: admissoes.aprovar(a["id"], escritorio_id, usuario, papel, hash_visto or "", obs),
                              "Aprovada. O agente salva no Domínio na próxima rodada.")
                motivo = st.text_input("Motivo da rejeição", key=f"adm_rej_{a['id']}")
                if st.button("Rejeitar", key=f"adm_rejeitar_{a['id']}"):
                    _adm_acao(lambda: admissoes.rejeitar(a["id"], escritorio_id, usuario, papel, motivo), "Rejeitada.")
        elif a["status"] == admissoes.APPROVED and pode_aprovar:
            motivo = st.text_input("Motivo para desfazer a aprovação", key=f"adm_desf_{a['id']}")
            if st.button("Desfazer aprovação (rejeitar)", key=f"adm_desfazer_{a['id']}"):
                _adm_acao(lambda: admissoes.rejeitar(a["id"], escritorio_id, usuario, papel, motivo),
                          "Aprovação desfeita.")
        elif a["status"] == admissoes.COMPLETED and pode_aprovar:
            st.caption("Conferiu e não ficou igual? Volte para a fila: o agente monta a prévia de novo "
                       "e ela passa pela aprovação outra vez.")
            motivo = st.text_input("O que não ficou certo?", key=f"adm_reab_{a['id']}")
            if st.button("Voltar para a fila", key=f"adm_reabrir_{a['id']}"):
                _adm_acao(lambda: admissoes.reabrir(a["id"], escritorio_id, usuario, papel, motivo),
                          "Voltou para a fila.")
        if a["status"] in (admissoes.AWAITING_DOCUMENTS, admissoes.BLOCKED, admissoes.FAILED, admissoes.CLAIMED):
            if a["status"] == admissoes.CLAIMED:
                st.caption(f"Se o agente parou (programa fechado, sessão caiu), devolva. Sem resposta, a tarefa volta "
                           f"sozinha: preparo em {admissoes.PRESA_PREPARO_MIN} min, gravação em "
                           f"{admissoes.PRESA_GRAVACAO_MIN} min (vira bloqueada).")
            if a["fase"] == admissoes.FASE_GRAVACAO and a["status"] in (admissoes.BLOCKED, admissoes.FAILED) \
                    and pode_aprovar:
                st.markdown("**Conferiu e salvou no Domínio?**")
                obs_c = st.text_input("Observação / matrícula no Domínio (opcional)", key=f"adm_conc_{a['id']}")
                if st.button("Marcar como concluída", type="primary", key=f"adm_concluir_{a['id']}"):
                    _adm_acao(lambda: admissoes.concluir(a["id"], escritorio_id, usuario, papel, obs_c),
                              "Concluída.")
            if a["fase"] == admissoes.FASE_GRAVACAO:
                destino = "para aprovação de novo"
                st.caption("Falhou ao salvar: confira no Domínio o que já foi gravado antes de aprovar de novo.")
            else:
                destino = "para a fila do agente"
            motivo = st.text_input("O que foi resolvido?", key=f"adm_dev_{a['id']}")
            if st.button(f"Devolver {destino}", key=f"adm_devolver_{a['id']}"):
                _adm_acao(lambda: admissoes.devolver_a_fila(a["id"], escritorio_id, usuario, motivo), "Devolvida.")

        with st.expander("Histórico"):
            for e in admissoes.listar_eventos(a["id"], escritorio_id):
                de = admissoes.STATUS_ROTULO.get(e["de"], e["de"]) if e["de"] else "—"
                para = admissoes.STATUS_ROTULO.get(e["para"], e["para"])
                st.write(f"{_adm_quando(e['quando'])} · {de} → **{para}** · {e['autor']}"
                         + (f" · {e['motivo']}" if e["motivo"] else ""))


def _adm_acao(fn, mensagem: str) -> None:
    try:
        fn()
    except (admissoes.TransicaoInvalida, admissoes.SemPermissao, admissoes.AdmissaoNaoEncontrada) as exc:
        st.error(str(exc))
        return
    st.toast(mensagem)
    st.rerun()


def _tela_gerenciar_clientes() -> None:
    """Tela dedicada para gerenciar os clientes (empresas) cadastrados:
    cadastrar, editar nome/código e remover. Disponível pra qualquer
    usuário logado (é só referência de negócio, não dado sensível) -
    super_admin_global escolhe qual escritório ver; os demais só enxergam
    o próprio. Remoção fica restrita a admin_escritorio/super_admin_global
    pra evitar que alguém apague por engano um código usado por outros."""
    _cabecalho_app("🏢", "Gerenciar Clientes", "Empresas clientes usadas na Conciliação Bancária e nas Admissões.")
    st.divider()

    eh_global = st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL
    pode_remover = True  # remover cliente é atividade: qualquer pessoa do escritório

    if eh_global:
        escritorios = auth.carregar_escritorios()
        if not escritorios:
            st.info("Nenhum escritório cadastrado ainda.")
            return
        escritorio_visto = st.selectbox(
            "Escritório",
            list(escritorios.keys()),
            format_func=lambda eid: escritorios.get(eid, {}).get("nome", eid),
            index=list(escritorios.keys()).index(st.session_state.get("escritorio_id"))
            if st.session_state.get("escritorio_id") in escritorios else 0,
        )
    else:
        escritorio_visto = st.session_state.get("escritorio_id")
        st.caption(f"Escritório: **{st.session_state.get('escritorio_nome')}**")

    st.subheader("Cadastrar cliente")
    _flash("flash_gerenciar_cliente")
    with st.form("gerenciar_cliente_form", clear_on_submit=True):
        novo_nome = st.text_input("Nome do cliente")
        novo_codigo = st.text_input("Código da empresa no Domínio")
        novo_cnpj = st.text_input("CNPJ/CPF (opcional)", help="Usado nas Admissões para reconhecer a empresa "
                                                               "das solicitações que chegam do Acessórias.")
        salvar = st.form_submit_button("Cadastrar", type="primary")
    if salvar:
        if not novo_nome.strip() or not novo_codigo.strip():
            st.error("Informe nome e código da empresa.")
        else:
            ok, msg = clientes.criar_cliente(escritorio_visto, novo_nome.strip(), novo_codigo.strip(), novo_cnpj)
            if ok:
                # solicitações de admissão que esperavam esta empresa voltam para a fila
                admissoes.religar_empresas(escritorio_visto, st.session_state.get("usuario_logado") or "sistema")
                _flash("flash_gerenciar_cliente", f"✅ {msg}")
                st.rerun()
            else:
                st.error(msg)

    st.divider()
    lista = clientes.listar_clientes(escritorio_visto)
    st.subheader(f"Clientes cadastrados ({len(lista)})")

    if not lista:
        st.info("Nenhum cliente cadastrado neste escritório ainda.")
        return

    for c in lista:
        aberto = bool(st.session_state.get(f"aberto_cliente_{c['id']}"))
        with st.expander(f"{c['nome']} — {c['codigo_dominio']}" + (f" — CNPJ {c['cnpj']}" if c.get("cnpj") else ""),
                         expanded=aberto):
            with st.form(f"editar_cliente_{c['id']}_form"):
                nome_edit = st.text_input("Nome", value=c["nome"], key=f"nome_cliente_{c['id']}")
                codigo_edit = st.text_input(
                    "Código da empresa no Domínio", value=c["codigo_dominio"], key=f"codigo_cliente_{c['id']}"
                )
                cnpj_edit = st.text_input("CNPJ/CPF (opcional)", value=c.get("cnpj") or "", key=f"cnpj_cliente_{c['id']}")
                salvar_edit = st.form_submit_button("💾 Salvar alterações")
            if salvar_edit:
                if not nome_edit.strip() or not codigo_edit.strip():
                    st.error("Nome e código não podem ficar em branco.")
                    st.session_state[f"aberto_cliente_{c['id']}"] = True
                else:
                    ok, msg = clientes.atualizar_cliente(
                        c["id"], escritorio_visto, nome_edit.strip(), codigo_edit.strip(), cnpj_edit
                    )
                    if ok:
                        admissoes.religar_empresas(escritorio_visto, st.session_state.get("usuario_logado") or "sistema")
                        _flash("flash_gerenciar_cliente", f"✅ {msg}")
                        st.session_state[f"aberto_cliente_{c['id']}"] = False
                        st.rerun()
                    else:
                        st.error(msg)
                        st.session_state[f"aberto_cliente_{c['id']}"] = True

            if pode_remover:
                confirmar = st.checkbox(
                    "Confirmar remoção definitiva", key=f"confirmar_remover_cliente_{c['id']}"
                )
                if confirmar:
                    st.session_state[f"aberto_cliente_{c['id']}"] = True
                if st.button(
                    "🗑️ Remover definitivamente", key=f"remover_cliente_{c['id']}", disabled=not confirmar,
                ):
                    clientes.remover_cliente(c["id"], escritorio_visto)
                    st.session_state[f"aberto_cliente_{c['id']}"] = False
                    _flash("flash_gerenciar_cliente", f"✅ Cliente '{c['nome']}' removido.")
                    st.rerun()


_CARACTERES_INVALIDOS_PASTA = str.maketrans({c: "_" for c in '/\\:*?"<>|'})


def _contar_arquivos_zip(conteudo: bytes) -> int:
    """Quantos arquivos tem dentro de um .zip de XMLs — usado só pra mostrar
    'quantidade de notas baixadas' na tela, sem abrir/extrair nada."""
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
            return len([n for n in zf.namelist() if not n.endswith("/")])
    except zipfile.BadZipFile:
        return 0


def _nome_pasta_empresa(empresa: dict) -> str:
    """'<código> - <razão social>' (como pede a especificação do issnet) —
    cai só no código quando não há razão social (ex.: issweb não captura)."""
    razao = (empresa.get("razao_social") or "").strip()
    nome = f"{empresa['codigo']} - {razao}" if razao else str(empresa["codigo"])
    return nome.translate(_CARACTERES_INVALIDOS_PASTA)


def _gerar_relatorio_geral(execucao: dict, empresas_exec: list[dict]) -> bytes:
    """Relatorio_Geral_Processamento.xlsx: uma linha por empresa/obrigação
    processada na execução, com status, movimento, quantidade de notas
    baixadas e erro (quando houver) — visão consolidada pra quem só quer
    conferir o lote sem abrir cada PDF/XML."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Processamento"
    ws.append(["Código", "Razão Social", "CNPJ/CPF", "Obrigação", "Status", "Movimento", "Notas (XML)", "Erro"])
    for empresa in empresas_exec:
        qtd_xml = _contar_arquivos_zip(bytes(empresa["xml_zip"])) if empresa.get("xml_zip") else 0
        ws.append([
            empresa["codigo"], empresa.get("razao_social") or "", empresa["cnpj_cpf"],
            empresa["obrigacao"], empresa["status"], empresa.get("movimento") or "",
            qtd_xml, empresa.get("erro") or "",
        ])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _montar_zip_execucao(execucao: dict, empresas_exec: list[dict]) -> bytes:
    """Monta um .zip só com os arquivos já concluídos da execução, uma
    pasta por empresa ('<código> - <razão social>') e dentro dela uma
    subpasta pela competência no formato MMAAAA (ex.: '10/082026/'). PDF e
    XML (quando houver) do mesmo jeito que a tela oferece pra baixar
    individualmente, mais um Relatorio_Geral_Processamento.xlsx na raiz do
    zip com o resumo de todas as empresas da execução (concluídas ou não)."""
    competencia = execucao.get("competencia") or ""
    pasta_competencia = competencia.replace("/", "") if competencia else "sem-competencia"

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for empresa in empresas_exec:
            if empresa["status"] != rpa_core.STATUS_CONCLUIDO:
                continue
            pasta = f"{_nome_pasta_empresa(empresa)}/{pasta_competencia}"
            if empresa.get("pdf"):
                zf.writestr(f"{pasta}/{empresa['pdf_nome']}", bytes(empresa["pdf"]))
            if empresa.get("xml_zip"):
                zf.writestr(f"{pasta}/{empresa['xml_zip_nome']}", bytes(empresa["xml_zip"]))
        zf.writestr("Relatorio_Geral_Processamento.xlsx", _gerar_relatorio_geral(execucao, empresas_exec))
    return buffer.getvalue()


def _interpolar_cor(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def _barra_retencao_arquivos(concluido_em) -> None:
    """Avisa quantos dias faltam até o PDF/XML dessa execução serem
    apagados por retenção (rpa_core.RETENCAO_ARQUIVOS_DIAS dias após
    concluído - ver rpa_core.limpar_arquivos_vencidos, quem apaga de
    fato). Barra que começa verde e vai virando vermelha conforme o
    prazo se aproxima, pra avisar antes do "Baixar tudo" sumir."""
    if not concluido_em:
        return
    total_dias = rpa_core.RETENCAO_ARQUIVOS_DIAS
    agora = datetime.now(timezone.utc)
    if concluido_em.tzinfo is None:
        concluido_em = concluido_em.replace(tzinfo=timezone.utc)
    dias_passados = (agora - concluido_em).total_seconds() / 86400
    fracao = max(0.0, min(1.0, dias_passados / total_dias))
    dias_restantes = max(0, total_dias - int(dias_passados))

    verde, amarelo, vermelho = (34, 197, 94), (234, 179, 8), (239, 68, 68)
    if fracao <= 0.5:
        cor = _interpolar_cor(verde, amarelo, fracao / 0.5)
    else:
        cor = _interpolar_cor(amarelo, vermelho, (fracao - 0.5) / 0.5)

    st.markdown(
        f"""
        <div style="margin:4px 0 10px 0;">
          <div style="font-size:0.8em;color:#666;margin-bottom:2px;">
            🗂️ Arquivos serão apagados em {dias_restantes} dia(s) (retenção de {total_dias} dias)
          </div>
          <div style="background:#e5e7eb;border-radius:6px;height:8px;width:100%;overflow:hidden;">
            <div style="background:rgb{cor};height:100%;width:{fracao * 100:.1f}%;"></div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _tela_rpa_manual(modulo_id: str, modulo_info: dict, escritorio_id: str, usuario: str) -> None:
    """Fluxo de apoio pra rotinas ainda não automatizadas (ver
    modulo_info['automatizado'] em rpa/registry.py): não roda nada
    sozinha - só reaproveita rpa_execucoes/rpa_empresas pra guardar a
    lista de empresas da planilha do mês, com link do portal pra abrir
    numa aba separada, e a pessoa marca cada empresa como feita à mão."""
    if modulo_id == "issnet_rest_dms":
        from rpa.issnet.urls import PORTAL_URLS

        st.markdown("**Script de automação assistida (roda no seu PC)**")
        st.caption(
            "O Cloudflare do portal bloqueia navegador controlado por automação de servidor — "
            "esse programa mecaniza os cliques DEPOIS que você loga manualmente (certificado). "
            "Baixe, extraia e dê duplo clique no .exe: abre uma janela onde você escolhe o "
            "município, faz login no portal e informa a planilha/pasta — sem precisar de terminal."
        )
        # link pra API (endereço fixo) - o arquivo temporário do
        # st.download_button podia expirar ("não estava disponível no site")
        st.link_button("📥 Baixar script de automação (.zip)", "/api/attended/download-zip", type="primary")
        st.caption(
            "O .zip traz um .exe pronto — não precisa instalar Python. O Windows pode avisar "
            "'aplicativo desconhecido' (SmartScreen) por não ter certificado de editor; clique em "
            "'Mais informações' → 'Executar assim mesmo'."
        )

        st.divider()
        st.markdown("**Abrir o portal:**")
        cols_link = st.columns(len(PORTAL_URLS))
        for col, (municipio, url) in zip(cols_link, PORTAL_URLS.items()):
            col.link_button(f"🔗 {municipio.title()}", url, use_container_width=True)

        st.divider()
        st.markdown("**Pasta onde os arquivos são salvos (script attended local)**")
        _escritorio_atual = auth.carregar_escritorios().get(escritorio_id, {})
        with st.form(f"pasta_raiz_{modulo_id}_form"):
            _pasta_raiz = st.text_input(
                "Pasta raiz no PC que roda o script",
                value=_escritorio_atual.get("pasta_raiz_local", ""),
                placeholder=r"C:\Prefeituras",
                help="Dentro dela, cada empresa vira uma pasta com o código (da planilha) e, "
                     "dentro dessa, uma subpasta com a competência (ex.: C:\\Prefeituras\\320\\082026\\).",
            )
            _salvar_pasta = st.form_submit_button("💾 Salvar pasta")
        if _salvar_pasta:
            auth.definir_pasta_raiz_local(escritorio_id, _pasta_raiz)
            _flash("flash_rpa_manual", "✅ Pasta raiz salva.")
            st.rerun()

    st.divider()
    st.subheader("Empresas do mês")
    _periodo_padrao = rpa_registry.preparar_periodo(modulo_id)
    _data_competencia = st.date_input(
        "Competência", value=date(_periodo_padrao["ano"], _periodo_padrao["mes"], 1),
        key=f"competencia_manual_{modulo_id}", format="DD/MM/YYYY",
    )
    competencia_escolhida = f"{_data_competencia.month:02d}/{_data_competencia.year}"

    st.caption("Colunas esperadas: " + " · ".join(modulo_info["colunas_planilha"]))
    st.link_button("📥 Baixar planilha modelo (.xlsx)", f"/api/modelo-planilha/{modulo_id}")
    up_planilha = st.file_uploader(
        "Planilha de empresas (.xlsx)", type=["xlsx"], key=f"up_planilha_manual_{modulo_id}",
    )
    if up_planilha:
        conteudo = up_planilha.getvalue()
        try:
            empresas = rpa_registry.ler_empresas(modulo_id, conteudo)
        except Exception as exc:
            st.error(str(exc))
        else:
            st.success(f"{len(empresas)} empresa(s) encontradas na planilha.")
            if st.button("📋 Criar lista de controle", type="primary"):
                execucao_id = rpa_core.criar_execucao(
                    escritorio_id, modulo_id, conteudo, up_planilha.name, usuario, empresas,
                    competencia_escolhida,
                )
                _flash(
                    "flash_rpa_manual",
                    f"✅ Lista #{execucao_id} criada — {len(empresas)} empresa(s), competência {competencia_escolhida}.",
                )
                st.rerun()

    st.divider()
    _flash("flash_rpa_manual")
    st.subheader("Listas de controle")

    # BOTAO TEMPORARIO DE MANUTENCAO - pedido explicito do usuario pra
    # apagar TODAS as listas (de qualquer escritorio) e reiniciar a
    # numeracao do zero, pra testar se o isolamento por escritorio
    # (listar_execucoes ja filtra por escritorio_id) aparece certo numa
    # lista vazia. So super_admin_global ve, e exige dois cliques
    # (checkbox de confirmacao + botao) pra nao apagar sem querer.
    # REMOVER essa caixa inteira depois de usar uma vez - ver
    # rpa_core.limpar_execucoes_modulo.
    if st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL:
        with st.expander("🛠️ Manutenção (temporário) — apagar TODAS as listas deste módulo"):
            st.warning(
                "Apaga TODAS as execuções/listas do módulo (de QUALQUER escritório, não só o "
                "selecionado) e os PDFs/XMLs junto — irreversível. Só pra reiniciar a numeração "
                "em teste."
            )
            _confirma_limpar = st.checkbox(
                "Confirmo que quero apagar TUDO deste módulo, de todos os escritórios",
                key=f"confirma_limpar_tudo_{modulo_id}",
            )
            if st.button("🗑️ Apagar todas as listas agora", disabled=not _confirma_limpar, key=f"btn_limpar_tudo_{modulo_id}"):
                qtd = rpa_core.limpar_execucoes_modulo(modulo_id)
                _flash("flash_rpa_manual", f"✅ {qtd} lista(s) apagada(s) — numeração reiniciada.")
                st.rerun()

    rpa_core.limpar_arquivos_vencidos()
    execucoes = rpa_core.listar_execucoes(escritorio_id, modulo_id)
    if not execucoes:
        st.info("Nenhuma lista criada ainda para esta rotina.")
        return

    _emoji_status_manual = {
        rpa_core.STATUS_PENDENTE: "⏳ Pendente", rpa_core.STATUS_RODANDO: "🔄 Rodando",
        rpa_core.STATUS_CONCLUIDO: "✅ Feito", rpa_core.STATUS_ERRO: "❌ Erro",
    }
    for execucao in execucoes:
        empresas_exec = rpa_core.listar_empresas(execucao["id"])
        concluidas = sum(1 for e in empresas_exec if e["status"] == rpa_core.STATUS_CONCLUIDO)
        erros = sum(1 for e in empresas_exec if e["status"] == rpa_core.STATUS_ERRO)
        # inclui PENDENTE/RODANDO travado numa execução que já não está
        # mais PENDENTE (processamento interrompido no meio) - essas
        # empresas nunca chegaram a rodar, mas a API do attended só
        # procura execução com status PENDENTE, então ficam invisíveis
        # pra sempre sem reabrir a execução (ver reabrir_execucao_se_incompleta).
        pendencias = sum(1 for e in empresas_exec if e["status"] != rpa_core.STATUS_CONCLUIDO)
        _competencia_exec = f" · competência {execucao['competencia']}" if execucao.get("competencia") else ""
        titulo = (
            f"📋 Lista #{execucao['id']} — {execucao['criado_em']:%d/%m/%Y %H:%M}{_competencia_exec} "
            f"({concluidas}/{len(empresas_exec)} feitas{f', {erros} erro(s)' if erros else ''})"
        )
        with st.expander(titulo):
            st.caption(f"Planilha: {execucao['planilha_nome']} · Enviada por {execucao['criado_por']}")
            if concluidas and execucao.get("concluido_em"):
                _barra_retencao_arquivos(execucao["concluido_em"])
            _cols_acoes_manual = st.columns(2)
            if concluidas:
                _pasta_comp_manual = (execucao.get("competencia") or "sem-competencia").replace("/", "")
                _cols_acoes_manual[0].download_button(
                    "📦 Baixar tudo (.zip)", _montar_zip_execucao(execucao, empresas_exec),
                    file_name=f"{modulo_id} {_pasta_comp_manual}.zip", key=f"zip_manual_{execucao['id']}",
                )
            if pendencias:
                if _cols_acoes_manual[1].button(
                    f"🔁 Reprocessar {pendencias} empresa(s) pendente(s) (via Sincronizar com o Hub)",
                    key=f"reprocessar_manual_{execucao['id']}",
                ):
                    rpa_core.reprocessar_falhas(execucao["id"])
                    rpa_core.reabrir_execucao_se_incompleta(execucao["id"])
                    _flash(
                        "flash_rpa_manual",
                        f"✅ Lista reaberta — rode o script attended de novo (Sincronizar com o "
                        "Hub) que ele processa só quem ainda não terminou.",
                    )
                    st.rerun()
            for empresa in empresas_exec:
                status_atual = empresa["status"]
                feito = status_atual == rpa_core.STATUS_CONCLUIDO
                cols = st.columns([1, 2, 2, 2, 1, 1, 1])
                cols[0].write(empresa["codigo"])
                cols[1].write(empresa["cnpj_cpf"])
                cols[2].write(empresa.get("municipio") or "—")
                cols[3].write(_emoji_status_manual.get(status_atual, status_atual))
                if empresa.get("erro"):
                    cols[3].caption(empresa["erro"][:120])
                if empresa.get("pdf"):
                    cols[4].download_button(
                        "PDF", bytes(empresa["pdf"]), file_name=empresa["pdf_nome"],
                        key=f"pdf_manual_{empresa['id']}",
                    )
                if empresa.get("xml_zip"):
                    cols[5].download_button(
                        "XML", bytes(empresa["xml_zip"]), file_name=empresa["xml_zip_nome"],
                        key=f"xml_manual_{empresa['id']}",
                    )
                if feito:
                    if cols[6].button("↩️", key=f"desfazer_manual_{empresa['id']}", help="Desfazer"):
                        rpa_core.marcar_empresa_status(empresa["id"], rpa_core.STATUS_PENDENTE)
                        st.rerun()
                else:
                    if cols[6].button("✔️", key=f"concluir_manual_{empresa['id']}", help="Marcar como feito"):
                        rpa_core.marcar_empresa_status(empresa["id"], rpa_core.STATUS_CONCLUIDO)
                        st.rerun()
            _conferencia_nfse_adn(escritorio_id, execucao, empresas_exec)


def _conferencia_nfse_adn(escritorio_id: str, execucao: dict, empresas_exec: list[dict]) -> None:
    """Na lista do REST/DMS: totais da NFS-e Nacional (ADN) de cada empresa na
    competência da execução, pra conferir com a DMS da prefeitura. Só aparece
    se o escritório já baixou notas no app NFS-e Nacional (ADN)."""
    competencia = execucao.get("competencia") or ""
    try:
        if not competencia or not nfse_banco.tem_notas(escritorio_id):
            return
        cnpjs = sorted({re.sub(r"\D", "", e.get("cnpj_cpf") or "") for e in empresas_exec})
        resumo = nfse_banco.resumo_por_cnpj(escritorio_id, cnpjs, competencia)
    except Exception:
        return
    st.markdown(f"**Conferência com a NFS-e Nacional (ADN) — {competencia}**")
    def _m(v):
        return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    vistos, linhas = set(), []
    for e in empresas_exec:
        cnpj = re.sub(r"\D", "", e.get("cnpj_cpf") or "")
        if not cnpj or cnpj in vistos:
            continue
        vistos.add(cnpj)
        r = resumo.get(cnpj)
        linhas.append({
            "Código": e["codigo"], "CNPJ": e["cnpj_cpf"],
            "Prestadas (ADN)": r["emitidas"] if r else 0, "Valor prestadas": _m(r["valor_emitidas"]) if r else "—",
            "Tomadas (ADN)": r["recebidas"] if r else 0, "Valor tomadas": _m(r["valor_recebidas"]) if r else "—",
            "Canceladas/substituídas": r["canceladas"] if r else 0,
        })
    st.dataframe(linhas, use_container_width=True, hide_index=True)
    st.caption("Notas baixadas no app 🧾 NFS-e Nacional (ADN). Sem notas = empresa sem NFS-e nacional no mês "
               "ou ainda não sincronizada.")


_STATUS_NFGO = {
    rpa_core.STATUS_PENDENTE: "⏳ Aguardando", rpa_core.STATUS_RODANDO: "🔄 Executando",
    rpa_core.STATUS_ERRO: "❌ Erro",
}


def _status_linha_nfgo(linha: dict | None) -> str:
    if linha is None:
        return "—"
    if linha["status"] == rpa_core.STATUS_CONCLUIDO:
        return "➖ Sem movimento" if linha.get("movimento") == "Sem movimento" else "✅ Concluído"
    return _STATUS_NFGO.get(linha["status"], linha["status"])


def _status_empresa_nfgo(linhas: list[dict]) -> str:
    """Status consolidado da empresa (Entrada + Saída): o pior dos dois."""
    status = [_status_linha_nfgo(l) for l in linhas]
    for rotulo in ("❌ Erro", "🔄 Executando", "⏳ Aguardando"):
        if rotulo in status:
            return rotulo
    if all(s == "➖ Sem movimento" for s in status):
        return "➖ Sem movimento"
    return "✅ Concluído"


def _agrupar_nfgo(empresas_exec: list[dict]) -> list[tuple[dict, dict | None, dict | None]]:
    """[(dados da empresa, linha ENTRADA, linha SAIDA)] na ordem da planilha."""
    grupos: dict = {}
    for e in empresas_exec:
        chave = (e["codigo"], e.get("inscricao_estadual") or "")
        grupo = grupos.setdefault(chave, {"empresa": e, "ENTRADA": None, "SAIDA": None})
        grupo[(e.get("obrigacao") or "").upper()] = e
    return [(g["empresa"], g["ENTRADA"], g["SAIDA"]) for g in grupos.values()]


def _qtd_xml_nfgo(linha: dict | None):
    if linha is None or linha["status"] in (rpa_core.STATUS_PENDENTE, rpa_core.STATUS_RODANDO):
        return None
    return linha.get("qtd_xml") if linha.get("qtd_xml") is not None else (0 if linha.get("movimento") == "Sem movimento" else None)


def _linhas_grade_nfgo(execucao: dict, empresas_exec: list[dict]) -> list[dict]:
    grade = []
    for empresa, entrada, saida in _agrupar_nfgo(empresas_exec):
        qtd_e, qtd_s = _qtd_xml_nfgo(entrada), _qtd_xml_nfgo(saida)
        atualizados = [l["atualizado_em"] for l in (entrada, saida) if l and l.get("atualizado_em")]
        observacoes = [
            f"{tipo}: {l.get('observacao') or l.get('erro')}"
            for tipo, l in (("Entrada", entrada), ("Saída", saida))
            if l and (l.get("observacao") or l.get("erro"))
        ]
        grade.append({
            "Código": empresa["codigo"],
            "Empresa": empresa.get("razao_social") or "",
            "CNPJ": empresa["cnpj_cpf"],
            "IE": empresa.get("inscricao_estadual") or "",
            "Competência": execucao.get("competencia") or "",
            "XML Entrada": qtd_e,
            "SEFAZ Entrada": entrada.get("qtd_notas_portal") if entrada else None,
            "XML Saída": qtd_s,
            "SEFAZ Saída": saida.get("qtd_notas_portal") if saida else None,
            "Total": (qtd_e or 0) + (qtd_s or 0) if qtd_e is not None or qtd_s is not None else None,
            "Status": _status_empresa_nfgo([l for l in (entrada, saida) if l]),
            "Data/Hora": max(atualizados).strftime("%d/%m/%Y %H:%M") if atualizados else "",
            "Observação": " | ".join(observacoes),
        })
    return grade


def _grade_nfgo_tela(execucao: dict, empresas_exec: list[dict]) -> list[dict]:
    """Grade pra tela: tudo como texto e célula vazia em vez de "None"
    (consulta ainda não feita). Texto em todas as colunas evita misturar
    número e texto na mesma coluna. O Excel usa a grade crua (números)."""
    return [{k: ("" if v is None else str(v)) for k, v in linha.items()}
            for linha in _linhas_grade_nfgo(execucao, empresas_exec)]


def _montar_zip_nfgo(execucao: dict, empresas_exec: list[dict]) -> bytes:
    """Mesma estrutura que o worker grava em disco (ver
    rpa/sefazgo_nfe/arquivos.py pasta_relativa): RPA NF GO/<código -
    empresa>/<MMAAAA>/ENTRADA|SAIDA/ com o ZIP de XMLs e o print da
    consulta, mais a planilha-resumo na raiz."""
    competencia = execucao.get("competencia") or ""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for e in empresas_exec:
            tipo = (e.get("obrigacao") or "").upper()
            pasta = nfgo_arquivos.pasta_relativa(e["codigo"], e.get("razao_social") or "", competencia, tipo)
            if e.get("xml_zip"):
                zf.writestr(f"{pasta}/{e['xml_zip_nome']}", bytes(e["xml_zip"]))
            if e.get("evidencia_png"):
                zf.writestr(f"{pasta}/{nfgo_arquivos.nome_evidencia(tipo, competencia)}", bytes(e["evidencia_png"]))

        zf.writestr(
            f"{nfgo_arquivos.PASTA_RAIZ}/Relatorio_RPA_NF_GO_{nfgo_arquivos.competencia_pasta(competencia)}.xlsx",
            _planilha_nfgo(execucao, empresas_exec),
        )
    return buffer.getvalue()


def _planilha_nfgo(execucao: dict, empresas_exec: list[dict]) -> bytes:
    """Excel da execução: aba "Resumo" (a mesma grade da tela, uma linha
    por empresa) e aba "Consultas" (uma linha por Entrada/Saída, com erro e
    data/hora). Cabeçalho destacado, filtro, painel congelado e larguras."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    def _aba(ws, colunas: list, linhas: list[list]) -> None:
        ws.append(colunas)
        for linha in linhas:
            ws.append(linha)
        for celula in ws[1]:
            celula.font = Font(bold=True, color="FFFFFF")
            celula.fill = PatternFill("solid", fgColor="1F6F43")
            celula.alignment = Alignment(vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, coluna in enumerate(colunas, start=1):
            maior = max([len(str(coluna))] + [len(str(l[i - 1])) for l in linhas if l[i - 1] is not None])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, maior + 2), 70)

    # aba Resumo (a primeira/ativa) com os MESMOS cabeçalhos da planilha de
    # envio (Código da Empresa, Razão Social, CNPJ, Inscrição Estadual): o
    # arquivo exportado serve de planilha do mês seguinte - é só subir de
    # novo no Hub (as colunas de resultado a mais são ignoradas na leitura)
    grade = _linhas_grade_nfgo(execucao, empresas_exec)
    nomes_envio = {"Código": "Código da Empresa", "Empresa": "Razão Social", "IE": "Inscrição Estadual"}
    colunas = list(grade[0].keys()) if grade else ["Código", "Empresa", "CNPJ", "IE"]
    _aba(wb.active, [nomes_envio.get(c, c) for c in colunas],
         [[(None if l[c] == "" else l[c]) for c in colunas] for l in grade])  # vazio = célula em branco
    wb.active.title = "Resumo"

    rotulo_status = {"PENDENTE": "Na fila", "RODANDO": "Processando", "CONCLUIDO": "Concluído", "ERRO": "Erro"}
    consultas = []
    for e in sorted(empresas_exec, key=lambda x: (str(x["codigo"]), x.get("obrigacao") or "")):
        consultas.append([
            e["codigo"], e.get("razao_social") or "", e.get("cnpj_cpf") or "", e.get("inscricao_estadual") or "",
            execucao.get("competencia") or "", "Saída" if (e.get("obrigacao") or "").upper() == "SAIDA" else "Entrada",
            rotulo_status.get(e["status"], e["status"]), e.get("movimento") or None,
            e.get("qtd_notas_portal"), e.get("qtd_xml"), e.get("xml_zip_nome") or None,
            e.get("observacao") or None, e.get("erro") or None,
            e["atualizado_em"].strftime("%d/%m/%Y %H:%M") if e.get("atualizado_em") else None,
        ])
    _aba(wb.create_sheet("Consultas"),
         ["Código", "Empresa", "CNPJ", "IE", "Competência", "Tipo", "Status", "Movimento",
          "Qtd SEFAZ", "XML no ZIP", "Arquivo", "Observação", "Erro", "Atualizado em"], consultas)

    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


def _botao_cancelar_execucao(execucao: dict, coluna, prefixo: str) -> None:
    """"⛔ Cancelar processamento": na fila, cancela na hora; rodando, o
    worker para na próxima etapa. O que não terminou vira erro "Cancelado
    pelo usuário" e o botão Reprocessar aparece (ver rpa_core)."""
    if execucao["status"] not in (rpa_core.STATUS_PENDENTE, rpa_core.STATUS_RODANDO):
        return
    if execucao.get("cancelar_solicitado"):
        coluna.caption("⛔ Cancelamento solicitado — o robô para na próxima etapa. Se o programa do PC "
                       "foi fechado ou travou, force o cancelamento:")
        if coluna.button("⛔ Forçar cancelamento", key=f"{prefixo}_forcar_{execucao['id']}"):
            qtd = rpa_core.forcar_cancelamento(execucao["id"], st.session_state.get("escritorio_id"))
            _flash("flash_rpa_hub", f"⛔ Execução cancelada ({qtd} consulta(s) marcadas) — use 🔁 Reprocessar quando quiser.")
            st.rerun()
        return
    if execucao["status"] == rpa_core.STATUS_RODANDO and execucao.get("modulo") in rpa_core.MODULOS_PC:
        contato = rpa_core.ultimo_contato_pc(st.session_state.get("escritorio_id"), execucao["modulo"])
        if contato is None or (contato["segundos"] or 0) > rpa_core.PC_SEM_CONTATO_S:
            coluna.warning("⚠️ O programa do PC parou de responder — se ele foi fechado, clique em "
                           "Cancelar processamento para liberar o Reprocessar.")
    if coluna.button("⛔ Cancelar processamento", key=f"{prefixo}_{execucao['id']}"):
        resultado = rpa_core.solicitar_cancelamento(execucao["id"], st.session_state.get("escritorio_id"))
        if resultado == "cancelada":
            _flash("flash_rpa_hub", "⛔ Execução cancelada — use 🔁 Reprocessar quando quiser rodar de novo.")
        elif resultado == "solicitado":
            _flash("flash_rpa_hub", "⛔ Cancelamento solicitado — o robô para na próxima etapa; depois use 🔁 Reprocessar.")
        st.rerun()


def _expander_execucao_nfgo(execucao: dict, emoji_status: dict) -> None:
    """Execução do RPA NF GO: grade Código | Empresa | CNPJ | IE |
    Competência | XML Entrada | XML Saída | Total | Status | Data/Hora e,
    por empresa, os ZIPs e o print (evidência) de cada consulta."""
    empresas_exec = rpa_core.listar_empresas(execucao["id"])
    concluidas = [e for e in empresas_exec if e["status"] == rpa_core.STATUS_CONCLUIDO]
    erros = sum(1 for e in empresas_exec if e["status"] == rpa_core.STATUS_ERRO)
    total_entrada = sum(e.get("qtd_xml") or 0 for e in empresas_exec if e.get("obrigacao") == "ENTRADA")
    total_saida = sum(e.get("qtd_xml") or 0 for e in empresas_exec if e.get("obrigacao") == "SAIDA")
    _competencia_exec = f" · competência {execucao['competencia']}" if execucao.get("competencia") else ""
    titulo = (
        f"{emoji_status.get(execucao['status'], '•')} Execução #{execucao['id']} — "
        f"{execucao['criado_em']:%d/%m/%Y %H:%M}{_competencia_exec} — "
        f"Entrada: {total_entrada} XMLs | Saída: {total_saida} XMLs | {execucao['status']}"
        f"{f' ({erros} consulta(s) com erro)' if erros else ''}"
    )
    with st.expander(titulo):
        _pasta = f" · Pasta: {execucao['pasta_destino']}" if execucao.get("pasta_destino") else ""
        st.caption(f"Planilha: {execucao['planilha_nome']} · Enviada por {execucao['criado_por']}{_pasta}")
        if concluidas and execucao.get("concluido_em"):
            _barra_retencao_arquivos(execucao["concluido_em"])
        _col_excel, *_cols_acoes = st.columns(4)
        _col_excel.download_button(
            "📊 Exportar Excel",
            _planilha_nfgo(execucao, empresas_exec),
            file_name=f"RPA NF GO {nfgo_arquivos.competencia_pasta(execucao.get('competencia') or '')} "
                      f"- execucao {execucao['id']}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"excel_nfgo_{execucao['id']}",
            help="Aba Resumo com as mesmas colunas da planilha de envio (serve de planilha do mês seguinte) "
                 "e aba Consultas com Entrada/Saída separadas.",
        )
        _botao_cancelar_execucao(execucao, _cols_acoes[2], "cancelar_nfgo")
        if any(e.get("xml_zip") or e.get("evidencia_png") for e in empresas_exec):
            _cols_acoes[0].download_button(
                "📦 Baixar tudo (.zip, uma pasta por empresa/competência/tipo)",
                _montar_zip_nfgo(execucao, empresas_exec),
                file_name=f"RPA NF GO {nfgo_arquivos.competencia_pasta(execucao.get('competencia') or '')}.zip",
                key=f"zip_nfgo_{execucao['id']}",
            )
        if erros:
            if _cols_acoes[1].button(
                f"🔁 Reprocessar {erros} consulta(s) com erro", key=f"reprocessar_nfgo_{execucao['id']}",
            ):
                qtd = rpa_core.reprocessar_falhas(execucao["id"])
                _flash(
                    "flash_rpa_hub",
                    f"✅ {qtd} consulta(s) voltaram para a fila — com o programa RPA NF GO aberto no PC "
                    "(\"Ficar aguardando o Hub\" marcado), começa sozinho em até 30 segundos.",
                )
                st.rerun()

        # sem o "Download as CSV" da barra da grade - o arquivo é o Excel acima
        st.markdown(
            "<style>button[aria-label='Download as CSV'], "
            "[data-testid='stElementToolbarButton'] button[aria-label*='CSV']{display:none !important}</style>",
            unsafe_allow_html=True,
        )
        st.dataframe(_grade_nfgo_tela(execucao, empresas_exec), use_container_width=True, hide_index=True)

        st.markdown("**Arquivos por empresa**")
        for empresa, entrada, saida in _agrupar_nfgo(empresas_exec):
            cols = st.columns([3, 2, 2])
            cols[0].write(nfgo_arquivos.nome_pasta_empresa(empresa["codigo"], empresa.get("razao_social") or ""))
            for col, tipo, linha in ((cols[1], "ENTRADA", entrada), (cols[2], "SAIDA", saida)):
                if linha is None:
                    continue
                col.caption(f"{tipo.title()}: {_status_linha_nfgo(linha)}")
                if linha.get("xml_zip"):
                    col.download_button(
                        f"⬇️ {linha['xml_zip_nome']}", bytes(linha["xml_zip"]), file_name=linha["xml_zip_nome"],
                        key=f"nfgo_zip_{linha['id']}",
                    )
                if linha.get("evidencia_png"):
                    with col.popover("🖼️ Print da consulta"):
                        st.image(bytes(linha["evidencia_png"]))
                if linha["status"] == rpa_core.STATUS_ERRO:
                    col.caption(f"⚠️ {linha.get('erro') or ''}")
                    if linha.get("screenshot_erro"):
                        with col.popover("🖼️ Tela do erro"):
                            st.image(bytes(linha["screenshot_erro"]))
                elif linha.get("observacao"):
                    col.caption(f"⚠️ {linha['observacao']}")


def _resumo_empresas_planilha(empresas: list[dict], eh_nfgo: bool) -> str:
    """'2 empresa(s)' - no RPA NF GO cada empresa vira duas linhas de fila
    (ENTRADA e SAIDA, ver rpa/sefazgo_nfe/planilha.py), então conta só as
    empresas e mostra as consultas à parte, em vez de len(empresas)."""
    if not eh_nfgo:
        return f"{len(empresas)} empresa(s)"
    qtd = len({(e["codigo"], e.get("inscricao_estadual")) for e in empresas})
    return f"{qtd} empresa(s) ({len(empresas)} consultas: Entrada e Saída)"


def _bloco_credenciais_certificado_senha(
    modulo_id: str, modulo_info: dict, escritorio_id: str, usuario: str, com_certificado: bool = True,
) -> dict | None:
    """Credenciais do RPA NF GO: CPF + senha do Acesso Restrito da SEFAZ-GO
    (obrigatório - é o que o formulário de login pede) e o certificado A1
    do escritório (opcional - apresentado no TLS quando o portal pedir, no
    lugar da janela "Selecionar certificado" do navegador). As duas ficam
    cifradas em rpa_credenciais (RPA_ENC_KEY), nunca em código. Retorna os
    metadados da credencial do portal (None = ainda não cadastrada)."""
    sistema_portal = modulo_info["sistema_credencial_portal"]
    sistema_cert = modulo_info["sistema_credencial"]

    st.subheader("Credenciais")
    cred_portal = rpa_core.tem_credencial(escritorio_id, sistema_portal)
    cred_cert = rpa_core.tem_credencial(escritorio_id, sistema_cert)
    col_portal, col_cert = st.columns(2) if com_certificado else (st.container(), None)
    with col_portal:
        if cred_portal:
            st.caption(
                f"✅ Acesso SEFAZ-GO — CPF {cred_portal['cnpj']} · "
                f"atualizado em {cred_portal['atualizado_em']:%d/%m/%Y %H:%M} por {cred_portal['atualizado_por']}"
            )
        else:
            st.caption("⚠️ CPF/senha do Acesso Restrito ainda não cadastrados (obrigatório).")
    if col_cert is not None:
        if cred_cert:
            col_cert.caption(
                f"✅ Certificado — titular {cred_cert['cnpj']} · "
                f"atualizado em {cred_cert['atualizado_em']:%d/%m/%Y %H:%M} por {cred_cert['atualizado_por']}"
            )
        else:
            col_cert.caption("ℹ️ Nenhum certificado cadastrado (opcional — só se o portal pedir).")

    with st.expander("Cadastrar / atualizar acesso SEFAZ-GO (CPF + senha)"):
        with st.form(f"credencial_portal_form_{modulo_id}", clear_on_submit=True):
            cpf_acesso = st.text_input("CPF de acesso (cadastro do escritório)")
            senha_acesso = st.text_input("Senha do Acesso Restrito", type="password")
            salvar_portal = st.form_submit_button("Salvar", type="primary")
        if salvar_portal:
            if not cpf_acesso.strip() or not senha_acesso:
                st.error("Informe CPF e senha.")
            else:
                cpf_limpo = re.sub(r"\D", "", cpf_acesso)
                rpa_core.salvar_credencial(escritorio_id, sistema_portal, cpf_limpo, senha_acesso, usuario)
                _flash("flash_rpa_hub", "✅ Acesso SEFAZ-GO salvo.")
                st.rerun()

    if not com_certificado:
        return cred_portal
    with st.expander("Cadastrar / atualizar certificado digital do escritório (A1)"):
        st.caption(
            "Só certificado A1 (arquivo .pfx/.p12) — A3 (token/cartão) não dá pra usar no "
            "worker do servidor. O robô apresenta este certificado quando o portal pedir, "
            "no lugar da janela de seleção de certificado do navegador."
        )
        with st.form(f"credencial_cert_form_{modulo_id}", clear_on_submit=True):
            titular_cert = st.text_input("CNPJ/CPF do titular do certificado")
            up_certificado = st.file_uploader("Certificado digital A1 (.pfx/.p12)", type=["pfx", "p12"])
            senha_cert = st.text_input("Senha do certificado", type="password")
            salvar_cert = st.form_submit_button("Salvar", type="primary")
        if salvar_cert:
            if not titular_cert.strip() or not up_certificado or not senha_cert:
                st.error("Informe o titular, o arquivo do certificado e a senha.")
            else:
                rpa_core.salvar_credencial_certificado(
                    escritorio_id, sistema_cert, titular_cert.strip(), up_certificado.getvalue(), senha_cert, usuario,
                )
                _flash("flash_rpa_hub", "✅ Certificado salvo.")
                st.rerun()
    return cred_portal


def _bloco_certificado_nfgo(escritorio_id: str, sistema_cert: str, usuario: str) -> None:
    """Certificado que o programa do PC escolhe na janela "Selecionar um
    certificado" do Edge. O que conta é o NOME do titular (empresa ou
    pessoa), igual ao da lista do Edge: o programa marca a linha com esse
    nome e só então clica OK (antes confirmava o 1º da lista, um
    MS-Organization-Access). O .pfx é opcional: serve pra ler o nome exato do
    titular e conferir a senha; fica cifrado aqui e não vai para o PC."""
    cred = rpa_core.tem_credencial(escritorio_id, sistema_cert)
    if cred:
        st.caption(
            f"✅ Certificado escolhido no Edge: **{cred['cnpj']}** · "
            f"atualizado em {cred['atualizado_em']:%d/%m/%Y %H:%M} por {cred['atualizado_por']}"
        )
    else:
        st.caption("ℹ️ Nenhum certificado cadastrado — com mais de um certificado no Windows, o programa "
                   "não escolhe sozinho (usa o do CPF de acesso, se achar).")
    with st.expander("Cadastrar / atualizar certificado (empresa ou titular)"):
        st.caption(
            "Informe o nome da empresa ou do titular do certificado como aparece na lista do Edge "
            "(ex.: EMPRESA EXEMPLO LTDA ou FULANO DE TAL). Se enviar o arquivo .pfx/.p12 com a senha, o nome é lido "
            "do próprio certificado. O certificado precisa estar instalado no Windows do PC."
        )
        with st.form(f"credencial_cert_nfgo_{escritorio_id}", clear_on_submit=True):
            nome_cert = st.text_input("Nome da empresa / titular do certificado")
            up_certificado = st.file_uploader("Certificado digital A1 (.pfx/.p12) — opcional", type=["pfx", "p12"])
            senha_cert = st.text_input("Senha do certificado", type="password")
            salvar_cert = st.form_submit_button("Salvar", type="primary")
        if salvar_cert:
            nome = re.sub(r"\s+", " ", nome_cert or "").strip()
            if up_certificado is not None:
                if not senha_cert:
                    st.error("Informe a senha do certificado.")
                    return
                pfx = up_certificado.getvalue()
                try:
                    titular = rpa_core.titular_do_pfx(pfx, senha_cert)
                except ValueError as exc:
                    st.error(str(exc))
                    return
                # e-CPF/e-CNPJ: "NOME:documento" - na lista do Edge o nome basta
                nome = nome or titular.split(":")[0].strip()
                rpa_core.salvar_credencial_certificado(escritorio_id, sistema_cert, nome, pfx, senha_cert, usuario)
            elif not nome:
                st.error("Informe o nome da empresa/titular ou envie o arquivo do certificado.")
                return
            else:
                rpa_core.atualizar_titular_credencial(escritorio_id, sistema_cert, nome, usuario)
            _flash("flash_rpa_hub", f"✅ Certificado salvo — o programa vai escolher '{nome}' na janela do Edge.")
            st.rerun()


def _planilha_salva_nfgo(escritorio_id: str, modulo_id: str) -> dict | None:
    """"Planilha salva" do escritório: a lista editada no Hub
    (rpa_planilhas_salvas); se ainda não houver, a planilha da execução mais
    recente. {'planilha': bytes, 'planilha_nome', 'quando'}."""
    salva = rpa_core.carregar_planilha_salva(escritorio_id, modulo_id)
    if salva:
        return {"planilha": bytes(salva["planilha"]), "planilha_nome": salva["planilha_nome"],
                "quando": salva["atualizado_em"]}
    ult = next((e for e in rpa_core.listar_execucoes(escritorio_id, modulo_id) if e.get("planilha_original")), None)
    if ult is None:
        return None
    return {"planilha": bytes(ult["planilha_original"]), "planilha_nome": ult.get("planilha_nome") or "",
            "quando": ult.get("criado_em")}


def _linhas_editor_nfgo(df) -> tuple[list[dict], list[str]]:
    """Linhas do editor -> [{executar, codigo, razao_social, cnpj_cpf,
    inscricao_estadual}] + avisos (linha sem Código/IE é ignorada)."""
    linhas, avisos = [], []
    registros = df.to_dict("records") if hasattr(df, "to_dict") else list(df)
    for i, r in enumerate(registros, start=1):
        codigo = str(r.get("Código") or "").strip()
        ie = nfgo_planilha.normalizar_ie(r.get("Inscrição Estadual"))
        if not codigo and not ie and not str(r.get("Empresa") or "").strip():
            continue  # linha nova em branco
        if not codigo or not ie:
            avisos.append(f"linha {i} ({r.get('Empresa') or 'sem nome'}): falta {'Código' if not codigo else 'Inscrição Estadual'}")
            continue
        linhas.append({"executar": bool(r.get("Executar", True)), "codigo": codigo,
                       "razao_social": str(r.get("Empresa") or "").strip(),
                       "cnpj_cpf": str(r.get("CNPJ") or "").strip(), "inscricao_estadual": ie})
    return linhas, avisos


def _bloco_planilha_salva_nfgo(escritorio_id: str, modulo_id: str, usuario: str, competencia: str,
                               pasta_destino: str) -> None:
    """Planilha salva editável: marcar quais empresas executar, excluir
    (selecionar a linha e apagar) e adicionar (linha nova no fim), sem subir
    a planilha de novo. "Salvar lista" grava; "Processar" grava a lista e
    cria a execução só com as marcadas."""
    salva = _planilha_salva_nfgo(escritorio_id, modulo_id)
    if salva is None:
        return
    try:
        empresas = rpa_registry.ler_empresas(modulo_id, salva["planilha"])
    except Exception as exc:
        st.warning(f"A planilha salva ({salva.get('planilha_nome') or 'sem nome'}) não pôde ser lida: {exc}. "
                   "Envie uma planilha nova abaixo.")
        return
    import pandas as pd
    base = pd.DataFrame(
        [{"Executar": True, "Código": e["codigo"], "Empresa": e["razao_social"], "CNPJ": e["cnpj_cpf"],
          "Inscrição Estadual": e["inscricao_estadual"]} for e in empresas if e["obrigacao"] == "SAIDA"],
        columns=["Executar", "Código", "Empresa", "CNPJ", "Inscrição Estadual"],
    )
    versao = st.session_state.get(f"nfgo_lista_versao_{modulo_id}", 0)
    with st.container(border=True):
        quando = salva.get("quando")
        st.markdown(
            f"**📋 Planilha salva:** {salva.get('planilha_nome') or 'planilha'} · {len(base)} empresa(s)"
            + (f" · atualizada em {quando:%d/%m/%Y %H:%M}" if quando else "")
        )
        with st.expander("Ver / editar empresas da planilha salva", expanded=False):
            st.caption("Desmarque **Executar** para deixar a empresa fora do próximo processamento. "
                       "Para **excluir**, selecione a linha (à esquerda) e apague (ícone de lixeira ou Delete). "
                       "Para **adicionar**, use a linha em branco no fim da tabela. "
                       "Clique em **Salvar lista** para guardar as mudanças.")
            # "Marcar/Desmarcar todas" parte da tabela JÁ editada (não perde
            # o que foi adicionado/excluído e ainda não salvo)
            em_edicao = st.session_state.get(f"nfgo_lista_em_edicao_{modulo_id}")
            if em_edicao is not None:
                base = em_edicao
            editado = st.data_editor(
                base, key=f"nfgo_lista_{modulo_id}_{versao}", num_rows="dynamic", hide_index=True,
                use_container_width=True,
                column_config={
                    "Executar": st.column_config.CheckboxColumn("Executar", default=True, width="small"),
                    "Código": st.column_config.TextColumn("Código", required=True),
                    "Inscrição Estadual": st.column_config.TextColumn("Inscrição Estadual", required=True,
                                                                      help="9 dígitos (com ou sem máscara)"),
                },
            )
            col_a, col_b, _ = st.columns([1, 1, 3])
            for col, rotulo, valor in ((col_a, "Marcar todas", True), (col_b, "Desmarcar todas", False)):
                if col.button(rotulo, key=f"nfgo_marcar_{valor}_{modulo_id}_{versao}"):
                    tabela = editado.copy()
                    tabela["Executar"] = valor
                    st.session_state[f"nfgo_lista_em_edicao_{modulo_id}"] = tabela.reset_index(drop=True)
                    st.session_state[f"nfgo_lista_versao_{modulo_id}"] = versao + 1
                    st.rerun()
        linhas, avisos = _linhas_editor_nfgo(editado)
        marcadas = [l for l in linhas if l["executar"]]
        mudou = [(l["codigo"], l["razao_social"], l["cnpj_cpf"], l["inscricao_estadual"]) for l in linhas] != [
            (e["codigo"], e["razao_social"], e["cnpj_cpf"], e["inscricao_estadual"]) for e in empresas
            if e["obrigacao"] == "SAIDA"]
        for aviso in avisos:
            st.warning(f"Ignorada — {aviso}.")
        st.caption(f"{len(marcadas)} de {len(linhas)} empresa(s) marcada(s) para executar"
                   + (" · lista com mudanças ainda não salvas" if mudou else ""))

        def _salvar_lista() -> None:
            rpa_core.salvar_planilha_salva(escritorio_id, modulo_id, nfgo_planilha.gerar_planilha(linhas),
                                           salva.get("planilha_nome") or "planilha.xlsx", usuario)

        ativa = next((e for e in rpa_core.listar_execucoes(escritorio_id, modulo_id)
                      if e["status"] in (rpa_core.STATUS_PENDENTE, rpa_core.STATUS_RODANDO)
                      and (e.get("competencia") or "") == competencia), None)
        if ativa is not None:
            st.caption(f"Já existe a execução #{ativa['id']} da competência {competencia} na fila ou rodando.")
        col_salvar, col_proc = st.columns([1, 2])
        if col_salvar.button("💾 Salvar lista", key=f"nfgo_salvar_lista_{modulo_id}", disabled=not mudou or not linhas):
            _salvar_lista()
            st.session_state.pop(f"nfgo_lista_em_edicao_{modulo_id}", None)
            st.session_state[f"nfgo_lista_versao_{modulo_id}"] = versao + 1
            _flash("flash_rpa_hub", f"✅ Planilha salva atualizada — {len(linhas)} empresa(s).")
            st.rerun()
        if col_proc.button(f"🚀 Processar {competencia} — {len(marcadas)} empresa(s) marcada(s)", type="primary",
                           key=f"processar_salva_{modulo_id}", disabled=ativa is not None or not marcadas):
            if mudou:
                _salvar_lista()  # o que foi adicionado/excluído fica para os próximos meses
            conteudo = nfgo_planilha.gerar_planilha(marcadas)
            fila = rpa_registry.ler_empresas(modulo_id, conteudo)
            execucao_id = rpa_core.criar_execucao(
                escritorio_id, modulo_id, conteudo, salva.get("planilha_nome") or "planilha.xlsx",
                usuario, fila, competencia, pasta_destino=pasta_destino.strip(),
            )
            st.session_state.pop(f"nfgo_lista_em_edicao_{modulo_id}", None)
            st.session_state[f"nfgo_lista_versao_{modulo_id}"] = versao + 1
            _flash("flash_rpa_hub", f"✅ Execução #{execucao_id} criada — competência {competencia}, "
                                    f"{_resumo_empresas_planilha(fila, True)} na fila.")
            st.rerun()


def _bloco_programa_nfgo(escritorio_id: str) -> None:
    """Download do programa do PC do RPA NF GO (attended_worker/gui_nfgo.py):
    a consulta de notas da SEFAZ-GO tem verificação da Cloudflare que não
    passa no navegador do servidor, então quem processa a fila é o Edge do
    escritório. O .exe é montado no deploy (job build-nfgo-exe)."""
    st.subheader("Programa do PC (processa a fila)")
    st.caption(
        "A consulta de notas da SEFAZ-GO só libera no navegador do escritório. Crie a execução "
        "aqui e processe pelo programa RPA NF GO: ele abre o Edge, confirma o certificado do "
        "escritório, faz a nova autenticação com o CPF/senha cadastrados abaixo e preenche a "
        "consulta. Os resultados (quantidades, print e ZIP) voltam para a grade abaixo."
    )
    _pasta_attended = Path(__file__).parent / "attended_worker"
    _exe = _pasta_attended / "dist" / "RPA Fiscal Sefaz GO.exe"
    if not _exe.exists():
        st.warning("O programa ainda não está disponível para download nesta versão do Hub.")
        return
    _contato = rpa_core.ultimo_contato_pc(escritorio_id, "sefazgo_nfe")
    if _contato and _contato["segundos"] is not None and _contato["segundos"] <= 90:
        st.success(f"🟢 Programa aberto no PC e aguardando a fila (último contato há {_contato['segundos']} s).")
    elif _contato:
        st.caption(f"⚪ Programa do PC sem contato desde {_contato['visto_em']:%d/%m/%Y %H:%M} — abra o RPA NF GO no PC para processar a fila.")
    _versao_arq = _pasta_attended / "VERSION_NFGO"
    _versao = _versao_arq.read_text(encoding="utf-8").strip() if _versao_arq.exists() else ""
    # link pra API (endereço fixo, aceita retomar) - não monta 25 MB na
    # memória a cada atualização da tela nem depende do arquivo temporário
    st.link_button(
        f"📥 Baixar programa RPA Fiscal Sefaz GO{f' v{_versao}' if _versao else ''} (.zip)",
        "/api/attended-nfgo/baixar-zip", type="primary",
    )
    st.caption(
        "Extraia e dê duplo clique no .exe (cria o atalho \"RPA Fiscal Sefaz GO\" na Área de Trabalho e, "
        "ao abrir, se atualiza sozinho quando há versão nova). O Windows pode avisar 'aplicativo desconhecido' (SmartScreen): "
        "'Mais informações' → 'Executar assim mesmo'."
    )


def _tela_rpa_hub(modulos: list | None = None, titulo: str = "Hub de RPAs", icone: str = "🤖",
                  subtitulo: str = "Fechamento mensal de REST e DMS no ISS Web.",
                  pai: tuple | None = None) -> None:
    """Hub de RPAs do escritório: cadastro de credenciais de procurador,
    upload de planilha e acompanhamento das execuções, por módulo (ISS Web
    é o primeiro — novos módulos só entram em rpa/registry.py, esta tela
    não muda). O processamento de verdade roda no worker separado
    (rpa_worker.py, container à parte com Playwright) — esta tela só
    enfileira em rpa_execucoes/rpa_empresas e mostra status/resultado.

    modulos: quais módulos esta tela mostra - padrão são os que não têm card
    próprio na home (sem 'app_home' no registry); o RPA NF GO passa só o dele.

    Escritório: qualquer usuário (inclusive comum) só vê/mexe nas
    credenciais, listas e execuções do PRÓPRIO escritório - só
    super_admin_global tem o seletor pra escolher QUALQUER escritório
    (mesmo padrão de _tela_historico/_tela_gerenciar_clientes), pra poder
    dar suporte sem precisar logar como o cliente."""
    _cabecalho_app(icone, titulo, subtitulo, pai=pai)

    eh_global = st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL
    if eh_global:
        escritorios = auth.carregar_escritorios()
        if not escritorios:
            st.info("Nenhum escritório cadastrado ainda.")
            return
        escritorio_id = st.selectbox(
            "Escritório",
            list(escritorios.keys()),
            format_func=lambda eid: escritorios.get(eid, {}).get("nome", eid),
            index=list(escritorios.keys()).index(st.session_state.get("escritorio_id"))
            if st.session_state.get("escritorio_id") in escritorios else 0,
        )
    else:
        escritorio_id = st.session_state.get("escritorio_id")
    usuario = st.session_state.get("usuario_logado")

    if modulos is None:
        modulos = [m for m, info in rpa_registry.MODULOS.items() if not info.get("app_home")]
    if len(modulos) == 1:
        modulo_id = modulos[0]
        st.caption(rpa_registry.MODULOS[modulo_id]["titulo"])
    else:
        modulo_id = st.selectbox(
            "Rotina", modulos,
            format_func=lambda m: rpa_registry.MODULOS[m]["titulo"],
        )
    modulo_info = rpa_registry.MODULOS[modulo_id]
    sistema = modulo_info["sistema_credencial"]

    if not modulo_info.get("automatizado", True):
        _tela_rpa_manual(modulo_id, modulo_info, escritorio_id, usuario)
        return

    _periodo_padrao = rpa_registry.preparar_periodo(modulo_id)
    _data_competencia = st.date_input(
        "Competência a executar", value=date(_periodo_padrao["ano"], _periodo_padrao["mes"], 1),
        key=f"competencia_{modulo_id}", format="DD/MM/YYYY",
        help="Escolha qualquer dia dentro do mês/ano desejado — só o mês e o ano importam, "
             "o dia é ignorado. Vem pré-preenchido com o mês anterior ao de hoje.",
    )
    competencia_escolhida = f"{_data_competencia.month:02d}/{_data_competencia.year}"

    tipo_auth = modulo_info.get("tipo_auth", "senha")
    if modulo_id == "sefazgo_nfe":
        # roda no programa do PC (Edge do escritório, certificado do
        # escritório) - não usa credencial guardada no Hub
        _bloco_programa_nfgo(escritorio_id)
        # CPF + senha do Acesso Restrito: o programa do PC usa na tela
        # "Este módulo requer nova autenticação" (o certificado fica no Windows)
        _bloco_credenciais_certificado_senha(modulo_id, modulo_info, escritorio_id, usuario, com_certificado=False)
        _bloco_certificado_nfgo(escritorio_id, modulo_info["sistema_credencial"], usuario)
        cred = True
    elif tipo_auth == "certificado_senha":
        cred = _bloco_credenciais_certificado_senha(modulo_id, modulo_info, escritorio_id, usuario)
    else:
        st.subheader("Credenciais do procurador")
        cred = rpa_core.tem_credencial(escritorio_id, sistema)
        if cred:
            st.caption(
                f"✅ Cadastrada — CNPJ {cred['cnpj']} · "
                f"atualizado em {cred['atualizado_em']:%d/%m/%Y %H:%M} por {cred['atualizado_por']}"
            )
        else:
            st.caption("⚠️ Nenhuma credencial cadastrada ainda para esta rotina.")

        with st.expander("Cadastrar / atualizar credencial"):
            if tipo_auth == "certificado":
                st.caption(
                    "Só certificado A1 (arquivo .pfx/.p12) — A3 é um token/leitor físico, "
                    "não dá pra usar no worker do servidor. Para A3, feche essa empresa pelo "
                    "navegador da própria máquina onde o leitor está instalado."
                )
                with st.form(f"credencial_form_{modulo_id}", clear_on_submit=True):
                    cnpj_proc = st.text_input("CPF/CNPJ do titular do certificado")
                    up_certificado = st.file_uploader("Certificado digital A1 (.pfx/.p12)", type=["pfx", "p12"])
                    senha_cert = st.text_input("Senha do certificado", type="password")
                    salvar_cred = st.form_submit_button("Salvar", type="primary")
                if salvar_cred:
                    if not cnpj_proc.strip() or not up_certificado or not senha_cert:
                        st.error("Informe CPF/CNPJ, o arquivo do certificado e a senha.")
                    else:
                        rpa_core.salvar_credencial_certificado(
                            escritorio_id, sistema, cnpj_proc.strip(), up_certificado.getvalue(), senha_cert, usuario,
                        )
                        _flash("flash_rpa_hub", "✅ Certificado salvo.")
                        st.rerun()
            else:
                with st.form(f"credencial_form_{modulo_id}", clear_on_submit=True):
                    cnpj_proc = st.text_input("CNPJ do procurador")
                    senha_proc = st.text_input("Senha do procurador", type="password")
                    salvar_cred = st.form_submit_button("Salvar", type="primary")
                if salvar_cred:
                    if not cnpj_proc.strip() or not senha_proc:
                        st.error("Informe CNPJ e senha.")
                    else:
                        rpa_core.salvar_credencial(escritorio_id, sistema, cnpj_proc.strip(), senha_proc, usuario)
                        _flash("flash_rpa_hub", "✅ Credencial salva.")
                        st.rerun()

    st.divider()
    _flash("flash_rpa_hub")

    st.subheader("Nova execução")
    _eh_nfgo = modulo_id == "sefazgo_nfe"
    st.caption("Colunas esperadas: " + " · ".join(modulo_info["colunas_planilha"]))
    # link pra API (endereço fixo) - o arquivo temporário do st.download_button
    # podia expirar entre atualizações da tela ("não estava disponível no site")
    st.link_button("📥 Baixar planilha modelo (.xlsx)", f"/api/modelo-planilha/{modulo_id}")
    if not cred:
        st.info("Cadastre a credencial do procurador acima antes de enviar uma planilha.")
    else:
        pasta_destino = ""
        if _eh_nfgo:
            # vem com a pasta da última execução (o escritório costuma usar sempre a mesma)
            _ultima_pasta = next(
                (e["pasta_destino"] for e in rpa_core.listar_execucoes(escritorio_id, modulo_id) if e.get("pasta_destino")),
                r"C:\RPA NF GO",
            )
            pasta_destino = st.text_input(
                "Pasta de destino dos XMLs",
                value=_ultima_pasta,
                key=f"pasta_destino_{modulo_id}",
                help="Referência da pasta usada no PC do escritório (no programa RPA NF GO você "
                     "escolhe a pasta de verdade). Dentro dela: RPA NF GO / CÓDIGO - EMPRESA / MMAAAA / "
                     "ENTRADA e SAIDA, com ENTRADA_MMAAAA.zip, SAIDA_MMAAAA.zip e o print de cada consulta. "
                     "Os mesmos arquivos também ficam no \"Baixar tudo (.zip)\" abaixo.",
            )
        if _eh_nfgo:
            _bloco_planilha_salva_nfgo(escritorio_id, modulo_id, usuario, competencia_escolhida, pasta_destino)
        up_planilha = st.file_uploader(
            "Planilha de empresas (.xlsx)" if not _eh_nfgo else "Ou envie uma planilha nova (.xlsx) — ela passa a ser a salva",
            type=["xlsx"], key=f"up_planilha_{modulo_id}",
        )
        if up_planilha:
            conteudo = up_planilha.getvalue()
            try:
                empresas = rpa_registry.ler_empresas(modulo_id, conteudo)
            except Exception as exc:
                st.error(str(exc))
            else:
                st.success(_resumo_empresas_planilha(empresas, _eh_nfgo) + " encontrada(s) na planilha para esta rotina.")
                with st.expander("Ver empresas identificadas"):
                    if _eh_nfgo:
                        st.dataframe(
                            [
                                {"Código": e["codigo"], "Empresa": e["razao_social"], "CNPJ": e["cnpj_cpf"],
                                 "Inscrição Estadual": e["inscricao_estadual"]}
                                for e in empresas if e["obrigacao"] == "SAIDA"
                            ],
                            use_container_width=True, hide_index=True,
                        )
                    else:
                        st.dataframe(
                            [
                                {"Código": e["codigo"], "CNPJ/CPF": e["cnpj_cpf"], "Obrigação": e["obrigacao"]}
                                for e in empresas
                            ],
                            use_container_width=True, hide_index=True,
                        )
                if st.button(
                    "🚀 Criar execução (processar no programa do PC)" if _eh_nfgo else "🚀 Iniciar processamento",
                    type="primary",
                ):
                    execucao_id = rpa_core.criar_execucao(
                        escritorio_id, modulo_id, conteudo, up_planilha.name, usuario, empresas,
                        competencia_escolhida, pasta_destino=pasta_destino.strip(),
                    )
                    if _eh_nfgo:  # a planilha enviada passa a ser a planilha salva
                        rpa_core.salvar_planilha_salva(escritorio_id, modulo_id, conteudo, up_planilha.name, usuario)
                    _flash(
                        "flash_rpa_hub",
                        f"✅ Execução #{execucao_id} criada — competência {competencia_escolhida}, "
                        f"{_resumo_empresas_planilha(empresas, _eh_nfgo)} na fila.",
                    )
                    st.rerun()

    st.divider()
    st.subheader("Execuções")
    # lista de execuções num fragmento: o "Atualizar status" (e a
    # atualização automática enquanto há execução ativa) recarrega só esta
    # parte, sem refazer a tela inteira
    _ativa_agora = any(
        e["status"] in (rpa_core.STATUS_PENDENTE, rpa_core.STATUS_RODANDO)
        for e in rpa_core.listar_execucoes(escritorio_id, modulo_id)
    )

    @st.fragment(run_every=15 if _ativa_agora else None)
    def _lista_execucoes() -> None:
        rpa_core.limpar_arquivos_vencidos()
        execucoes = rpa_core.listar_execucoes(escritorio_id, modulo_id)
        _ativa = any(e["status"] in (rpa_core.STATUS_PENDENTE, rpa_core.STATUS_RODANDO) for e in execucoes)
        if not execucoes:
            st.info("Nenhuma execução ainda para esta rotina.")
            return

        # o clique já recarrega só este fragmento (lista de execuções)
        st.button("🔄 Atualizar status", key=f"atualizar_status_{modulo_id}")
        if _ativa:
            st.caption("🔄 Atualizando sozinho a cada 15 segundos enquanto há execução na fila ou rodando.")

        emoji_status = {"PENDENTE": "⏳", "RODANDO": "🔄", "CONCLUIDO": "✅", "ERRO": "❌"}
        if _eh_nfgo:
            for execucao in execucoes:
                _expander_execucao_nfgo(execucao, emoji_status)
            return
        for execucao in execucoes:
            empresas_exec = rpa_core.listar_empresas(execucao["id"])
            concluidas = sum(1 for e in empresas_exec if e["status"] == rpa_core.STATUS_CONCLUIDO)
            erros = sum(1 for e in empresas_exec if e["status"] == rpa_core.STATUS_ERRO)
            _competencia_exec = f" · competência {execucao['competencia']}" if execucao.get("competencia") else ""
            titulo = (
                f"{emoji_status.get(execucao['status'], '•')} Execução #{execucao['id']} — "
                f"{execucao['criado_em']:%d/%m/%Y %H:%M}{_competencia_exec} — {execucao['status']} "
                f"({concluidas}/{len(empresas_exec)} concluídas, {erros} erro(s))"
            )
            with st.expander(titulo):
                st.caption(f"Planilha: {execucao['planilha_nome']} · Enviada por {execucao['criado_por']}")
                if concluidas and execucao.get("concluido_em"):
                    _barra_retencao_arquivos(execucao["concluido_em"])
                _cols_acoes = st.columns(3)
                _botao_cancelar_execucao(execucao, _cols_acoes[2], "cancelar")
                if concluidas:
                    _pasta_competencia_zip = (execucao.get("competencia") or "sem-competencia").replace("/", "")
                    _cols_acoes[0].download_button(
                        "📦 Baixar tudo (.zip, uma pasta por empresa/competência)",
                        _montar_zip_execucao(execucao, empresas_exec),
                        file_name=f"DMS-XML {_pasta_competencia_zip}.zip",
                        key=f"zip_execucao_{execucao['id']}",
                    )
                if erros:
                    if _cols_acoes[1].button(
                        f"🔁 Reprocessar {erros} empresa(s) com erro", key=f"reprocessar_{execucao['id']}",
                    ):
                        qtd = rpa_core.reprocessar_falhas(execucao["id"])
                        _flash("flash_rpa_hub", f"✅ {qtd} empresa(s) voltaram para a fila — o worker processa em instantes.")
                        st.rerun()
                for empresa in empresas_exec:
                    cols = st.columns([1, 2, 1, 1, 2])
                    cols[0].write(empresa["codigo"])
                    cols[1].write(empresa["cnpj_cpf"])
                    cols[2].write(empresa["obrigacao"])
                    cols[3].write(empresa["status"])
                    if empresa["status"] == rpa_core.STATUS_CONCLUIDO and empresa["pdf"]:
                        cols[4].download_button(
                            "⬇️ PDF", bytes(empresa["pdf"]), file_name=empresa["pdf_nome"],
                            key=f"pdf_{empresa['id']}",
                        )
                        if empresa.get("xml_zip"):
                            _qtd_xml = _contar_arquivos_zip(bytes(empresa["xml_zip"]))
                            cols[4].download_button(
                                f"⬇️ XML ({_qtd_xml})", bytes(empresa["xml_zip"]), file_name=empresa["xml_zip_nome"],
                                key=f"xml_{empresa['id']}",
                            )
                    elif empresa["status"] == rpa_core.STATUS_ERRO:
                        cols[4].caption(f"⚠️ {empresa['erro']}")
                        if empresa.get("screenshot_erro"):
                            with cols[4].popover("🖼️ Ver tela do erro"):
                                st.image(bytes(empresa["screenshot_erro"]))
                    else:
                        cols[4].write("—")
                _conferencia_nfse_adn(escritorio_id, execucao, empresas_exec)

    _lista_execucoes()


_APPS_HOME = [
    {
        "id": "conciliacao",
        "icone": "🏦",
        "titulo": "Conciliação Bancária Automática",
        "descricao": "Extrato, fluxo de caixa, razão contábil e balancete com importação do Domínio.",
        "departamento": "Financeiro",
        "tela": "conciliacao",
    },
    {
        "id": "rpa_hub",
        "icone": "🤖",
        "titulo": "RPA — Fechamento REST/DMS",
        "descricao": "Fechamento mensal de REST e DMS no ISS Web.",
        "departamento": "Fiscal",
        "tela": "rpa_hub",
        "grupo": "rpa_fiscal",
    },
    {
        "id": "rpa_folha",
        "icone": "📋",
        "titulo": "RPA — Folha de Pagamento",
        "descricao": "Fechamento da folha no Domínio Folha com automação assistida.",
        "departamento": "Pessoal",
        "tela": None,
        "grupo": "rpa_folha",
    },
    {
        "id": "admissoes",
        "icone": "🧑‍💼",
        "titulo": "Admissões",
        "descricao": "Solicitações de admissão dos canais, fila do agente e aprovação do DP antes de salvar no Domínio.",
        "departamento": "Pessoal",
        "tela": "admissoes",
        "grupo": "rpa_folha",
    },
    {
        "id": "rpa_nfgo",
        "icone": "🧾",
        "titulo": "RPA NF GO",
        "descricao": "Download mensal dos XMLs de NF-e (Entrada e Saída) na SEFAZ-GO.",
        "departamento": "Fiscal",
        "tela": "rpa_nfgo",
        "grupo": "rpa_fiscal",
    },
    {
        "id": "calculadora_rtc",
        "icone": "🧮",
        "titulo": "Calculadora RTC — Regime Regular",
        "descricao": "CBS, IBS e Imposto Seletivo pela calculadora oficial da Receita Federal (LC 214/2025).",
        "departamento": "Fiscal",
        "tela": "calculadora_rtc",
        "grupo": "rpa_fiscal",
    },
    {
        "id": "calculadora_rtc_sn",
        "icone": "🧮",
        "titulo": "Calculadora RTC — Simples Nacional",
        "descricao": "CBS e IBS do optante pelo Simples pela calculadora oficial da Receita Federal (LC 214/2025).",
        "departamento": "Fiscal",
        "tela": "calculadora_rtc_sn",
        "grupo": "rpa_fiscal",
    },
    {
        "id": "nfse_adn",
        "icone": "🧾",
        "titulo": "NFS-e Nacional (ADN)",
        "descricao": "Baixa as NFS-e emitidas e recebidas das empresas no Ambiente de Dados Nacional, com XML, PDF e Excel.",
        "departamento": "Fiscal",
        "tela": "nfse_adn",
        "grupo": "rpa_fiscal",
    },
    {
        "id": "gerador_danfse",
        "icone": "📄",
        "titulo": "Gerador de DANFSe",
        "descricao": "PDF do DANFSe a partir do XML da NFS-e nacional, pelo gerador oficial da Receita Federal.",
        "departamento": "Fiscal",
        "tela": "gerador_danfse",
        "grupo": "rpa_fiscal",
    },
    {
        "id": "obrigacoes",
        "icone": "📊",
        "titulo": "Controle de Obrigações",
        "descricao": "Obrigações concluídas, pendentes, em atraso e enviadas ao cliente, por colaborador e empresa — integrado ao Acessórias.",
        "departamento": "Gestão",
        "tela": "obrigacoes",
    },
    {
        "id": "societario",
        "icone": "🏛️",
        "titulo": "Hub Societário",
        "descricao": "Processos societários, alvarás e licenças: Kanban, andamento, checklist, lembretes e revisão de minutas por IA.",
        "departamento": "Societário",
        "tela": "societario",
    },
    {
        "id": "marketing",
        "icone": "📣",
        "titulo": "Marketing & Comercial",
        "descricao": "CRM, campanhas, contatos, funil, propostas e vendas. Abre em outra aba, já logado.",
        "departamento": "Marketing & Comercial",
        "tela": None,
        # app separado (pasta marketing/, servico "marketing" do
        # docker-compose), no subdominio DOMINIO_MARKETING - o card passa
        # pela API do Hub (/api/sso/marketing, ver api.py), que entra no
        # CRM direto com o usuario ja logado aqui. Sem a variavel, fica
        # "Em breve".
        "url": "/api/sso/marketing" if os.environ.get("DOMINIO_MARKETING") else None,
    },
    {
        "id": "honorarios",
        "icone": "💼",
        "titulo": "Honorários Control",
        "descricao": "Honorários, clientes, cobranças, boletos e NFS-e. Abre em outra aba, já logado.",
        "departamento": "Financeiro",
        "tela": None,
        # app separado (repo RedeG7/honorariocontrol), no dominio
        # DOMINIO_HONORARIOS - entra ja logado via /api/sso/honorarios
        # (api.py), na conta com o mesmo usuario/e-mail do Hub.
        "url": "/api/sso/honorarios" if os.environ.get("DOMINIO_HONORARIOS") else None,
    },
    {
        "id": "inssobras",
        "icone": "🏗️",
        "titulo": "Simulador INSS Obras",
        "descricao": "Simulação de INSS de obras, link público de captação, propostas. Abre em outra aba, já logado.",
        "departamento": "RDO",
        "tela": None,
        # app separado (pasta inss-obras/, servico "inssobras" do
        # docker-compose), no subdominio DOMINIO_INSSOBRAS - entra ja logado
        # via /api/sso/inssobras (api.py).
        "url": "/api/sso/inssobras" if os.environ.get("DOMINIO_INSSOBRAS") else None,
    },
    {
        "id": "rh",
        "icone": "👥",
        "titulo": "RH",
        "descricao": "Colaboradores, férias, ocorrências, avaliações, metas, PDI, pesquisas e métricas. Abre em outra aba, já logado.",
        "departamento": "Pessoal",
        "tela": None,
        # app separado (pasta rh/, servico "rh" do docker-compose), no
        # subdominio DOMINIO_RH - entra ja logado via /api/sso/rh (api.py).
        "url": "/api/sso/rh" if os.environ.get("DOMINIO_RH") else None,
    },
    {
        "id": "dominioia",
        "icone": "🤖",
        "titulo": "Domínio IA",
        "descricao": "Assistente do Domínio Sistemas: tira dúvidas pela documentação e indica as automações do escritório. Abre em outra aba, já logado.",
        "departamento": "Gestão",
        "tela": None,
        # app separado (repo RedeG7/dominio-ia, em /opt/dominio-ia), no
        # subdominio DOMINIO_DOMINIOIA - entra ja logado via
        # /api/sso/dominioia (api.py).
        "url": "/api/sso/dominioia" if os.environ.get("DOMINIO_DOMINIOIA") else None,
    },
    {
        "id": "whatsapp",
        "icone": "💬",
        "titulo": "WhatsApp Disparos",
        "descricao": "Campanhas de WhatsApp a partir de planilha, modelos de mensagem, contatos e conversas. Abre em outra aba, já logado.",
        "departamento": "Marketing & Comercial",
        "tela": None,
        # app separado (pasta whatsapp/, servico "whatsapp" do
        # docker-compose), no subdominio DOMINIO_WHATSAPP - entra ja logado
        # via /api/sso/whatsapp (api.py).
        "url": "/api/sso/whatsapp" if os.environ.get("DOMINIO_WHATSAPP") else None,
    },
    {
        "id": "atendimento",
        "icone": "🎧",
        "titulo": "Atendimento",
        "descricao": "Atendimento aos clientes pelo WhatsApp com assistente de IA, filas por setor, protocolos e relatórios. Abre em outra aba, já logado.",
        "departamento": "Gestão",
        "tela": None,
        # app separado (pasta atendimento/, servico "atendimento" do
        # docker-compose), no subdominio DOMINIO_ATENDIMENTO - entra ja logado
        # via /api/sso/atendimento (api.py).
        "url": "/api/sso/atendimento" if os.environ.get("DOMINIO_ATENDIMENTO") else None,
    },
]


_CARDS_POR_LINHA = 3

# Grupos de apps: na tela inicial aparece UM card por grupo, que abre um menu
# com os apps filhos (os de _APPS_HOME com "grupo": <id>). Um RPA novo do
# Fiscal so precisa de uma entrada em _APPS_HOME com "grupo": "rpa_fiscal"
# (do Pessoal, "grupo": "rpa_folha") -
# a permissao continua por app (o grupo aparece se o usuario tiver ao menos
# um filho liberado).
_GRUPOS_APPS = {
    "rpa_fiscal": {
        "icone": "🧾",
        "titulo": "RPA Fiscal",
        "departamento": "Fiscal",
        "tela": "rpa_fiscal",
        "subtitulo": "Escolha qual automação do Fiscal você quer usar.",
    },
    "rpa_folha": {
        "icone": "📋",
        "titulo": "RPA Folha",
        "departamento": "Pessoal",
        "tela": "rpa_folha",
        "subtitulo": "Escolha qual automação do Pessoal você quer usar.",
    },
}


def _filhos_do_grupo(grupo_id: str, apps_visiveis: list) -> list:
    return [a for a in apps_visiveis if a.get("grupo") == grupo_id]


def _apps_para_home(apps_visiveis: list) -> list:
    """Apps da tela inicial: os sem grupo + um card por grupo que tenha ao
    menos um filho liberado (na posicao do primeiro filho)."""
    saida, vistos = [], set()
    for a in apps_visiveis:
        g = a.get("grupo")
        if not g:
            saida.append(a)
        elif g not in vistos and g in _GRUPOS_APPS:
            vistos.add(g)
            info = _GRUPOS_APPS[g]
            filhos = _filhos_do_grupo(g, apps_visiveis)
            saida.append({
                "id": g, "icone": info["icone"], "titulo": info["titulo"],
                "descricao": " · ".join(f["titulo"].replace("RPA — ", "").replace("RPA ", "") for f in filhos),
                "departamento": info["departamento"], "tela": info["tela"], "eh_grupo": True,
            })
    return saida


def _apps_permitidos_efetivos(escritorio_id: str, usuario: str) -> set:
    """IDs de app (_APPS_HOME) visíveis para este usuário: interseção entre
    o teto do escritório (todos, se ele não restringiu nada) e o refino do
    próprio usuário (todos os do escritório, se ele não restringiu nada) -
    configurado em Gerenciar Escritórios/Usuários. super_admin_global nunca
    é restringido (é quem administra o hub inteiro)."""
    if st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL:
        return {a["id"] for a in _APPS_HOME}

    todos = {a["id"] for a in _APPS_HOME}
    escritorio = auth.carregar_escritorios().get(escritorio_id, {})
    apps_escritorio = set(escritorio.get("apps_permitidos") or todos) & todos

    usuarios = auth.carregar_usuarios()
    apps_usuario = set(usuarios.get(usuario, {}).get("apps_permitidos") or apps_escritorio)

    return apps_escritorio & apps_usuario


# Departamentos dos apps (chip colorido no card, filtro "Todos os
# departamentos" e contador na faixa de numeros da tela inicial).
_DEPARTAMENTOS = {
    "Financeiro": {"icone": "💲", "cor": "#3b82f6"},
    "Fiscal": {"icone": "🧾", "cor": "#a855f7"},
    "Pessoal": {"icone": "👥", "cor": "#f97316"},
    # "chip": rotulo curto no card (o nome inteiro vai no filtro de departamentos)
    "Marketing & Comercial": {"icone": "📣", "cor": "#ec4899", "chip": "Comercial"},
    "RDO": {"icone": "🏗️", "cor": "#f59e0b"},
    "Gestão": {"icone": "📊", "cor": "#14b8a6"},
    "Societário": {"icone": "🏛️", "cor": "#eab308"},
}
_FILTRO_TODOS_DEPTOS = "Todos os departamentos"

_PAPEL_ROTULO = {
    auth.PAPEL_SUPER_GLOBAL: "Super administrador",
    auth.PAPEL_ADMIN_ESCRITORIO: "Administrador do escritório",
    auth.PAPEL_USUARIO: "Usuário",
}


def _app_disponivel(app: dict) -> bool:
    return bool(app.get("tela") or app.get("url"))


def _estilo_home() -> None:
    """Visual da tela inicial (mesma identidade da tela de login: fundo
    escuro, verde em degrade, quebra-cabeca). Os seletores st-key-* pegam
    os elementos pelo `key=` dado no Python (Streamlit >= 1.39)."""
    st.markdown(
        """
        <style>
        header[data-testid="stHeader"] {background:transparent;}
        footer {visibility:hidden; height:0;}
        .block-container {padding-top:2.2rem !important; padding-bottom:1rem !important; max-width:1400px !important;}
        .stApp {
            background:
                radial-gradient(1100px 600px at 85% -10%, rgba(34,224,138,0.14), transparent 60%),
                radial-gradient(900px 500px at -10% 110%, rgba(34,224,138,0.08), transparent 60%),
                linear-gradient(160deg, #070b14 0%, #0b1220 55%, #060a12 100%);
        }
        .hh-decor {position:fixed; inset:0; z-index:0; overflow:hidden; pointer-events:none;}
        .hh-decor .puzzle {
            position:absolute; top:10px; right:12%; font-size:340px; line-height:1; opacity:0.08;
            transform:rotate(12deg); filter:hue-rotate(70deg) saturate(1.6) grayscale(0.2);
        }
        .hh-decor svg {position:absolute; left:0; bottom:-30px; width:100%; opacity:0.5;}
        [data-testid="stMainBlockContainer"] > div {position:relative; z-index:1;}

        /* ---- sidebar ---- */
        section[data-testid="stSidebar"] {background:#0a101c; border-right:1px solid rgba(255,255,255,0.06);}
        .hh-brand {display:flex; align-items:center; gap:10px; margin:-8px 0 18px 4px;}
        .hh-brand .ic {font-size:34px; filter:hue-rotate(70deg) saturate(1.6) brightness(1.15) drop-shadow(0 0 10px rgba(34,224,138,.45));}
        .hh-brand .tx {font-size:28px; font-weight:800; color:#f5f7fa; letter-spacing:-0.5px;}
        .hh-brand .tx span {background:linear-gradient(90deg,#22e08a,#a8e63d); -webkit-background-clip:text; background-clip:text; color:transparent;}
        .hh-sep {border-top:1px solid rgba(255,255,255,0.07); margin:10px 0 12px;}
        .hh-sec {font-size:11px; letter-spacing:1.5px; color:#5b6a82; text-transform:uppercase; margin:2px 0 6px 6px;}
        [class*="st-key-nav_"] button {
            justify-content:flex-start !important; border:none !important; background:transparent !important;
            color:#c3cddd !important; padding:0.55rem 0.8rem !important; border-radius:10px !important;
        }
        [class*="st-key-nav_"] button > div {justify-content:flex-start !important; width:100%;}
        [class*="st-key-nav_"] button > div > span {gap:12px;}
        [class*="st-key-nav_"] button:hover {background:rgba(255,255,255,0.05) !important; color:#fff !important;}
        [class*="st-key-nav_"] button[kind="primary"] {
            background:linear-gradient(90deg,rgba(34,224,138,0.28),rgba(34,224,138,0.10)) !important;
            border:1px solid rgba(34,224,138,0.35) !important; color:#fff !important; font-weight:700 !important;
        }
        .st-key-nav_sair button {color:#f87171 !important;}

        /* ---- topo ---- */
        .hh-user {display:flex; align-items:center; justify-content:flex-end; gap:10px;}
        .hh-avatar {width:40px; height:40px; border-radius:50%; background:#0f766e; color:#e6fffa; font-weight:700;
            display:flex; align-items:center; justify-content:center; font-size:14px;}
        .hh-user .n {font-weight:700; color:#f5f7fa; font-size:14px; line-height:1.1;}
        .hh-user .p {font-size:12px; color:#93a1b7;}
        .hh-hello {font-size:38px; font-weight:800; color:#f5f7fa; margin:0; line-height:1.15;}
        .hh-hello span {background:linear-gradient(90deg,#22e08a,#a8e63d); -webkit-background-clip:text; background-clip:text; color:transparent;}
        .hh-welcome {font-size:19px; font-weight:700; color:#f5f7fa; margin-top:6px;}
        .hh-welcome span {color:#22e08a;}
        .hh-sub {color:#93a1b7; font-size:15px; margin-top:2px;}
        .hh-office {margin-top:14px; font-weight:700; color:#e6edf6; font-size:14.5px;}
        .hh-tagline {padding-top:18px;}
        .hh-tagline p {font-style:italic; font-size:21px; line-height:1.35; color:#dfe6ef; margin:0 0 12px;}
        .hh-underline {width:70px; height:4px; border-radius:4px; background:linear-gradient(90deg,#22e08a,#a8e63d);}

        /* ---- numeros ---- */
        .hh-stats {display:grid; grid-template-columns:repeat(3,1fr); gap:18px; margin:26px 0 30px;}
        .hh-stat {display:flex; align-items:center; gap:18px; padding:20px 22px; border-radius:16px;
            background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.09);}
        .hh-stat .bub {width:62px; height:62px; border-radius:50%; flex:none; display:flex; align-items:center; justify-content:center; font-size:26px;}
        .hh-stat .big {font-size:32px; font-weight:800; color:#f5f7fa; line-height:1;}
        .hh-stat .lbl {font-size:15px; color:#dfe6ef; margin-left:8px;}
        .hh-stat .dsc {font-size:13px; color:#93a1b7; margin-top:6px;}
        .hh-stat .deco {margin-left:auto; font-size:26px; opacity:.55;}
        @media (max-width: 900px) {.hh-stats {grid-template-columns:1fr;}}

        /* ---- secao de apps ---- */
        .hh-sect-title {font-size:22px; font-weight:800; color:#f5f7fa;}
        .hh-sect-sub {font-size:13.5px; color:#93a1b7;}
        [class*="st-key-hcard_"] {
            background:rgba(255,255,255,0.03) !important; border:1px solid rgba(255,255,255,0.09) !important;
            border-radius:16px !important; padding:16px 18px 14px !important;
        }
        .hh-card-head {display:flex; gap:14px; align-items:flex-start; min-height:104px;}
        .hh-tile {width:62px; height:62px; border-radius:14px; flex:none; display:flex; align-items:center; justify-content:center; font-size:30px;}
        .hh-card-title {display:flex; justify-content:space-between; gap:8px; align-items:flex-start;}
        .hh-card-title b {color:#f5f7fa; font-size:15.5px;}
        .hh-badge {font-size:11.5px; padding:3px 9px; border-radius:20px; white-space:nowrap; font-weight:600;}
        .hh-badge.ok {background:rgba(34,224,138,0.12); color:#4ade80; border:1px solid rgba(34,224,138,0.25);}
        .hh-badge.soon {background:rgba(148,163,184,0.12); color:#cbd5e1; border:1px solid rgba(148,163,184,0.25);}
        .hh-desc {color:#93a1b7; font-size:13px; margin-top:6px; line-height:1.4;}
        .hh-chip {display:inline-block; font-size:12px; padding:6px 10px; border-radius:9px; font-weight:600; white-space:nowrap;}
        .st-key-home_busca [data-baseweb="input"], .st-key-home_busca input,
        .st-key-home_depto [role="group"], .st-key-home_depto input,
        .st-key-home_depto [data-baseweb="select"] > div {
            background:#111a2c !important; border-color:rgba(255,255,255,0.12) !important;
            color:#e6edf6 !important; border-radius:10px !important;
        }
        .st-key-home_depto button, .st-key-home_depto svg {color:#e6edf6 !important; background:transparent !important;}
        .st-key-home_busca input::placeholder {color:#7c8aa3 !important;}
        [class*="st-key-acessar_"] button, [class*="st-key-acessar_"] a {
            background:linear-gradient(90deg,#22e08a,#a8e63d) !important; color:#06210f !important;
            font-weight:800 !important; border:none !important; border-radius:10px !important;
        }
        [class*="st-key-embreve_"] button {background:#1e293b !important; color:#94a3b8 !important; border:none !important; border-radius:10px !important;}
        [class*="st-key-fav_"] button {background:transparent !important; border:none !important; font-size:20px !important; color:#facc15 !important; padding:0 !important;}
        .hh-empty {color:#93a1b7; padding:24px 4px;}
        .hh-crumb {font-size:12.5px; color:#6f7f97; margin-bottom:8px;}
        .hh-page {display:flex; align-items:center; gap:16px;}
        .hh-page-ic {width:60px; height:60px; border-radius:14px; flex:none; display:flex; align-items:center;
            justify-content:center; font-size:30px; background:rgba(34,224,138,0.12); border:1px solid rgba(34,224,138,0.25);}
        .hh-page-t {font-size:30px; font-weight:800; color:#f5f7fa; line-height:1.15;}
        .hh-footer {text-align:center; margin-top:34px; font-size:11px; letter-spacing:2.5px; color:#4a5773;}
        </style>
        <div class="hh-decor">
            <div class="puzzle">🧩</div>
            <svg viewBox="0 0 1600 260" preserveAspectRatio="none">
                <path d="M0,140 C300,220 500,60 850,120 C1150,175 1350,80 1600,140 L1600,260 L0,260 Z" fill="rgba(34,224,138,0.08)"/>
                <path d="M0,180 C320,240 620,120 900,160 C1200,200 1380,140 1600,190 L1600,260 L0,260 Z" fill="rgba(34,224,138,0.13)"/>
            </svg>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _iniciais(nome: str) -> str:
    partes = [p for p in (nome or "").split() if p]
    if not partes:
        return "?"
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[-1][0]).upper()


_TELAS_APPS = {"conciliacao", "obrigacoes", "societario", "rpa_fiscal", "rpa_hub", "rpa_nfgo", "calculadora_rtc", "calculadora_rtc_sn", "gerador_danfse", "nfse_adn", "rpa_folha", "admissoes", "historico",
               "gerenciar_clientes"}


def _sidebar_hub(papel_usuario: str) -> None:
    """Menu lateral do Hub APP, o mesmo em todas as telas (a tela atual
    fica destacada). Telas com opcoes proprias (ex.: Parametros da
    Conciliacao) acrescentam o conteudo delas abaixo deste menu."""
    tela = st.session_state.get("tela", "home")
    filtro = st.session_state.get("home_filtro", "todos")

    def _nav(rotulo, chave, icone, ativo=False):
        return st.button(rotulo, key=f"nav_{chave}", icon=icone, use_container_width=True,
                         type="primary" if ativo else "secondary")

    def _ir_home(filtro_novo):
        st.session_state["tela"] = "home"
        st.session_state["home_filtro"] = filtro_novo
        st.rerun()

    with st.sidebar:
        st.markdown('<div class="hh-brand"><div class="ic">🧩</div><div class="tx">Hub <span>APP</span></div></div>',
                    unsafe_allow_html=True)
        if _nav("Início", "inicio", ":material/home:", ativo=tela == "home" and filtro == "todos"):
            st.session_state.pop("home_busca", None)
            st.session_state.pop("home_depto", None)
            _ir_home("todos")
        if _nav("Aplicativos", "aplicativos", ":material/apps:", ativo=tela in _TELAS_APPS and tela not in ("obrigacoes", "societario")):
            _ir_home("todos")
        if tela == "obrigacoes":  # com o app aberto, as telas dele entram aqui no menu
            tela_obrigacoes.menu_lateral(papel_usuario in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO))
        if tela == "societario":
            tela_societario.menu_lateral(papel_usuario in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO))
        if _nav("Meus Favoritos", "favoritos", ":material/star:", ativo=tela == "home" and filtro == "favoritos"):
            _ir_home("favoritos")

        if papel_usuario in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO):
            st.markdown('<div class="hh-sep"></div><div class="hh-sec">Administração</div>', unsafe_allow_html=True)
            if papel_usuario == auth.PAPEL_SUPER_GLOBAL and _nav(
                    "Gerenciar Escritórios", "escritorios", ":material/domain:",
                    ativo=tela == "gerenciar_escritorios"):
                st.session_state["tela"] = "gerenciar_escritorios"
                st.rerun()
            if papel_usuario == auth.PAPEL_SUPER_GLOBAL and _nav(
                    "Financeiro e Bloqueios", "financeiro_admin", ":material/payments:",
                    ativo=tela == "financeiro_admin"):
                st.session_state["tela"] = "financeiro_admin"
                st.rerun()
            if papel_usuario == auth.PAPEL_ADMIN_ESCRITORIO and _nav(
                    "Financeiro", "financeiro", ":material/receipt_long:", ativo=tela == "financeiro"):
                st.session_state["tela"] = "financeiro"
                st.rerun()
            if _nav("Gerenciar Usuários", "usuarios", ":material/group:", ativo=tela == "gerenciar_usuarios"):
                st.session_state["tela"] = "gerenciar_usuarios"
                st.rerun()
            # permissoes de app ficam na tela de usuarios (apps permitidos)
            if _nav("Permissões", "permissoes", ":material/verified_user:"):
                st.session_state["tela"] = "gerenciar_usuarios"
                st.rerun()
            if _nav("Integrações", "integracoes", ":material/hub:", ativo=tela == "integracoes"):
                st.session_state["tela"] = "integracoes"
                st.rerun()
            if _nav("Logs de Acesso", "logs", ":material/list:", ativo=tela == "logs_acesso"):
                st.session_state["tela"] = "logs_acesso"
                st.rerun()

        st.markdown('<div class="hh-sep"></div>', unsafe_allow_html=True)
        if _nav("Configurações (trocar senha)", "config", ":material/settings:"):
            st.session_state["mostrar_trocar_senha"] = True
            st.rerun()
        if _nav("Sair", "sair", ":material/logout:"):
            _fazer_logout()


def _chip_usuario_html() -> str:
    nome = st.session_state.get("nome_usuario") or st.session_state.get("usuario_logado") or ""
    papel = st.session_state.get("papel_usuario")
    return (f'<div class="hh-user"><div class="hh-avatar">{html.escape(_iniciais(nome))}</div>'
            f'<div><div class="n">{html.escape(nome)}</div>'
            f'<div class="p">{html.escape(_PAPEL_ROTULO.get(papel, papel or ""))}</div></div></div>')


def _cabecalho_app(icone: str, titulo: str, subtitulo: str = "", pai: tuple | None = None) -> None:
    """Cabecalho padrao das telas do Hub (mesmo visual da tela inicial):
    caminho Inicio › tela, icone, titulo, subtitulo e o usuario logado.
    `pai` = (rotulo, tela) quando a tela fica dentro de um grupo (ex.: RPA
    Fiscal): entra no caminho e ganha um botao de voltar."""
    if pai and st.button(f"← {pai[0]}", key=f"voltar_{pai[1]}"):
        st.session_state["tela"] = pai[1]
        st.rerun()
    caminho = f"Início &nbsp;›&nbsp; {html.escape(pai[0])} &nbsp;›&nbsp; " if pai else "Início &nbsp;›&nbsp; "
    c_tit, c_user = st.columns([3, 1.1])
    with c_tit:
        st.markdown(
            f'<div class="hh-crumb">{caminho}{html.escape(titulo)}</div>'
            f'<div class="hh-page"><div class="hh-page-ic">{icone}</div>'
            f'<div><div class="hh-page-t">{html.escape(titulo)}</div>'
            + (f'<div class="hh-sub">{html.escape(subtitulo)}</div>' if subtitulo else "")
            + '</div></div>',
            unsafe_allow_html=True,
        )
    with c_user:
        st.markdown(_chip_usuario_html(), unsafe_allow_html=True)
    st.markdown('<div class="hh-sep" style="margin:14px 0 18px"></div>', unsafe_allow_html=True)


def _tela_home() -> None:
    """Tela inicial (Hub APP): menu lateral, saudacao, numeros, busca/filtro
    por departamento e um card por aplicativo. Cada app novo so precisa de
    uma entrada em _APPS_HOME - nao mexe no roteamento das telas."""
    papel_usuario = st.session_state.get("papel_usuario")
    usuario = st.session_state.get("usuario_logado")
    nome = st.session_state.get("nome_usuario") or usuario

    col_esq, col_dir = st.columns([3, 1.1])
    with col_esq:
        st.markdown(
            f'<div class="hh-hello">Olá, <span>{html.escape(nome)}</span>! 👋</div>'
            '<div class="hh-welcome">Bem-vindo ao <span>Hub APP</span>!</div>'
            '<div class="hh-sub">Sua central inteligente de automação contábil para todos os departamentos.</div>'
            f'<div class="hh-office">🏢 &nbsp;{html.escape(st.session_state.get("escritorio_nome") or "")}</div>',
            unsafe_allow_html=True,
        )
    with col_dir:
        st.markdown(
            _chip_usuario_html() +
            '<div class="hh-tagline"><p>Conectando<br/>pessoas, processos<br/>e resultados.</p>'
            '<div class="hh-underline"></div></div>',
            unsafe_allow_html=True,
        )

    _ids_visiveis = _apps_permitidos_efetivos(st.session_state.get("escritorio_id"), usuario)
    _apps_visiveis = [a for a in _APPS_HOME if a["id"] in _ids_visiveis]
    n_disponiveis = sum(1 for a in _apps_visiveis if _app_disponivel(a))
    n_deptos = len({a["departamento"] for a in _apps_visiveis})
    st.markdown(
        '<div class="hh-stats">'
        '<div class="hh-stat"><div class="bub" style="background:rgba(34,224,138,0.14)">🟩</div>'
        f'<div><span class="big">{n_disponiveis}</span><span class="lbl">Aplicativos</span>'
        '<div class="dsc">Disponíveis no seu acesso</div></div><div class="deco">📶</div></div>'
        '<div class="hh-stat"><div class="bub" style="background:rgba(168,85,247,0.16)">👥</div>'
        f'<div><span class="big">{n_deptos}</span><span class="lbl">Departamentos</span>'
        '<div class="dsc">Integrados e automatizados</div></div><div class="deco">🔗</div></div>'
        '<div class="hh-stat"><div class="bub" style="background:rgba(59,130,246,0.16)">🛡️</div>'
        '<div><span class="big">24/7</span><span class="lbl">Acesso seguro</span>'
        '<div class="dsc">Seus dados protegidos</div></div><div class="deco">🔒</div></div>'
        '</div>',
        unsafe_allow_html=True,
    )

    favoritos = set(auth.carregar_usuarios().get(usuario, {}).get("apps_favoritos") or [])
    # quem favoritou um app que agora mora dentro de um grupo mantem o favorito no card do grupo
    favoritos |= {a["grupo"] for a in _APPS_HOME if a.get("grupo") and a["id"] in favoritos}
    so_favoritos = st.session_state.get("home_filtro") == "favoritos"

    c_tit, c_busca, c_depto = st.columns([2.6, 1.3, 1.1], vertical_alignment="bottom")
    with c_tit:
        st.markdown(
            f'<div class="hh-sect-title">{"⭐ Meus favoritos" if so_favoritos else "🟩 Seus aplicativos"}</div>'
            '<div class="hh-sect-sub">Selecione um aplicativo para acessar e automatize seus processos.</div>',
            unsafe_allow_html=True,
        )
    with c_busca:
        busca = st.text_input("Pesquisar aplicativo", key="home_busca", placeholder="🔍  Pesquisar aplicativo...",
                              label_visibility="collapsed")
    with c_depto:
        deptos = [_FILTRO_TODOS_DEPTOS] + sorted({a["departamento"] for a in _apps_visiveis})
        depto = st.selectbox("Departamento", deptos, key="home_depto", label_visibility="collapsed")

    termo = (busca or "").strip().lower()
    apps = [
        a for a in _apps_para_home(_apps_visiveis)
        if (not so_favoritos or a["id"] in favoritos)
        and (depto == _FILTRO_TODOS_DEPTOS or a["departamento"] == depto)
        and (not termo or termo in (a["titulo"] + " " + a["descricao"]).lower())
    ]
    if not _apps_visiveis:
        st.markdown('<div class="hh-empty">Nenhum aplicativo liberado para o seu usuário ainda — fale com o '
                    'administrador do seu escritório.</div>', unsafe_allow_html=True)
    elif not apps:
        msg = ("Você ainda não marcou nenhum favorito — use a ☆ no card de um aplicativo."
               if so_favoritos and not favoritos else "Nenhum aplicativo encontrado com esse filtro.")
        st.markdown(f'<div class="hh-empty">{msg}</div>', unsafe_allow_html=True)
    else:
        st.write("")
        # grade de _CARDS_POR_LINHA: app novo entra na linha de baixo com o
        # mesmo tamanho de card (ultima linha incompleta alinhada a esquerda).
        for inicio in range(0, len(apps), _CARDS_POR_LINHA):
            colunas = st.columns(_CARDS_POR_LINHA)
            for coluna, app in zip(colunas, apps[inicio:inicio + _CARDS_POR_LINHA]):
                _card_app(coluna, app, usuario, favoritos)

    st.markdown('<div class="hh-footer">HUB APP &nbsp;|&nbsp; A CONTABILIDADE MAIS INTELIGENTE</div>',
                unsafe_allow_html=True)


def _card_app(coluna, app: dict, usuario: str, favoritos: set, com_favorito: bool = True) -> None:
    """Um card da tela inicial: icone, titulo, status, descricao,
    departamento, estrela de favorito e botao Acessar/Em breve."""
    depto = _DEPARTAMENTOS.get(app["departamento"], {"icone": "•", "cor": "#64748b"})
    cor = depto["cor"]
    disponivel = _app_disponivel(app)
    badge = ('<span class="hh-badge ok">✔ Disponível</span>' if disponivel
             else '<span class="hh-badge soon">⏱ Em breve</span>')
    with coluna:
        with st.container(border=True, key=f"hcard_{app['id']}"):
            st.markdown(
                f'<div class="hh-card-head"><div class="hh-tile" style="background:{cor}22">{app["icone"]}</div>'
                f'<div style="flex:1"><div class="hh-card-title"><b>{html.escape(app["titulo"])}</b>{badge}</div>'
                f'<div class="hh-desc">{html.escape(app["descricao"])}</div></div></div>',
                unsafe_allow_html=True,
            )
            if com_favorito:
                c_chip, c_fav, c_btn = st.columns([1.5, 0.4, 2.3], vertical_alignment="center")
            else:
                c_chip, c_btn = st.columns([1.5, 2.7], vertical_alignment="center")
                c_fav = None
            c_chip.markdown(
                f'<span class="hh-chip" style="background:{cor}26;color:{cor};border:1px solid {cor}55">'
                f'{depto["icone"]} {html.escape(depto.get("chip", app["departamento"]))}</span>',
                unsafe_allow_html=True,
            )
            eh_fav = app["id"] in favoritos
            if c_fav is not None and c_fav.button("★" if eh_fav else "☆", key=f"fav_{app['id']}",
                            help="Tirar dos favoritos" if eh_fav else "Adicionar aos favoritos"):
                novos = (favoritos - {app["id"]}) if eh_fav else (favoritos | {app["id"]})
                auth.definir_favoritos(usuario, sorted(novos))
                st.rerun()
            with c_btn:
                if app.get("url"):
                    with st.container(key=f"acessar_{app['id']}"):
                        st.link_button("Acessar →", app["url"], use_container_width=True)
                elif app["tela"]:
                    with st.container(key=f"acessar_{app['id']}"):
                        if st.button("Acessar →", key=f"home_abrir_{app['tela']}", use_container_width=True):
                            st.session_state["tela"] = app["tela"]
                            st.rerun()
                else:
                    with st.container(key=f"embreve_{app['id']}"):
                        st.button("Em breve", key=f"home_em_breve_{app['id']}",
                                  use_container_width=True, disabled=True)


_PAI_RPA_FISCAL = ("RPA Fiscal", "rpa_fiscal")
_PAI_RPA_FOLHA = ("RPA Folha", "rpa_folha")


def _tela_grupo_apps(grupo_id: str) -> None:
    """Menu de um grupo de apps (ex.: RPA Fiscal): um card por app filho
    que o usuario pode usar. Sem nenhum liberado, volta pra tela inicial."""
    info = _GRUPOS_APPS[grupo_id]
    ids = _apps_permitidos_efetivos(st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado"))
    filhos = _filhos_do_grupo(grupo_id, [a for a in _APPS_HOME if a["id"] in ids])
    if not filhos:
        st.session_state["tela"] = "home"
        st.rerun()
    if st.button("← Início", key=f"voltar_home_{grupo_id}"):
        st.session_state["tela"] = "home"
        st.rerun()
    _cabecalho_app(info["icone"], info["titulo"], info["subtitulo"])
    for inicio in range(0, len(filhos), _CARDS_POR_LINHA):
        colunas = st.columns(_CARDS_POR_LINHA)
        for coluna, app in zip(colunas, filhos[inicio:inicio + _CARDS_POR_LINHA]):
            _card_app(coluna, app, st.session_state.get("usuario_logado"), set(), com_favorito=False)


# ---------------------------------------------------------------- Calculadora RTC

@st.cache_data(ttl=3600, show_spinner=False)
def _rtc_ufs() -> list:
    return calculadora_rtc.ufs()


@st.cache_data(ttl=3600, show_spinner=False)
def _rtc_municipios(sigla_uf: str) -> list:
    return calculadora_rtc.municipios(sigla_uf)


@st.cache_data(ttl=3600, show_spinner=False)
def _rtc_classificacoes(data_iso: str) -> list:
    return calculadora_rtc.lista_classificacoes(calculadora_rtc.situacoes_cbs_ibs(date.fromisoformat(data_iso)))


@st.cache_data(ttl=3600, show_spinner=False)
def _rtc_classificacoes_detalhe(data_iso: str) -> list:
    return calculadora_rtc.classificacoes_cbs_ibs(date.fromisoformat(data_iso))


def _rtc_moeda(v) -> str:
    return "R$ " + f"{float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _rtc_pct(v) -> str:
    return "" if v is None else f"{v:.4f}".rstrip("0").rstrip(".").replace(".", ",") + "%"


def _tela_calculadora_rtc() -> None:
    """Calculadora RTC - Regime Regular: tela sobre a calculadora oficial da
    Receita Federal (serviço calculadora-rtc do docker-compose). O cálculo é
    todo da API da Receita; regras de montagem/leitura em calculadora_rtc.py."""
    _cabecalho_app("🧮", "Calculadora RTC — Regime Regular",
                   "CBS, IBS e Imposto Seletivo (LC 214/2025) pela calculadora oficial da Receita Federal.",
                   pai=_PAI_RPA_FISCAL)
    try:
        v_rf = calculadora_rtc.versao()
        st.session_state["rtc_versao_rf"] = v_rf
    except calculadora_rtc.ErroCalculadora as e:
        v_rf = None
        erro_conexao = str(e)
    rotulo_rf = (f" · calculadora da Receita {v_rf.get('versaoApp', '?')}, tabelas {v_rf.get('versaoDb', '?')} "
                 f"de {v_rf.get('dataVersaoDb', '?')}") if v_rf else ""
    with st.expander(f"Versão {calculadora_rtc.VERSAO}{rotulo_rf} — novidades"):
        if v_rf and v_rf.get("descricaoVersaoDb"):
            st.caption(f"Tabelas oficiais: {v_rf['descricaoVersaoDb']}")
        for versao_, data_, itens in calculadora_rtc.NOVIDADES:
            st.markdown(f"**{versao_}** ({data_})" + chr(10) + chr(10).join(f"- {i}" for i in itens))
    if not v_rf:
        st.error(f"A calculadora da Receita não respondeu: {erro_conexao} Tente de novo em alguns minutos; "
                 "se continuar, avise o suporte (serviço calculadora-rtc na VPS).")
        return

    aba_calc, aba_base, aba_tab = st.tabs(["Cálculo da operação", "Base de cálculo (NF-e/NFC-e)", "Consultar tabelas"])
    with aba_calc:
        _rtc_aba_calculo()
    with aba_base:
        _rtc_aba_base()
    with aba_tab:
        _rtc_aba_tabelas()


def _rtc_aba_calculo() -> None:
    c_data, c_uf, c_mun = st.columns([1, 1, 2])
    data_fato = c_data.date_input("Data do fato gerador", value=date.today(), min_value=date(2026, 1, 1),
                                  max_value=date(2040, 12, 31), format="DD/MM/YYYY", key="rtc_data")
    lista_ufs = _rtc_ufs()
    siglas = [u["sigla"] for u in lista_ufs]
    uf = c_uf.selectbox("UF", siglas, index=siglas.index("GO") if "GO" in siglas else 0, key="rtc_uf")
    lista_mun = _rtc_municipios(uf)
    cod_mun = [m["codigo"] for m in lista_mun]
    nomes_mun = {m["codigo"]: m["nome"] for m in lista_mun}
    padrao_mun = cod_mun.index(5208707) if 5208707 in cod_mun else 0  # Goiânia
    municipio = c_mun.selectbox("Município", cod_mun, index=padrao_mun, key=f"rtc_mun_{uf}",
                                format_func=lambda c: f"{nomes_mun.get(c, c)} ({c})")

    aliquotas = None
    if calculadora_rtc.aliquotas_obrigatorias(data_fato):
        sug = calculadora_rtc.aliquotas_sugeridas(data_fato.year)
        st.info(f"De 2027 em diante a Receita ainda não publicou as alíquotas de referência: informe as alíquotas "
                f"(o resultado sai como **simulado**). Já vêm preenchidas a CBS de {_rtc_pct(sug[0])} (estimativa "
                "usada pela Receita nos exemplos) e, em 2027/2028, o IBS de 0,05% + 0,05% previsto na lei.")
        a1, a2, a3 = st.columns(3)
        ano = data_fato.year
        aliquotas = (
            a1.number_input("CBS (%)", 0.0, 100.0, float(sug[0]), 0.1, format="%.4f", key=f"rtc_cbs_{ano}"),
            a2.number_input("IBS estadual (%)", 0.0, 100.0, float(sug[1]), 0.05, format="%.4f", key=f"rtc_ibsuf_{ano}"),
            a3.number_input("IBS municipal (%)", 0.0, 100.0, float(sug[2]), 0.05, format="%.4f", key=f"rtc_ibsmun_{ano}"),
        )
        if ano >= 2029 and not (aliquotas[1] or aliquotas[2]):
            st.warning("Informe as alíquotas do IBS estadual e municipal do ano escolhido.")
    else:
        simular = st.toggle("Simular com outra alíquota (ex.: CBS ainda em votação)", key="rtc_simular_2026",
                            help="Sem isto, vale o que a Receita já cadastrou para 2026: CBS 0,9% e IBS estadual 0,1%.")
        if simular:
            st.info("A calculadora da Receita só aceita alíquota informada a partir de 2027. Para simular, o Hub "
                    "calcula no modo **simulado** da Receita (regras de 01/01/2027) com as alíquotas abaixo; o "
                    "resultado e o PDF saem marcados como simulação. Imposto Seletivo não entra (começa em 2027).")
            a1, a2, a3 = st.columns(3)
            aliquotas = (
                a1.number_input("CBS (%)", 0.0, 100.0, 0.9, 0.1, format="%.4f", key="rtc_cbs_sim2026"),
                a2.number_input("IBS estadual (%)", 0.0, 100.0, 0.1, 0.05, format="%.4f", key="rtc_ibsuf_sim2026"),
                a3.number_input("IBS municipal (%)", 0.0, 100.0, 0.0, 0.05, format="%.4f", key="rtc_ibsmun_sim2026"),
            )
        else:
            st.caption("Em 2026 valem as alíquotas de teste já cadastradas pela Receita (CBS 0,9% e IBS estadual "
                       "0,1%). O Imposto Seletivo só começa em 2027.")
    data_calc = calculadora_rtc.data_para_calculo(data_fato, aliquotas is not None)
    observacao = ""
    if data_calc != data_fato:
        observacao = (f"Simulação: fato gerador em {data_fato.strftime('%d/%m/%Y')}, calculado no modo simulado "
                      f"da Receita (regras de {data_calc.strftime('%d/%m/%Y')}) com CBS {_rtc_pct(aliquotas[0])}, "
                      f"IBS estadual {_rtc_pct(aliquotas[1])} e IBS municipal {_rtc_pct(aliquotas[2])}.")

    classif = _rtc_classificacoes(data_calc.isoformat())
    opcoes = [f"{c['cClassTrib']} — {c['descricao'][:110]}" for c in classif]
    padrao = next((o for o in opcoes if o.startswith("000001")), opcoes[0] if opcoes else None)
    if "rtc_itens" not in st.session_state:
        st.session_state["rtc_itens"] = [{"codigo": "", "cClassTrib": padrao, "base": 1000.0,
                                          "quantidade": None, "unidade": "UN", "is_aliquota": None}]
    st.markdown("**Itens da operação**")
    st.caption("O CST sai do cClassTrib (os 3 primeiros dígitos). NCM tem 8 dígitos e NBS, 9. A base é o valor "
               "do item já sem ICMS, ISS, PIS e Cofins (use a aba Base de cálculo para chegar nela).")
    itens = st.data_editor(
        st.session_state["rtc_itens"], num_rows="dynamic", use_container_width=True, key="rtc_editor",
        column_order=["codigo", "cClassTrib", "base", "quantidade", "unidade", "is_aliquota"],
        column_config={
            "codigo": st.column_config.TextColumn("NCM / NBS", help="NCM (8 dígitos) do produto ou NBS (9) do serviço"),
            "cClassTrib": st.column_config.SelectboxColumn("cClassTrib", options=opcoes, required=True, width="large"),
            "base": st.column_config.NumberColumn("Base (R$)", min_value=0.0, step=0.01, format="%.2f", required=True),
            "quantidade": st.column_config.NumberColumn("Qtd.", min_value=0.0),
            "unidade": st.column_config.TextColumn("Unid.", max_chars=6),
            "is_aliquota": st.column_config.NumberColumn(
                "IS ad valorem (%)", min_value=0.0, help="Só para itens com Imposto Seletivo (a partir de 2027)"),
        },
    )

    b_calc, b_limpar, _ = st.columns([1, 1, 4])
    b_limpar.button("Limpar", key="rtc_limpar", icon=":material/restart_alt:", use_container_width=True,
                    on_click=_rtc_limpar, help="Apaga os itens e o resultado para começar um cálculo novo")
    if b_calc.button("Calcular", type="primary", key="rtc_calcular", icon=":material/calculate:",
                     use_container_width=True):
        if observacao:  # simulação de 2026: sem Imposto Seletivo
            itens = [{**i, "is_aliquota": None} for i in itens]
        operacao = calculadora_rtc.montar_operacao(data_calc, uf, municipio, itens, aliquotas)
        if not operacao["itens"]:
            st.warning("Preencha ao menos um item com cClassTrib e base de cálculo.")
        else:
            try:
                with st.spinner("Calculando na calculadora da Receita..."):
                    resposta, aviso = calculadora_rtc.calcular(operacao)
                st.session_state["rtc_resultado"] = (operacao, resposta, aviso,
                                                     str(nomes_mun.get(municipio, "")), data_fato, observacao)
                st.session_state.pop("rtc_xml_gerado", None)
            except calculadora_rtc.ErroCalculadora as e:
                st.session_state.pop("rtc_resultado", None)
                st.error(f"A calculadora recusou a operação: {e}")

    if "rtc_resultado" in st.session_state:
        _rtc_resultado(*st.session_state["rtc_resultado"])


def _rtc_limpar() -> None:
    """Botão Limpar: volta a tela de cálculo ao início (itens e resultado)."""
    for chave in ("rtc_resultado", "rtc_xml_gerado", "rtc_itens", "rtc_editor"):
        st.session_state.pop(chave, None)


def _rtc_resultado(operacao: dict, resposta: dict, aviso, local: str = "", data_fato=None,
                   observacao: str = "") -> None:
    linhas = calculadora_rtc.linhas_resultado(resposta)
    tot = calculadora_rtc.totais(resposta)
    st.markdown('<div class="hh-sep" style="margin:14px 0"></div>', unsafe_allow_html=True)
    if observacao:
        st.warning(observacao, icon=":material/science:")
    if aviso or any(l["situacao"] == calculadora_rtc.ESTADOS["CALCULO_SIMULADO"] for l in linhas):
        st.caption("Resultado simulado: calculado com as alíquotas informadas, ainda não publicadas oficialmente.")
    m = st.columns(2)
    m[0].metric("Base de cálculo", _rtc_moeda(tot["base"]))
    m[1].metric("Total dos tributos", _rtc_moeda(tot["total"]))
    m = st.columns(3)
    m[0].metric("CBS", _rtc_moeda(tot["cbs"]))
    m[1].metric("IBS", _rtc_moeda(tot["ibs"]),
                help=f"Estadual {_rtc_moeda(tot['ibs_uf'])} · Municipal {_rtc_moeda(tot['ibs_mun'])}")
    m[2].metric("Imposto Seletivo", _rtc_moeda(tot["is"]))

    tabela = [{
        "Item": l["item"], "Situação": l["situacao"], "CST": l["cst"], "cClassTrib": l["cClassTrib"],
        "Base": _rtc_moeda(l["base"]),
        "CBS %": _rtc_pct(l["aliq_cbs"]), "Redução %": _rtc_pct(l["red_cbs"]),
        "CBS efetiva %": _rtc_pct(l["efet_cbs"] if l["efet_cbs"] is not None else l["aliq_cbs"]),
        "CBS": _rtc_moeda(l["cbs"]),
        "IBS UF %": _rtc_pct(l["efet_ibs_uf"] if l["efet_ibs_uf"] is not None else l["aliq_ibs_uf"]),
        "IBS UF": _rtc_moeda(l["ibs_uf"]),
        "IBS Mun %": _rtc_pct(l["efet_ibs_mun"] if l["efet_ibs_mun"] is not None else l["aliq_ibs_mun"]),
        "IBS Mun": _rtc_moeda(l["ibs_mun"]),
        "IS": _rtc_moeda(l["is"]), "Total": _rtc_moeda(l["total"]),
    } for l in linhas]
    st.dataframe(tabela, use_container_width=True, hide_index=True)
    for l in linhas:
        if l["erros"]:
            st.warning(f"Item {l['item']}: {l['erros']}")
    with st.expander("Memória de cálculo"):
        com_memoria = [l for l in linhas if l["memoria"]]
        if not com_memoria:
            st.caption("A calculadora não devolveu memória de cálculo para estes itens.")
        for l in com_memoria:
            st.markdown(f"**Item {l['item']}** · cClassTrib {l['cClassTrib']}" + chr(10) + chr(10).join(
                f"- **{rotulo}:** {texto}" for rotulo, texto in l["memoria"]))

    c_pdf, c_xml = st.columns(2)
    try:
        pdf = calculadora_rtc.gerar_pdf(operacao, resposta, local, st.session_state.get("rtc_versao_rf"), aviso,
                                        st.session_state.get("escritorio_nome") or "", data_fato, observacao)
        c_pdf.download_button("Baixar relatório (PDF)", pdf, file_name="calculo_rtc.pdf", mime="application/pdf",
                              use_container_width=True, icon=":material/picture_as_pdf:", key="rtc_pdf")
    except Exception as e:  # noqa: BLE001 - o PDF não pode derrubar a tela do resultado
        c_pdf.error(f"Não deu para gerar o PDF: {e}")
    if any(l["erros"] for l in linhas):
        c_xml.button("Gerar XML da NF-e", disabled=True, use_container_width=True, key="rtc_xml_off",
                     help="Corrija os itens com erro para gerar o XML.")
    elif c_xml.button("Gerar XML da NF-e (grupo de tributação)", use_container_width=True, key="rtc_xml"):
        try:
            st.session_state["rtc_xml_gerado"] = calculadora_rtc.gerar_xml_nfe(operacao)
        except calculadora_rtc.ErroCalculadora as e:
            st.error(f"Não deu para gerar o XML: {e}")
    if st.session_state.get("rtc_xml_gerado"):
        c_xml.download_button("Baixar XML", st.session_state["rtc_xml_gerado"], file_name="grupo_ibscbs_nfe.xml",
                              mime="application/xml", use_container_width=True, key="rtc_xml_baixar")


def _rtc_aba_base() -> None:
    st.caption("Monta a base de cálculo unificada da NF-e/NFC-e: a calculadora aplica a vigência de cada valor ao "
               "ano (ex.: PIS e Cofins só existem em 2026; ICMS sai da base até ser extinto) e avisa o que ignorou.")
    c1, c2, c3 = st.columns(3)
    ano = c1.number_input("Ano do fato gerador", 2026, 2040, date.today().year, key="rtc_b_ano")
    tipo = c2.selectbox("Documento", [55, 65], format_func=lambda t: "NF-e (55)" if t == 55 else "NFC-e (65)",
                        key="rtc_b_tipo")
    natureza = c3.selectbox("Natureza", ["bem", "servico"], format_func=lambda n: "Bem" if n == "bem" else "Serviço",
                            key="rtc_b_nat")
    campos = [("vProd", "Valor dos produtos"), ("vFrete", "Frete"), ("vSeg", "Seguro"), ("vOutro", "Outras despesas"),
              ("vDesc", "Desconto"), ("vIS", "Imposto Seletivo"), ("vICMS", "ICMS"), ("vFCP", "FCP"),
              ("vPIS", "PIS"), ("vCOFINS", "Cofins")]
    valores = {}
    cols = st.columns(5)
    for i, (campo, rotulo) in enumerate(campos):
        valores[campo] = cols[i % 5].number_input(rotulo, 0.0, None, 0.0, 0.01, format="%.2f", key=f"rtc_b_{campo}")
    if st.button("Calcular base", key="rtc_b_calc", icon=":material/calculate:"):
        try:
            r = calculadora_rtc.base_calculo_unificada(
                {"anoFatoGerador": int(ano), "tipoDocumento": int(tipo), "natureza": natureza, **valores})
        except calculadora_rtc.ErroCalculadora as e:
            st.error(f"A calculadora recusou os valores: {e}")
        else:
            m = st.columns(3)
            m[0].metric("Base CBS/IBS (regime regular)", _rtc_moeda(r.get("baseRG")))
            m[1].metric("Base do Imposto Seletivo", _rtc_moeda(r.get("baseIS")))
            m[2].metric("Base do Simples Nacional", _rtc_moeda(r.get("baseSN")))
            for a in r.get("avisos") or []:
                st.caption(f"⚠️ {a}")


def _rtc_aba_tabelas() -> None:
    data_ref = st.date_input("Data de referência", value=date.today(), min_value=date(2026, 1, 1),
                             format="DD/MM/YYYY", key="rtc_t_data")
    st.markdown("**Classificações tributárias (cClassTrib) de CBS/IBS**")
    busca = st.text_input("Buscar por código ou descrição", key="rtc_t_busca", placeholder="ex.: 200028, educação, cesta")
    termo = (busca or "").strip().lower()
    linhas = [{
        "cClassTrib": c.get("codigo"), "Descrição": c.get("descricao"),
        "Tratamento": c.get("descricaoTratamentoTributario"), "Tipo de alíquota": c.get("tipoAliquota"),
        "Redução CBS %": c.get("percentualReducaoCbs"), "Redução IBS UF %": c.get("percentualReducaoIbsUf"),
        "Redução IBS Mun %": c.get("percentualReducaoIbsMun"), "Crédito na entrada": c.get("creditoOperacaoAntecedente"),
        "Exige": c.get("nomenclatura"),
    } for c in _rtc_classificacoes_detalhe(data_ref.isoformat())
        if not termo or termo in f"{c.get('codigo', '')} {c.get('descricao', '')}".lower()]
    st.dataframe(linhas, use_container_width=True, hide_index=True, height=360)
    st.caption(f"{len(linhas)} classificação(ões).")

    st.markdown("**NCM ou NBS**")
    c_cod, c_btn = st.columns([3, 1], vertical_alignment="bottom")
    codigo = c_cod.text_input("Código (NCM com 8 dígitos ou NBS com 9)", key="rtc_t_cod")
    if c_btn.button("Consultar", key="rtc_t_consultar", use_container_width=True):
        dig = calculadora_rtc.so_digitos(codigo)
        try:
            if len(dig) == 8:
                _rtc_cartao_ncm_nbs("NCM", dig, calculadora_rtc.consultar_ncm(dig, data_ref), data_ref)
            elif len(dig) == 9:
                _rtc_cartao_ncm_nbs("NBS", dig, calculadora_rtc.consultar_nbs(dig, data_ref), data_ref)
            else:
                st.warning("Digite um NCM (8 dígitos) ou uma NBS (9 dígitos).")
        except calculadora_rtc.ErroCalculadora as e:
            st.warning(str(e))


def _rtc_cartao_ncm_nbs(tipo: str, codigo: str, dados: dict, data_ref: date) -> None:
    """Resultado da consulta de NCM/NBS em cartão: código formatado, a
    hierarquia da classificação (capítulo › ... › subitem) e se o item é
    tributado pelo Imposto Seletivo."""
    rotulo = calculadora_rtc.formatar_codigo(tipo, codigo)
    niveis = calculadora_rtc.niveis_classificacao(dados)
    titulo = niveis[-1][1] if niveis else "Sem descrição"
    passos = "".join(
        f'<div style="display:flex;gap:12px;align-items:flex-start;padding:9px 0;'
        f'{"" if i == 0 else "border-top:1px solid rgba(255,255,255,0.06);"}">'
        f'<div style="flex:none;width:96px;font-size:11.5px;text-transform:uppercase;letter-spacing:.04em;'
        f'color:#94a3b8;padding-top:2px">{html.escape(nome)}</div>'
        f'<div style="flex:1;min-width:0;color:#e2e8f0;font-size:14px;line-height:1.45;'
        f'padding-left:{min(i, 4) * 10}px">{"" if i == 0 else "› "}{html.escape(texto)}</div></div>'
        for i, (nome, texto) in enumerate(niveis))

    def selo(txt, ok):
        cor, fundo = ("#fbbf24", "rgba(251,191,36,0.12)") if ok else ("#4ade80", "rgba(34,224,138,0.12)")
        return (f'<span style="display:inline-block;font-size:12px;font-weight:600;padding:4px 10px;'
                f'border-radius:20px;color:{cor};background:{fundo};border:1px solid {cor}55;'
                f'margin:0 6px 6px 0">{html.escape(txt)}</span>')

    tem_is = bool(dados.get("tributadoPeloImpostoSeletivo"))
    selos = selo("Tributado pelo Imposto Seletivo" if tem_is else "Fora do Imposto Seletivo", tem_is)
    if tem_is:
        if dados.get("temAliquotaAdValorem"):
            selos += selo("IS com alíquota ad valorem (%)", True)
        if dados.get("temAliquotaAdRem"):
            selos += selo("IS com alíquota ad rem (por unidade)", True)

    st.markdown(
        f'<div style="border:1px solid rgba(255,255,255,0.10);background:rgba(255,255,255,0.03);'
        f'border-radius:16px;padding:18px 20px;margin-top:8px">'
        f'<div style="display:flex;flex-wrap:wrap;gap:8px 14px;align-items:baseline;margin-bottom:6px">'
        f'<span style="font-size:12px;font-weight:700;color:#38bdf8;background:rgba(56,189,248,0.12);'
        f'border:1px solid rgba(56,189,248,0.35);padding:3px 9px;border-radius:8px">{tipo}</span>'
        f'<span style="font-size:22px;font-weight:700;color:#f5f7fa;letter-spacing:.02em">{rotulo}</span>'
        f'<span style="font-size:12.5px;color:#94a3b8">vigente em {data_ref.strftime("%d/%m/%Y")}</span></div>'
        f'<div style="font-size:16px;font-weight:600;color:#f5f7fa;margin-bottom:12px">{html.escape(titulo)}</div>'
        f'<div style="margin-bottom:12px">{selos}</div>'
        f'<div style="font-size:12.5px;font-weight:600;color:#cbd5e1;margin-bottom:2px">Classificação</div>'
        f'{passos}</div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------- Calculadora RTC - Simples Nacional

@st.cache_data(ttl=3600, show_spinner=False)
def _rtcsn_atividades(data_iso: str) -> list:
    return calculadora_rtc_sn.atividades(date.fromisoformat(data_iso))


def _rtcsn_opcoes(mapa: dict) -> list:
    return [f"{k} — {v}" if k else v for k, v in mapa.items()]


def _tela_calculadora_rtc_sn() -> None:
    """Calculadora RTC - Simples Nacional: tela sobre a calculadora oficial
    da Receita Federal para o Simples (serviço calculadora-rtc-sn do
    docker-compose). O cálculo é todo da API da Receita; regras de
    montagem/leitura em calculadora_rtc_sn.py."""
    _cabecalho_app("🧮", "Calculadora RTC — Simples Nacional",
                   "CBS e IBS do optante pelo Simples (LC 214/2025) pela calculadora oficial da Receita Federal.",
                   pai=_PAI_RPA_FISCAL)
    try:
        v_rf = calculadora_rtc_sn.versao()
        st.session_state["rtcsn_versao_rf"] = v_rf
    except calculadora_rtc.ErroCalculadora as e:
        v_rf = None
        erro_conexao = str(e)
    rotulo_rf = (f" · calculadora da Receita {v_rf.get('versaoApp', '?')}, tabelas {v_rf.get('versaoDb', '?')} "
                 f"de {v_rf.get('dataVersaoDb', '?')}") if v_rf else ""
    with st.expander(f"Versão {calculadora_rtc_sn.VERSAO}{rotulo_rf} — novidades"):
        if v_rf and v_rf.get("descricaoVersaoDb"):
            st.caption(f"Tabelas oficiais: {v_rf['descricaoVersaoDb']}")
        for versao_, data_, itens in calculadora_rtc_sn.NOVIDADES:
            st.markdown(f"**{versao_}** ({data_})" + chr(10) + chr(10).join(f"- {i}" for i in itens))
    if not v_rf:
        st.error(f"A calculadora da Receita não respondeu: {erro_conexao} Tente de novo em alguns minutos; "
                 "se continuar, avise o suporte (serviço calculadora-rtc-sn na VPS).")
        return

    aba_calc, aba_ativ = st.tabs(["Cálculo da operação", "Atividades do Simples"])
    with aba_calc:
        _rtcsn_aba_calculo()
    with aba_ativ:
        _rtcsn_aba_atividades()


def _rtcsn_aba_calculo() -> None:
    sn = calculadora_rtc_sn
    hoje = max(date.today(), sn.INICIO)
    c_data, c_doc, c_gov = st.columns([1, 1, 1.4])
    data_fato = c_data.date_input("Data do fato gerador", value=hoje, min_value=sn.INICIO,
                                  max_value=date(2040, 12, 31), format="DD/MM/YYYY", key="rtcsn_data")
    tp_doc = c_doc.selectbox("Documento", list(sn.DOCUMENTOS), format_func=sn.DOCUMENTOS.get, key="rtcsn_doc")
    ente = c_gov.selectbox("Compra governamental", list(sn.ENTE_GOV), format_func=sn.ENTE_GOV.get,
                           key="rtcsn_gov", help="Adquirente da administração pública (arts. 372 e 473 da LC 214/2025)")
    nfse = tp_doc == sn.NFSE

    if nfse:
        r1, r2, r3 = st.columns(3)
        regime = {
            "opSimpNac": r1.selectbox("Situação no Simples (opSimpNac)", list(sn.OP_SIMP_NAC),
                                      format_func=lambda k: f"{k} — {sn.OP_SIMP_NAC[k]}", key="rtcsn_opsn"),
            "regApIBSCBSSN": r2.selectbox("IBS e CBS (regApIBSCBSSN)", list(sn.REG_AP_IBSCBS),
                                          format_func=lambda k: f"{k} — {sn.REG_AP_IBSCBS[k]}", key="rtcsn_regib"),
            "regApTribSN": r3.selectbox("Federais e ISS (regApTribSN)", list(sn.REG_AP_TRIB),
                                        format_func=lambda k: f"{k} — {sn.REG_AP_TRIB[k]}", key="rtcsn_regtr"),
        }
    else:
        rotulo = st.selectbox("Regime do emitente", list(sn.REGIMES_CRT), key="rtcsn_regime")
        crt, tp_reg = sn.REGIMES_CRT[rotulo]
        regime = {"CRT": crt, "tpRegimeIBSCBS": tp_reg}
    calcula = sn.regime_calcula(regime)
    sublimite = sn.regime_sublimite(regime)

    catalogo = _rtcsn_atividades(data_fato.isoformat())
    ativ_doc = sn.atividades_do_documento(catalogo, tp_doc)
    op_ativ = [sn.rotulo_atividade(a) for a in ativ_doc]
    try:
        classif = _rtc_classificacoes(data_fato.isoformat())
        op_class = [f"{c['cClassTrib']} — {c['descricao'][:110]}" for c in classif]
    except calculadora_rtc.ErroCalculadora:
        op_class = []  # calculadora do Regime Regular fora: cClassTrib digitado
    padrao_class = next((o for o in op_class if o.startswith("000001")), "000001")

    chave_itens = f"rtcsn_itens_{tp_doc}"
    if chave_itens not in st.session_state:
        linha = {"atividade": op_ativ[0] if op_ativ else "", "cClassTrib": padrao_class, "codigo": "",
                 "base": 1000.0}
        if nfse:
            linha.update({"tribISSQN": "1 — " + sn.TRIB_ISSQN["1"], "tpRetISSQN": "1 — " + sn.TP_RET_ISSQN["1"],
                          "tpBM": sn.TP_BM[""]})
        else:
            linha["vis"] = 0.0
        st.session_state[chave_itens] = [linha]

    st.markdown("**Itens da operação**" if not nfse else "**Serviço da NFS-e**")
    st.caption("A atividade (cAtivSN) define o anexo; a lista mostra só as aceitas no documento escolhido. "
               + ("A base é o valor do serviço menos os descontos incondicionados (vReceitaBrutaSN). A NFS-e tem "
                  "um serviço só." if nfse else
                  "A base é vProd + frete + seguro + outras − desconto, sem o Imposto Seletivo."))
    colunas = {
        "atividade": st.column_config.SelectboxColumn("Atividade (cAtivSN)", options=op_ativ, required=True,
                                                      width="large"),
        "cClassTrib": (st.column_config.SelectboxColumn("cClassTrib", options=op_class, required=True, width="large")
                       if op_class else st.column_config.TextColumn("cClassTrib", required=True)),
        "codigo": st.column_config.TextColumn("NCM / NBS", help="NCM (8 dígitos) do produto ou NBS (9) do serviço"),
        "base": st.column_config.NumberColumn("Base (R$)", min_value=0.0, step=0.01, format="%.2f", required=True),
    }
    if nfse:
        colunas.update({
            "tribISSQN": st.column_config.SelectboxColumn("Tributação do ISS", options=_rtcsn_opcoes(sn.TRIB_ISSQN)),
            "tpRetISSQN": st.column_config.SelectboxColumn("Retenção do ISS", options=_rtcsn_opcoes(sn.TP_RET_ISSQN)),
            "tpBM": st.column_config.SelectboxColumn("Benefício municipal", options=_rtcsn_opcoes(sn.TP_BM)),
        })
    else:
        colunas["vis"] = st.column_config.NumberColumn("IS já calculado (R$)", min_value=0.0, step=0.01,
                                                       format="%.2f", help="Imposto Seletivo do item, se houver")
    itens = st.data_editor(st.session_state[chave_itens], num_rows="fixed" if nfse else "dynamic",
                           use_container_width=True, key=f"rtcsn_editor_{tp_doc}",
                           column_order=list(colunas), column_config=colunas)
    codigos = [sn.codigo_atividade(i.get("atividade")) for i in itens]

    aliquotas, faltando = None, []
    if not calcula:
        st.info("Neste regime o optante apura o IBS e a CBS pelo regime regular: a calculadora devolve só a "
                "receita bruta do Simples, sem tributos (use a Calculadora RTC — Regime Regular para o cálculo).")
    else:
        fator_r = None
        if sn.ATIVIDADE_FATOR_R in codigos:
            fator_r = st.radio("Fator \"r\" (folha ÷ receita dos últimos 12 meses)", [True, False], horizontal=True,
                               format_func=lambda v: "28% ou mais — Anexo III" if v else "Menos de 28% — Anexo V",
                               key="rtcsn_fator_r")
        anexos = sn.anexos_usados(codigos, catalogo, fator_r)
        st.markdown("**Alíquotas efetivas do período (PGDAS-D)**")
        st.caption("Informe, em %, as alíquotas efetivas de CBS e IBS de cada anexo usado pelos itens, como no "
                   "PGDAS-D do mês. Nos anexos III a V, o par \"sem redistribuição do ISS\" vale quando o ISS não "
                   "entra no Simples (retido, isento, imune, fora do Simples); vazio, a calculadora usa o par normal."
                   + (" Com sublimite excedido o IBS sai do Simples: só a CBS é pedida." if sublimite else ""))
        valores = {}
        for anexo in anexos:
            com_iss = anexo in sn.ANEXOS_COM_ISS
            cols = st.columns(4 if com_iss else 2)
            v = {"cbs": cols[0].number_input(f"Anexo {anexo} — CBS (%)", 0.0, 100.0, None, 0.01, format="%.4f",
                                             key=f"rtcsn_{anexo}_cbs")}
            if not sublimite:
                v["ibs"] = cols[1].number_input(f"Anexo {anexo} — IBS (%)", 0.0, 100.0, None, 0.01, format="%.4f",
                                                key=f"rtcsn_{anexo}_ibs")
            if com_iss:
                v["cbs_sem"] = cols[2].number_input("CBS sem redistribuição (%)", 0.0, 100.0, None, 0.01,
                                                    format="%.4f", key=f"rtcsn_{anexo}_cbs_sem")
                if not sublimite:
                    v["ibs_sem"] = cols[3].number_input("IBS sem redistribuição (%)", 0.0, 100.0, None, 0.01,
                                                        format="%.4f", key=f"rtcsn_{anexo}_ibs_sem")
            valores[anexo] = v
            if v["cbs"] is None:
                faltando.append(anexo)
        aliquotas = sn.montar_aliquotas(valores, fator_r, sublimite)

    chave_res = f"rtcsn_resultado_{tp_doc}"
    b_calc, b_limpar, _ = st.columns([1, 1, 4])
    b_limpar.button("Limpar", key="rtcsn_limpar", icon=":material/restart_alt:", use_container_width=True,
                    on_click=_rtcsn_limpar, help="Apaga os itens, as alíquotas e o resultado para começar de novo")
    if b_calc.button("Calcular", type="primary", key="rtcsn_calcular", icon=":material/calculate:",
                     use_container_width=True):
        operacao = sn.montar_operacao(data_fato, tp_doc, regime, itens, aliquotas, ente or None)
        if not operacao["itens"]:
            st.warning("Preencha ao menos um item com cClassTrib e base de cálculo.")
        elif faltando:
            st.warning("Informe a alíquota efetiva de CBS do(s) anexo(s) " + ", ".join(faltando) + ".")
        else:
            try:
                with st.spinner("Calculando na calculadora da Receita..."):
                    st.session_state[chave_res] = (operacao, sn.calcular(operacao))
            except calculadora_rtc.ErroCalculadora as e:
                st.session_state.pop(chave_res, None)
                st.error(f"A calculadora recusou a operação: {e}")

    if chave_res in st.session_state:
        _rtcsn_resultado(*st.session_state[chave_res])


def _rtcsn_limpar() -> None:
    """Botão Limpar: volta a tela de cálculo ao início (itens, alíquotas e
    resultado de todos os documentos)."""
    for chave in [k for k in st.session_state if k.startswith(("rtcsn_itens_", "rtcsn_editor_", "rtcsn_resultado_"))]:
        st.session_state.pop(chave, None)
    for anexo in calculadora_rtc_sn.ANEXOS:  # campos de alíquota voltam a ficar vazios
        for campo in ("cbs", "ibs", "cbs_sem", "ibs_sem"):
            st.session_state[f"rtcsn_{anexo}_{campo}"] = None


def _rtcsn_resultado(operacao: dict, resposta: dict) -> None:
    sn = calculadora_rtc_sn
    linhas = sn.linhas_resultado(resposta)
    tot = sn.totais(resposta)
    st.markdown('<div class="hh-sep" style="margin:14px 0"></div>', unsafe_allow_html=True)
    m = st.columns(3)
    m[0].metric("Receita bruta do Simples", _rtc_moeda(tot["receita"]))
    m[1].metric("Base de cálculo", _rtc_moeda(tot["base"]))
    m[2].metric("Total dos tributos", _rtc_moeda(tot["total"]))
    m = st.columns(3)
    m[0].metric("CBS", _rtc_moeda(tot["cbs"]))
    m[1].metric("IBS", _rtc_moeda(tot["ibs"]))
    nfse = operacao.get("tpDoc") == sn.NFSE
    if nfse or tot["cbs_pend"] or tot["ibs_pend"]:
        m[2].metric("Pendente/suspenso", _rtc_moeda(tot["cbs_pend"] + tot["ibs_pend"]),
                    help=f"CBS {_rtc_moeda(tot['cbs_pend'])} · IBS {_rtc_moeda(tot['ibs_pend'])} "
                         "(opção pelo Simples pendente ou exportação indireta)")
    else:
        m[2].metric("Imposto Seletivo", _rtc_moeda(tot["is"]))

    tabela = [{
        "Item": l["item"], "Situação": l["situacao"], "Atividade": l["atividade"], "Anexo": l["anexo"],
        "Par de alíquotas": l["regra"], "Receita bruta": _rtc_moeda(l["receita"]), "Base": _rtc_moeda(l["base"]),
        "CBS %": _rtc_pct(l["aliq_cbs"]), "CBS": _rtc_moeda(l["cbs"]),
        "IBS %": _rtc_pct(l["aliq_ibs"]), "IBS": _rtc_moeda(l["ibs"]),
        "Pendente/suspenso": _rtc_moeda(l["cbs_pend"] + l["ibs_pend"]),
        "IS": _rtc_moeda(l["is"]), "Total": _rtc_moeda(l["total"]),
    } for l in linhas]
    if nfse:
        for t in tabela:
            t.pop("IS")
    st.dataframe(tabela, use_container_width=True, hide_index=True)
    for a in sn.avisos_gerais(resposta):
        st.caption(f"⚠️ {a}")
    for l in linhas:
        if l["erros"]:
            st.warning(f"Item {l['item']}: {l['erros']}")
        if l["motivo"]:
            st.info(f"Item {l['item']} não calculado: {l['motivo']}")
        for a in l["avisos"]:
            st.caption(f"⚠️ Item {l['item']}: {a}")
    with st.expander("Memória de cálculo"):
        for l in linhas:
            if l["memoria"]:
                st.markdown(f"**Item {l['item']}**" + chr(10) + chr(10).join(
                    f"- **{rotulo}:** {texto}" for rotulo, texto in l["memoria"]))
    c_pdf, _ = st.columns(2)
    try:
        pdf = sn.gerar_pdf(operacao, resposta, st.session_state.get("rtcsn_versao_rf"),
                           st.session_state.get("escritorio_nome") or "")
        c_pdf.download_button("Baixar relatório (PDF)", pdf, file_name="calculo_rtc_simples.pdf",
                              mime="application/pdf", use_container_width=True, icon=":material/picture_as_pdf:",
                              key="rtcsn_pdf")
    except Exception as e:  # noqa: BLE001 - o PDF não pode derrubar a tela do resultado
        c_pdf.error(f"Não deu para gerar o PDF: {e}")


def _rtcsn_aba_atividades() -> None:
    sn = calculadora_rtc_sn
    data_ref = st.date_input("Data de referência", value=max(date.today(), sn.INICIO), min_value=sn.INICIO,
                             format="DD/MM/YYYY", key="rtcsn_t_data")
    busca = (st.text_input("Buscar por código ou descrição", key="rtcsn_t_busca",
                           placeholder="ex.: 09, construção, transporte") or "").strip().lower()
    linhas = [{
        "Código": a.get("codigo"), "Atividade": a.get("descricao"), "Anexo": a.get("rotuloAnexo"),
        "Fator \"r\"": "Sim (III ou V)" if a.get("sujeitaFatorR") else "",
        "Documentos": ", ".join(sn.DOCUMENTOS.get(d, d) for d in a.get("tpDocsAdmissiveis") or []) or "Todos",
    } for a in _rtcsn_atividades(data_ref.isoformat())
        if not busca or busca in f"{a.get('codigo', '')} {a.get('descricao', '')}".lower()]
    st.dataframe(linhas, use_container_width=True, hide_index=True, height=520)
    st.caption(f"{len(linhas)} atividade(s). O código é o cAtivSN da NT 2026.005 (na DPS da NFS-e, cAtvSN).")


# ---------------------------------------------------------------- Gerador de DANFSe

def _tela_gerador_danfse() -> None:
    """Gerador de DANFSe: PDF da NFS-e nacional pelo gerador oficial da
    Receita (serviço gerador-danfse do docker-compose). O PDF é todo do
    gerador; leitura dos XMLs e montagem do .zip em gerador_danfse.py."""
    gd = gerador_danfse
    _cabecalho_app("📄", "Gerador de DANFSe",
                   "PDF da NFS-e nacional (NT 008 SE/CGNFS-e) pelo gerador oficial da Receita Federal.",
                   pai=_PAI_RPA_FISCAL)
    with st.expander(f"Versão {gd.VERSAO} · gerador da Receita {gd.MOTOR} — novidades"):
        for versao_, data_, itens in gd.NOVIDADES:
            st.markdown(f"**{versao_}** ({data_})" + chr(10) + chr(10).join(f"- {i}" for i in itens))
    if not gd.disponivel():
        st.error("O gerador de DANFSe da Receita não respondeu. Tente de novo em alguns minutos; "
                 "se continuar, avise o suporte (serviço gerador-danfse na VPS).")
        return

    rodada = st.session_state.setdefault("gdanfse_rodada", 0)
    enviados = st.file_uploader("XMLs das NFS-e (soltos ou em .zip)", type=["xml", "zip"],
                                accept_multiple_files=True, key=f"gdanfse_up_{rodada}",
                                help="XML da NFS-e nacional (raiz NFSe), como baixado do Emissor Nacional ou do "
                                     f"Portal da NFS-e. Até {gd.MAX_ARQUIVOS} notas por vez.")
    if not enviados:
        st.caption("O DANFSe é a representação em PDF da NFS-e do padrão nacional. Ele não substitui a nota: "
                   "vale o XML assinado.")
        return

    xmls, avisos = gd.ler_arquivos([(a.name, a.getvalue()) for a in enviados])
    for a in avisos:
        st.warning(a)
    if not xmls:
        return
    resumos = [gd.resumo(x) for _, x in xmls]

    c_sit, c_can, c_limpar = st.columns([1.3, 1, 1])
    sit_padrao = c_sit.selectbox("Situação das notas", list(gd.SITUACOES), format_func=gd.SITUACOES.get,
                                 key="gdanfse_sit", help="Substituída e Cancelada saem com a marca d'água no PDF. "
                                                         "Dá para mudar nota a nota na tabela.")
    canhoto = c_can.toggle("Imprimir o canhoto", value=True, key="gdanfse_canhoto")
    c_limpar.button("Limpar", key="gdanfse_limpar", icon=":material/restart_alt:", use_container_width=True,
                    on_click=_gdanfse_limpar, help="Tira os arquivos e o resultado para começar de novo")

    linhas = [{
        "Gerar": not r["erro"],
        "Nota": r["numero"],
        "Emissão": gd.data_br(r["emissao"]),
        "Prestador": r["prestador"],
        "Tomador": r["tomador"],
        "Valor": gd.moeda(r["valor"]),
        "Situação": gd.SITUACOES[sit_padrao],
        "Arquivo": nome,
        "Problema": r["erro"],
    } for (nome, _), r in zip(xmls, resumos)]
    editado = st.data_editor(
        linhas, use_container_width=True, hide_index=True, num_rows="fixed",
        key=f"gdanfse_tabela_{rodada}_{sit_padrao}",
        disabled=["Nota", "Emissão", "Prestador", "Tomador", "Valor", "Arquivo", "Problema"],
        column_config={
            "Gerar": st.column_config.CheckboxColumn("Gerar", width="small"),
            "Situação": st.column_config.SelectboxColumn("Situação", options=list(gd.SITUACOES.values()),
                                                         required=True),
            "Problema": st.column_config.TextColumn("Problema", width="medium"),
        },
    )
    escolhidas = [i for i, l in enumerate(editado) if l["Gerar"]]
    st.caption(f"{len(xmls)} XML(s) lido(s) · {len(escolhidas)} marcado(s) para gerar.")

    if st.button("Gerar DANFSe", type="primary", key="gdanfse_gerar", icon=":material/picture_as_pdf:",
                 disabled=not escolhidas):
        por_rotulo = {v: k for k, v in gd.SITUACOES.items()}
        pdfs, erros = [], []
        barra = st.progress(0.0, text="Gerando no gerador da Receita...")
        for n, i in enumerate(escolhidas, 1):
            nome, xml = xmls[i]
            try:
                pdf = gd.gerar_pdf(xml, por_rotulo[editado[i]["Situação"]], canhoto)
                pdfs.append((gd.nome_pdf(resumos[i], nome), pdf))
            except gd.ErroDanfse as e:
                erros.append((nome, str(e)))
                if e.status is None:  # gerador caiu: não adianta tentar as outras
                    break
            barra.progress(n / len(escolhidas), text=f"Gerando no gerador da Receita... {n}/{len(escolhidas)}")
        barra.empty()
        nomes = gd.nomes_unicos([n for n, _ in pdfs])
        st.session_state["gdanfse_resultado"] = ([(nm, p) for nm, (_, p) in zip(nomes, pdfs)], erros)

    if "gdanfse_resultado" in st.session_state:
        _gdanfse_resultado(*st.session_state["gdanfse_resultado"])


def _gdanfse_limpar() -> None:
    st.session_state["gdanfse_rodada"] = st.session_state.get("gdanfse_rodada", 0) + 1
    st.session_state.pop("gdanfse_resultado", None)


def _gdanfse_resultado(pdfs: list, erros: list) -> None:
    st.markdown('<div class="hh-sep" style="margin:14px 0"></div>', unsafe_allow_html=True)
    for nome, msg in erros:
        st.error(f"{nome}: {msg}")
    if not pdfs:
        return
    st.success(f"{len(pdfs)} DANFSe gerado(s).")
    if len(pdfs) == 1:
        nome, pdf = pdfs[0]
        st.download_button(f"Baixar {nome}", pdf, file_name=nome, mime="application/pdf", type="primary",
                           key="gdanfse_baixar_um", icon=":material/download:")
        return
    st.download_button(f"Baixar todos ({len(pdfs)} PDFs em .zip)", gerador_danfse.zip_pdfs(pdfs),
                       file_name="DANFSe.zip", mime="application/zip", type="primary", key="gdanfse_baixar_zip",
                       icon=":material/download:")
    with st.expander("Baixar um por um"):
        for n, (nome, pdf) in enumerate(pdfs):
            st.download_button(nome, pdf, file_name=nome, mime="application/pdf", key=f"gdanfse_baixar_{n}")


def _tela_logs_acesso() -> None:
    """Ultimos acessos (login no Hub e entrada no Marketing pelo card).
    super_admin_global ve todos os escritorios; admin de escritorio so o
    proprio."""
    _cabecalho_app("📜", "Logs de Acesso", "Entradas no Hub e nos apps que abrem em outra aba (Marketing, Honorários, INSS Obras, RH).")
    global_ = st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL
    linhas = auth.listar_acessos(None if global_ else st.session_state.get("escritorio_id"))
    if not linhas:
        st.info("Nenhum acesso registrado ainda.")
        return
    escritorios = auth.carregar_escritorios() if global_ else {}
    usuarios = auth.carregar_usuarios()
    tabela = []
    for l in linhas:
        quando = l["quando"].astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M:%S")
        item = {"Quando": quando, "Usuário": l["usuario"],
                "Nome": usuarios.get(l["usuario"], {}).get("nome", "—"), "Acesso": l["origem"]}
        if global_:
            item["Escritório"] = escritorios.get(l["escritorio_id"] or "", {}).get("nome", l["escritorio_id"] or "—")
        tabela.append(item)
    st.caption(f"Últimos {len(tabela)} acessos (mais recentes primeiro).")
    st.dataframe(tabela, use_container_width=True, hide_index=True)


_LIMITE_LINHAS_TABELA_TELA = 300


def _espelho_para_tela(texto: str, limite: int = _LIMITE_LINHAS_TABELA_TELA) -> str:
    """O espelho completo vai inteiro para o download, mas desenhar milhares
    de linhas de tabela markdown de uma vez trava o navegador (planilhas de
    ERP chegam a 3-4 mil lançamentos) - na tela cada tabela mostra só as
    primeiras `limite` linhas e avisa quantas ficaram de fora."""
    saida: list = []
    linhas = texto.splitlines()
    i = 0
    while i < len(linhas):
        if linhas[i].startswith("|"):
            j = i
            while j < len(linhas) and linhas[j].startswith("|"):
                j += 1
            tabela = linhas[i:j]
            corpo = tabela[2:]
            if len(corpo) > limite:
                saida.extend(tabela[:2 + limite])
                saida.append("")
                saida.append(f"_… mais {len(corpo) - limite} linha(s) nesta tabela não são exibidas aqui "
                             "(tela leve) — o espelho completo está no download abaixo._")
            else:
                saida.extend(tabela)
            i = j
        else:
            saida.append(linhas[i])
            i += 1
    return "\n".join(saida)


_renderizar_cookie_pendente()

if "usuario_logado" not in st.session_state:
    # antes de exigir login de novo: a pagina pode ter sido so atualizada
    # (F5), que abre uma conexao Streamlit nova e zera o session_state -
    # se o navegador ainda tiver um cookie de sessao valido, reloga sem
    # pedir usuario/senha de novo.
    _token_cookie = st.context.cookies.get(_COOKIE_SESSAO, "")
    _dados_cookie = auth.validar_sessao(_token_cookie) if _token_cookie else None
    if _dados_cookie:
        _popular_sessao(_dados_cookie, token=_token_cookie)
        st.rerun()

if "usuario_logado" not in st.session_state:
    _tela_login()
    st.stop()

# Escritório bloqueado pelo super admin (Financeiro e Bloqueios): os
# usuários dele só veem o aviso com o WhatsApp de contato e os boletos -
# conferido a cada interação, então o bloqueio vale na hora.
if st.session_state.get("papel_usuario") != auth.PAPEL_SUPER_GLOBAL and \
        financeiro.esta_bloqueado(st.session_state.get("escritorio_id")):
    _estilo_home()
    tela_financeiro.render_bloqueado(st.session_state.get("escritorio_id"), st.session_state.get("escritorio_nome", ""),
                                     st.session_state.get("nome_usuario", ""), _fazer_logout)
    st.stop()

if st.session_state.get("deve_trocar_senha"):
    _tela_trocar_senha(obrigatoria=True)
    st.stop()

if st.session_state.get("mostrar_trocar_senha"):
    _tela_trocar_senha(obrigatoria=False)
    st.stop()

# tela atual também na URL (?tela=...): F5 ou uma sessão nova do Streamlit
# (reconexão, Hub reiniciado no deploy) voltava sempre pra tela inicial
_TELAS_URL = {"home", "obrigacoes", "societario", "rpa_fiscal", "rpa_hub", "rpa_nfgo", "calculadora_rtc", "calculadora_rtc_sn", "gerador_danfse", "nfse_adn", "rpa_folha", "admissoes", "conciliacao", "historico", "gerenciar_clientes",
              "gerenciar_escritorios", "gerenciar_usuarios", "logs_acesso", "integracoes", "financeiro", "financeiro_admin"}
if "tela" not in st.session_state:
    _tela_url = st.query_params.get("tela", "home")
    st.session_state["tela"] = _tela_url if _tela_url in _TELAS_URL else "home"
if st.session_state["tela"] in _TELAS_URL and st.query_params.get("tela") != st.session_state["tela"]:
    st.query_params["tela"] = st.session_state["tela"]

# Controle de Obrigações sempre abre no Dashboard quando se entra nele vindo
# de outra tela (lá dentro, a tela escolhida no menu lateral é mantida)
if st.session_state.get("tela") == "obrigacoes" and st.session_state.get("_tela_anterior") != "obrigacoes":
    st.session_state["ob_secao"] = "Dashboard"
# Hub Societário: entrando vindo de outra tela, abre na Visão geral (a não ser
# que o pop-up de lembrete tenha mandado abrir um processo)
if st.session_state.get("tela") == "societario" and st.session_state.get("_tela_anterior") != "societario"         and not st.session_state.get("soc_proc"):
    st.session_state["soc_secao"] = "Visão geral"
st.session_state["_tela_anterior"] = st.session_state.get("tela")

_estilo_home()
_sidebar_hub(st.session_state.get("papel_usuario"))

# lembretes do Hub Societário vencidos abrem em pop-up em qualquer tela do Hub
# (a própria função limita a uma consulta por minuto)
if "societario" in _apps_permitidos_efetivos(st.session_state.get("escritorio_id"),
                                              st.session_state.get("usuario_logado")):
    tela_societario.popup_lembretes(st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado"))

if st.session_state.get("tela") == "home":
    _tela_home()
    st.stop()

if st.session_state.get("tela") == "gerenciar_escritorios":
    if st.session_state.get("papel_usuario") != auth.PAPEL_SUPER_GLOBAL:
        st.session_state["tela"] = "home"
    else:
        _tela_gerenciar_escritorios()
        st.stop()

if st.session_state.get("tela") == "financeiro_admin":
    if st.session_state.get("papel_usuario") != auth.PAPEL_SUPER_GLOBAL:
        st.session_state["tela"] = "home"
    else:
        tela_financeiro.render_admin(_cabecalho_app, st.session_state.get("usuario_logado"))
        st.stop()

if st.session_state.get("tela") == "financeiro":
    if st.session_state.get("papel_usuario") not in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO):
        st.session_state["tela"] = "home"
    else:
        tela_financeiro.render_financeiro(_cabecalho_app, st.session_state.get("escritorio_id"),
                                          st.session_state.get("escritorio_nome", ""))
        st.stop()

if st.session_state.get("tela") == "gerenciar_usuarios":
    if st.session_state.get("papel_usuario") not in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO):
        st.session_state["tela"] = "home"
    else:
        _tela_gerenciar_usuarios()
        st.stop()

if st.session_state.get("tela") == "integracoes":
    if st.session_state.get("papel_usuario") not in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO):
        st.session_state["tela"] = "home"
    else:
        _tela_integracoes()
        st.stop()

if st.session_state.get("tela") == "logs_acesso":
    if st.session_state.get("papel_usuario") not in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO):
        st.session_state["tela"] = "home"
    else:
        _tela_logs_acesso()
        st.stop()

if st.session_state.get("tela") == "historico":
    # qualquer usuario logado pode ver (inclusive usuario comum) - sempre
    # restrito ao proprio escritorio, ja garantido dentro de _tela_historico.
    _tela_historico()
    st.stop()

if st.session_state.get("tela") == "gerenciar_clientes":
    _tela_gerenciar_clientes()
    st.stop()

if st.session_state.get("tela") == "rpa_fiscal":
    _tela_grupo_apps("rpa_fiscal")
    st.stop()

if st.session_state.get("tela") == "rpa_hub":
    if "rpa_hub" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    _tela_rpa_hub(titulo="RPA — Fechamento REST/DMS", pai=_PAI_RPA_FISCAL)
    st.stop()

if st.session_state.get("tela") == "rpa_nfgo":
    if "rpa_nfgo" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    _tela_rpa_hub(
        modulos=[m for m, info in rpa_registry.MODULOS.items() if info.get("app_home") == "rpa_nfgo"],
        titulo="RPA NF GO", icone="🧾",
        subtitulo="Download mensal dos XMLs de NF-e (Entrada e Saída) na SEFAZ-GO.",
        pai=_PAI_RPA_FISCAL,
    )
    st.stop()

if st.session_state.get("tela") == "calculadora_rtc":
    if "calculadora_rtc" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    _tela_calculadora_rtc()
    st.stop()

if st.session_state.get("tela") == "calculadora_rtc_sn":
    if "calculadora_rtc_sn" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    _tela_calculadora_rtc_sn()
    st.stop()

if st.session_state.get("tela") == "nfse_adn":
    if "nfse_adn" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    tela_nfse_adn.render(_cabecalho_app, _PAI_RPA_FISCAL, st.session_state.get("escritorio_id"),
                         st.session_state.get("usuario_logado"))
    st.stop()

if st.session_state.get("tela") == "gerador_danfse":
    if "gerador_danfse" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    _tela_gerador_danfse()
    st.stop()

if st.session_state.get("tela") == "obrigacoes":
    if "obrigacoes" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    tela_obrigacoes.render(_cabecalho_app, st.session_state.get("papel_usuario") in (
        auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO),
        eh_global=st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL)
    st.stop()

if st.session_state.get("tela") == "societario":
    if "societario" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    tela_societario.render(_cabecalho_app, st.session_state.get("papel_usuario") in (
        auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO),
        eh_global=st.session_state.get("papel_usuario") == auth.PAPEL_SUPER_GLOBAL)
    st.stop()

if st.session_state.get("tela") == "rpa_folha":
    _tela_grupo_apps("rpa_folha")
    st.stop()

if st.session_state.get("tela") == "admissoes":
    if "admissoes" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    _tela_admissoes()
    st.stop()

if st.session_state.get("tela") == "conciliacao":
    if "conciliacao" not in _apps_permitidos_efetivos(
        st.session_state.get("escritorio_id"), st.session_state.get("usuario_logado")
    ):
        st.session_state["tela"] = "home"
        st.rerun()
    # sem st.stop() no caso permitido: cai no corpo principal do arquivo
    # (a tela de Conciliacao Bancaria sempre foi o "resto do script", sem
    # funcao propria - so ganhou esse guard explicito aqui pra checar
    # permissao antes de renderizar).

with st.sidebar:
    st.markdown('<div class="hh-sep"></div><div class="hh-sec">Conciliação Bancária</div>', unsafe_allow_html=True)
    if st.button("Gerenciar Clientes", key="nav_clientes", icon=":material/business:", use_container_width=True):
        st.session_state["tela"] = "gerenciar_clientes"
        st.rerun()
    if st.button("Histórico de Lançamentos", key="nav_historico", icon=":material/history:", use_container_width=True):
        st.session_state["tela"] = "historico"
        st.rerun()
    st.markdown('<div class="hh-sep"></div>', unsafe_allow_html=True)

def _resetar_empresa() -> None:
    """Limpa os arquivos e parametros preenchidos, pra comecar a
    conciliacao de outra empresa do zero - chamada tanto pelo botao do
    topo quanto pelo de baixo, perto dos downloads."""
    _chaves_reset_empresa = [
        "forcar_escolha_conta",
        "sel_conta_saida_padrao", "sel_conta_entrada_padrao", "filtro_pendencias",
        "sel_conta_grupo_filtrado", "historico_ultima_assinatura", "pend_contas_manuais",
        "pagina_pendencias_individual",
    ]
    for _chave in _chaves_reset_empresa:
        st.session_state.pop(_chave, None)
    # selectboxes individuais de tratativa de pendencia (chave dinamica
    # por lancamento) - limpa todas de uma vez, nao da pra listar antes.
    for _chave in list(st.session_state.keys()):
        if _chave.startswith("sel_ci_"):
            del st.session_state[_chave]
    # os 3 file_uploader tem uma peculiaridade do Streamlit: apagar a
    # chave do session_state sozinho nao limpa visualmente o arquivo ja
    # selecionado - precisa trocar a propria key do widget (por isso o
    # contador "reset_seq" usado no key= deles mais abaixo).
    st.session_state["reset_seq"] = st.session_state.get("reset_seq", 0) + 1
    # limpa o cache de processamento (@st.cache_data) tambem - garante que
    # a proxima conciliacao roda 100% do zero, sem reaproveitar nenhum
    # resultado (balancete/conta banco/conciliacao) calculado antes.
    st.cache_data.clear()


def _resetar_lancamento() -> None:
    """Limpa os arquivos e pendencias do lancamento atual (extrato,
    balancete, competencia, saldos) pra rodar a proxima competencia -
    mas MANTEM a empresa (cliente) e o modo de arquivo selecionados,
    ja que normalmente e a mesma empresa que vai lancar o mes seguinte
    (diferente do botao "Novo lançamento" do topo, que zera tudo,
    inclusive a empresa, pra comecar outra do zero)."""
    _seq_atual = st.session_state.get("reset_seq", 0)
    _cliente_atual = st.session_state.get(f"sel_cliente_empresa_{_seq_atual}")
    _modo_atual = st.session_state.get(f"radio_modo_arquivos_{_seq_atual}")
    _resetar_empresa()
    _seq_novo = st.session_state.get("reset_seq", 0)
    if _cliente_atual:
        st.session_state[f"sel_cliente_empresa_{_seq_novo}"] = _cliente_atual
    if _modo_atual:
        st.session_state[f"radio_modo_arquivos_{_seq_novo}"] = _modo_atual


_cabecalho_app("🏦", "Conciliação Bancária Automatizada",
               "Extrato/fluxo de caixa × razão contábil × balancete → espelho + arquivo de importação Domínio")
_titulo_col, _reset_col = st.columns([5, 1.4])
with _titulo_col:
    st.caption(f"🏢 {st.session_state.get('escritorio_nome')}")
with _reset_col:
    if st.button(
        "🆕 Novo lançamento", use_container_width=True, key="btn_nova_empresa_topo",
        help="Limpa arquivos, parâmetros e cache, pra começar a conciliação de outra empresa do zero.",
    ):
        _resetar_empresa()
        st.rerun()

# Alem dos file_uploader, o selectbox de empresa e o radio de modo de
# arquivo tambem sofrem da mesma peculiaridade do Streamlit (apagar a
# chave do session_state sozinho nao reseta visualmente o valor ja
# escolhido) - por isso usam o mesmo sufixo "reset_seq" no key= deles.
_reset_seq = st.session_state.get("reset_seq", 0)

# ---------------------------------------------------------------------------
# Deteccao automatica de arquivos numa pasta
# ---------------------------------------------------------------------------

_PADROES = {
    "extrato": ["extrato", "fluxo", "movimento", "ofx"],
    "razao": ["razao", "razão", "livro razao"],
    "balancete": ["balancete", "balanco", "balanço"],
}


def _identificar_arquivos_na_pasta(pasta: Path) -> dict:
    """Varre a pasta e tenta identificar extrato/razao/balancete pelo nome.
    Retorna dict {categoria: [candidatos]} - nao decide sozinho quando ha
    mais de um candidato, deixa o usuario escolher na interface."""
    candidatos = {k: [] for k in _PADROES}
    exts_validas = {".ofx", ".csv", ".pdf", ".xlsx"}
    for f in pasta.iterdir():
        if not f.is_file() or f.suffix.lower() not in exts_validas:
            continue
        nome = f.name.lower()
        for categoria, termos in _PADROES.items():
            if any(t in nome for t in termos):
                candidatos[categoria].append(f)
    return candidatos


# ---------------------------------------------------------------------------
# Sidebar - parametros gerais
# ---------------------------------------------------------------------------

with st.sidebar:
    st.header("Parâmetros")

    _escritorio_id_atual = st.session_state.get("escritorio_id")
    _lista_clientes = clientes.listar_clientes(_escritorio_id_atual)
    _flash("flash_cliente_salvo")

    empresa_codigo: Optional[str] = None
    empresa_nome_selecionado: Optional[str] = None
    if _lista_clientes:
        _opcoes_cliente = ["(selecione)"] + [f"{c['nome']} — {c['codigo_dominio']}" for c in _lista_clientes]
        _escolha_cliente = st.selectbox(
            "Empresa (cliente) *", _opcoes_cliente, key=f"sel_cliente_empresa_{_reset_seq}",
        )
        if _escolha_cliente != "(selecione)":
            _cliente_sel = _lista_clientes[_opcoes_cliente.index(_escolha_cliente) - 1]
            empresa_codigo = _cliente_sel["codigo_dominio"]
            empresa_nome_selecionado = _cliente_sel["nome"]
    else:
        st.info("Nenhum cliente cadastrado ainda — cadastre um abaixo.")

    with st.expander("➕ Cadastrar novo cliente"):
        with st.form("novo_cliente_form", clear_on_submit=True):
            _cliente_nome_novo = st.text_input("Nome do cliente")
            _cliente_codigo_novo = st.text_input("Código da empresa no Domínio")
            _salvar_cliente = st.form_submit_button("Cadastrar cliente", type="primary")
        if _salvar_cliente:
            if not _cliente_nome_novo.strip() or not _cliente_codigo_novo.strip():
                st.error("Informe nome e código da empresa.")
            else:
                _ok, _msg = clientes.criar_cliente(
                    _escritorio_id_atual, _cliente_nome_novo.strip(), _cliente_codigo_novo.strip()
                )
                if _ok:
                    _flash("flash_cliente_salvo", f"✅ {_msg}")
                    st.rerun()
                else:
                    st.error(_msg)

        if _lista_clientes:
            st.caption("Remover cliente cadastrado:")
            for _c in _lista_clientes:
                _cc1, _cc2 = st.columns([4, 1])
                with _cc1:
                    st.caption(f"{_c['nome']} — {_c['codigo_dominio']}")
                with _cc2:
                    if st.button("🗑️", key=f"remover_cliente_{_c['id']}"):
                        clientes.remover_cliente(_c["id"], _escritorio_id_atual)
                        _flash("flash_cliente_salvo", f"✅ Cliente '{_c['nome']}' removido.")
                        st.rerun()

    competencia = st.text_input(
        "Competência (MM-AAAA)",
        value="",
        placeholder="Ex: 01-2026 — deixe em branco p/ detectar do balancete",
        help="Se deixado em branco, a competência é detectada automaticamente a partir do texto do balancete informado.",
        key=f"input_competencia_{_reset_seq}",
    )

    col1, col2 = st.columns(2)
    with col1:
        saldo_inicial_razao = st.number_input(
            "Saldo inicial razão (R$)", value=0.0, step=0.01, format="%.2f",
            key=f"input_saldo_razao_{_reset_seq}",
        )
    with col2:
        saldo_inicial_extrato = st.number_input(
            "Saldo inicial extrato (R$)", value=0.0, step=0.01, format="%.2f",
            key=f"input_saldo_extrato_{_reset_seq}",
        )

    with st.expander("Avançado"):
        dias_tolerancia = st.number_input(
            "Dias de tolerância no match (cheques)", value=0, min_value=0, max_value=15,
            key=f"input_dias_tolerancia_{_reset_seq}",
        )
        usar_sugestoes = st.checkbox(
            "Sugerir contrapartidas automaticamente pelo balancete", value=True,
            help="Analisa o balancete (contas analíticas) e cruza com o histórico do extrato por CPF/CNPJ, "
                 "nome e palavras-chave. Só aplica sozinho quando a confiança é alta e marca a origem no "
                 "espelho; o restante aparece como dica.",
            key=f"input_usar_sugestoes_{_reset_seq}",
        )
        cod_historico = st.text_input(
            "Código de histórico padrão Domínio", value="",
            help="Confirme contra a tabela de históricos do escritório antes de importar.",
            key=f"input_cod_historico_{_reset_seq}",
        )

st.divider()

# ---------------------------------------------------------------------------
# Escolha de origem dos arquivos: upload ou pasta
# ---------------------------------------------------------------------------

modo = st.radio(
    "Como fornecer os arquivos?", ["Upload de arquivos", "Caminho de uma pasta"],
    horizontal=True, key=f"radio_modo_arquivos_{_reset_seq}",
)

extrato_path: Optional[str] = None
razao_path: Optional[str] = None
balancete_path: Optional[str] = None

if "tmpdir" not in st.session_state:
    st.session_state.tmpdir = Path(tempfile.mkdtemp(prefix="conc_upload_"))
_tmpdir = st.session_state.tmpdir
_reset_seq = st.session_state.get("reset_seq", 0)


def _salvar_upload(uploaded_file, destino_nome: str) -> str:
    destino = _tmpdir / destino_nome
    destino.write_bytes(uploaded_file.getvalue())
    return str(destino)


if modo == "Upload de arquivos":
    c1, c2, c3 = st.columns(3)
    with c1:
        up_extrato = st.file_uploader(
            "Extrato / fluxo de caixa", type=["ofx", "csv", "pdf", "xlsx"], key=f"up_extrato_{_reset_seq}",
        )
    with c2:
        up_razao = st.file_uploader(
            "Razão contábil da conta (opcional)", type=["csv", "pdf", "xlsx"], key=f"up_razao_{_reset_seq}",
        )
    with c3:
        up_balancete = st.file_uploader(
            "Balancete", type=["csv", "pdf"], key=f"up_balancete_{_reset_seq}",
        )

    if up_extrato:
        extrato_path = _salvar_upload(up_extrato, f"extrato{Path(up_extrato.name).suffix}")
    if up_razao:
        razao_path = _salvar_upload(up_razao, f"razao{Path(up_razao.name).suffix}")
    if up_balancete:
        balancete_path = _salvar_upload(up_balancete, f"balancete{Path(up_balancete.name).suffix}")

else:
    st.warning(
        "⚠️ Esse caminho é lido no **servidor** onde o app está rodando (não no seu computador). "
        "Como este sistema fica hospedado na nuvem (hub.redeg7.com), ele não enxerga pastas do seu "
        "PC — use \"Upload de arquivos\" acima para enviar os arquivos diretamente daqui. Esta opção "
        "só funciona quando o app roda localmente na própria máquina onde os arquivos estão."
    )
    pasta_str = st.text_input(
        "Caminho da pasta com os arquivos", placeholder=r"C:\Clientes\EmpresaX\2026-01",
        key=f"input_pasta_caminho_{_reset_seq}",
    )
    if pasta_str:
        pasta = Path(pasta_str)
        if not pasta.is_dir():
            st.error(f"Pasta não encontrada no servidor: {pasta_str} — lembre-se que este caminho "
                     "precisa existir na máquina onde o app está rodando, não no seu computador.")
        else:
            candidatos = _identificar_arquivos_na_pasta(pasta)
            st.write("Arquivos identificados automaticamente (confira/ajuste antes de rodar):")
            c1, c2, c3 = st.columns(3)

            def _seletor(col, categoria, label):
                opcoes = candidatos[categoria] or list(pasta.glob("*"))
                opcoes_validas = [f for f in opcoes if f.is_file() and f.suffix.lower() in (".ofx", ".csv", ".pdf", ".xlsx")]
                nomes = ["(selecione)"] + [f.name for f in opcoes_validas]
                with col:
                    escolha = st.selectbox(label, nomes, key=f"sel_{categoria}_{_reset_seq}")
                if escolha != "(selecione)":
                    return str(pasta / escolha)
                return None

            extrato_path = _seletor(c1, "extrato", "Extrato")
            razao_path = _seletor(c2, "razao", "Razão (opcional)")
            balancete_path = _seletor(c3, "balancete", "Balancete")

# ---------------------------------------------------------------------------
# Conta banco: identificada automaticamente cruzando extrato x balancete.
# O usuario nao "lanca" nada aqui - so confirma se o app pedir, quando a
# identificacao automatica fica ambigua.
# ---------------------------------------------------------------------------


def _versao_arquivo(caminho: str) -> tuple:
    """(mtime, tamanho) do arquivo, usado como parte da CHAVE dos caches. O
    upload sempre grava no mesmo caminho (extrato.pdf, balancete.pdf...); se
    esse valor nao entrar na chave - parametro com "_" na frente NAO entra no
    Streamlit - trocar de extrato reaproveita a analise, a conta banco e a
    conciliacao do extrato anterior."""
    info = Path(caminho).stat()
    return (info.st_mtime_ns, info.st_size)


@st.cache_data(show_spinner=False)
def _parse_balancete_cached(path: str, versao: tuple):
    return cb.parse_balancete(path)


@st.cache_data(show_spinner=False)
def _detectar_conta_banco_cached(extrato_path: str, extrato_versao: tuple,
                                  balancete_path: str, balancete_versao: tuple):
    contas = _parse_balancete_cached(balancete_path, balancete_versao)
    return cb.detectar_conta_banco(extrato_path, contas)


@st.cache_data(show_spinner=False)
def _analisar_extrato_cached(extrato_path: str, extrato_versao: tuple):
    return cb.analisar_extrato(extrato_path)


@st.cache_data(show_spinner=False)
def _diagnostico_conta_cached(extrato_path: str, extrato_versao: tuple,
                              balancete_path: str, balancete_versao: tuple):
    contas = _parse_balancete_cached(balancete_path, balancete_versao)
    return cb.diagnosticar_conta_banco(extrato_path, contas)


def _mostrar_analise_extrato(caminho: str) -> None:
    try:
        a = _analisar_extrato_cached(caminho, _versao_arquivo(caminho))
    except Exception as exc:
        st.warning(f"Não consegui ler o extrato para analisar: {exc}")
        return
    banco = (a.instituicao or (a.banco or "").title() or "não identificado")
    with st.expander(f"🔎 Análise do extrato — {banco} · {a.qtd} lançamento(s)", expanded=False):
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Banco", banco, help=f"Formato do arquivo: {a.formato}"
                  + (f" · código do banco {a.banco_codigo}" if a.banco_codigo else ""))
        c2.metric("Conta", a.conta or "—", help="Número da conta lido do próprio extrato "
                  "(usado para casar com o nome da conta no balancete).")
        periodo = (f"{a.periodo_inicio:%d/%m/%Y} a {a.periodo_fim:%d/%m/%Y}"
                   if a.periodo_inicio and a.periodo_fim else "—")
        c3.metric("Período", periodo)
        c4.metric("Lançamentos", a.qtd)
        d1, d2, d3 = st.columns(3)
        d1.metric("Entradas", cb.fmt_money(a.entradas))
        d2.metric("Saídas", cb.fmt_money(a.saidas))
        d3.metric("Saldo informado no arquivo",
                  cb.fmt_money(a.saldo_final_informado) if a.saldo_final_informado is not None else "—")


conta_contabil: Optional[str] = None

if extrato_path:
    _mostrar_analise_extrato(extrato_path)

if balancete_path:
    try:
        contas_balancete = _parse_balancete_cached(balancete_path, _versao_arquivo(balancete_path))
    except Exception as exc:
        st.error(f"Erro ao ler o balancete: {exc}")
        contas_balancete = []

    _contas_nome_ilegivel = [
        c for c in contas_balancete if c.nome.startswith(cb.NOME_ILEGIVEL_BALANCETE_PREFIXO)
    ]
    if _contas_nome_ilegivel:
        with st.expander(
            f"⚠️ {len(_contas_nome_ilegivel)} conta(s) do balancete com nome ilegível "
            "(código recuperado, mas o nome não — clique para ver os códigos)"
        ):
            st.caption(
                "Nome comprido demais ficou sobreposto ao código no PDF de origem — o código foi "
                "recuperado (aparece como \"não identificado\" na lista de contas), mas confira o "
                "nome real no balancete original pela classificação antes de vincular:"
            )
            st.write(", ".join(f"{c.codigo} ({c.classificacao})" for c in _contas_nome_ilegivel))

    if contas_balancete:
        conta_auto = None
        if extrato_path:
            conta_auto = _detectar_conta_banco_cached(
                extrato_path, _versao_arquivo(extrato_path),
                balancete_path, _versao_arquivo(balancete_path),
            )

        _assinatura_extrato = Path(extrato_path).stat().st_size if extrato_path else None
        if (st.session_state.get("forcar_escolha_conta")
                and st.session_state.get("forcar_escolha_conta_assinatura") != _assinatura_extrato):
            st.session_state["forcar_escolha_conta"] = False

        if conta_auto and not st.session_state.get("forcar_escolha_conta"):
            conta_contabil = conta_auto.nome
            st.success(f"Conta banco identificada automaticamente a partir do extrato: "
                       f"{conta_auto.codigo} — {conta_auto.nome}")
            if st.button("Não é essa conta — escolher manualmente"):
                st.session_state["forcar_escolha_conta"] = True
                st.session_state["forcar_escolha_conta_assinatura"] = _assinatura_extrato
                st.rerun()
        else:
            if not extrato_path:
                st.info("Informe o extrato para o app tentar identificar a conta banco automaticamente "
                         "(cruzando o banco do extrato com o balancete).")
            else:
                st.warning("Não consegui identificar a conta banco automaticamente a partir do extrato — "
                            "confirme qual é, abaixo (o balancete continua sendo a fonte de verdade).")
                try:
                    st.info(_diagnostico_conta_cached(
                        extrato_path, _versao_arquivo(extrato_path),
                        balancete_path, _versao_arquivo(balancete_path),
                    ))
                except Exception:
                    pass
            provaveis = cb.contas_provaveis_banco(contas_balancete)
            mostrar_todas = st.checkbox(
                "Mostrar todas as contas do balancete (em vez de só as prováveis de banco/caixa)",
                value=not provaveis,
            )
            opcoes = contas_balancete if (mostrar_todas or not provaveis) else provaveis
            rotulos = ["(selecione)"] + [f"{c.codigo} — {c.nome}" for c in opcoes]
            escolha = st.selectbox(
                "Conta banco a conciliar (lida do balancete) *", rotulos, key=f"sel_conta_banco_{_reset_seq}",
            )
            if escolha != "(selecione)":
                conta_contabil = opcoes[rotulos.index(escolha) - 1].nome
                if st.session_state.get("forcar_escolha_conta"):
                    if st.button("Voltar para identificação automática"):
                        st.session_state["forcar_escolha_conta"] = False
                        st.rerun()
else:
    st.info("Informe o balancete acima para o app identificar, a partir dele, qual conta banco será conciliada.")

st.divider()

# ---------------------------------------------------------------------------
# Execucao
# ---------------------------------------------------------------------------

pronto = all([extrato_path, balancete_path, empresa_codigo, conta_contabil])

if not pronto:
    st.info("Preencha o código da empresa, informe extrato + balancete (razão é opcional) e escolha a conta banco "
             "(a partir do balancete) — a conciliação roda automaticamente assim que tudo estiver pronto. "
             "Competência também é opcional: se deixada em branco, é detectada do balancete.")

if pronto:

    def _mtime(path: Optional[str]) -> tuple:
        return _versao_arquivo(path) if path else (0, 0)

    @st.cache_data(show_spinner=False)
    def _processar_cached(
        extrato_path, razao_path, balancete_path, conta_contabil, competencia,
        saldo_inicial_razao, saldo_inicial_extrato, dias_tolerancia,
        extrato_versao, razao_versao, balancete_versao, usar_sugestoes=True,
    ):
        log = []
        _print_original = print
        import builtins
        def _capture_print(*a, **kw):
            log.append(" ".join(str(x) for x in a))
        builtins.print = _capture_print
        try:
            resultado = cb.processar(
                extrato_path=extrato_path,
                razao_path=razao_path,
                balancete_path=balancete_path,
                conta_contabil_nome=conta_contabil,
                competencia=competencia or None,
                saldo_inicial_razao=saldo_inicial_razao,
                saldo_inicial_extrato=saldo_inicial_extrato,
                dias_tolerancia=dias_tolerancia,
                usar_sugestoes=usar_sugestoes,
            )
        finally:
            builtins.print = _print_original
        return resultado, log

    out_dir = _tmpdir / "saida"
    out_dir.mkdir(exist_ok=True)

    with st.spinner("Conciliando automaticamente..."):
        try:
            # cache_data devolve uma COPIA a cada chamada - seguro mutar
            # `resultado` abaixo (aplicar_contrapartida_padrao) sem
            # corromper o que ficou em cache.
            resultado, log = _processar_cached(
                extrato_path, razao_path, balancete_path, conta_contabil, competencia,
                saldo_inicial_razao, saldo_inicial_extrato, int(dias_tolerancia),
                _mtime(extrato_path), _mtime(razao_path), _mtime(balancete_path),
                bool(usar_sugestoes),
            )
        except Exception as exc:
            st.error(f"Erro ao processar: {exc}")
            st.stop()

    if not razao_path:
        st.info("Razão não informada — todos os itens do extrato foram tratados como pendentes de lançamento "
                 "(sem uma razão prévia para comparar).")

    # -----------------------------------------------------------------
    # `resultado` vem de @st.cache_data (uma COPIA nova a cada rerun) -
    # entao as escolhas manuais (grupo filtrado / individual) de reruns
    # anteriores precisam ser reaplicadas aqui, ANTES de contar quantas
    # pendencias restam, senao o contador nunca desce e cada selecao
    # dispara um st.rerun() que reaplica de novo -> loop infinito.
    # -----------------------------------------------------------------
    def _chave_estavel_mov(idx: int, mov) -> str:
        return f"{idx}_{mov.data.isoformat()}_{round(mov.valor, 2)}_{hash(mov.descricao)}"

    _idx_por_mov = {id(m): i for i, m in enumerate(resultado.pendentes_banco)}
    _pend_manuais = st.session_state.setdefault("pend_contas_manuais", {})
    if _pend_manuais:
        for _idx_mov, _mov in enumerate(resultado.pendentes_banco):
            if _mov.status != "conta_nao_identificada":
                continue
            _codigo_salvo = _pend_manuais.get(_chave_estavel_mov(_idx_mov, _mov))
            if _codigo_salvo:
                cb.aplicar_contrapartida_padrao(
                    [_mov], resultado.conta_banco,
                    conta_saida_codigo=_codigo_salvo, conta_entrada_codigo=_codigo_salvo,
                )

    # -----------------------------------------------------------------
    # Correcao em massa: pendencias sem contrapartida especifica podem
    # receber uma conta padrao (ex.: Fornecedores / Adiantamento de
    # Clientes) aplicada de uma vez a TODAS as saidas/entradas nessa
    # situacao - assim elas entram no arquivo de importacao Dominio em
    # vez de ficarem de fora. O balancete continua sendo a fonte: so
    # aparecem contas que realmente existem nele.
    # -----------------------------------------------------------------
    _nome_por_codigo = {c.codigo: c.nome for c in resultado.contas}
    _sugeridas_auto = [m for m in resultado.pendentes_banco if (m.categoria or "").startswith("Sugerida")]
    if _sugeridas_auto:
        with st.expander(
            f"💡 {len(_sugeridas_auto)} contrapartida(s) sugerida(s) automaticamente pelo balancete — revise"
        ):
            st.caption("Aplicadas sozinhas por terem alta confiança (CPF/CNPJ ou nome da conta no histórico, "
                       "ou palavra-chave com uma única conta possível). Para trocar alguma, desligue a "
                       "sugestão automática em Avançado e trate pelo agrupamento/filtro abaixo.")
            if len(_sugeridas_auto) > 300:
                st.caption(f"Mostrando as primeiras 300 de {len(_sugeridas_auto)} (lista completa no espelho "
                           "e na memória .csv para download).")
            st.dataframe(
                [{
                    "Data": f"{m.data:%d/%m/%Y}", "Valor": cb.fmt_money(m.valor), "Histórico": m.descricao[:80],
                    "Conta": f"{(m.conta_debito if m.valor < 0 else m.conta_credito)} — "
                             f"{_nome_por_codigo.get(m.conta_debito if m.valor < 0 else m.conta_credito, '')}",
                    "Motivo": (m.categoria or "").replace("Sugerida: ", ""),
                } for m in _sugeridas_auto[:300]],
                use_container_width=True, hide_index=True,
            )

    pendentes_sem_conta = [m for m in resultado.pendentes_banco if m.status == "conta_nao_identificada"]
    qtd_saida = sum(1 for m in pendentes_sem_conta if m.valor < 0)
    qtd_entrada = sum(1 for m in pendentes_sem_conta if m.valor >= 0)
    conta_saida_codigo: Optional[str] = None
    conta_entrada_codigo: Optional[str] = None

    if pendentes_sem_conta:
        st.warning(
            f"{len(pendentes_sem_conta)} pendência(s) sem contrapartida específica identificada "
            f"({qtd_saida} saída(s), {qtd_entrada} entrada(s)) — sem uma conta escolhida abaixo, "
            "elas ficam de fora do arquivo de importação Domínio (nunca inventamos o código)."
        )
        rotulos_contas = ["(não atribuir)"] + [f"{c.codigo} — {c.nome}" for c in resultado.contas]
        csa, cse = st.columns(2)
        if qtd_saida:
            with csa:
                escolha = st.selectbox(
                    f"Conta padrão para as {qtd_saida} saída(s) sem fornecedor identificado",
                    rotulos_contas, key="sel_conta_saida_padrao",
                )
                if escolha != "(não atribuir)":
                    conta_saida_codigo = escolha.split(" — ")[0]
        if qtd_entrada:
            with cse:
                escolha = st.selectbox(
                    f"Conta padrão para as {qtd_entrada} entrada(s) sem identificação",
                    rotulos_contas, key="sel_conta_entrada_padrao",
                )
                if escolha != "(não atribuir)":
                    conta_entrada_codigo = escolha.split(" — ")[0]

        if conta_saida_codigo or conta_entrada_codigo:
            qtd_aplicados = cb.aplicar_contrapartida_padrao(
                resultado.pendentes_banco, resultado.conta_banco,
                conta_saida_codigo=conta_saida_codigo, conta_entrada_codigo=conta_entrada_codigo,
            )
            st.success(f"{qtd_aplicados} pendência(s) resolvida(s) com a conta padrão escolhida — "
                       "já entram no arquivo de importação Domínio abaixo.")

        # -------------------------------------------------------------
        # Filtro + tratativa agrupada ou individual: a conta padrao acima
        # so cobre "todas as saidas"/"todas as entradas" de uma vez - aqui
        # da pra filtrar por descricao (ex.: nome de um fornecedor) e
        # aplicar uma conta so aquele grupo filtrado, ou linha por linha.
        # -------------------------------------------------------------
        pendentes_restantes = [m for m in resultado.pendentes_banco if m.status == "conta_nao_identificada"]
        if pendentes_restantes:
            _grupos_fav = cb.agrupar_por_favorecido(pendentes_restantes)
            with st.expander(
                f"👥 Tratar por favorecido — {len(_grupos_fav)} grupo(s) para {len(pendentes_restantes)} pendência(s)"
            ):
                st.caption("Agrupa os lançamentos do mesmo CPF/CNPJ ou nome. Escolha a conta uma vez e ela vale "
                           "para todos do grupo. Os mais frequentes aparecem primeiro; as dicas (💡) vêm da "
                           "análise do balancete.")
                _FAV_POR_PAGINA = 15
                _total_pag_fav = max(1, -(-len(_grupos_fav) // _FAV_POR_PAGINA))
                _pag_fav = 1
                if _total_pag_fav > 1:
                    _pag_fav = st.number_input("Página de grupos", min_value=1, max_value=_total_pag_fav,
                                               step=1, key="pagina_favorecidos")
                for _g in _grupos_fav[(_pag_fav - 1) * _FAV_POR_PAGINA:_pag_fav * _FAV_POR_PAGINA]:
                    _dica = next((m.sugestoes[0] for m in _g.movimentos if m.sugestoes), None)
                    _opcoes_g = list(rotulos_contas)
                    if _dica:
                        _rot_dica = f"{_dica.codigo} — {_dica.nome}"
                        if _rot_dica in _opcoes_g:
                            _opcoes_g.remove(_rot_dica)
                            _opcoes_g.insert(1, f"💡 {_rot_dica}")
                    fg1, fg2, fg3 = st.columns([3, 2, 4])
                    with fg1:
                        st.write(f"**{_g.rotulo[:45]}**")
                        st.caption(f"{len(_g.movimentos)} lançamento(s) · {cb.fmt_money(_g.total)}"
                                   + (f" · {_dica.motivo}" if _dica else ""))
                    with fg3:
                        _esc_g = st.selectbox("Conta", _opcoes_g, key=f"sel_fav_{hash(_g.chave)}",
                                              label_visibility="collapsed")
                    if _esc_g != "(não atribuir)":
                        _cod_g = _esc_g.replace("💡 ", "").split(" — ")[0]
                        for _m in _g.movimentos:
                            _pend_manuais[_chave_estavel_mov(_idx_por_mov[id(_m)], _m)] = _cod_g
                        cb.aplicar_contrapartida_padrao(
                            _g.movimentos, resultado.conta_banco,
                            conta_saida_codigo=_cod_g, conta_entrada_codigo=_cod_g,
                        )
                        st.rerun()

        pendentes_restantes = [m for m in resultado.pendentes_banco if m.status == "conta_nao_identificada"]
        if pendentes_restantes:
            with st.expander(
                f"🔍 Filtrar e tratar pendências agrupadas ou individualmente "
                f"({len(pendentes_restantes)} restante(s))"
            ):
                filtro = st.text_input(
                    "Filtrar por descrição (ex.: nome do fornecedor/cliente)",
                    key="filtro_pendencias",
                )
                filtradas = (
                    [m for m in pendentes_restantes if filtro.strip().lower() in m.descricao.lower()]
                    if filtro.strip() else pendentes_restantes
                )
                st.caption(
                    f"{len(filtradas)} pendência(s) encontrada(s)"
                    + (" com esse filtro." if filtro.strip() else ".")
                )

                if filtradas:
                    st.markdown("**Aplicar uma conta a todas as pendências filtradas de uma vez (agrupado):**")
                    cg1, cg2 = st.columns([3, 1])
                    with cg1:
                        escolha_grupo = st.selectbox(
                            "Conta para o grupo filtrado", rotulos_contas, key="sel_conta_grupo_filtrado",
                        )
                    with cg2:
                        st.write("")
                        aplicar_grupo = st.button("Aplicar ao grupo")
                    if aplicar_grupo:
                        if escolha_grupo == "(não atribuir)":
                            st.error("Escolha uma conta antes de aplicar ao grupo.")
                        else:
                            codigo_grupo = escolha_grupo.split(" — ")[0]
                            for _mov_grupo in filtradas:
                                _chave = _chave_estavel_mov(_idx_por_mov[id(_mov_grupo)], _mov_grupo)
                                _pend_manuais[_chave] = codigo_grupo
                            qtd_grupo = cb.aplicar_contrapartida_padrao(
                                filtradas, resultado.conta_banco,
                                conta_saida_codigo=codigo_grupo, conta_entrada_codigo=codigo_grupo,
                            )
                            st.success(f"{qtd_grupo} pendência(s) do grupo filtrado resolvida(s).")
                            st.rerun()

                    st.markdown("**Ou tratar uma pendência por vez (individual):**")
                    # Renderizar um st.selectbox com TODO o plano de contas pra
                    # cada pendencia de uma vez trava a tela por minutos quando
                    # ha centenas delas - por isso so mostra ate 30 por pagina
                    # (nao um limite bloqueante: da pra folhear todas as
                    # pendencias, filtradas ou nao, 30 em 30).
                    _PAGINA_TAMANHO = 30
                    _total_paginas = max(1, -(-len(filtradas) // _PAGINA_TAMANHO))
                    _chave_pagina = "pagina_pendencias_individual"
                    if st.session_state.get(_chave_pagina, 1) > _total_paginas:
                        st.session_state[_chave_pagina] = _total_paginas
                    if _total_paginas > 1:
                        _pc1, _pc2 = st.columns([1, 3])
                        with _pc1:
                            _pagina_atual = st.number_input(
                                "Página", min_value=1, max_value=_total_paginas, step=1,
                                key=_chave_pagina,
                            )
                        with _pc2:
                            st.write("")
                            st.caption(f"{len(filtradas)} pendência(s) no total — {_PAGINA_TAMANHO} por página "
                                       f"({_total_paginas} página(s)).")
                    else:
                        _pagina_atual = 1
                    _inicio_pagina = (_pagina_atual - 1) * _PAGINA_TAMANHO
                    for _idx_ind, mov in enumerate(filtradas[_inicio_pagina:_inicio_pagina + _PAGINA_TAMANHO]):
                        chave_ind = (
                            f"sel_ci_{_inicio_pagina + _idx_ind}_"
                            f"{hash((mov.data, round(mov.valor, 2), mov.descricao))}"
                        )
                        ci1, ci2, ci3 = st.columns([2, 3, 3])
                        with ci1:
                            st.caption(f"{mov.data:%d/%m/%Y} · {cb.fmt_money(mov.valor)}")
                        with ci2:
                            st.caption(mov.descricao[:70])
                        with ci3:
                            escolha_ind = st.selectbox(
                                "Conta", rotulos_contas, key=chave_ind, label_visibility="collapsed",
                            )
                        if escolha_ind != "(não atribuir)":
                            codigo_ind = escolha_ind.split(" — ")[0]
                            _chave_ind_estavel = _chave_estavel_mov(_idx_por_mov[id(mov)], mov)
                            if _pend_manuais.get(_chave_ind_estavel) != codigo_ind:
                                _pend_manuais[_chave_ind_estavel] = codigo_ind
                                cb.aplicar_contrapartida_padrao(
                                    [mov], resultado.conta_banco,
                                    conta_saida_codigo=codigo_ind, conta_entrada_codigo=codigo_ind,
                                )
                                st.rerun()

    log_saidas = []
    _print_original = print
    import builtins
    def _capture_print(*a, **kw):
        log_saidas.append(" ".join(str(x) for x in a))
    builtins.print = _capture_print
    try:
        info = cb.gerar_saidas(str(out_dir), resultado, empresa_codigo=empresa_codigo, cod_historico=cod_historico)
    finally:
        builtins.print = _print_original

    # so grava no historico quando a combinacao de entradas mudar - sem
    # isso, qualquer clique na tela (Streamlit reexecuta o script inteiro
    # a cada interacao) duplicaria o lancamento no historico.
    _assinatura_execucao = (
        empresa_codigo, competencia, conta_contabil,
        _mtime(extrato_path), _mtime(razao_path), _mtime(balancete_path),
    )
    if st.session_state.get("historico_ultima_assinatura") != _assinatura_execucao:
        historico.registrar(
            escritorio_id=st.session_state.get("escritorio_id"),
            usuario=st.session_state.get("usuario_logado"),
            empresa_codigo=empresa_codigo,
            empresa_nome=empresa_nome_selecionado,
        )
        st.session_state["historico_ultima_assinatura"] = _assinatura_execucao

    if info.get("aviso_ocr"):
        qtd_alertas = info.get("qtd_alertas_valor", 0)
        detalhe_alertas = (
            f" **{qtd_alertas} lançamento(s)** ficaram marcados com ⚠️ no espelho abaixo — o valor "
            "lido não bateu com a variação do saldo impresso no extrato, então comece a conferência "
            "por eles." if qtd_alertas else
            " Nenhum lançamento ficou marcado como divergente do saldo impresso, mas ainda assim "
            "vale uma conferência rápida."
        )
        st.error(
            "⚠️ O extrato foi lido via **OCR** (reconhecimento de imagem), porque o PDF não tinha "
            "texto real embutido — comum em PDFs gerados por \"Imprimir em PDF\" do navegador. "
            "OCR pode errar dígitos em valores monetários." + detalhe_alertas
        )

    st.success(f"Conciliação concluída automaticamente — competência: {resultado.competencia}.")

    with st.expander("Log de execução"):
        _linhas_log = [l for bloco in (log + log_saidas) for l in str(bloco).splitlines()]
        if len(_linhas_log) > 150:
            st.caption(f"Log com {len(_linhas_log)} linhas — mostrando as primeiras 150.")
            _linhas_log = _linhas_log[:150]
        st.code("\n".join(_linhas_log))

    espelho_path = info["espelho_path"]
    memoria_path = info["memoria_path"]
    import_path = info["import_path"]

    espelho_texto = espelho_path.read_text(encoding="utf-8")
    diferenca_ok = "DIFERENCA: R$ 0,00" in espelho_texto or "DIFERENCA: -R$ 0,00" in espelho_texto
    if diferenca_ok:
        st.success("Saldo fechou com tolerância ZERO ✓")
    else:
        st.warning("Saldo NÃO fechou — revise as pendências abaixo antes de importar.")

    st.caption(f"Arquivo de importação Domínio: {info['qtd_prontos']} lançamento(s) pronto(s) "
               f"(de {len(resultado.pendentes_banco)} pendência(s) do extrato).")

    st.subheader("Espelho de conciliação")
    st.markdown(_espelho_para_tela(espelho_texto))

    st.subheader("Downloads")
    dl1, dl2, dl3, dl4 = st.columns(4)
    with dl1:
        st.download_button("⬇ Espelho (.md)", espelho_path.read_bytes(),
                            file_name=espelho_path.name, mime="text/markdown")
    with dl2:
        st.download_button("⬇ Memória (.csv)", memoria_path.read_bytes(),
                            file_name=memoria_path.name, mime="text/csv")
    with dl3:
        st.download_button("⬇ Importação Domínio (.txt)", import_path.read_bytes(),
                            file_name=import_path.name, mime="text/plain")
    with dl4:
        if st.button(
            "🆕 Novo lançamento", use_container_width=True, key="btn_novo_lancamento_downloads",
            help="Limpa extrato, balancete, competência e pendências deste lançamento, pra rodar o "
                 "próximo (mantém a empresa selecionada).",
        ):
            _resetar_lancamento()
            st.rerun()

    st.caption("Antes de importar no Domínio: confira o código de histórico contra a tabela do escritório. "
               "O .txt de importação segue sempre o leiaute de 10 colunas separadas por ';' — pendências "
               "marcadas 'A CONFIRMAR' no espelho acima nunca entram nesse arquivo com texto inválido; "
               "elas só entram quando resolvidas (individualmente ou via conta padrão em massa acima).")
