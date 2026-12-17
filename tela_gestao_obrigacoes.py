"""Telas da Gestão de Obrigações do Hub (dados em gestao_obrigacoes.py).
Chamadas por tela_obrigacoes.render quando a seção escolhida no menu
lateral é uma destas: Lista de Entregas, Cadastro de Empresas, Cadastro de
Obrigações, Regimes, Base de conhecimento, Consultar documentos, Documentos
recebidos, Robô e e-mail."""

from __future__ import annotations

import hashlib
import html
from datetime import date, datetime, timedelta

import streamlit as st

import gestao_obrigacoes as go

SECOES = [
    ("Lista de Entregas", ":material/task_alt:"),
    ("Documentos recebidos", ":material/inbox:"),
    ("Cadastro de Empresas", ":material/business:"),
    ("Cadastro de Obrigações", ":material/rule:"),
    ("Regimes", ":material/account_tree:"),
    ("Departamentos", ":material/forward_to_inbox:"),
    ("Base de conhecimento", ":material/menu_book:"),
    ("Consultar documentos", ":material/plagiarism:"),
    ("Robô e e-mail", ":material/smart_toy:"),
]
NOMES = [s[0] for s in SECOES]
_SO_ADMIN = {"Robô e e-mail"}


def _ok(msg: str) -> None:
    st.session_state["go_msg"] = msg


def _msg() -> None:
    m = st.session_state.pop("go_msg", None)
    if m:
        st.success(m)


def _sel(evento, linhas):
    try:
        i = evento.selection.rows[0]
    except (AttributeError, IndexError, TypeError):
        return None
    return linhas[i] if 0 <= i < len(linhas) else None


def _escolha_ou_digite(alvo, rotulo: str, opcoes: list[str], atual, chave: str):
    """Selectbox que aceita digitar um valor novo (Streamlit novo); no antigo,
    cai num campo de texto."""
    try:
        return alvo.selectbox(rotulo, opcoes, index=opcoes.index(atual) if atual in opcoes else None,
                              accept_new_options=True, placeholder="Escolha ou digite", key=chave)
    except TypeError:
        return alvo.text_input(rotulo, atual or "", key=chave, help=("Ex.: " + ", ".join(opcoes[:6])) if opcoes else None)


def render(secao: str, esc: str, usuario: str, pode_configurar: bool) -> None:
    _msg()
    if secao in _SO_ADMIN and not pode_configurar:
        st.info("Só o administrador do escritório acessa esta tela.")
        return
    {"Lista de Entregas": _lista, "Documentos recebidos": _documentos, "Cadastro de Empresas": _empresas,
     "Cadastro de Obrigações": _obrigacoes, "Regimes": _regimes, "Departamentos": _departamentos,
     "Base de conhecimento": _base,
     "Consultar documentos": _consultar, "Robô e e-mail": _robo}[secao](esc, usuario, pode_configurar)


# ---------------------------------------------------------------- lista de entregas

_POR_PAGINA_ENT = 20
_SIT_CHECK = [("Pendentes", go.PENDENTE), ("Entregues", go.ENTREGUE), ("Dispensadas", go.DISPENSADA)]
_COR_SIT = {"Atrasada": ("#fff", "#d9534f", "Atrasada!"), "Vence hoje": ("#fff", "#f0ad4e", "Vence hoje"),
            "Pendente": ("#3c763d", "transparent", ""), "Entregue": ("#fff", "#5cb85c", "Entregue"),
            "Entregue com atraso": ("#fff", "#8a9a3b", "Entregue c/ atraso"),
            "Dispensada": ("#fff", "#999", "Dispensada")}


def _mes_txt(d) -> str:
    return f"{go.MESES[d.month - 1][:3]}/{d.year}" if d else ""


def _final_cnpj(cnpj: str) -> str:
    d = go.so_digitos(cnpj)
    return d[-6:-2] + "-" + d[-2:] if len(d) == 14 else d


def _acao_entrega(eid: int, modo: str) -> None:
    st.session_state["go_l_acao"] = (eid, modo)


def _marcadas() -> set:
    """Ids marcados para o lote (valem entre as páginas da lista)."""
    return st.session_state.setdefault("go_l_marcadas", set())


def _marcar(chave: str, ids: list[int]) -> None:
    if st.session_state.get(chave):
        _marcadas().update(ids)
    else:
        _marcadas().difference_update(ids)


def _marcar_todas(ids: list[int]) -> None:
    st.session_state["go_l_marcadas"] = set(ids)


def _abrir_lote(modo: str) -> None:
    st.session_state["go_l_lote"] = modo


def _lista(esc: str, usuario: str, pode_configurar: bool) -> None:
    hoje = datetime.now(go.FUSO).date()
    # Entregas geradas sozinhas (mês corrente e próximo); a API também gera todo dia.
    if st.session_state.get("go_l_auto") != (esc, hoje):
        try:
            go.garantir_entregas(esc, hoje)
        except Exception:  # noqa: BLE001 - a lista abre mesmo assim
            pass
        st.session_state["go_l_auto"] = (esc, hoje)
    r = go.resumo(esc, hoje)
    st.markdown(
        "<div style='display:flex;gap:1.4rem;flex-wrap:wrap;font-size:.9rem;margin-bottom:.3rem'>"
        f"<span>Pendentes no prazo: <b>{r['pendentes']}</b></span>"
        f"<span style='color:#d9534f'>Atrasadas: <b>{r['atrasadas']}</b></span>"
        f"<span style='color:#e08e0b'>Vencem em 5 dias: <b>{r['vencem_5d']}</b></span>"
        f"<span style='color:#3c763d'>Entregues no mês: <b>{r['entregues_mes']}</b></span>"
        f"<span>Documentos para conferir: <b>{r['conferir']}</b></span></div>", unsafe_allow_html=True)

    ini_padrao = go.somar_meses(hoje.replace(day=1), -1)
    fim_padrao = go.somar_meses(hoje.replace(day=1), 1) - timedelta(days=1)
    f = st.columns([3, 0.9, 0.9, 0.9, 0.9])
    busca = go.sem_acento(f[0].text_input("Filtrar por Empresa", placeholder="Nome, código, CNPJ ou obrigação",
                                          key="go_l_busca"))
    marc = [s for (rot, s), c in zip(_SIT_CHECK, f[1:4])
            if c.checkbox(rot, value=(s == go.PENDENTE), key=f"go_l_ck_{s}")]
    so_atraso = f[4].checkbox("Só atrasadas", key="go_l_ck_atr")
    with st.expander("Filtros", icon=":material/filter_list:"):
        a = st.columns(4)
        meses = [None] + [go.somar_meses(hoje.replace(day=1), i) for i in range(-24, 13)]
        comp_de = a[0].selectbox("Competência de", meses, format_func=lambda d: _mes_txt(d) or "—", key="go_l_cde")
        comp_ate = a[1].selectbox("Competência até", meses, format_func=lambda d: _mes_txt(d) or "—", key="go_l_cate")
        prazo = a[2].date_input("Prazo de / até", (ini_padrao, fim_padrao), format="DD/MM/YYYY", key="go_l_prazo")
        baixa = a[3].date_input("Entregue/dispensada de / até", (), format="DD/MM/YYYY", key="go_l_baixa")
    p_ini, p_fim = (tuple(prazo) + (None, None))[:2] if prazo else (None, None)
    b_ini, b_fim = (tuple(baixa) + (None, None))[:2] if baixa else (None, None)
    entregas = go.buscar_entregas(esc, p_ini, p_fim or p_ini, comp_de, comp_ate, marc or None,
                                  b_ini, b_fim or b_ini) if marc else []
    with st.expander("Departamento, obrigação e responsável", expanded=False, icon=":material/tune:") as _x:
        b = st.columns(3)
        deptos = b[0].multiselect("Dpto", sorted({e["departamento"] or "Sem departamento" for e in entregas}),
                                  key="go_l_dep", placeholder="Todos")
        obrs = b[1].multiselect("Obrigação", sorted({e["obrigacao"] for e in entregas}), key="go_l_obr",
                                placeholder="Todas")
        resps = b[2].multiselect("Responsável", sorted({e["responsavel"] for e in entregas if e.get("responsavel")}),
                                 key="go_l_resp", placeholder="Todos")
        if pode_configurar and st.button("Gerar agora as entregas que faltam", type="tertiary", key="go_gerar",
                                         help="As entregas do mês e do próximo já são geradas sozinhas todo dia; "
                                              "use depois de mudar empresas, regimes ou prazos."):
            _ok(f"{go.garantir_entregas(esc, hoje)} entrega(s) criada(s).")
            st.rerun()

    def passa(e):
        if so_atraso and go.situacao_entrega(e, hoje) != "Atrasada":
            return False
        if deptos and (e["departamento"] or "Sem departamento") not in deptos:
            return False
        if obrs and e["obrigacao"] not in obrs or resps and e.get("responsavel") not in resps:
            return False
        return not busca or busca in go.sem_acento(
            f"{e['empresa']} {e.get('empresa_codigo') or ''} {e['cnpj']} {go.formatar_cnpj(e['cnpj'])} {e['obrigacao']}")
    vis = [e for e in entregas if passa(e)]
    if not marc:
        st.info("Marque Pendentes, Entregues ou Dispensadas.")
        return
    if not vis:
        st.info("Nenhuma entrega com esses filtros.")
        return

    paginas = max(1, -(-len(vis) // _POR_PAGINA_ENT))
    pag = min(st.session_state.get("go_l_pag", 1), paginas)
    st.markdown(
        "<style>[class*='st-key-go_l_obr_'] button p{color:#c9302c;font-weight:600;text-align:left}"
        "[class*='st-key-go_l_obr_'] button{padding:0;min-height:0;justify-content:flex-start}"
        "[class*='st-key-go_l_lin_']{border-top:1px solid rgba(128,128,128,.25);padding-top:.35rem;gap:.2rem}"
        "[class*='st-key-go_l_lin_'] p{margin-bottom:0}"
        ".go-cab{font-size:.8rem;font-weight:700;opacity:.75}"
        ".go-sel{padding:1px 7px;border-radius:4px;font-size:.78rem;font-weight:700;white-space:nowrap}</style>",
        unsafe_allow_html=True)
    da_pagina = vis[(pag - 1) * _POR_PAGINA_ENT: pag * _POR_PAGINA_ENT]
    pend = [e for e in vis if e["status"] == go.PENDENTE]
    # só conta o que está no filtro: nada escondido entra no lote
    lote = [e for e in pend if e["id"] in _marcadas()]
    if pend:
        l = st.columns([1.5, 1.5, 1.7, 1.3, 1.6], vertical_alignment="center")
        l[0].button(f"Dar baixa em lote ({len(lote)})", icon=":material/thumb_up:", type="primary", key="go_l_lote_ent",
                    disabled=not lote, on_click=_abrir_lote, args=("entregar",), use_container_width=True)
        l[1].button(f"Dispensar em lote ({len(lote)})", icon=":material/close:", key="go_l_lote_disp",
                    disabled=not lote, on_click=_abrir_lote, args=("dispensar",), use_container_width=True)
        l[2].button(f"Marcar todas do filtro ({len(pend)})", key="go_l_todas", type="tertiary",
                    disabled=len(lote) == len(pend), on_click=_marcar_todas, args=([e["id"] for e in pend],))
        l[3].button("Limpar seleção", key="go_l_nenhuma", type="tertiary", disabled=not lote,
                    on_click=_marcar_todas, args=([],))
    larg = [0.3, 4, 1.9, 2.2, 1.1, 1.3, 0.45, 0.45]
    cab = st.columns(larg, vertical_alignment="center")
    pend_pag = [e["id"] for e in da_pagina if e["status"] == go.PENDENTE]
    if pend_pag:
        st.session_state["go_l_sel_pag"] = all(i in _marcadas() for i in pend_pag)
        cab[0].checkbox("Marcar a página", key="go_l_sel_pag", label_visibility="collapsed",
                        help="Marcar todas desta página", on_change=_marcar, args=("go_l_sel_pag", pend_pag))
    for c, t in zip(cab[1:], ["Obrigação / Empresa", "Prazo", "Dpto - Resp.", "Compet.", "Protocolo", "", ""]):
        c.markdown(f"<span class='go-cab'>{t}</span>", unsafe_allow_html=True)
    for e in da_pagina:
        sit = go.situacao_entrega(e, hoje)
        if sit == "Pendente" and e.get("prazo") == hoje:
            sit = "Vence hoje"
        cor, fundo, rotulo = _COR_SIT.get(sit, ("#333", "transparent", sit))
        with st.container(key=f"go_l_lin_{e['id']}"):
            sel, *c = st.columns(larg, vertical_alignment="center")
            if e["status"] == go.PENDENTE:
                k = f"go_l_sel_{e['id']}"
                st.session_state[k] = e["id"] in _marcadas()
                sel.checkbox("Marcar", key=k, label_visibility="collapsed", on_change=_marcar, args=(k, [e["id"]]))
            c[0].button(e["obrigacao"], key=f"go_l_obr_{e['id']}", type="tertiary", on_click=_acao_entrega,
                        args=(e["id"], "ver"), help="Abrir a entrega")
            cod = e.get("empresa_codigo") or ""
            c[0].markdown(f"<span style='font-size:.85rem'>{html.escape(e['empresa'])} "
                          f"<span style='opacity:.6'>[{html.escape(str(cod)) + ' | ' if cod else ''}"
                          f"{_final_cnpj(e['cnpj'])}]</span></span>", unsafe_allow_html=True)
            selo = f" <span class='go-sel' style='color:{cor};background:{fundo}'>{rotulo}</span>" if rotulo else ""
            c[1].markdown(f"{go.data_br(e['prazo'])}{selo}", unsafe_allow_html=True)
            dr = " - ".join(x for x in (e["departamento"] or "", e.get("responsavel") or "") if x) or "—"
            c[2].markdown(f"<span style='font-size:.85rem'>{html.escape(dr)}</span>", unsafe_allow_html=True)
            ccomp = "#c9302c" if sit == "Atrasada" else "inherit"
            c[3].markdown(f"<span style='color:{ccomp};font-size:.85rem'>{_mes_txt(e['competencia'])}</span>",
                          unsafe_allow_html=True)
            extra = (e.get("protocolo") or "") + (" 💬" if e.get("comentario") or e.get("justificativa") else "") \
                + (" 📎" if e.get("nome_arquivo") else "")
            c[4].markdown(f"<span style='font-size:.8rem'>{html.escape(extra.strip()) or '—'}</span>",
                          unsafe_allow_html=True)
            if e["status"] == go.PENDENTE:
                c[5].button("", icon=":material/close:", key=f"go_l_disp_{e['id']}", help="Dispensar",
                            on_click=_acao_entrega, args=(e["id"], "dispensar"))
                c[6].button("", icon=":material/thumb_up:", key=f"go_l_ent_{e['id']}", help="Entregar (dar baixa)",
                            on_click=_acao_entrega, args=(e["id"], "entregar"))
            else:
                c[6].button("", icon=":material/undo:", key=f"go_l_reab_{e['id']}", help="Reabrir",
                            on_click=_acao_entrega, args=(e["id"], "ver"))
    n1, n2, n3 = st.columns([1, 2, 1])
    if n1.button("‹ Anterior", disabled=pag <= 1, key="go_l_ant", use_container_width=True):
        st.session_state["go_l_pag"] = pag - 1
        st.rerun()
    n2.markdown(f"<div style='text-align:center;padding-top:.4rem'>Página {pag} de {paginas} · "
                f"{len(vis)} entrega(s)</div>", unsafe_allow_html=True)
    if n3.button("Próxima ›", disabled=pag >= paginas, key="go_l_prox", use_container_width=True):
        st.session_state["go_l_pag"] = pag + 1
        st.rerun()

    modo_lote = st.session_state.pop("go_l_lote", None)
    acao = st.session_state.pop("go_l_acao", None)
    if modo_lote and lote:
        _dialogo_lote(esc, usuario, lote, hoje, modo_lote)
    elif acao:
        sel = next((x for x in vis if x["id"] == acao[0]), None)
        if sel:
            _dialogo_entrega(esc, usuario, sel, hoje, acao[1])


@st.dialog("Em lote", width="large")
def _dialogo_lote(esc: str, usuario: str, lote: list[dict], hoje: date, modo: str) -> None:
    dispensar = modo == "dispensar"
    exigem = [] if dispensar else [e for e in lote if e.get("exigir_robo")]
    valem = [e for e in lote if e not in exigem]
    st.markdown(f"**{'Dispensar' if dispensar else 'Dar baixa em'} {len(valem)} entrega(s)**")
    if exigem:
        st.warning(f"Fora do lote: {len(exigem)}. Continua pendente o que exige o documento: "
                   + ", ".join(sorted({e["obrigacao"] for e in exigem})) + ".")
    if not valem:
        return
    st.dataframe([{"Obrigação": e["obrigacao"], "Empresa": e["empresa"], "Competência": _mes_txt(e["competencia"]),
                   "Prazo": go.data_br(e["prazo"]), "Situação": go.situacao_entrega(e, hoje)} for e in valem],
                 hide_index=True, use_container_width=True, height=min(38 + 35 * len(valem), 260))
    just = st.text_area("Justificativa (vale para todas)", key="go_l_lote_just")
    if not dispensar:
        st.caption("A baixa em lote não envia documento nem e-mail ao cliente.")
    if st.button("Confirmar", type="primary", key="go_l_lote_ok", icon=":material/check:"):
        try:
            r = go.baixar_em_lote(esc, [e["id"] for e in valem], usuario, just, dispensar)
        except go.ErroGestao as x:
            st.error(str(x))
            return
        _marcar_todas([])
        _ok(f"{r['feitas']} entrega(s) {'dispensada(s)' if dispensar else 'com baixa'} em lote.")
        st.rerun()


@st.dialog("Entrega", width="large")
def _dialogo_entrega(esc: str, usuario: str, e: dict, hoje: date, modo: str) -> None:
    _baixa(esc, usuario, e, hoje, modo)


def _baixa(esc: str, usuario: str, e: dict, hoje: date, modo: str = "entregar") -> None:
    st.markdown(f"**{html.escape(e['obrigacao'])}**  \n{html.escape(e['empresa'])} · "
                f"{go.formatar_cnpj(e['cnpj'])}")
    st.caption(f"Competência {go.competencia_txt(e['competencia'])} · prazo {go.data_br(e['prazo'])} · "
               f"{go.situacao_entrega(e, hoje)}"
               + (f" · {e['departamento']}" if e.get("departamento") else "")
               + (f" · resp. {e['responsavel']}" if e.get("responsavel") else ""))
    if e["status"] != go.PENDENTE:
        st.write(f"Por {e.get('entregue_por') or '—'} em {go.data_br(e.get('entregue_em'))}"
                 + (f" · protocolo {e['protocolo']}" if e.get("protocolo") else "")
                 + (f" · e-mail para {e['email_para']}" if e.get("email_para") else ""))
        for rot, campo in (("Justificativa", "justificativa"), ("Comentário", "comentario"),
                           ("Arquivo", "nome_arquivo")):
            if e.get(campo):
                st.write(f"{rot}: {e[campo]}")
        if st.button("Reabrir", key=f"go_reabrir_{e['id']}", icon=":material/undo:"):
            go.reabrir(esc, e["id"])
            _ok("Entrega reaberta.")
            st.rerun()
        return
    if modo == "dispensar":
        just = st.text_area("Justificativa da dispensa", key=f"go_just_{e['id']}")
        if st.button("Dispensar", type="primary", key=f"go_disp_{e['id']}", icon=":material/close:"):
            try:
                go.dispensar(esc, e["id"], usuario, just)
                _ok("Entrega dispensada.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))
        return
    c1, c2 = st.columns(2)
    protocolo = c1.text_input("Número do protocolo da entrega", key=f"go_prot_{e['id']}")
    comentario = c2.text_input("Comentário", key=f"go_com_{e['id']}")
    arq = st.file_uploader("Anexar o documento (PDF) — envia ao cliente e dá baixa", type=["pdf"],
                           key=f"go_arq_{e['id']}")
    b1, b2 = st.columns([1, 1])
    if b1.button("OK - Salvar", type="primary", key=f"go_ok_{e['id']}", use_container_width=True,
                 icon=":material/thumb_up:"):
        try:
            if arq is not None:
                _anexar(esc, usuario, e, arq)
            elif e.get("exigir_robo"):
                raise go.ErroGestao("Esta obrigação exige o documento: anexe o PDF (ou mande pela pasta do "
                                    "robô) para dar baixa.")
            else:
                go.dar_baixa(esc, e["id"], usuario, protocolo, comentario)
                _ok("Baixa registrada.")
            st.rerun()
        except go.ErroGestao as x:
            st.error(str(x))
    if b2.button("Dispensar…", key=f"go_ir_disp_{e['id']}", use_container_width=True):
        st.session_state["go_l_acao"] = (e["id"], "dispensar")
        st.rerun()


def _anexar(esc: str, usuario: str, e: dict, arq) -> None:
    """Anexo pela tela: grava o documento e processa como conferido para esta entrega."""
    import hashlib
    from gestao_obrigacoes import auth
    dados = arq.getvalue()
    if dados[:4] != b"%PDF":
        raise go.ErroGestao("O arquivo não é um PDF")
    with auth.conectar() as conn:
        doc_id = conn.execute("""
            INSERT INTO obg_documentos (escritorio_id, nome_arquivo, sha256, tamanho, conteudo, texto, origem,
                                        enviado_por, status) VALUES (%s,%s,%s,%s,%s,%s,'tela',%s,'conferir')
            RETURNING id""", (esc, arq.name, hashlib.sha256(dados).hexdigest(), len(dados), dados,
                              go.extrair_texto_pdf(dados)[:200000], usuario)).fetchone()["id"]
        conn.commit()
    r = go.processar_documento(esc, doc_id, usuario, manual={"empresa_id": e["empresa_id"],
                                                             "obrigacao_id": e["obrigacao_id"],
                                                             "competencia": e["competencia"]})
    _ok(_texto_resultado(r))


def _texto_resultado(r: dict) -> str:
    if r["status"] == go.DOC_ENVIADO:
        return f"Documento enviado por e-mail e baixa dada ({r.get('obrigacao')} · {r.get('empresa')})."
    if r["status"] == go.DOC_BAIXADO:
        return "Baixa dada sem e-mail" + (f": {r['motivo']}" if r.get("motivo") else ".")
    return f"{go.STATUS_DOC.get(r['status'], r['status'])}: {r.get('motivo') or ''}"


# ---------------------------------------------------------------- documentos recebidos

def _documentos(esc: str, usuario: str, pode_configurar: bool) -> None:
    f1, f2 = st.columns([1.3, 3])
    filtro = f1.selectbox("Mostrar", ["Para conferir", "Todos", "Enviados", "E-mail agendado", "Com erro no e-mail",
                                      "Duplicados"],
                          key="go_d_filtro")
    status = {"Para conferir": [go.DOC_CONFERIR, go.DOC_ERRO_ENVIO], "Enviados": [go.DOC_ENVIADO, go.DOC_BAIXADO],
              "Com erro no e-mail": [go.DOC_ERRO_ENVIO], "Duplicados": [go.DOC_DUPLICADO],
              "E-mail agendado": [go.DOC_AGENDADO]}.get(filtro)
    docs = go.listar_documentos(esc, status)
    with f2.expander("Enviar PDF pela tela (o mesmo que soltar na pasta do robô)"):
        arqs = st.file_uploader("PDFs", type=["pdf"], accept_multiple_files=True, key="go_d_up")
        if arqs and st.button("Processar", key="go_d_proc"):
            res = []
            for a in arqs:
                try:
                    r = go.receber_documento(esc, a.name, a.getvalue(), usuario, origem="tela")
                    res.append(f"{a.name}: {_texto_resultado(r)}")
                except go.ErroGestao as x:
                    res.append(f"{a.name}: {x}")
            _ok("  \n".join(res))
            st.rerun()
    st.caption(f"{len(docs)} documento(s). Clique numa linha para conferir.")
    if not docs:
        return
    dados = [{"Recebido": go.data_br(d["recebido_em"]), "Arquivo": d["nome_arquivo"],
              "Situação": go.STATUS_DOC.get(d["status"], d["status"]), "Empresa": d.get("empresa") or "",
              "Obrigação": d.get("obrigacao") or "", "Competência": go.competencia_txt(d.get("competencia")),
              "Como": go.METODOS.get(d.get("metodo") or "", ""),
              "Motivo / erro": d.get("email_erro") or (d.get("motivo") if d["status"] != go.DOC_ENVIADO else ""),
              "E-mail para": d.get("email_para") or "", "Salvo em": d.get("destino") or ""} for d in docs]
    ev = st.dataframe(dados, hide_index=True, use_container_width=True, height=420, key="go_tab_docs",
                      on_select="rerun", selection_mode="single-row")
    sel = _sel(ev, docs)
    if sel:
        _conferir(esc, usuario, sel)


def _conferir(esc: str, usuario: str, d: dict) -> None:
    with st.container(border=True):
        st.markdown(f"**{html.escape(d['nome_arquivo'])}** — {go.STATUS_DOC.get(d['status'], d['status'])}")
        if d.get("motivo"):
            st.caption(d["motivo"])
        if d.get("caminho_origem"):
            st.caption(f"Pasta de origem: {d['caminho_origem']}")
        nome, conteudo = go.conteudo_documento(esc, d["id"])
        st.download_button("Baixar PDF", conteudo, file_name=nome, mime="application/pdf", key=f"go_dl_{d['id']}")
        empresas = [e for e in go.listar_empresas(esc) if e["ativa"]]
        if not empresas:
            st.info("Cadastre as empresas primeiro.")
            return
        ids = [e["id"] for e in empresas]
        c1, c2, c3 = st.columns([2, 2, 1])
        eid = c1.selectbox("Empresa", ids, index=ids.index(d["empresa_id"]) if d.get("empresa_id") in ids else 0,
                           format_func=lambda i: next(f"{e['razao']} · {go.formatar_cnpj(e['cnpj'])} · "
                                                      f"{e.get('regime') or 'sem regime'}"
                                                      for e in empresas if e["id"] == i), key=f"go_c_emp_{d['id']}")
        from gestao_obrigacoes import auth
        with auth.conectar() as conn:
            obs = go.obrigacoes_da_empresa(conn, esc, [eid]).get(eid, [])
        if not obs:
            c2.warning("A empresa não tem obrigações (confira o regime dela).")
            return
        oids = [o["id"] for o in obs]
        oid = c2.selectbox("Obrigação (do regime da empresa)", oids,
                           index=oids.index(d["obrigacao_id"]) if d.get("obrigacao_id") in oids else 0,
                           format_func=lambda i: next(o["nome"] for o in obs if o["id"] == i), key=f"go_c_ob_{d['id']}")
        comp_padrao = d.get("competencia") or go.somar_meses(date.today().replace(day=1), -1)
        comp_txt = c3.text_input("Competência (MM/AAAA)", value=go.competencia_txt(comp_padrao),
                                 key=f"go_c_comp_{d['id']}")
        b1, b2 = st.columns([1, 1])
        if b1.button("Confirmar, enviar e dar baixa", type="primary", key=f"go_c_ok_{d['id']}"):
            comp = go._ler_competencia(comp_txt)
            if not comp:
                st.error("Competência inválida (use MM/AAAA).")
                return
            try:
                r = go.processar_documento(esc, d["id"], usuario, manual={"empresa_id": eid, "obrigacao_id": oid,
                                                                          "competencia": comp})
                _ok(_texto_resultado(r) + " O robô move o arquivo na pasta do PC na próxima volta.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))
        if b2.button("Descartar", key=f"go_c_desc_{d['id']}"):
            go.descartar_documento(esc, d["id"])
            _ok("Documento descartado.")
            st.rerun()
        if st.checkbox("Ver o texto lido do PDF", key=f"go_c_txt_{d['id']}"):
            st.code(go.extrair_texto_pdf(conteudo)[:6000] or "(PDF sem texto: escaneado?)")


# ---------------------------------------------------------------- empresas

def _empresas(esc: str, usuario: str, pode_configurar: bool) -> None:
    edit = st.session_state.get("go_e_edit")
    if edit:
        _tela_empresa(esc, None if edit == "nova" else int(edit))
        return
    empresas = go.listar_empresas(esc)
    regimes = go.listar_regimes(esc)
    f1, f2, f3, f4 = st.columns([2.2, 1.4, 1, 1.2])
    busca = go.sem_acento(f1.text_input("Procurar", placeholder="Razão, fantasia, CNPJ ou código", key="go_e_busca"))
    reg = f2.selectbox("Regime", ["Todos"] + [r["nome"] for r in regimes], key="go_e_reg")
    situ = f3.selectbox("Situação", ["Ativas", "Inativas", "Todas"], key="go_e_sit")
    f4.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    if f4.button("Nova empresa", icon=":material/add_circle:", type="primary", use_container_width=True,
                 key="go_e_nova"):
        _abrir_empresa("nova")
        st.rerun()
    vis = [e for e in empresas
           if (not busca or busca in go.sem_acento(f"{e['razao']} {e.get('fantasia')} {e['cnpj']} {e.get('codigo')}"))
           and (reg == "Todos" or e.get("regime") == reg)
           and (situ == "Todas" or e["ativa"] == (situ == "Ativas"))]
    paginas = max(1, -(-len(vis) // _POR_PAGINA))
    pag = min(st.session_state.get("go_e_pag", 1), paginas)
    p1, p2, p3 = st.columns([4, 0.5, 0.5])
    p1.caption(f"{len(vis)} de {len(empresas)} empresa(s) · pág {pag}/{paginas} · clique no nome da empresa para "
               "abrir o cadastro")
    if p2.button("", icon=":material/chevron_left:", key="go_e_ant", disabled=pag <= 1, use_container_width=True):
        st.session_state["go_e_pag"] = pag - 1
        st.rerun()
    if p3.button("", icon=":material/chevron_right:", key="go_e_prox", disabled=pag >= paginas,
                 use_container_width=True):
        st.session_state["go_e_pag"] = pag + 1
        st.rerun()
    pesos = [0.6, 3, 2.2, 2, 1.5, 1.6, 0.7]
    st.markdown("<style>[class*='st-key-go_e_abrir_'] button p{color:#4aa3df;font-weight:600;text-align:left}"
                "[class*='st-key-go_e_abrir_'] button{padding:0;min-height:0;justify-content:flex-start}"
                "[class*='st-key-go_e_lin_']{border-top:1px solid rgba(128,128,128,.25);padding-top:.4rem}</style>",
                unsafe_allow_html=True)
    with st.container(border=True):
        h = st.columns(pesos)
        for col, t in zip(h, ["**Cód.**", "**Razão social**", "**Nome fantasia**", "**CNPJ/CPF**", "**Cidade**",
                              "**Regime**", "**Ativa**"]):
            col.markdown(t)
        for e in vis[(pag - 1) * _POR_PAGINA: pag * _POR_PAGINA]:
            c = st.container(key=f"go_e_lin_{e['id']}").columns(pesos, vertical_alignment="center")
            c[0].markdown(html.escape(str(e.get("codigo") or "")))
            c[1].button(e["razao"], key=f"go_e_abrir_{e['id']}", type="tertiary", on_click=_abrir_empresa,
                        args=(e["id"],), help="Abrir o cadastro da empresa")
            c[2].markdown(html.escape(e.get("fantasia") or ""))
            c[3].markdown(go.formatar_cnpj(e["cnpj"]))
            c[4].markdown(html.escape(f"{e.get('cidade') or ''}{' [' + e['uf'] + ']' if e.get('uf') else ''}"))
            c[5].markdown(html.escape(e.get("regime") or "Indefinido"))
            c[6].markdown(_sn(e["ativa"]))
        if not vis:
            st.caption("Nenhuma empresa com esses filtros.")


def _abrir_empresa(valor) -> None:
    st.session_state["go_e_edit"] = valor
    st.session_state["go_e_form_ver"] = st.session_state.get("go_e_form_ver", 0) + 1


def _limpar_form_empresa(sufixo) -> None:
    for chave in [c for c in st.session_state if str(c).startswith(f"go_fe_{sufixo}_")]:
        del st.session_state[chave]


def _ini(chave: str, valor) -> None:
    if chave not in st.session_state:
        st.session_state[chave] = valor


def _buscar_cnpj(k: str, regimes: list[dict]) -> None:
    """Callback do botão Pesquisar: consulta a Receita e preenche os campos."""
    try:
        d = go.consultar_cnpj(st.session_state.get(f"{k}_cnpj", ""))
    except go.ErroGestao as e:
        st.session_state[f"{k}_cnpj_msg"] = ("erro", str(e))
        return
    st.session_state[f"{k}_cnpj"] = go.formatar_cnpj(d["cnpj"])
    for campo, chave in (("razao", "razao"), ("fantasia", "fant"), ("cidade", "cid"), ("uf", "uf"),
                         ("endereco", "end"), ("numero", "num"), ("complemento", "compl"), ("cep", "cep"),
                         ("bairro", "bairro"), ("telefone", "fone")):
        if d.get(campo):
            st.session_state[f"{k}_{chave}"] = d[campo]
    if d.get("inscricoes_estaduais") and not any(x.get("Inscrição estadual") for x in
                                                 st.session_state.get(f"{k}_ie_base") or []):
        st.session_state[f"{k}_ie_base"] = [{"Inscrição estadual": x["ie"], "Data": None, "UF": x["uf"]}
                                            for x in d["inscricoes_estaduais"]]
        st.session_state[f"{k}_ie_ver"] = st.session_state.get(f"{k}_ie_ver", 0) + 1
    sug = go.regime_sugerido(d, regimes)
    if sug and not st.session_state.get(f"{k}_reg"):
        st.session_state[f"{k}_reg"] = sug
    contatos = st.session_state.get(f"{k}_cont_base") or []
    if not any((c.get("Nome") or c.get("E-mail")) for c in contatos):
        novos = [{"Nome": s["nome"].title(), "Cargo": s["cargo"], "E-mail": "", "Celular": "",
                  "Departamentos": [], "Recebe e-mail": True} for s in d.get("socios", [])[:5]]
        if d.get("email"):
            if novos:
                novos[0]["E-mail"] = d["email"]
                novos[0]["Celular"] = d.get("telefone") or ""
            else:
                novos = [{"Nome": d["razao"], "Cargo": "", "E-mail": d["email"], "Celular": d.get("telefone") or "",
                          "Departamentos": [], "Recebe e-mail": True}]
        if novos:
            st.session_state[f"{k}_cont_base"] = novos
            st.session_state[f"{k}_cont_ver"] = st.session_state.get(f"{k}_cont_ver", 0) + 1
    extra = []
    if d.get("situacao"):
        extra.append(f"situação {d['situacao']}")
    if d.get("mei"):
        extra.append("optante pelo MEI")
    elif d.get("simples"):
        extra.append("optante pelo Simples Nacional")
    st.session_state[f"{k}_cnpj_msg"] = ("ok", "Dados da Receita preenchidos" + (f" ({', '.join(extra)})" if extra else "")
                                         + ". Confira e clique em Salvar.")


def _tela_empresa(esc: str, empresa_id) -> None:
    regimes = go.listar_regimes(esc)
    e = go.obter_empresa(esc, empresa_id) if empresa_id else {"contatos": [], "ajustes": {}, "ativa": True}
    if empresa_id and not e:
        st.session_state.pop("go_e_edit", None)
        st.rerun()
    k = f"go_fe_{empresa_id or 'nova'}_{st.session_state.get('go_e_form_ver', 0)}"
    obs = go.listar_obrigacoes(esc)
    deptos = sorted({o["departamento"] for o in obs if o.get("departamento")}
                    | {d for c in e["contatos"] for d in (c.get("departamentos") or [])})

    t1, t2 = st.columns([5, 1])
    t1.caption("Empresas › Cadastro de empresa cliente do escritório")
    if t2.button("Voltar", icon=":material/undo:", key=f"{k}_voltar_top", use_container_width=True):
        st.session_state.pop("go_e_edit", None)
        st.rerun()

    _ini(f"{k}_cnpj", go.formatar_cnpj(e.get("cnpj")))
    _ini(f"{k}_reg", e.get("regime_id") or 0)
    _ini(f"{k}_grupo", e.get("grupo") or "")
    _ini(f"{k}_cod", e.get("codigo") or "")
    _ini(f"{k}_razao", e.get("razao") or "")
    _ini(f"{k}_ativa", bool(e.get("ativa", True)))
    _ini(f"{k}_fant", e.get("fantasia") or "")
    _ini(f"{k}_cid", e.get("cidade") or "")
    _ini(f"{k}_uf", e.get("uf") or "")
    for chave, campo in (("end", "endereco"), ("num", "numero"), ("compl", "complemento"), ("cep", "cep"),
                         ("bairro", "bairro"), ("fone", "telefone"), ("site", "website"), ("nire", "nire"),
                         ("im", "insc_municipal"), ("outros", "outros_ids")):
        _ini(f"{k}_{chave}", e.get(campo) or "")
    _ini(f"{k}_imdata", e.get("insc_municipal_data"))
    _ini(f"{k}_isenta", bool(e.get("ie_isenta")))
    _ini(f"{k}_ie_base", [{"Inscrição estadual": x.get("ie") or "",
                           "Data": _data_ou_none(x.get("data")), "UF": x.get("uf") or ""}
                          for x in (e.get("inscricoes_estaduais") or [])])
    _ini(f"{k}_cont_base", [{"Nome": x.get("nome") or "", "Cargo": x.get("cargo") or "", "E-mail": x.get("email") or "",
                             "Celular": x.get("celular") or "", "Departamentos": list(x.get("departamentos") or []),
                             "Recebe e-mail": bool(x.get("recebe", True))} for x in e["contatos"]])

    with st.container(border=True):
        c = st.columns([1.4, 0.45, 1.6, 1.4, 0.8], vertical_alignment="bottom")
        cnpj = c[0].text_input("CNPJ / CPF", key=f"{k}_cnpj", placeholder="00.000.000/0000-00")
        c[1].button("", icon=":material/search:", key=f"{k}_buscar", help="Pesquisar o CNPJ na Receita e preencher",
                    on_click=_buscar_cnpj, args=(k, regimes), use_container_width=True)
        rids = [0] + [r["id"] for r in regimes if r.get("ativo", True) or r["id"] == e.get("regime_id")]
        if st.session_state.get(f"{k}_reg") not in rids:
            st.session_state[f"{k}_reg"] = 0
        regime_id = c[2].selectbox("Regime tributário", rids, key=f"{k}_reg",
                                   format_func=lambda i: "Indefinido" if not i else
                                   next(r["nome"] for r in regimes if r["id"] == i)) or None
        grupo = c[3].text_input("Grupo de empresas", key=f"{k}_grupo")
        codigo = c[4].text_input("ID empresa", key=f"{k}_cod")
        msg = st.session_state.pop(f"{k}_cnpj_msg", None)
        if msg:
            (st.success if msg[0] == "ok" else st.error)(msg[1])
        c = st.columns([2.4, 0.7, 1.8, 1.1, 0.5])
        razao = c[0].text_input("Razão social", key=f"{k}_razao")
        ativa = c[1].selectbox("Ativa?", [True, False], format_func=_sn, key=f"{k}_ativa")
        fantasia = c[2].text_input("Nome fantasia", key=f"{k}_fant")
        cidade = c[3].text_input("Cidade", key=f"{k}_cid")
        uf = c[4].text_input("UF", key=f"{k}_uf", max_chars=2)
        c = st.columns([2.6, 0.7, 1.6, 1])
        endereco = c[0].text_input("Endereço", key=f"{k}_end")
        numero = c[1].text_input("Número", key=f"{k}_num")
        complemento = c[2].text_input("Complemento", key=f"{k}_compl")
        cep = c[3].text_input("CEP", key=f"{k}_cep")
        c = st.columns([1.6, 1.2, 1.8, 1.2])
        bairro = c[0].text_input("Bairro", key=f"{k}_bairro")
        fone = c[1].text_input("Fone(s)", key=f"{k}_fone")
        site = c[2].text_input("Website da empresa", key=f"{k}_site")
        nire = c[3].text_input("NIRE", key=f"{k}_nire")
        c = st.columns([1.2, 1, 2.8])
        im = c[0].text_input("Insc. municipal", key=f"{k}_im")
        im_data = c[1].date_input("Data da insc. municipal", key=f"{k}_imdata", format="DD/MM/YYYY")
        outros = c[2].text_input("Outros identificadores", key=f"{k}_outros", placeholder="Ex.: CPF / CEI / CAEPF")
        c = st.columns([4, 1], vertical_alignment="center")
        c[0].markdown("**Inscrições estaduais**")
        isenta = c[1].checkbox("Empresa isenta", key=f"{k}_isenta")
        ies = []
        if not isenta:
            ies = st.data_editor(
                st.session_state[f"{k}_ie_base"] or [{"Inscrição estadual": "", "Data": None, "UF": ""}],
                num_rows="dynamic", use_container_width=True, key=f"{k}_ie_{st.session_state.get(f'{k}_ie_ver', 0)}",
                column_config={"Inscrição estadual": st.column_config.TextColumn(width="large"),
                               "Data": st.column_config.DateColumn(format="DD/MM/YYYY"),
                               "UF": st.column_config.TextColumn(max_chars=2)})

        st.markdown("**Contatos na empresa** — quem recebe os documentos por e-mail. Em *Departamentos* escolha de "
                    "quais departamentos o contato recebe (vazio = recebe de todos).")
        base = st.session_state[f"{k}_cont_base"] or [{"Nome": "", "Cargo": "", "E-mail": "", "Celular": "",
                                                       "Departamentos": [], "Recebe e-mail": True}]
        multi = hasattr(st.column_config, "MultiselectColumn")
        if multi:
            col_dep = st.column_config.MultiselectColumn("Departamentos", options=deptos, accept_new_options=True,
                                                         width="large")
        else:  # Streamlit antigo: departamentos separados por vírgula
            base = [{**r, "Departamentos": ", ".join(r.get("Departamentos") or [])} for r in base]
            col_dep = st.column_config.TextColumn("Departamentos", help="Separados por vírgula: " + ", ".join(deptos),
                                                  width="large")
        editados = st.data_editor(
            base, num_rows="dynamic", use_container_width=True, key=f"{k}_cont_{st.session_state.get(f'{k}_cont_ver', 0)}",
            column_config={"Departamentos": col_dep, "Recebe e-mail": st.column_config.CheckboxColumn(default=True)})
        obs_txt = st.text_area("Observação", e.get("observacao") or "", key=f"{k}_obs", height=68)

    b = st.columns(2)
    if b[0].button("Salvar", icon=":material/save:", type="primary", key=f"{k}_salvar", use_container_width=True):
        contatos = [{"nome": r.get("Nome"), "cargo": r.get("Cargo"), "email": r.get("E-mail"),
                     "celular": r.get("Celular"), "recebe": r.get("Recebe e-mail", True) is not False,
                     "departamentos": _lista_deptos(r.get("Departamentos"))}
                    for r in editados]
        try:
            novo = go.salvar_empresa(esc, {"cnpj": cnpj, "codigo": codigo.strip() or None, "razao": razao.strip(),
                                           "fantasia": fantasia.strip() or None, "regime_id": regime_id,
                                           "grupo": grupo.strip() or None, "cidade": cidade.strip() or None,
                                           "uf": uf.strip().upper() or None, "ativa": ativa,
                                           "endereco": endereco.strip() or None, "numero": numero.strip() or None,
                                           "complemento": complemento.strip() or None,
                                           "cep": cep.strip() or None, "bairro": bairro.strip() or None,
                                           "telefone": fone.strip() or None, "website": site.strip() or None,
                                           "nire": nire.strip() or None, "insc_municipal": im.strip() or None,
                                           "insc_municipal_data": im_data, "ie_isenta": isenta,
                                           "outros_ids": outros.strip() or None,
                                           "inscricoes_estaduais": [
                                               {"ie": r.get("Inscrição estadual"), "data": r.get("Data"),
                                                "uf": r.get("UF")} for r in ies],
                                           "observacao": obs_txt.strip() or None, "contatos": contatos}, empresa_id)
            _abrir_empresa(novo)
            _ok("Empresa salva." if empresa_id else "Empresa cadastrada. Agora confira as obrigações dela abaixo.")
            st.rerun()
        except go.ErroGestao as x:
            st.error(str(x))
    if b[1].button("Voltar", icon=":material/undo:", key=f"{k}_voltar", use_container_width=True):
        st.session_state.pop("go_e_edit", None)
        st.rerun()

    if empresa_id:
        _obrigacoes_da_empresa(esc, empresa_id, e, obs)
    else:
        st.caption("Depois de salvar, aparecem aqui as obrigações da empresa (as do regime e as avulsas).")


def _data_ou_none(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _lista_deptos(v) -> list[str]:
    if isinstance(v, str):
        v = v.split(",")
    return [d.strip() for d in (v or []) if d and str(d).strip()]


def _ativar_obrigacao(esc: str, empresa_id: int, oid: int, chave: str) -> None:
    go.vincular_empresa(esc, oid, empresa_id, bool(st.session_state.get(chave)))


def _abrir_obrigacao(oid: int) -> None:
    st.session_state["ob_secao"] = "Cadastro de Obrigações"
    st.session_state["go_o_edit"] = oid


def _selos(x: dict) -> str:
    return (f":green[**{x['ok']}** no prazo] · :red[**{x['atraso']}** atraso] · "
            f":orange[**{x['vencendo']}** vencendo] · :blue[**{x['futuras']}** a vencer]")


def _obrigacoes_da_empresa(esc: str, empresa_id: int, e: dict, obs: list[dict]) -> None:
    hoje = datetime.now(go.FUSO).date()
    lista = go.obrigacoes_cadastro_empresa(esc, empresa_id, hoje)
    ativas = [x for x in lista if x["ativa"]]
    with st.container(border=True):
        st.markdown(f"**Obrigações dessa empresa** — {len(ativas)} ativa(s). Regime: "
                    f"{html.escape(e.get('regime') or 'indefinido')}.")
        ja = {x["id"] for x in ativas}
        opcoes = [o for o in obs if o["ativa"] and o["id"] not in ja]
        a, b = st.columns([5, 1], vertical_alignment="bottom")
        nova = a.selectbox("Adicionar obrigação", [o["id"] for o in opcoes], index=None, placeholder="Selecione...",
                           label_visibility="collapsed",
                           format_func=lambda i: next(f"{o['nome']} [{o.get('departamento') or 'sem departamento'}]"
                                                      for o in opcoes if o["id"] == i), key=f"go_eob_add_{empresa_id}")
        if b.button("Adicionar", icon=":material/add_circle:", type="primary", key=f"go_eob_addb_{empresa_id}",
                    disabled=nova is None, use_container_width=True):
            go.vincular_empresa(esc, nova, empresa_id, True)
            _ok("Obrigação adicionada a esta empresa.")
            st.rerun()
        if not lista:
            st.caption("Nenhuma obrigação. Escolha o regime da empresa (as obrigações do regime vêm sozinhas) ou "
                       "adicione acima.")
            return
        grupos: dict[str, list[dict]] = {}
        for x in lista:
            grupos.setdefault(x.get("departamento") or "Sem departamento", []).append(x)
        for depto, itens in grupos.items():
            soma = {c: sum(i[c] for i in itens if i["ativa"]) for c in ("ok", "atraso", "vencendo", "futuras")}
            n = sum(1 for i in itens if i["ativa"])
            with st.expander(f"**{depto}** · {n} obrigação(ões)   {_selos(soma)}"):
                for x in itens:
                    c = st.columns([2.6, 0.7, 3, 0.7, 1.4], vertical_alignment="center")
                    c[0].button(x["nome"], key=f"go_eob_ab_{empresa_id}_{x['id']}", type="tertiary",
                                on_click=_abrir_obrigacao, args=(x["id"],), help="Abrir a configuração da obrigação")
                    c[1].caption("Regime" if x["do_regime"] else "Avulsa")
                    c[2].markdown(_selos(x))
                    c[3].caption(f"{x.get('tempo_previsto') or 0} min")
                    chave = f"go_eob_at_{empresa_id}_{x['id']}"
                    st.session_state[chave] = bool(x["ativa"])
                    c[4].selectbox("Ativa?", [True, False], format_func=lambda v: f"Ativa? {_sn(v)}", key=chave,
                                   label_visibility="collapsed", on_change=_ativar_obrigacao,
                                   args=(esc, empresa_id, x["id"], chave))


# ---------------------------------------------------------------- obrigações

_POR_PAGINA = 15
_LEMBRAR = list(range(0, 46)) + list(range(50, 181, 10))
_SIM_NAO = [True, False]


def _sn(b) -> str:
    return "Sim" if b else "Não"


def _data_curta(regra: str, m: int) -> str:
    """Como no Acessórias: 20/Jan, 5DU/Jan, UDU/Jan."""
    mes = go.MESES[m - 1][:3]
    if not regra:
        return ""
    tipo, _, n = regra.partition(":")
    if tipo == "dia":
        return f"{int(n):02d}/{mes}"
    if tipo == "du":
        return f"{n}DU/{mes}"
    return f"UDU/{mes}"


def _datas_html(prazos: dict) -> str:
    itens = [_data_curta((prazos or {}).get(str(m), ""), m) for m in range(1, 13)]
    linhas = []
    for bloco in (itens[:6], itens[6:]):
        vis = [i for i in bloco if i]
        if vis:
            linhas.append(" ".join(vis))
    return "<br>".join(html.escape(l) for l in linhas) or "<span style='opacity:.5'>—</span>"


def _obrigacoes(esc: str, usuario: str, pode_configurar: bool) -> None:
    edit = st.session_state.get("go_o_edit")
    if edit:
        _tela_obrigacao(esc, None if edit == "nova" else int(edit))
        return
    obs = go.listar_obrigacoes(esc)
    qtd = go.qtd_empresas_por_obrigacao(esc)
    f1, f2, f3, f4 = st.columns([2.4, 1.4, 1, 1.2])
    busca = go.sem_acento(f1.text_input("Filtrar obrigação", key="go_o_busca", placeholder="Nome ou mininome"))
    deptos = sorted({o["departamento"] for o in obs if o.get("departamento")})
    depto = f2.selectbox("Departamento", ["Todos"] + deptos, key="go_o_depto")
    situ = f3.selectbox("Situação", ["Ativas", "Inativas", "Todas"], key="go_o_sit")
    f4.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    if f4.button("Nova obrigação", icon=":material/add_circle:", type="primary", use_container_width=True,
                 key="go_o_nova"):
        st.session_state["go_o_edit"] = "nova"
        st.rerun()
    vis = [o for o in obs if (not busca or busca in go.sem_acento(f"{o['nome']} {o.get('mininome') or ''}"))
           and (depto == "Todos" or o.get("departamento") == depto)
           and (situ == "Todas" or o["ativa"] == (situ == "Ativas"))]
    paginas = max(1, -(-len(vis) // _POR_PAGINA))
    pag = min(st.session_state.get("go_o_pag", 1), paginas)
    p1, p2, p3 = st.columns([4, 0.5, 0.5])
    p1.caption(f"{len(vis)} reg · pág {pag}/{paginas} · clique no nome da obrigação para configurar")
    if p2.button("", icon=":material/chevron_left:", key="go_o_ant", disabled=pag <= 1, use_container_width=True):
        st.session_state["go_o_pag"] = pag - 1
        st.rerun()
    if p3.button("", icon=":material/chevron_right:", key="go_o_prox", disabled=pag >= paginas,
                 use_container_width=True):
        st.session_state["go_o_pag"] = pag + 1
        st.rerun()

    pesos = [3, 3.6, 0.9, 1.3]
    st.markdown("<style>[class*='st-key-go_o_abrir_'] button p{color:#4aa3df;font-weight:600;text-align:left}"
                "[class*='st-key-go_o_abrir_'] button{padding:0;min-height:0;justify-content:flex-start}"
                "[class*='st-key-go_o_lin_']{border-top:1px solid rgba(128,128,128,.25);padding-top:.5rem}</style>",
                unsafe_allow_html=True)
    with st.container(border=True):
        h = st.columns(pesos)
        h[0].markdown("**Obrigação** / Departamento / Qtde empresas")
        h[1].markdown("**Datas para entrega** (DU = dia útil)")
        h[2].markdown("**Multa?**<br>**Robô?**", unsafe_allow_html=True)
        h[3].markdown("**Compet.**<br>**Lembrar**", unsafe_allow_html=True)
        for o in vis[(pag - 1) * _POR_PAGINA: pag * _POR_PAGINA]:
            c = st.container(key=f"go_o_lin_{o['id']}").columns(pesos, vertical_alignment="center")
            rot = o["nome"] + ("" if o["ativa"] else "  (inativa)")
            if c[0].button(rot, key=f"go_o_abrir_{o['id']}", type="tertiary"):
                st.session_state["go_o_edit"] = o["id"]
                st.rerun()
            n = qtd.get(o["id"], 0)
            c[0].caption(f"{o.get('departamento') or 'Sem departamento'}"
                         + (f" · {o['responsavel']}" if o.get("responsavel") else "")
                         + f" · {n} empresa{'s' if n != 1 else ''}")
            c[1].markdown(f"<div style='font-family:monospace;font-size:.85rem'>{_datas_html(o.get('prazos'))}</div>",
                          unsafe_allow_html=True)
            robo = bool(o.get("palavras") or o.get("alternativas"))
            c[2].markdown(f"{_sn(o['multa'])}<br>{_sn(robo)}", unsafe_allow_html=True)
            dias = int(o.get("lembrar_dias") or 0)
            c[3].markdown(f"{go.COMPETENCIAS.get(o['competencia_ref'], '')}<br>{dias} dia{'s' if dias != 1 else ''} "
                          f"antes", unsafe_allow_html=True)
        if not vis:
            st.caption("Nenhuma obrigação com esses filtros.")


def _copiar_mes(k: str, m: int) -> None:
    """Copia a data do mês m para os meses seguintes (como no Acessórias)."""
    valor = st.session_state.get(f"{k}_m{m}")
    for seg in range(m + 1, 13):
        st.session_state[f"{k}_m{seg}"] = valor


def _vincular_pdf(esc: str, oid: int, k: str, nome: str, sug: dict) -> None:
    atual = (st.session_state.get(f"{k}_pal") or "").strip()
    pal = sug["palavras"] if not atual else atual
    try:
        go.vincular_pdf_modelo(esc, oid, nome, sug["palavras"], sug["titulo"])
        if not atual:
            st.session_state[f"{k}_pal"] = pal
            go.salvar_layout(esc, oid, pal)
        _ok(f"PDF {nome} vinculado à obrigação" + ("" if atual else f": o robô reconhece por \"{sug['titulo']}\"")
            + ". Ele também ficou na Base de conhecimento.")
    except go.ErroGestao as x:
        _ok(str(x))


def _tela_obrigacao(esc: str, oid) -> None:
    obs = go.listar_obrigacoes(esc)
    o = next((x for x in obs if x["id"] == oid), None) if oid else None
    if oid and not o:
        st.session_state.pop("go_o_edit", None)
        st.rerun()
    o = o or {"prazos": {}, **go._PADRAO_OBRIG}
    k = f"go_fo_{oid or 'nova'}"
    deptos = sorted({x["departamento"] for x in obs if x.get("departamento")})
    resps = sorted({x["responsavel"] for x in obs if x.get("responsavel")})

    t1, t2 = st.columns([5, 1])
    t1.caption("Obrigações › Cadastro de obrigação")
    if t2.button("Voltar", icon=":material/undo:", key=f"{k}_voltar_top", use_container_width=True):
        st.session_state.pop("go_o_edit", None)
        st.rerun()

    with st.container(border=True):
        c = st.columns([2.4, 1.1, 1.5, 1.5, 0.9])
        nome = c[0].text_input("Nome da obrigação", o.get("nome") or "", key=f"{k}_nome")
        mininome = c[1].text_input("Mininome", o.get("mininome") or "", key=f"{k}_mini",
                                   help="Nome curto, usado no nome do arquivo e no e-mail.")
        dep_ops = deptos if not o.get("departamento") or o["departamento"] in deptos else deptos + [o["departamento"]]
        departamento = _escolha_ou_digite(c[2], "Departamento", dep_ops, o.get("departamento"), f"{k}_dep")
        resp_ops = resps if not o.get("responsavel") or o["responsavel"] in resps else resps + [o["responsavel"]]
        responsavel = _escolha_ou_digite(c[3], "Responsável", resp_ops, o.get("responsavel"), f"{k}_resp")
        tempo = c[4].number_input("Tempo previsto (min)", 0, 10000, int(o.get("tempo_previsto") or 0), step=5,
                                  key=f"{k}_tempo")

        prazos = {}
        for m in range(1, 13):
            chave = f"{k}_m{m}"
            if chave not in st.session_state:
                atual = (o.get("prazos") or {}).get(str(m), "")
                st.session_state[chave] = atual if atual in go.OPCOES_REGRA else ""
        h1, h2 = st.columns([4, 1.2], vertical_alignment="bottom")
        h1.markdown("**Datas de entrega** (DU = dia útil)")
        with h2.popover("Copiar para demais meses", icon=":material/keyboard_double_arrow_right:",
                        use_container_width=True):
            de = st.selectbox("Copiar a data de", range(1, 12), format_func=lambda m: go.MESES[m - 1],
                              key=f"{k}_cpde")
            st.button("Copiar para os meses seguintes", key=f"{k}_cpok", on_click=_copiar_mes, args=(k, de),
                      use_container_width=True)
        for linha in (range(1, 7), range(7, 13)):
            cols = st.columns(6)
            for i, m in enumerate(linha):
                prazos[str(m)] = cols[i].selectbox(f"Entrega {go.MESES[m - 1]}", go.OPCOES_REGRA,
                                                   format_func=go.rotulo_regra, key=f"{k}_m{m}")

        c = st.columns([2, 1, 2, 1])
        lem_atual = int(o.get("lembrar_dias") or 0)
        lem_ops = sorted(set(_LEMBRAR) | {lem_atual})
        lembrar = c[0].selectbox("Lembrar responsável quantos dias antes?", lem_ops, index=lem_ops.index(lem_atual),
                                 format_func=lambda d: f"{d} dias antes", key=f"{k}_lem")
        lembrar_uteis = c[1].selectbox("Tipo dos dias antes", [False, True], index=int(bool(o.get("lembrar_uteis"))),
                                       format_func=lambda b: "Dias úteis" if b else "Dias corridos", key=f"{k}_lemt")
        nao_util = c[2].selectbox("Prazos fixos em dias não-úteis", list(go.NAO_UTIL), format_func=go.NAO_UTIL.get,
                                  index=list(go.NAO_UTIL).index(o["nao_util"]), key=f"{k}_nu",
                                  help="Vale para 'Todo dia N' que cair em fim de semana ou feriado.")
        sabado = c[3].selectbox("Sábado é útil?", [False, True], index=int(bool(o.get("sabado_util"))),
                                format_func=_sn, key=f"{k}_sab")

        c = st.columns([2, 1, 1, 1, 1])
        comps = list(go.COMPETENCIAS)
        comp = c[0].selectbox("Competências referentes a", comps, format_func=go.COMPETENCIAS.get,
                              index=comps.index(o["competencia_ref"]) if o["competencia_ref"] in comps else 0,
                              key=f"{k}_comp")
        exigir = c[1].selectbox("Exigir robô?", _SIM_NAO, index=0 if o.get("exigir_robo") else 1, format_func=_sn,
                                key=f"{k}_exr", help="Sim = a baixa só é dada com o documento (PDF) anexado ou "
                                                     "recebido pela pasta do robô.")
        multa = c[2].selectbox("Passível de multa?", _SIM_NAO, index=0 if o.get("multa") else 1, format_func=_sn,
                               key=f"{k}_mul")
        alerta = c[3].selectbox("Alerta guia ñ-lida?", _SIM_NAO, index=0 if o.get("alerta_guia", True) else 1,
                                format_func=_sn, key=f"{k}_alg",
                                help="Guardado para o alerta de guia não lida pelo cliente.")
        ativa = c[4].selectbox("Ativa?", _SIM_NAO, index=0 if o.get("ativa", True) else 1, format_func=_sn,
                               key=f"{k}_at")
        comentario = st.text_area("Comentário padrão", o.get("comentario_padrao") or "", key=f"{k}_cpad", height=68,
                                  placeholder="Comentário padrão")

    with st.expander("Robô: leitura do PDF, envio por e-mail e pasta onde salvar",
                     expanded=not (o.get("palavras") or o.get("alternativas"))):
        st.caption("Como o robô reconhece esta obrigação no PDF (acentos e maiúsculas não importam; uma por linha ou "
                   "separadas por vírgula). A empresa é achada pelo CNPJ e só as obrigações do regime dela contam.")
        c = st.columns(3)
        palavras = c[0].text_area("Precisa ter TODAS", o.get("palavras") or "", key=f"{k}_pal", height=90,
                                  help="Ex.: Documento de Arrecadação do Simples Nacional")
        alternativas = c[1].text_area("E ao menos UMA destas (opcional)", o.get("alternativas") or "",
                                      key=f"{k}_alt", height=90, help="Ex.: códigos de receita 2089, 0220")
        excluir = c[2].text_area("NÃO pode ter (opcional)", o.get("excluir") or "", key=f"{k}_exc", height=90,
                                 help="Ex.: RETIFICADORA")
        c = st.columns([1, 2.4, 1.6])
        envia = c[0].selectbox("Envia e-mail ao cliente?", _SIM_NAO, index=0 if o.get("envia_email", True) else 1,
                               format_func=_sn, key=f"{k}_env")
        caminho = c[1].text_input("Caminho local (pastas para salvar)", o.get("caminho") or "",
                                  placeholder=go.CAMINHO_PADRAO, key=f"{k}_cam",
                                  help="Dentro da pasta de destino do robô. Variáveis: {empresa} {fantasia} "
                                       "{empresa_codigo} {cnpj_numeros} {regime} {departamento} {obrigacao} "
                                       "{mininome} {ano} {mes} {mes_nome}. Vazio = padrão.")
        mini_arq = c[2].text_input("Nome do arquivo salvo", o.get("mininome_arquivo") or "",
                                   placeholder="{mininome} {mes}-{ano}", key=f"{k}_marq",
                                   help="Vazio = mantém o nome original do arquivo.")
        teste = st.file_uploader("Testar o layout com um PDF", type=["pdf"], key=f"{k}_teste")
        if teste is not None:
            txt = go.extrair_texto_pdf(teste.getvalue())
            pts = go.pontuar_layout(go.sem_acento(f"{teste.name}\n{txt}"),
                                    {"palavras": palavras, "alternativas": alternativas, "excluir": excluir})
            docs = go.documentos_no_texto(txt)
            achadas = go.competencias_no_texto(txt)
            (st.success if pts else st.warning)(
                f"{'Bate com o layout' if pts else 'NÃO bate com o layout'} · CNPJ/CPF lidos: "
                f"{', '.join(go.formatar_cnpj(d) for d in docs) or 'nenhum'} · competências: "
                f"{', '.join(go.competencia_txt(x) for x in achadas) or 'nenhuma'}")
            sug = go.sugerir_layout(txt, teste.name)
            if oid and sug["palavras"]:
                st.button(f"Vincular este PDF à obrigação (reconhecer por: {sug['titulo'][:60]})",
                          icon=":material/link:", type="primary", key=f"{k}_vinc_pdf", on_click=_vincular_pdf,
                          args=(esc, oid, k, teste.name, sug),
                          help="Coloca o título do documento em 'Precisa ter TODAS' e guarda o PDF como modelo na "
                               "Base de conhecimento ligado a esta obrigação.")
            elif not oid:
                st.caption("Salve a obrigação para poder vincular o PDF a ela.")
            st.code(txt[:6000] or "(sem texto)")

    b = st.columns(3)
    if b[0].button("Salvar", icon=":material/save:", type="primary", key=f"{k}_salvar", use_container_width=True):
        try:
            novo = go.salvar_obrigacao(esc, {
                "nome": (nome or "").strip(), "mininome": (mininome or "").strip() or None,
                "departamento": (departamento or "").strip() or None,
                "responsavel": (responsavel or "").strip() or None, "tipo": "O", "prazos": prazos,
                "competencia_ref": comp, "nao_util": nao_util, "sabado_util": sabado, "lembrar_dias": lembrar,
                "lembrar_uteis": lembrar_uteis, "tempo_previsto": int(tempo), "exigir_robo": exigir,
                "alerta_guia": alerta, "multa": multa, "envia_email": envia,
                "palavras": palavras.strip() or None, "alternativas": alternativas.strip() or None,
                "excluir": excluir.strip() or None, "caminho": caminho.strip() or None,
                "mininome_arquivo": mini_arq.strip() or None, "comentario_padrao": comentario.strip() or None,
                "ativa": ativa}, oid)
            if not oid:
                for chave in [c for c in st.session_state if str(c).startswith("go_fo_nova")]:
                    del st.session_state[chave]
            st.session_state["go_o_edit"] = novo
            _ok("Obrigação salva.")
            st.rerun()
        except go.ErroGestao as x:
            st.error(str(x))
    if b[1].button("Nova", icon=":material/add_circle:", key=f"{k}_nova", use_container_width=True):
        for chave in [c for c in st.session_state if str(c).startswith("go_fo_nova")]:
            del st.session_state[chave]
        st.session_state["go_o_edit"] = "nova"
        st.rerun()
    if b[2].button("Voltar", icon=":material/undo:", key=f"{k}_voltar", use_container_width=True):
        st.session_state.pop("go_o_edit", None)
        st.rerun()

    if oid:
        _empresas_da_obrigacao(esc, oid)


def _empresas_da_obrigacao(esc: str, oid: int) -> None:
    lista = go.empresas_da_obrigacao(esc, oid)
    with st.container(border=True):
        st.markdown(f"**Empresas que precisam entregar essa obrigação [{len(lista)} empresa"
                    f"{'s' if len(lista) != 1 else ''}]**")
        st.caption("Vêm do regime da empresa (Cadastro de Empresas › Regime) ou foram adicionadas aqui como avulsas.")
        if lista:
            dados = [{"Razão social": e["razao"], "Nome fantasia": e.get("fantasia") or "",
                      "CNPJ": go.formatar_cnpj(e["cnpj"]),
                      "Cidade": f"{e.get('cidade') or ''}{' [' + e['uf'] + ']' if e.get('uf') else ''}",
                      "Regime": e.get("regime") or "", "Origem": "Regime" if e["do_regime"] else "Avulsa"}
                     for e in lista]
            ev = st.dataframe(dados, hide_index=True, use_container_width=True, key=f"go_eo_tab_{oid}",
                              height=min(38 + 35 * len(dados), 360), on_select="rerun",
                              selection_mode="single-row")
            sel = _sel(ev, lista)
            if sel and st.button(f"Tirar {sel['razao']} desta obrigação", icon=":material/delete:",
                                 key=f"go_eo_tirar_{oid}"):
                go.vincular_empresa(esc, oid, sel["id"], False)
                _ok("Empresa tirada desta obrigação.")
                st.rerun()
        ja = {e["id"] for e in lista}
        outras = [e for e in go.listar_empresas(esc) if e["ativa"] and e["id"] not in ja]
        if outras:
            a, b = st.columns([4, 1], vertical_alignment="bottom")
            nova = a.selectbox("Adicionar empresa a essa obrigação", [e["id"] for e in outras], index=None,
                               placeholder="Escolha a empresa",
                               format_func=lambda i: next(f"{e['razao']} · {go.formatar_cnpj(e['cnpj'])}"
                                                          for e in outras if e["id"] == i), key=f"go_eo_add_{oid}")
            if b.button("Adicionar", icon=":material/add:", key=f"go_eo_addb_{oid}", disabled=nova is None,
                        use_container_width=True):
                go.vincular_empresa(esc, oid, nova, True)
                _ok("Empresa adicionada a esta obrigação.")
                st.rerun()


# ---------------------------------------------------------------- regimes

def _regimes(esc: str, usuario: str, pode_configurar: bool) -> None:
    edit = st.session_state.get("go_r_edit")
    if edit:
        _tela_regime(esc, None if edit == "novo" else int(edit))
        return
    regimes = go.listar_regimes(esc)
    f1, f2, f3 = st.columns([2.6, 1, 1.2])
    busca = go.sem_acento(f1.text_input("Filtrar pelo nome", key="go_r_busca"))
    situ = f2.selectbox("Situação", ["Ativos", "Inativos", "Todos"], key="go_r_sit")
    f3.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    if f3.button("Novo regime", icon=":material/add_circle:", type="primary", use_container_width=True,
                 key="go_r_novo_b"):
        _limpar_prefixo("go_fr_novo_")
        st.session_state["go_r_edit"] = "novo"
        st.rerun()
    if not regimes:
        st.info("Nenhum regime cadastrado.")
        if st.button("Criar os regimes padrão (Simples, Presumido, Real, MEI...)", key="go_r_padrao"):
            go.criar_regimes_padrao(esc)
            st.rerun()
        return
    vis = [r for r in regimes if (not busca or busca in go.sem_acento(r["nome"]))
           and (situ == "Todos" or bool(r.get("ativo", True)) == (situ == "Ativos"))]
    st.caption(f"{len(vis)} registro(s) · clique no regime para ver as obrigações dele por departamento. A empresa "
               "recebe as obrigações do regime dela.")
    pesos = [4, 1.2, 1.2, 0.8]
    st.markdown("<style>[class*='st-key-go_r_abrir_'] button p{color:#4aa3df;font-weight:600;text-align:left}"
                "[class*='st-key-go_r_abrir_'] button{padding:0;min-height:0;justify-content:flex-start}"
                "[class*='st-key-go_r_lin_']{border-top:1px solid rgba(128,128,128,.25);padding-top:.4rem}</style>",
                unsafe_allow_html=True)
    with st.container(border=True):
        h = st.columns(pesos)
        for col, t in zip(h, ["**Regime tributário**", "**Obrigações**", "**Empresas**", "**Ativo?**"]):
            col.markdown(t)
        for r in vis:
            c = st.container(key=f"go_r_lin_{r['id']}").columns(pesos, vertical_alignment="center")
            if c[0].button(r["nome"], key=f"go_r_abrir_{r['id']}", type="tertiary"):
                st.session_state["go_r_edit"] = r["id"]
                st.rerun()
            c[1].markdown(str(r["qtd_obrigacoes"]))
            c[2].markdown(str(r["qtd_empresas"]))
            c[3].markdown(_sn(r.get("ativo", True)))
        if not vis:
            st.caption("Nenhum regime com esse filtro.")


def _limpar_prefixo(prefixo: str) -> None:
    for chave in [c for c in st.session_state if str(c).startswith(prefixo)]:
        del st.session_state[chave]


def _tempo_regime(esc: str, rid: int, oid: int, chave: str) -> None:
    v = st.session_state.get(chave)
    go.tempo_no_regime(esc, rid, oid, int(v) if v is not None else None)


def _tela_regime(esc: str, rid) -> None:
    regimes = go.listar_regimes(esc)
    r = next((x for x in regimes if x["id"] == rid), None) if rid else {"nome": "", "ativo": True}
    if rid and not r:
        st.session_state.pop("go_r_edit", None)
        st.rerun()
    k = f"go_fr_{rid or 'novo'}"
    t1, t2 = st.columns([5, 1])
    t1.caption("Regimes tributários › Cadastro de regime tributário")
    if t2.button("Voltar", icon=":material/undo:", key=f"{k}_voltar_top", use_container_width=True):
        st.session_state.pop("go_r_edit", None)
        st.rerun()
    with st.container(border=True):
        c = st.columns([3, 1, 1, 1, 1], vertical_alignment="bottom")
        nome = c[0].text_input("Nome do regime", r.get("nome") or "", key=f"{k}_nome")
        ativo = c[1].selectbox("Ativo?", [True, False], index=0 if r.get("ativo", True) else 1, format_func=_sn,
                               key=f"{k}_ativo")
        if c[2].button("Salvar", icon=":material/save:", type="primary", key=f"{k}_salvar", use_container_width=True):
            try:
                novo = go.salvar_regime(esc, nome, ativo, rid)
                _limpar_prefixo(f"{k}_")
                st.session_state["go_r_edit"] = novo
                _ok("Regime salvo." if rid else "Regime criado. Agora adicione as obrigações dele.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))
        if c[3].button("Novo", icon=":material/add_circle:", key=f"{k}_novo", use_container_width=True):
            _limpar_prefixo("go_fr_novo_")
            st.session_state["go_r_edit"] = "novo"
            st.rerun()
        if c[4].button("Voltar", icon=":material/undo:", key=f"{k}_voltar", use_container_width=True):
            st.session_state.pop("go_r_edit", None)
            st.rerun()
    if not rid:
        st.caption("Salve o regime para depois adicionar as obrigações dele.")
        return

    lista = go.obrigacoes_regime_detalhe(esc, rid)
    with st.container(border=True):
        st.markdown("**Obrigações que devem ser entregues nesse regime** — :violet[as empresas desse regime recebem "
                    "estas obrigações automaticamente (no cadastro da empresa dá para desligar alguma).]")
        ja = {x["id"] for x in lista}
        opcoes = [o for o in go.listar_obrigacoes(esc, so_ativas=True) if o["id"] not in ja]
        a, b = st.columns([5, 1], vertical_alignment="bottom")
        nova = a.selectbox("Adicionar obrigação", [o["id"] for o in opcoes], index=None, placeholder="Selecione...",
                           label_visibility="collapsed",
                           format_func=lambda i: next(f"{o['nome']} [{o.get('departamento') or 'sem departamento'}]"
                                                      for o in opcoes if o["id"] == i), key=f"{k}_add")
        if b.button("Adicionar", icon=":material/add_circle:", type="primary", key=f"{k}_addb", disabled=nova is None,
                    use_container_width=True):
            go.vincular_regime(esc, rid, nova, True)
            _ok("Obrigação adicionada ao regime.")
            st.rerun()
        if not lista:
            st.caption("Nenhuma obrigação neste regime ainda.")
        grupos: dict[str, list[dict]] = {}
        for x in lista:
            grupos.setdefault(x.get("departamento") or "Sem departamento", []).append(x)
        for depto, itens in grupos.items():
            with st.expander(f"**{depto}** · {len(itens)} obrigação(ões)"):
                h = st.columns([4, 1.4, 1.2])
                h[1].caption("Tempo previsto (min)")
                for x in itens:
                    c = st.columns([4, 1.4, 1.2], vertical_alignment="center")
                    c[0].button(x["nome"] + ("" if x["ativa"] else "  (inativa)"), key=f"{k}_ab_{x['id']}",
                                type="tertiary", on_click=_abrir_obrigacao, args=(x["id"],),
                                help="Abrir a configuração da obrigação")
                    chave = f"{k}_tempo_{x['id']}"
                    st.session_state[chave] = int(x["tempo"] or 0)
                    c[1].number_input("Tempo previsto (min)", 0, 10000, step=5, key=chave,
                                      label_visibility="collapsed", on_change=_tempo_regime,
                                      args=(esc, rid, x["id"], chave))
                    if c[2].button("Remover", icon=":material/delete:", key=f"{k}_rm_{x['id']}",
                                   use_container_width=True):
                        go.vincular_regime(esc, rid, x["id"], False)
                        _ok(f"{x['nome']} saiu deste regime.")
                        st.rerun()

    empresas = [e for e in go.listar_empresas(esc) if e.get("regime_id") == rid]
    with st.expander(f"Empresas que estão nesse regime [{len(empresas)} empresa{'s' if len(empresas) != 1 else ''}]"):
        if empresas:
            st.dataframe([{"Código": e.get("codigo") or "", "Razão social": e["razao"],
                           "Nome fantasia": e.get("fantasia") or "", "CNPJ": go.formatar_cnpj(e["cnpj"]),
                           "Ativa": _sn(e["ativa"])} for e in empresas],
                         hide_index=True, use_container_width=True, height=min(38 + 35 * len(empresas), 420))
        else:
            st.caption("Nenhuma empresa neste regime.")


# ---------------------------------------------------------------- robô e e-mail

# ---------------------------------------------------------------- departamentos (envio)

_LEGENDA = ("**Variáveis** (as mesmas do Acessórias): [NomeCli] primeiro nome do cliente · [NomeCompCli] nome completo "
            "· [NomeResp] responsável pela obrigação · [Office] escritório · [NomeDpto] departamento · [EmpresaCli] "
            "razão social · [EmpresaFantasia] · [EmpresaCNPJ] · [EmpresaID] código · [EmpresaGrupo] · [VctoDoc] "
            "vencimento · [CompDoc] competência · [LinkDoc] nome do PDF anexo · [Cmts] comentário padrão da "
            "obrigação · [ObrNome] · [ObrMininome] · [SigMail] assinatura (nome do remetente).")


def _departamentos(esc: str, usuario: str, pode_configurar: bool) -> None:
    deps = go.listar_departamentos(esc)
    edit = st.session_state.get("go_dp_edit")
    if edit:
        _tela_departamento(esc, usuario, next((d for d in deps if d["nome"] == edit), go._depto_padrao(edit)))
        return
    st.caption("Como cada departamento manda os documentos ao cliente: **na hora** (um e-mail por documento) ou "
               "**agrupado** (um e-mail com todos os documentos da empresa naquele departamento, no horário "
               "escolhido). A baixa da entrega é dada quando o documento chega; o e-mail segue o agendamento.")
    c = st.columns([3, 1.2], vertical_alignment="bottom")
    novo = c[0].text_input("Novo departamento", key="go_dp_novo", placeholder="Ex.: DEPTO_FISCAL")
    if c[1].button("Novo", icon=":material/add_circle:", type="primary", key="go_dp_novo_b", disabled=not novo.strip(),
                   use_container_width=True):
        st.session_state["go_dp_edit"] = novo.strip()
        st.rerun()
    if not deps:
        st.info("Nenhum departamento ainda. Eles aparecem aqui a partir do campo Departamento das obrigações.")
        return
    pesos = [3, 1.2, 2.6, 1.3]
    st.markdown("<style>[class*='st-key-go_dp_abrir_'] button p{color:#4aa3df;font-weight:600;text-align:left}"
                "[class*='st-key-go_dp_abrir_'] button{padding:0;min-height:0;justify-content:flex-start}"
                "[class*='st-key-go_dp_lin_']{border-top:1px solid rgba(128,128,128,.25);padding-top:.4rem}</style>",
                unsafe_allow_html=True)
    with st.container(border=True):
        h = st.columns(pesos)
        for col, t in zip(h, ["**Departamento**", "**Obrigações**", "**Envio dos e-mails**", "**Na fila**"]):
            col.markdown(t)
        for i, d in enumerate(deps):
            c = st.container(key=f"go_dp_lin_{i}").columns(pesos, vertical_alignment="center")
            if c[0].button(d["nome"], key=f"go_dp_abrir_{i}", type="tertiary"):
                st.session_state["go_dp_edit"] = d["nome"]
                st.rerun()
            n = d["qtd_obrigacoes"]
            c[1].markdown(f"{n} obrigaç{'ões' if n != 1 else 'ão'}")
            c[2].markdown(go.ENVIOS.get(d["envio"], d["envio"]))
            c[3].markdown(f"{d['na_fila']} documento(s)" if d["na_fila"] else "-")


def _modelos_padrao(k: str) -> None:
    for suf, padrao in (("tv", go.TITULO_VENC_PADRAO), ("ts", go.TITULO_SEM_VENC_PADRAO),
                        ("ta", go.TITULO_AGRUPADO_PADRAO), ("ca", go.CORPO_AGRUPADO_PADRAO)):
        if not (st.session_state.get(f"{k}_{suf}") or "").strip():
            st.session_state[f"{k}_{suf}"] = padrao
    if not (st.session_state.get(f"{k}_ci") or "").strip():
        st.session_state[f"{k}_ci"] = go.CORPO_AGRUPADO_PADRAO.replace(
            "a lista de documentos", "o documento").replace("- [ObrNome]", "[ObrNome]")


def _tela_departamento(esc: str, usuario: str, d: dict) -> None:
    k = "go_fdp_" + hashlib.md5(d["nome"].encode()).hexdigest()[:10]
    t1, t2 = st.columns([5, 1])
    t1.caption("Departamentos › Envio dos e-mails do departamento")
    if t2.button("Voltar", icon=":material/undo:", key=f"{k}_voltar_top", use_container_width=True):
        st.session_state.pop("go_dp_edit", None)
        st.rerun()
    cfg = go.obter_config(esc)
    with st.container(border=True):
        c = st.columns([2, 2, 2])
        c[0].text_input("Nome do departamento", d["nome"], disabled=True, key=f"{k}_nome")
        opcoes = list(go.ENVIOS)
        envio = c[1].selectbox("Envio dos e-mails agrupados / agendados", opcoes,
                               index=opcoes.index(d["envio"]) if d["envio"] in opcoes else 0,
                               format_func=go.ENVIOS.get, key=f"{k}_envio",
                               help="Na hora: um e-mail por documento, assim que ele é reconhecido. Os outros "
                                    "juntam os documentos da empresa no departamento e mandam um e-mail só (às 8h "
                                    "nos envios por dia). Somente manual: fica na fila até clicar em Enviar agora.")
        resp = c[2].text_input("Endereço de 'Responder para'", d.get("responder_para") or "", key=f"{k}_resp",
                               placeholder="fiscal@seuescritorio.com.br",
                               help="Quando o cliente clicar em Responder, a resposta vai para este e-mail.")
        gest = st.text_input("Usuários gestores do departamento", d.get("gestores") or "", key=f"{k}_gest",
                             placeholder="Nomes separados por vírgula")
        if envio not in ("imediato", "manual"):
            prox = go.proximo_envio(envio)
            st.caption(f"Próximo envio agrupado: **{go.data_br(prox)}**")

        st.markdown("##### E-mail individual (um documento por e-mail)")
        st.caption(_LEGENDA)
        c = st.columns(2)
        tv = c[0].text_input("Título ao enviar documento COM vencimento", d.get("titulo_venc") or "",
                             key=f"{k}_tv", placeholder=f"Vazio = {cfg['assunto']}")
        ts = c[1].text_input("Título ao enviar documento SEM vencimento", d.get("titulo_sem_venc") or "",
                             key=f"{k}_ts", placeholder=f"Vazio = {cfg['assunto']}")
        ci = st.text_area("Corpo do e-mail individual", d.get("corpo_individual") or "", key=f"{k}_ci", height=150,
                          placeholder="Vazio = o modelo geral de Robô e e-mail:\n" + cfg["corpo"])

        st.markdown("##### E-mail agrupado / agendado (vários documentos num e-mail)")
        st.caption("As linhas que têm variável do documento ([ObrNome], [VctoDoc], [LinkDoc], [CompDoc], [Cmts]...) "
                   "repetem uma vez para cada documento; os PDFs vão todos anexos.")
        ta = st.text_input("Título do e-mail agrupado", d.get("titulo_agrupado") or "", key=f"{k}_ta",
                           placeholder=f"Padrão: {go.TITULO_AGRUPADO_PADRAO}")
        ca = st.text_area("Corpo do e-mail agrupado", d.get("corpo_agrupado") or "", key=f"{k}_ca", height=200,
                          placeholder=go.CORPO_AGRUPADO_PADRAO)
        st.button("Preencher os modelos padrão para editar", key=f"{k}_padrao", icon=":material/edit_note:",
                  on_click=_modelos_padrao, args=(k,))

    b = st.columns([1, 1, 1.6, 2.4])
    if b[0].button("Salvar", icon=":material/save:", type="primary", key=f"{k}_salvar", use_container_width=True):
        try:
            go.salvar_departamento(esc, usuario, {"nome": d["nome"], "envio": envio, "responder_para": resp,
                                                  "gestores": gest, "titulo_venc": tv, "titulo_sem_venc": ts,
                                                  "corpo_individual": ci, "titulo_agrupado": ta, "corpo_agrupado": ca})
            _limpar_prefixo(f"{k}_")
            _ok(f"Departamento {d['nome']} salvo: {go.ENVIOS[envio].lower()}.")
            st.rerun()
        except go.ErroGestao as x:
            st.error(str(x))
    if b[1].button("Voltar", icon=":material/undo:", key=f"{k}_voltar", use_container_width=True):
        st.session_state.pop("go_dp_edit", None)
        st.rerun()
    fila = [x for x in go.listar_documentos(esc, [go.DOC_AGENDADO])
            if go.sem_acento(x.get("departamento") or "") == go.sem_acento(d["nome"])]
    if fila and b[2].button(f"Enviar agora ({len(fila)} na fila)", icon=":material/send:", key=f"{k}_agora",
                            use_container_width=True):
        try:
            r = go.enviar_agendados(esc, [x["id"] for x in fila])
            _ok(f"{r['emails']} e-mail(s) enviado(s) com {r['documentos']} documento(s)"
                + (f"; {r['erros']} com erro (tenta de novo em 1 hora)" if r["erros"] else "") + ".")
        except go.ErroGestao as x:
            _ok(str(x))
        st.rerun()
    if fila:
        st.markdown("**Na fila deste departamento**")
        st.dataframe([{"Empresa": x.get("empresa") or "", "Obrigação": x.get("obrigacao") or "",
                       "Competência": go.competencia_txt(x.get("competencia")), "Para": x.get("email_para") or "",
                       "Previsto": go.data_br(x.get("envio_previsto")) if x.get("envio_previsto") else "Manual",
                       "Erro": x.get("email_erro") or ""} for x in fila],
                     hide_index=True, use_container_width=True, height=min(38 + 35 * len(fila), 360))


# ---------------------------------------------------------------- base de conhecimento

def _importar_base(esc: str) -> None:
    st.markdown(
        "No Acessórias, abra **Base de conhecimento**, filtre **Com alguma obrigação correspondente**, mostre todos "
        "os registros na página, selecione tudo (**Ctrl+A**), copie (**Ctrl+C**) e cole abaixo. Também aceita o "
        "arquivo .txt com as colunas Descrição, Obrigação, Envia e-mail, Cópia local, Ao reenviar, Sem demanda.")
    ver = st.session_state.get("go_b_imp_ver", 0)
    arq = st.file_uploader("Arquivo .txt", type=["txt", "tsv", "csv"], key=f"go_b_arq_{ver}")
    txt = st.text_area("Ou cole aqui o texto da página", height=140, key=f"go_b_txt_{ver}")
    if st.button("Importar", icon=":material/upload:", type="primary", key="go_b_imp",
                 disabled=not (arq or txt.strip())):
        texto = arq.getvalue().decode("utf-8", errors="replace") if arq else txt
        try:
            r = go.importar_base_conhecimento(esc, texto)
        except go.ErroGestao as x:
            st.error(str(x))
            return
        falta = r["sem_obrigacao"]
        _ok(f"Base importada: {r['lidos']} documento(s) ({r['novos']} novo(s), {r['atualizados']} atualizado(s)); "
            f"{r['ligados']} ligado(s) a uma obrigação do Hub."
            + (f"  \nObrigações que não existem no Hub com esse nome ({len(falta)}): {', '.join(falta[:40])}"
               f"{'...' if len(falta) > 40 else ''}. Cadastre ou ligue manualmente." if falta else ""))
        st.session_state["go_b_imp_ver"] = ver + 1
        st.rerun()


def _base(esc: str, usuario: str, pode_configurar: bool) -> None:
    itens = go.listar_base(esc)
    obrigs = go.listar_obrigacoes(esc)
    edit = st.session_state.get("go_b_edit")
    if edit:
        _tela_item_base(esc, None if edit == "novo" else int(edit), itens, obrigs)
        return
    st.caption("Cada documento da base diz **qual obrigação ele é**. Quando o PDF não bate com o layout cadastrado "
               "na obrigação, o Hub procura as palavras do documento da base; se ainda assim não reconhecer, a IA "
               "compara o PDF com a descrição destes documentos.")
    f1, f2, f3, f4 = st.columns([2.2, 1.8, 1.1, 1.1])
    busca = go.sem_acento(f1.text_input("Procurar", placeholder="Descrição, obrigação ou palavras", key="go_b_busca"))
    filtro = f2.selectbox("Obrigação", ["Todas", "Ligadas a uma obrigação", "Sem obrigação no Hub"], key="go_b_filtro")
    f3.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    if f3.button("Novo", icon=":material/add_circle:", type="primary", use_container_width=True, key="go_b_novo"):
        _limpar_prefixo("go_fb_novo_")
        st.session_state["go_b_edit"] = "novo"
        st.rerun()
    f4.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    with f4.popover("Importar", icon=":material/download:", use_container_width=True):
        _importar_base(esc)
    vis = [b for b in itens
           if (not busca or busca in go.sem_acento(f"{b['descricao']} {b.get('obrigacao') or b.get('obrigacao_nome')} "
                                                   f"{b.get('palavras')}"))
           and (filtro == "Todas" or bool(b.get("obrigacao_id")) == (filtro == "Ligadas a uma obrigação"))]
    sem = sum(1 for b in itens if not b.get("obrigacao_id"))
    st.caption(f"{len(vis)} de {len(itens)} documento(s)" + (f" · {sem} sem obrigação no Hub" if sem else "")
               + ". Clique numa linha para editar.")
    if sem and st.button(f"Ligar de novo pelo nome da obrigação ({sem} sem vínculo)", key="go_b_religar"):
        _ok(f"{go.religar_base(esc)} documento(s) ligado(s).")
        st.rerun()
    if not itens:
        st.info("A base está vazia. Use **Importar** para trazer a Base de conhecimento do Acessórias, ou **Novo**.")
        return
    dados = [{"Descrição do documento": b["descricao"],
              "Obrigação correspondente": b.get("obrigacao") or f"⚠ {b.get('obrigacao_nome') or '-'} (não existe no Hub)",
              "Departamento": b.get("departamento") or "", "Palavras que reconhecem": b.get("palavras") or "",
              "Envia e-mail?": b.get("envia_email") or "", "Ativo": _sn(b.get("ativo", True))} for b in vis]
    ver = st.session_state.get("go_b_tab_ver", 0)
    ev = st.dataframe(dados, hide_index=True, use_container_width=True, key=f"go_tab_base_{ver}",
                      height=min(38 + 35 * len(dados), 560), on_select="rerun", selection_mode="single-row")
    sel = _sel(ev, vis)
    if sel:
        st.session_state["go_b_edit"] = sel["id"]
        st.session_state["go_b_tab_ver"] = ver + 1
        st.rerun()


def _tela_item_base(esc: str, item_id, itens: list[dict], obrigs: list[dict]) -> None:
    b = next((x for x in itens if x["id"] == item_id), None) if item_id else {"ativo": True}
    if item_id and not b:
        st.session_state.pop("go_b_edit", None)
        st.rerun()
    k = f"go_fb_{item_id or 'novo'}"
    t1, t2 = st.columns([5, 1])
    t1.caption("Base de conhecimento › Documento")
    if t2.button("Voltar", icon=":material/undo:", key=f"{k}_voltar_top", use_container_width=True):
        st.session_state.pop("go_b_edit", None)
        st.rerun()
    with st.container(border=True):
        desc = st.text_input("Descrição do documento", b.get("descricao") or "", key=f"{k}_desc",
                             placeholder="[FEDERAL] DARF (IRPJ - Domínio)")
        ids = [o["id"] for o in obrigs]
        atual = b.get("obrigacao_id")
        c = st.columns([3, 1])
        oid = c[0].selectbox("Obrigação correspondente", ids, index=ids.index(atual) if atual in ids else None,
                             placeholder="Selecione...", key=f"{k}_ob",
                             format_func=lambda i: next(f"{o['nome']} [{o.get('departamento') or 'sem departamento'}]"
                                                        for o in obrigs if o["id"] == i))
        ativo = c[1].selectbox("Ativo?", [True, False], index=0 if b.get("ativo", True) else 1, format_func=_sn,
                               key=f"{k}_ativo")
        if b.get("obrigacao_nome") and not atual:
            st.warning(f"No Acessórias este documento é da obrigação **{b['obrigacao_nome']}**, que não existe no Hub "
                       "com esse nome. Escolha a obrigação equivalente.")
        palavras = st.text_area(
            "Palavras que reconhecem o PDF", b.get("palavras") or "", height=80, key=f"{k}_pal",
            help="Todas precisam aparecer no texto do PDF (uma por linha ou separadas por vírgula). Em branco: usa a "
                 "descrição sem o [grupo] e sem o (sistema).")
        if b.get("envia_email"):
            st.caption(f"Do Acessórias: envia e-mail **{b['envia_email']}** · cópia local **{_sn(b.get('copia_local'))}**"
                       f" · ao reenviar **{b.get('reenviar') or '-'}** · sem demanda **{b.get('sem_demanda') or '-'}**")
        c = st.columns([1, 1, 1, 3])
        if c[0].button("Salvar", icon=":material/save:", type="primary", key=f"{k}_salvar", use_container_width=True):
            try:
                novo = go.salvar_item_base(esc, {"descricao": desc, "obrigacao_id": oid, "palavras": palavras,
                                                 "ativo": ativo}, item_id)
                _limpar_prefixo(f"{k}_")
                st.session_state["go_b_edit"] = novo
                _ok("Documento salvo.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))
        if item_id and c[1].button("Excluir", icon=":material/delete:", key=f"{k}_excluir", use_container_width=True):
            go.excluir_item_base(esc, item_id)
            st.session_state.pop("go_b_edit", None)
            _ok("Documento excluído da base.")
            st.rerun()
        if c[2].button("Voltar", icon=":material/undo:", key=f"{k}_voltar", use_container_width=True):
            st.session_state.pop("go_b_edit", None)
            st.rerun()


# ---------------------------------------------------------------- consultar documentos

def _consultar(esc: str, usuario: str, pode_configurar: bool) -> None:
    st.caption("Mande até 30 PDFs para ver se o Hub reconhece cada um: empresa, obrigação, documento da base de "
               "conhecimento e competência. **Só consulta:** não grava, não envia e-mail e não dá baixa.")
    cfg = go.obter_config(esc)
    ver = st.session_state.get("go_cd_ver", 0)
    with st.container(border=True):
        arqs = st.file_uploader("PDFs", type=["pdf"], accept_multiple_files=True, key=f"go_cd_up_{ver}")
        c = st.columns([3, 1, 1], vertical_alignment="center")
        usar_ia = c[0].checkbox("Usar a IA quando o layout e a base não reconhecerem", bool(cfg.get("usar_ia", True)),
                                key="go_cd_ia")
        if c[1].button("Consultar", icon=":material/search:", type="primary", key="go_cd_ok", disabled=not arqs,
                       use_container_width=True):
            if len(arqs) > 30:
                st.error("Mande no máximo 30 PDFs por vez.")
            else:
                with st.spinner("Lendo os PDFs..."):
                    st.session_state["go_cd_res"] = go.consultar_documentos(
                        esc, [(a.name, a.getvalue()) for a in arqs], usar_ia=usar_ia)
        if c[2].button("Limpar", icon=":material/close:", key="go_cd_limpar", use_container_width=True):
            st.session_state.pop("go_cd_res", None)
            st.session_state["go_cd_ver"] = ver + 1
            st.rerun()
    res = st.session_state.get("go_cd_res")
    if not res:
        return
    ok = sum(1 for r in res if r["reconhecido"])
    st.markdown(f"**Relatório:** {ok} de {len(res)} documento(s) reconhecido(s).")
    st.dataframe([{"": "✅" if r["reconhecido"] else "⚠️", "Arquivo": r["arquivo"], "Empresa": r["empresa"],
                   "Obrigação": r["obrigacao"], "Documento da base": r["base"], "Competência": r["competencia"],
                   "Reconhecido por": r["metodo"]} for r in res],
                 hide_index=True, use_container_width=True, height=min(38 + 35 * len(res), 420))
    for i, r in enumerate(res):
        cor = "green" if r["reconhecido"] else "orange"
        with st.expander(f":{cor}[{'Reconhecido' if r['reconhecido'] else 'Não reconhecido'}] · {r['arquivo']}"):
            c = st.columns(3)
            c[0].markdown(f"**Empresa**  \n{r['empresa'] or '-'}  \n{r['cnpj']}")
            c[1].markdown(f"**Obrigação**  \n{r['obrigacao'] or '-'}  \n{r['departamento']}")
            c[2].markdown(f"**Competência**  \n{r['competencia'] or '-'}  \n{r['entrega']}")
            c = st.columns(3)
            c[0].markdown(f"**Documento da base**  \n{r['base'] or '-'}")
            c[1].markdown(f"**Reconhecido por**  \n{r['metodo'] or '-'}")
            c[2].markdown(f"**Motivo**  \n{r['motivo'] or '-'}")
            if r["texto"]:
                st.text_area("Texto lido do PDF", r["texto"], height=160, disabled=True, key=f"go_cd_txt_{ver}_{i}")


def _robo(esc: str, usuario: str, pode_configurar: bool) -> None:
    cfg = go.obter_config(esc)
    st.markdown("#### 1. Robô da pasta (programa do PC)")
    st.markdown(
        "Instale o **Agente de Obrigações** no PC do escritório. Ele olha a pasta de entrada **a cada 5 segundos**, "
        "manda cada PDF para o Hub, e depois **move o arquivo** para a pasta de destino, no caminho configurado na "
        "obrigação (mantendo a estrutura de pastas). O que não for identificado vai para a subpasta *Conferir* e "
        "aparece em **Documentos recebidos**.")
    st.link_button("Baixar o agente (.zip)", "/api/attended-obrigacoes/download-zip", icon=":material/download:")
    st.caption("No agente: endereço do Hub (https://hub.redeg7.com), usuário e senha do Hub, pasta de entrada e "
               "pasta de destino.")

    st.markdown("#### 2. E-mail de envio (SMTP do escritório)")
    c = st.columns([2, 0.8, 1.2])
    host = c[0].text_input("Servidor SMTP", cfg.get("smtp_host") or "", placeholder="smtp.gmail.com", key="go_s_host")
    porta = c[1].number_input("Porta", 1, 65535, int(cfg.get("smtp_porta") or 587), key="go_s_porta")
    seg = c[2].selectbox("Segurança", ["starttls", "ssl", "nenhuma"], index=["starttls", "ssl", "nenhuma"].index(
        cfg.get("smtp_seguranca") or "starttls"), format_func={"starttls": "STARTTLS (587)", "ssl": "SSL (465)",
                                                                 "nenhuma": "Nenhuma"}.get, key="go_s_seg")
    c = st.columns(2)
    usuario_smtp = c[0].text_input("Usuário", cfg.get("smtp_usuario") or "", key="go_s_user")
    senha = c[1].text_input("Senha (senha de app)", type="password", key="go_s_senha",
                            placeholder="•••••• (salva)" if cfg["senha_salva"] else "",
                            help="Gmail/Outlook: use uma senha de app. Em branco mantém a salva.")
    c = st.columns(3)
    rem_nome = c[0].text_input("Nome do remetente", cfg.get("remetente_nome") or "", key="go_s_rnome")
    rem_email = c[1].text_input("E-mail do remetente", cfg.get("remetente_email") or "", key="go_s_remail")
    copia = c[2].text_input("Cópia (opcional)", cfg.get("copia") or "", key="go_s_copia")
    assunto = st.text_input("Assunto", cfg["assunto"], key="go_s_assunto")
    corpo = st.text_area("Mensagem", cfg["corpo"], height=150, key="go_s_corpo",
                         help="Variáveis: {empresa} {cnpj} {obrigacao} {competencia} {vencimento} {vencimento_txt} "
                              "{departamento} {escritorio}")
    c = st.columns(2)
    auto = c[0].toggle("Enviar e dar baixa automaticamente quando o robô identificar", cfg["enviar_automatico"],
                       key="go_s_auto")
    ia = c[1].toggle("Usar a IA (Claude) quando o layout não identificar", cfg["usar_ia"], key="go_s_ia",
                     help="Usa a chave da Claude salva em Administração › Integrações › IA.")
    b1, b2 = st.columns([1, 3])
    if b1.button("Salvar", type="primary", key="go_s_salvar", use_container_width=True):
        go.salvar_config(esc, usuario, {"smtp_host": host.strip(), "smtp_porta": int(porta), "smtp_seguranca": seg,
                                        "smtp_usuario": usuario_smtp.strip(), "remetente_nome": rem_nome.strip(),
                                        "remetente_email": rem_email.strip(), "copia": copia.strip(),
                                        "assunto": assunto, "corpo": corpo, "enviar_automatico": auto,
                                        "usar_ia": ia}, senha)
        _ok("Configuração salva.")
        st.rerun()
    with b2.popover("Enviar e-mail de teste"):
        para = st.text_input("Para", key="go_s_teste_para")
        if st.button("Enviar", key="go_s_teste") and para:
            try:
                go.enviar_email(esc, [para.strip()], "Teste do Hub - Gestão de Obrigações",
                                "E-mail de teste do Hub. Se chegou, o envio está funcionando.", [])
                st.success("Enviado.")
            except go.ErroGestao as x:
                st.error(str(x))

    st.markdown("#### 3. Importar do Acessórias")
    st.caption("Traz empresas (com regime e contatos), as obrigações (deduzidas das entregas já sincronizadas no "
               "Controle de Obrigações) e a lista de obrigações de cada regime. Não apaga nada e não mexe em "
               "layout, caminho ou regime já configurados aqui. Depois, preencha o layout de leitura das obrigações.")
    if st.button("Importar agora", key="go_imp"):
        with st.status("Importando do Acessórias...", expanded=True) as s:
            try:
                r = go.importar_acessorias(esc, progresso=s.write)
                s.update(label="Importação concluída", state="complete")
                _ok(f"Importado: {r['empresas']} empresas, {r['contatos']} contatos, {r['obrigacoes']} obrigações, "
                    f"{r['regimes']} regimes configurados.")
                st.rerun()
            except Exception as x:  # noqa: BLE001
                s.update(label="Falhou", state="error")
                st.error(f"{type(x).__name__}: {x}")

    st.markdown("#### 4. Feriados do escritório")
    st.caption("Feriados nacionais (inclusive Carnaval, Sexta-feira Santa e Corpus Christi) já são considerados. "
               "Acrescente os estaduais e municipais.")
    from gestao_obrigacoes import auth
    with auth.conectar() as conn:
        fer = [dict(r) for r in conn.execute("SELECT data, descricao FROM obg_feriados WHERE escritorio_id = %s "
                                             "ORDER BY data", (esc,)).fetchall()]
    ed = st.data_editor([{"Data": f["data"], "Descrição": f.get("descricao") or ""} for f in fer] or
                        [{"Data": None, "Descrição": ""}], num_rows="dynamic", key="go_fer",
                        column_config={"Data": st.column_config.DateColumn(format="DD/MM/YYYY")})
    if st.button("Salvar feriados", key="go_fer_salvar"):
        with auth.conectar() as conn:
            conn.execute("DELETE FROM obg_feriados WHERE escritorio_id = %s", (esc,))
            for r in ed:
                if r.get("Data"):
                    conn.execute("INSERT INTO obg_feriados VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                                 (esc, r["Data"], r.get("Descrição")))
            conn.commit()
        _ok("Feriados salvos.")
        st.rerun()
