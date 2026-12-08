"""Telas da Gestão de Obrigações do Hub (dados em gestao_obrigacoes.py).
Chamadas por tela_obrigacoes.render quando a seção escolhida no menu
lateral é uma destas: Lista de Entregas, Cadastro de Empresas, Cadastro de
Obrigações, Regimes, Documentos recebidos, Robô e e-mail."""

from __future__ import annotations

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


def render(secao: str, esc: str, usuario: str, pode_configurar: bool) -> None:
    _msg()
    if secao in _SO_ADMIN and not pode_configurar:
        st.info("Só o administrador do escritório acessa esta tela.")
        return
    {"Lista de Entregas": _lista, "Documentos recebidos": _documentos, "Cadastro de Empresas": _empresas,
     "Cadastro de Obrigações": _obrigacoes, "Regimes": _regimes,
     "Robô e e-mail": _robo}[secao](esc, usuario, pode_configurar)


# ---------------------------------------------------------------- lista de entregas

def _lista(esc: str, usuario: str, pode_configurar: bool) -> None:
    hoje = datetime.now(go.FUSO).date()
    r = go.resumo(esc, hoje)
    c = st.columns(5)
    c[0].metric("Pendentes no prazo", r["pendentes"])
    c[1].metric("Atrasadas", r["atrasadas"])
    c[2].metric("Vencem em 5 dias", r["vencem_5d"])
    c[3].metric("Entregues no mês", r["entregues_mes"])
    c[4].metric("Documentos para conferir", r["conferir"])

    f = st.columns([1, 1, 1.4, 1.4, 2])
    meses = [go.somar_meses(hoje.replace(day=1), i) for i in range(-6, 4)]
    mes = f[0].selectbox("Vencimento", meses, index=6, format_func=lambda d: f"{go.MESES[d.month - 1][:3]}/{d.year}",
                         key="go_l_mes")
    sit = f[1].selectbox("Situação", ["Pendentes", "Atrasadas", "Entregues", "Dispensadas", "Todas"],
                         key="go_l_sit")
    entregas = go.listar_entregas(esc, mes, go.somar_meses(mes, 1) - timedelta(days=1))
    deptos = sorted({e["departamento"] or "Sem departamento" for e in entregas})
    depto = f[2].selectbox("Departamento", ["Todos"] + deptos, key="go_l_depto")
    resps = sorted({e["responsavel"] for e in entregas if e.get("responsavel")})
    resp = f[3].selectbox("Responsável", ["Todos"] + resps, key="go_l_resp")
    busca = go.sem_acento(f[4].text_input("Buscar", placeholder="Empresa, CNPJ ou obrigação", key="go_l_busca"))

    def passa(e):
        s = go.situacao_entrega(e, hoje)
        if sit == "Pendentes" and s != "Pendente" or sit == "Atrasadas" and s != "Atrasada":
            return False
        if sit == "Entregues" and not s.startswith("Entregue") or sit == "Dispensadas" and s != "Dispensada":
            return False
        if depto != "Todos" and (e["departamento"] or "Sem departamento") != depto:
            return False
        if resp != "Todos" and e.get("responsavel") != resp:
            return False
        return not busca or busca in go.sem_acento(f"{e['empresa']} {e['cnpj']} {e['obrigacao']}")
    vis = [e for e in entregas if passa(e)]

    b1, b2 = st.columns([1, 3])
    if b1.button(f"Gerar entregas de {go.MESES[mes.month - 1]}", key="go_gerar", use_container_width=True,
                 help="Cria as entregas do mês para cada empresa ativa, conforme as obrigações do regime dela "
                      "(não duplica as que já existem)."):
        n = go.gerar_entregas(esc, mes.year, mes.month)
        _ok(f"{n} entrega(s) criada(s) para {go.MESES[mes.month - 1]}/{mes.year}.")
        st.rerun()
    b2.caption(f"{len(vis)} de {len(entregas)} entrega(s) com vencimento em {go.MESES[mes.month - 1]}/{mes.year}. "
               "Clique numa linha para dar baixa, anexar o documento ou dispensar.")
    if not vis:
        return
    dados = [{"Obrigação": e["obrigacao"], "Empresa": e["empresa"], "CNPJ": go.formatar_cnpj(e["cnpj"]),
              "Competência": go.competencia_txt(e["competencia"]), "Prazo": go.data_br(e["prazo"]),
              "Situação": go.situacao_entrega(e, hoje), "Departamento": e["departamento"] or "",
              "Responsável": e.get("responsavel") or "", "Entregue em": go.data_br(e.get("entregue_em")),
              "E-mail para": e.get("email_para") or "", "Protocolo": e.get("protocolo") or ""} for e in vis]
    ev = st.dataframe(dados, hide_index=True, use_container_width=True, height=440, key="go_tab_ent",
                      on_select="rerun", selection_mode="single-row")
    sel = _sel(ev, vis)
    if sel:
        _baixa(esc, usuario, sel, hoje)


def _baixa(esc: str, usuario: str, e: dict, hoje: date) -> None:
    with st.container(border=True):
        st.markdown(f"**{html.escape(e['obrigacao'])}** — {html.escape(e['empresa'])} · competência "
                    f"{go.competencia_txt(e['competencia'])} · prazo {go.data_br(e['prazo'])} · "
                    f"{go.situacao_entrega(e, hoje)}")
        if e["status"] != go.PENDENTE:
            st.caption(f"Por {e.get('entregue_por') or '—'} em {go.data_br(e.get('entregue_em'))}"
                       + (f" · justificativa: {e['justificativa']}" if e.get("justificativa") else "")
                       + (f" · arquivo: {e['nome_arquivo']}" if e.get("nome_arquivo") else ""))
            if st.button("Reabrir", key=f"go_reabrir_{e['id']}"):
                go.reabrir(esc, e["id"])
                _ok("Entrega reaberta.")
                st.rerun()
            return
        c1, c2 = st.columns(2)
        protocolo = c1.text_input("Número do protocolo da entrega", key=f"go_prot_{e['id']}")
        arq = c2.file_uploader("Anexar o documento (PDF) — envia ao cliente e dá baixa", type=["pdf"],
                               key=f"go_arq_{e['id']}")
        comentario = st.text_input("Comentário", key=f"go_com_{e['id']}")
        b1, b2, b3 = st.columns([1, 1, 2])
        if b1.button("OK - Salvar", type="primary", key=f"go_ok_{e['id']}", use_container_width=True):
            try:
                if arq is not None:
                    _anexar(esc, usuario, e, arq)
                else:
                    go.dar_baixa(esc, e["id"], usuario, protocolo, comentario)
                    _ok("Baixa registrada.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))
        just = b3.text_input("Justificativa da dispensa", key=f"go_just_{e['id']}", label_visibility="collapsed",
                             placeholder="Justificativa (para dispensar)")
        if b2.button("Dispensar", key=f"go_disp_{e['id']}", use_container_width=True):
            try:
                go.dispensar(esc, e["id"], usuario, just)
                _ok("Entrega dispensada.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))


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
    filtro = f1.selectbox("Mostrar", ["Para conferir", "Todos", "Enviados", "Com erro no e-mail", "Duplicados"],
                          key="go_d_filtro")
    status = {"Para conferir": [go.DOC_CONFERIR, go.DOC_ERRO_ENVIO], "Enviados": [go.DOC_ENVIADO, go.DOC_BAIXADO],
              "Com erro no e-mail": [go.DOC_ERRO_ENVIO], "Duplicados": [go.DOC_DUPLICADO]}.get(filtro)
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
              "Como": {"regra": "Layout", "ia": "IA", "manual": "Conferido"}.get(d.get("metodo") or "", ""),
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
    empresas = go.listar_empresas(esc)
    regimes = go.listar_regimes(esc)
    f1, f2, f3, f4 = st.columns([2.2, 1.4, 1, 1])
    busca = go.sem_acento(f1.text_input("Procurar", placeholder="Razão, fantasia, CNPJ ou código", key="go_e_busca"))
    reg = f2.selectbox("Regime", ["Todos"] + [r["nome"] for r in regimes], key="go_e_reg")
    situ = f3.selectbox("Situação", ["Ativas", "Inativas", "Todas"], key="go_e_sit")
    if f4.button("Nova empresa", icon=":material/add:", use_container_width=True, key="go_e_nova"):
        st.session_state["go_e_edit"] = "nova"
    vis = [e for e in empresas
           if (not busca or busca in go.sem_acento(f"{e['razao']} {e.get('fantasia')} {e['cnpj']} {e.get('codigo')}"))
           and (reg == "Todos" or e.get("regime") == reg)
           and (situ == "Todas" or e["ativa"] == (situ == "Ativas"))]
    st.caption(f"{len(vis)} de {len(empresas)} empresa(s). Clique numa linha para editar.")
    if st.session_state.get("go_e_edit") == "nova":
        _form_empresa(esc, None, regimes)
    if vis:
        dados = [{"Código": e.get("codigo") or "", "Razão social": e["razao"], "Nome fantasia": e.get("fantasia") or "",
                  "CNPJ/CPF": go.formatar_cnpj(e["cnpj"]), "Regime": e.get("regime") or "",
                  "Grupo": e.get("grupo") or "", "Contatos": e["qtd_contatos"], "E-mails": e.get("emails") or "",
                  "Ativa": "Sim" if e["ativa"] else "Não"} for e in vis]
        ev = st.dataframe(dados, hide_index=True, use_container_width=True, height=380, key="go_tab_emp",
                          on_select="rerun", selection_mode="single-row")
        sel = _sel(ev, vis)
        if sel and st.session_state.get("go_e_edit") != "nova":
            _form_empresa(esc, sel["id"], regimes)


def _form_empresa(esc: str, empresa_id, regimes: list[dict]) -> None:
    e = go.obter_empresa(esc, empresa_id) if empresa_id else {"contatos": [], "ajustes": {}, "ativa": True}
    k = f"go_fe_{empresa_id or 'nova'}"
    deptos = sorted({o["departamento"] for o in go.listar_obrigacoes(esc) if o.get("departamento")})
    with st.container(border=True):
        st.markdown(f"#### {'Nova empresa' if not empresa_id else html.escape(e['razao'])}")
        c = st.columns([1.3, 1.6, 1.4, 0.7])
        cnpj = c[0].text_input("CNPJ / CPF", go.formatar_cnpj(e.get("cnpj")), key=f"{k}_cnpj")
        rids = [None] + [r["id"] for r in regimes]
        regime_id = c[1].selectbox("Regime tributário", rids, index=rids.index(e.get("regime_id"))
                                   if e.get("regime_id") in rids else 0,
                                   format_func=lambda i: "Indefinido" if i is None else
                                   next(r["nome"] for r in regimes if r["id"] == i), key=f"{k}_reg")
        grupo = c[2].text_input("Grupo de empresas", e.get("grupo") or "", key=f"{k}_grupo")
        codigo = c[3].text_input("ID / código", e.get("codigo") or "", key=f"{k}_cod")
        c = st.columns([2.2, 0.6, 1.8, 1, 0.5])
        razao = c[0].text_input("Razão social", e.get("razao") or "", key=f"{k}_razao")
        ativa = c[1].selectbox("Ativa?", [True, False], index=0 if e.get("ativa", True) else 1,
                               format_func=lambda b: "Sim" if b else "Não", key=f"{k}_ativa")
        fantasia = c[2].text_input("Nome fantasia", e.get("fantasia") or "", key=f"{k}_fant")
        cidade = c[3].text_input("Cidade", e.get("cidade") or "", key=f"{k}_cid")
        uf = c[4].text_input("UF", e.get("uf") or "", key=f"{k}_uf", max_chars=2)

        st.markdown("**Contatos na empresa** — quem recebe os documentos por e-mail. Em *Departamentos*, deixe "
                    "vazio para receber de todos, ou escreva os departamentos separados por vírgula "
                    f"({', '.join(deptos) or 'ex.: Fiscal, Pessoal'}).")
        linhas = [{"Nome": x.get("nome") or "", "Cargo": x.get("cargo") or "", "E-mail": x.get("email") or "",
                   "Celular": x.get("celular") or "", "Departamentos": ", ".join(x.get("departamentos") or []),
                   "Recebe e-mail": bool(x.get("recebe", True))} for x in e["contatos"]]
        editados = st.data_editor(linhas or [{"Nome": "", "Cargo": "", "E-mail": "", "Celular": "",
                                              "Departamentos": "", "Recebe e-mail": True}],
                                  num_rows="dynamic", use_container_width=True, key=f"{k}_cont",
                                  column_config={"Recebe e-mail": st.column_config.CheckboxColumn(default=True)})

        ajustes = dict(e.get("ajustes") or {})
        todas = go.listar_obrigacoes(esc, so_ativas=True)
        do_regime = set(go.obrigacoes_do_regime(esc, regime_id)) if regime_id else set()
        st.markdown(f"**Obrigações desta empresa** — {len(do_regime)} vêm do regime. Desmarque as que esta "
                    "empresa não entrega e acrescente as avulsas.")
        nomes = {o["id"]: f"{o['nome']} [{o.get('departamento') or '-'}]" for o in todas}
        manter = st.multiselect("Do regime", sorted(do_regime, key=lambda i: nomes.get(i, "")),
                                default=[i for i in sorted(do_regime, key=lambda i: nomes.get(i, ""))
                                         if ajustes.get(i) is not False],
                                format_func=lambda i: nomes.get(i, str(i)), key=f"{k}_reg_ob")
        avulsas = st.multiselect("Avulsas (fora do regime)", [i for i in nomes if i not in do_regime],
                                 default=[i for i, inc in ajustes.items() if inc and i not in do_regime and i in nomes],
                                 format_func=lambda i: nomes.get(i, str(i)), key=f"{k}_avul")
        obs = st.text_area("Observação", e.get("observacao") or "", key=f"{k}_obs", height=68)
        b1, b2 = st.columns([1, 4])
        if b1.button("Salvar", type="primary", key=f"{k}_salvar", use_container_width=True):
            novos_aj = {i: False for i in do_regime if i not in manter}
            novos_aj.update({i: True for i in avulsas})
            contatos = [{"nome": r.get("Nome"), "cargo": r.get("Cargo"), "email": r.get("E-mail"),
                         "celular": r.get("Celular"), "recebe": r.get("Recebe e-mail", True),
                         "departamentos": [d.strip() for d in (r.get("Departamentos") or "").split(",") if d.strip()]}
                        for r in editados]
            try:
                go.salvar_empresa(esc, {"cnpj": cnpj, "codigo": codigo.strip() or None, "razao": razao.strip(),
                                        "fantasia": fantasia.strip() or None, "regime_id": regime_id,
                                        "grupo": grupo.strip() or None, "cidade": cidade.strip() or None,
                                        "uf": uf.strip().upper() or None, "ativa": ativa,
                                        "observacao": obs.strip() or None, "contatos": contatos,
                                        "ajustes": novos_aj}, empresa_id)
                st.session_state.pop("go_e_edit", None)
                _ok("Empresa salva.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))
        if not empresa_id and b2.button("Cancelar", key=f"{k}_canc"):
            st.session_state.pop("go_e_edit", None)
            st.rerun()


# ---------------------------------------------------------------- obrigações

def _obrigacoes(esc: str, usuario: str, pode_configurar: bool) -> None:
    obs = go.listar_obrigacoes(esc)
    f1, f2, f3 = st.columns([2.5, 1.4, 1])
    busca = go.sem_acento(f1.text_input("Filtrar obrigação", key="go_o_busca"))
    deptos = sorted({o["departamento"] for o in obs if o.get("departamento")})
    depto = f2.selectbox("Departamento", ["Todos"] + deptos, key="go_o_depto")
    if f3.button("Nova obrigação", icon=":material/add:", use_container_width=True, key="go_o_nova"):
        st.session_state["go_o_edit"] = "nova"
    vis = [o for o in obs if (not busca or busca in go.sem_acento(o["nome"]))
           and (depto == "Todos" or o.get("departamento") == depto)]
    st.caption(f"{len(vis)} de {len(obs)} obrigação(ões). Clique numa linha para editar. "
               "Sem layout = o robô só identifica pela IA ou pela conferência manual.")
    if st.session_state.get("go_o_edit") == "nova":
        _form_obrigacao(esc, None, deptos)
    if not vis:
        return
    dados = [{"Obrigação": o["nome"], "Departamento": o.get("departamento") or "",
              "Responsável": o.get("responsavel") or "",
              "Datas de entrega": " · ".join(f"{go.MESES[int(m) - 1][:3]}: {go.rotulo_regra(r)}"
                                             for m, r in sorted((o.get("prazos") or {}).items(), key=lambda x: int(x[0]))
                                             if r)[:120],
              "Competência": go.COMPETENCIAS.get(o["competencia_ref"], ""), "Multa": "Sim" if o["multa"] else "Não",
              "Layout": "Sim" if (o.get("palavras") or o.get("alternativas")) else "—",
              "Regimes": o.get("regimes") or "", "Ativa": "Sim" if o["ativa"] else "Não"} for o in vis]
    ev = st.dataframe(dados, hide_index=True, use_container_width=True, height=380, key="go_tab_ob",
                      on_select="rerun", selection_mode="single-row")
    sel = _sel(ev, vis)
    if sel and st.session_state.get("go_o_edit") != "nova":
        _form_obrigacao(esc, sel["id"], deptos, sel)


def _form_obrigacao(esc: str, oid, deptos: list[str], o: dict | None = None) -> None:
    o = o or {"prazos": {}, "competencia_ref": "mes_anterior", "nao_util": "antecipar", "lembrar_dias": 5,
              "envia_email": True, "ativa": True, "tipo": "O"}
    k = f"go_fo_{oid or 'nova'}"
    with st.container(border=True):
        st.markdown(f"#### {'Nova obrigação' if not oid else html.escape(o['nome'])}")
        c = st.columns([2.4, 1, 1.6, 1.4])
        nome = c[0].text_input("Nome da obrigação", o.get("nome") or "", key=f"{k}_nome")
        mininome = c[1].text_input("Mininome", o.get("mininome") or "", key=f"{k}_mini")
        departamento = c[2].text_input("Departamento", o.get("departamento") or "", key=f"{k}_dep",
                                       help="Ex.: " + ", ".join(deptos[:6]) if deptos else None)
        responsavel = c[3].text_input("Responsável", o.get("responsavel") or "", key=f"{k}_resp")
        st.markdown("**Datas de entrega por mês**")
        prazos = {}
        for linha in (range(0, 6), range(6, 12)):
            cols = st.columns(6)
            for i, m in enumerate(linha):
                atual = (o.get("prazos") or {}).get(str(m + 1), "")
                prazos[str(m + 1)] = cols[i].selectbox(
                    f"Entrega {go.MESES[m]}", go.OPCOES_REGRA,
                    index=go.OPCOES_REGRA.index(atual) if atual in go.OPCOES_REGRA else 0,
                    format_func=go.rotulo_regra, key=f"{k}_m{m + 1}")
        c = st.columns(6)
        comp = c[0].selectbox("Competências referentes a", list(go.COMPETENCIAS), format_func=go.COMPETENCIAS.get,
                              index=list(go.COMPETENCIAS).index(o["competencia_ref"]), key=f"{k}_comp")
        nao_util = c[1].selectbox("Prazos fixos em dias não-úteis", list(go.NAO_UTIL), format_func=go.NAO_UTIL.get,
                                  index=list(go.NAO_UTIL).index(o["nao_util"]), key=f"{k}_nu")
        sabado = c[2].selectbox("Sábado é útil?", [False, True], index=int(bool(o.get("sabado_util"))),
                                format_func=lambda b: "Sim" if b else "Não", key=f"{k}_sab")
        lembrar = c[3].number_input("Lembrar quantos dias antes", 0, 60, int(o.get("lembrar_dias") or 5),
                                    key=f"{k}_lem")
        multa = c[4].selectbox("Passível de multa?", [False, True], index=int(bool(o.get("multa"))),
                               format_func=lambda b: "Sim" if b else "Não", key=f"{k}_mul")
        ativa = c[5].selectbox("Ativa?", [True, False], index=0 if o.get("ativa", True) else 1,
                               format_func=lambda b: "Sim" if b else "Não", key=f"{k}_at")

        st.markdown("**Layout de leitura do PDF** — como o robô reconhece esta obrigação (acentos e maiúsculas não "
                    "importam; uma por linha ou separadas por vírgula). A empresa é achada pelo CNPJ e só as "
                    "obrigações do regime dela são consideradas.")
        c = st.columns(3)
        palavras = c[0].text_area("Precisa ter TODAS", o.get("palavras") or "", key=f"{k}_pal", height=90,
                                  help="Ex.: Documento de Arrecadação do Simples Nacional")
        alternativas = c[1].text_area("E ao menos UMA destas (opcional)", o.get("alternativas") or "",
                                      key=f"{k}_alt", height=90, help="Ex.: códigos de receita 2089, 0220")
        excluir = c[2].text_area("NÃO pode ter (opcional)", o.get("excluir") or "", key=f"{k}_exc", height=90,
                                 help="Ex.: RETIFICADORA")
        st.markdown("**Envio e onde salvar no PC**")
        c = st.columns([1, 2.4, 1.6])
        envia = c[0].selectbox("Envia e-mail ao cliente?", [True, False], index=0 if o.get("envia_email", True) else 1,
                               format_func=lambda b: "Sim" if b else "Não", key=f"{k}_env")
        caminho = c[1].text_input("Caminho local (pastas para salvar)", o.get("caminho") or "",
                                  placeholder=go.CAMINHO_PADRAO, key=f"{k}_cam",
                                  help="Dentro da pasta de destino do robô. Variáveis: {empresa} {fantasia} "
                                       "{empresa_codigo} {cnpj_numeros} {regime} {departamento} {obrigacao} "
                                       "{mininome} {ano} {mes} {mes_nome}. Vazio = padrão.")
        mini_arq = c[2].text_input("Nome do arquivo salvo", o.get("mininome_arquivo") or "",
                                   placeholder="{mininome} {mes}-{ano}", key=f"{k}_marq",
                                   help="Vazio = mantém o nome original do arquivo.")
        comentario = st.text_input("Comentário padrão", o.get("comentario_padrao") or "", key=f"{k}_cpad")

        teste = st.file_uploader("Testar o layout com um PDF", type=["pdf"], key=f"{k}_teste")
        if teste is not None:
            txt = go.extrair_texto_pdf(teste.getvalue())
            pts = go.pontuar_layout(go.sem_acento(f"{teste.name}\n{txt}"),
                                    {"palavras": palavras, "alternativas": alternativas, "excluir": excluir})
            docs = go.documentos_no_texto(txt)
            comps = go.competencias_no_texto(txt)
            (st.success if pts else st.warning)(
                f"{'Bate com o layout' if pts else 'NÃO bate com o layout'} · CNPJ/CPF lidos: "
                f"{', '.join(go.formatar_cnpj(d) for d in docs) or 'nenhum'} · competências: "
                f"{', '.join(go.competencia_txt(x) for x in comps) or 'nenhuma'}")
            with st.expander("Texto lido do PDF"):
                st.code(txt[:6000] or "(sem texto)")

        b1, b2 = st.columns([1, 4])
        if b1.button("Salvar", type="primary", key=f"{k}_salvar", use_container_width=True):
            try:
                go.salvar_obrigacao(esc, {
                    "nome": nome.strip(), "mininome": mininome.strip() or None, "departamento": departamento.strip(),
                    "responsavel": responsavel.strip() or None, "tipo": "O", "prazos": prazos,
                    "competencia_ref": comp, "nao_util": nao_util, "sabado_util": sabado, "lembrar_dias": lembrar,
                    "multa": multa, "envia_email": envia, "palavras": palavras.strip() or None,
                    "alternativas": alternativas.strip() or None, "excluir": excluir.strip() or None,
                    "caminho": caminho.strip() or None, "mininome_arquivo": mini_arq.strip() or None,
                    "comentario_padrao": comentario.strip() or None, "ativa": ativa}, oid)
                st.session_state.pop("go_o_edit", None)
                _ok("Obrigação salva.")
                st.rerun()
            except go.ErroGestao as x:
                st.error(str(x))
        if not oid and b2.button("Cancelar", key=f"{k}_canc"):
            st.session_state.pop("go_o_edit", None)
            st.rerun()


# ---------------------------------------------------------------- regimes

def _regimes(esc: str, usuario: str, pode_configurar: bool) -> None:
    regimes = go.listar_regimes(esc)
    if not regimes:
        st.info("Nenhum regime cadastrado.")
        if st.button("Criar os regimes padrão (Simples, Presumido, Real, MEI...)", key="go_r_padrao"):
            go.criar_regimes_padrao(esc)
            st.rerun()
        return
    st.caption("Cada regime tem a sua lista de obrigações. A empresa recebe as obrigações do regime dela "
               "(no cadastro da empresa dá para desligar alguma ou acrescentar avulsas).")
    st.dataframe([{"Regime": r["nome"], "Obrigações": r["qtd_obrigacoes"], "Empresas": r["qtd_empresas"]}
                  for r in regimes], hide_index=True, use_container_width=True)
    c1, c2 = st.columns([2, 1])
    rid = c1.selectbox("Configurar o regime", [r["id"] for r in regimes],
                       format_func=lambda i: next(r["nome"] for r in regimes if r["id"] == i), key="go_r_sel")
    with c2.popover("Novo regime"):
        novo = st.text_input("Nome do regime", key="go_r_novo")
        if st.button("Criar", key="go_r_criar") and novo.strip():
            from gestao_obrigacoes import auth
            with auth.conectar() as conn:
                go.garantir_regime(conn, esc, novo)
                conn.commit()
            st.rerun()
    todas = go.listar_obrigacoes(esc, so_ativas=True)
    atuais = set(go.obrigacoes_do_regime(esc, rid))
    nomes = {o["id"]: f"{o['nome']} [{o.get('departamento') or '-'}]" for o in todas}
    escolhidas = st.multiselect("Obrigações do regime", list(nomes), default=[i for i in nomes if i in atuais],
                                format_func=nomes.get, key=f"go_r_obs_{rid}")
    if st.button("Salvar obrigações do regime", type="primary", key="go_r_salvar"):
        go.salvar_regime_obrigacoes(esc, rid, escolhidas)
        _ok("Regime salvo.")
        st.rerun()


# ---------------------------------------------------------------- robô e e-mail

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
