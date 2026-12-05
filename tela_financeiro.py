"""Telas do Financeiro: aviso de acesso bloqueado, Financeiro do escritório
(boletos e vencimentos) e o painel do super admin (bloquear/desbloquear e
publicar boletos)."""

from __future__ import annotations

import datetime as dt
import html
from typing import Callable

import streamlit as st

import auth
import financeiro


def _moeda(v) -> str:
    if v is None:
        return "—"
    return f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _situacao(b: dict) -> str:
    if b["status"] == financeiro.PAGO:
        return "✅ Pago"
    return "🔴 Vencido" if b["vencido"] else "🟡 Em aberto"


def _link_boleto(b: dict) -> str:
    return f"/api/financeiro/boleto/{b['id']}"


_SIT_COB = {"pago": "✅ Pago", "vencido": "🔴 Vencido", "aberto": "🟡 Em aberto"}


def _cobrancas(escritorio_id: str) -> tuple[list[dict], str]:
    """Cobranças do Honorários do cliente vinculado ao escritório ([], erro)."""
    v = financeiro.vinculos().get(escritorio_id) or {}
    if not v.get("cliente_id"):
        return [], ""
    try:
        return [c for c in financeiro.cobrancas_honorarios([v["cliente_id"]]) if c.get("clienteId") == v["cliente_id"]], ""
    except financeiro.IntegracaoErro as e:
        return [], str(e)


def _cartao_cobranca(c: dict, chave: str) -> None:
    with st.container(border=True):
        col = st.columns([2.4, 1.2, 1.2, 1.2, 1.4])
        col[0].markdown(f"**{html.escape(c.get('descricao') or 'Cobrança')}**")
        col[1].markdown(f"Vencimento<br>**{c['vencimento']:%d/%m/%Y}**" if c.get("vencimento") else "Vencimento<br>—",
                        unsafe_allow_html=True)
        col[2].markdown(f"Valor<br>**{_moeda(c.get('valor'))}**", unsafe_allow_html=True)
        sit = _SIT_COB.get(c.get("situacao"), c.get("situacao") or "")
        if c.get("situacao") == "pago" and c.get("pagoEm"):
            sit += f" em {dt.date.fromisoformat(str(c['pagoEm'])[:10]):%d/%m/%Y}"
        col[3].markdown(f"Situação<br>**{sit}**", unsafe_allow_html=True)
        if c.get("boletoUrl") and c.get("situacao") != "pago":
            col[4].link_button("⬇️ Boleto / PIX", c["boletoUrl"], use_container_width=True)
        if c.get("situacao") != "pago" and (c.get("pixCopiaECola") or c.get("linhaDigitavel")):
            with st.expander("Copiar PIX ou linha digitável"):
                if c.get("pixCopiaECola"):
                    st.caption("PIX copia e cola:")
                    st.code(c["pixCopiaECola"], language=None)
                if c.get("linhaDigitavel"):
                    st.caption("Linha digitável:")
                    st.code(c["linhaDigitavel"], language=None)


def _lista_boletos_cliente(escritorio_id: str) -> None:
    cobr, erro = _cobrancas(escritorio_id)
    boletos = financeiro.listar_boletos(escritorio_id)
    if erro:
        st.warning("Não foi possível carregar as cobranças agora. Tente novamente em instantes.")
    if not cobr and not boletos:
        if not erro:
            st.info("Nenhum boleto disponível no momento.")
        return
    abertos_c = [c for c in cobr if c.get("situacao") in ("aberto", "vencido")]
    abertos_b = [b for b in boletos if b["status"] == financeiro.ABERTO]
    if abertos_c or abertos_b:
        m = st.columns(3)
        m[0].metric("Em aberto", len(abertos_c) + len(abertos_b))
        m[1].metric("Vencidos", sum(1 for c in abertos_c if c["situacao"] == "vencido")
                    + sum(1 for b in abertos_b if b["vencido"]))
        m[2].metric("Valor em aberto", _moeda(sum(float(c.get("valor") or 0) for c in abertos_c)
                                             + sum(float(b["valor"] or 0) for b in abertos_b)))
    # em aberto primeiro (mais antigos antes), depois os pagos mais recentes
    d = lambda c: c.get("vencimento") or dt.date.min
    ordem = (sorted([c for c in cobr if c.get("situacao") != "pago"], key=d)
             + sorted([c for c in cobr if c.get("situacao") == "pago"], key=d, reverse=True))
    for i, c in enumerate(ordem):
        _cartao_cobranca(c, f"c{i}")
    for b in boletos:
        with st.container(border=True):
            c = st.columns([2.4, 1.2, 1.2, 1.2, 1.4])
            c[0].markdown(f"**{html.escape(b['descricao'] or 'Boleto')}**")
            c[1].markdown(f"Vencimento<br>**{b['vencimento']:%d/%m/%Y}**", unsafe_allow_html=True)
            c[2].markdown(f"Valor<br>**{_moeda(b['valor'])}**", unsafe_allow_html=True)
            c[3].markdown(f"Situação<br>**{_situacao(b)}**", unsafe_allow_html=True)
            if b["tem_arquivo"]:
                c[4].link_button("⬇️ Baixar boleto", _link_boleto(b), use_container_width=True)
            if b["linha_digitavel"] and b["status"] == financeiro.ABERTO:
                st.caption("Linha digitável / PIX copia e cola (clique no ícone para copiar):")
                st.code(b["linha_digitavel"], language=None)


def _botao_whatsapp(escritorio_nome: str) -> None:
    st.link_button(f"💬 Falar no WhatsApp {financeiro.WHATSAPP_ROTULO}", financeiro.link_whatsapp(escritorio_nome),
                   type="primary")


def render_bloqueado(escritorio_id: str, escritorio_nome: str, nome_usuario: str, sair: Callable[[], None]) -> None:
    """Tela única de quem está num escritório bloqueado: aviso + Financeiro."""
    with st.sidebar:
        st.markdown('<div class="hh-brand"><div class="ic">🧩</div><div class="tx">Hub <span>APP</span></div></div>',
                    unsafe_allow_html=True)
        st.caption(f"{nome_usuario} · {escritorio_nome}")
        if st.button("Sair", icon=":material/logout:", use_container_width=True, key="bloq_sair"):
            sair()
    aviso, fin = st.tabs(["🔒 Acesso bloqueado", "💰 Financeiro"])
    with aviso:
        st.markdown(
            f"""
            <div style="max-width:720px;margin:30px auto 10px;padding:28px 30px;border-radius:16px;
                        border:1px solid rgba(255,90,90,.45);background:rgba(255,90,90,.08);text-align:center">
              <div style="font-size:46px">🔒</div>
              <div style="font-size:24px;font-weight:800;margin:6px 0 10px">Acesso ao Hub bloqueado</div>
              <div style="font-size:16px;line-height:1.5">
                O acesso do escritório <b>{html.escape(escritorio_nome)}</b> aos módulos do Hub está
                temporariamente bloqueado.<br>Entre em contato com a RedeG7 pelo WhatsApp
                <b>{financeiro.WHATSAPP_ROTULO}</b> para regularizar.
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        motivo = financeiro.situacao_bloqueio(escritorio_id)["motivo"]
        if motivo:
            st.info(f"Motivo: {motivo}")
        _, meio, _ = st.columns([1, 1.2, 1])
        with meio:
            _botao_whatsapp(escritorio_nome)
            st.caption("Os boletos e as datas de vencimento estão na aba **💰 Financeiro**.")
    with fin:
        _lista_boletos_cliente(escritorio_id)


def render_financeiro(cabecalho: Callable, escritorio_id: str, escritorio_nome: str) -> None:
    """Financeiro do escritório (acesso liberado): boletos e vencimentos."""
    cabecalho("💰", "Financeiro", "Boletos do Hub RedeG7 e datas de vencimento.")
    _lista_boletos_cliente(escritorio_id)
    st.divider()
    st.caption(f"Dúvidas sobre cobrança: WhatsApp {financeiro.WHATSAPP_ROTULO}")
    _botao_whatsapp(escritorio_nome)


def _tabela_fixa(linhas: list[dict]) -> None:
    """Tabela só de leitura em HTML. O st.dataframe abre, no duplo clique, uma caixa
    flutuante com o valor da célula que fica parada na tela quando a página rola."""
    if not linhas:
        st.caption("Nenhum escritório cadastrado.")
        return
    cols = list(linhas[0])
    num = {"Boletos em aberto", "Vencidos", "Valor em aberto", "Maior atraso"}
    th = "".join(f'<th style="text-align:{"right" if c in num else "left"}">{html.escape(c)}</th>' for c in cols)
    trs = "".join(
        "<tr>" + "".join(f'<td style="text-align:{"right" if c in num else "left"}">{html.escape(str(l[c]))}</td>'
                         for c in cols) + "</tr>"
        for l in linhas
    )
    st.markdown(
        '<style>.fin-tab{width:100%;border-collapse:collapse;font-size:14px;margin-bottom:12px}'
        '.fin-tab th,.fin-tab td{padding:8px 12px;border-bottom:1px solid rgba(128,128,128,.25)}'
        '.fin-tab th{font-weight:600;opacity:.75}.fin-tab tr:hover td{background:rgba(128,128,128,.08)}</style>'
        f'<table class="fin-tab"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>',
        unsafe_allow_html=True,
    )


def render_admin(cabecalho: Callable, usuario: str) -> None:
    """Super admin: bloquear/desbloquear escritórios e publicar boletos."""
    cabecalho("💰", "Financeiro e Bloqueios", "Boletos dos escritórios clientes e bloqueio de acesso ao Hub.")
    escritorios = auth.carregar_escritorios()
    vinc = financeiro.vinculos()

    with st.expander(f"⚙️ Integração com o Honorários Control (conta: {financeiro.conta_honorarios()})"):
        st.caption("As cobranças dos escritórios vêm desta conta do Honorários. Cada escritório é ligado a um "
                   "cliente dela logo abaixo.")
        with st.form("fin_conta_form"):
            conta = st.text_input("Conta do Honorários (usuário ou e-mail)", value=financeiro.conta_honorarios())
            if st.form_submit_button("Salvar conta"):
                financeiro.definir_config("honorarios_conta", conta)
                st.session_state["fin_flash"] = "Conta do Honorários atualizada."
                st.rerun()
        if st.button("🔄 Atualizar cobranças e aplicar bloqueios automáticos agora", key="fin_avaliar"):
            r = financeiro.avaliar_bloqueios()
            nomes = lambda ids: ", ".join(escritorios.get(i, {}).get("nome", i) for i in ids) or "nenhum"
            st.session_state["fin_flash"] = (f"Erro: {r['erro']}" if r["erro"] else
                                             f"Bloqueados: {nomes(r['bloqueados'])}. Desbloqueados: {nomes(r['desbloqueados'])}.")
            st.rerun()

    ids_cli = [v["cliente_id"] for v in vinc.values() if v["cliente_id"]]
    cobr_todas, erro_int = [], ""
    if ids_cli:
        try:
            cobr_todas = financeiro.cobrancas_honorarios(ids_cli)
        except financeiro.IntegracaoErro as e:
            erro_int = str(e)
    if erro_int:
        st.warning(f"Honorários Control: {erro_int}")

    # filtro de competência dos totais em aberto (padrão: a atual = mês anterior)
    comps = financeiro.competencias_recentes(12)
    rot_comp = lambda c: "Todas as competências" if c == "todas" else (
        f"{c[5:7]}/{c[:4]}" + (" (atual)" if c == comps[0] else ""))
    comp_sel = st.selectbox("Competência dos valores em aberto", comps + ["todas"], format_func=rot_comp, key="fin_comp")
    na_comp = lambda comp: comp_sel == "todas" or comp == comp_sel
    boletos_hub = [b for b in financeiro.listar_boletos() if b["status"] == financeiro.ABERTO]

    linhas = []
    for eid, e in sorted(escritorios.items(), key=lambda x: x[1]["nome"].lower()):
        v = vinc.get(eid) or {}
        cob = [c for c in cobr_todas if v.get("cliente_id") and c.get("clienteId") == v["cliente_id"]]
        ab = [c for c in cob if c.get("situacao") in ("aberto", "vencido") and na_comp(financeiro.competencia_cobranca(c))]
        bh = [b for b in boletos_hub if b["escritorio_id"] == eid and na_comp(financeiro.competencia_boleto(b))]
        atraso = financeiro.maior_atraso(cob)
        bloq = financeiro.esta_bloqueado(eid)
        alerta = ""
        if atraso and not bloq:
            alerta = " ⚠️" if atraso >= v.get("dias", 10) else ""
        linhas.append({
            "Escritório": e["nome"],
            "Cliente no Honorários": v.get("cliente_nome") or "— não vinculado",
            "Acesso": "🔒 Bloqueado" if bloq else "✅ Liberado",
            "Regra": (f"Automático após {v.get('dias', 10)} dias" if v.get("modo") == financeiro.AUTOMATICO
                      else "Manual"),
            "Boletos em aberto": len(ab) + len(bh),
            "Vencidos": sum(1 for c in ab if c["situacao"] == "vencido") + sum(1 for b in bh if b["vencido"]),
            "Valor em aberto": _moeda(sum(float(c.get("valor") or 0) for c in ab) + sum(float(b["valor"] or 0) for b in bh)),
            "Maior atraso": (f"{atraso} dias{alerta}" if atraso else "—"),
        })
    _tabela_fixa(linhas)
    st.caption(f"Boletos, vencidos e valor em aberto da competência {rot_comp(comp_sel).lower() if comp_sel == 'todas' else rot_comp(comp_sel)}. "
               "Maior atraso considera todas as competências. ⚠️ = regra manual com atraso acima do limite: avalie o bloqueio.")

    ids = sorted(escritorios, key=lambda i: escritorios[i]["nome"].lower())
    eid = st.selectbox("Escritório", ids, format_func=lambda i: f"{escritorios[i]['nome']} ({i})", key="fin_esc")
    if not eid:
        return
    nome = escritorios[eid]["nome"]
    v = vinc.get(eid) or {"cliente_id": None, "cliente_nome": "", "modo": financeiro.MANUAL, "dias": 10}

    if (msg := st.session_state.pop("fin_flash", None)):
        st.success(msg)

    # --- vínculo com o Honorários
    st.subheader("Cliente no Honorários Control")
    try:
        clientes = financeiro.clientes_honorarios()
    except financeiro.IntegracaoErro as e:
        clientes = []
        st.warning(str(e))
    if clientes:
        opcoes = [None] + [c["id"] for c in clientes]
        rot = {c["id"]: f"{c['nome']}" + (f" · {c['documento']}" if c.get("documento") else "")
               + ("" if c.get("ativo", True) else " (inativo)") for c in clientes}
        atual = v["cliente_id"] if v["cliente_id"] in rot else None
        with st.form("fin_vinc_form"):
            cid = st.selectbox("Cliente vinculado (digite para buscar)", opcoes, index=opcoes.index(atual),
                               format_func=lambda i: "— nenhum —" if i is None else rot[i])
            if st.form_submit_button("Salvar vínculo"):
                financeiro.vincular_cliente(eid, cid, rot.get(cid, "").split(" · ")[0] if cid else "")
                auth.registrar_acesso(usuario, eid, f"Financeiro: vínculo com cliente {cid or '-'} do Honorários")
                st.session_state["fin_flash"] = f"Vínculo de {nome} salvo."
                st.rerun()

    # --- regra de bloqueio
    st.subheader("Regra de bloqueio")
    with st.form("fin_regra_form"):
        modo = st.radio("Quando houver cobrança vencida", [financeiro.MANUAL, financeiro.AUTOMATICO],
                        index=1 if v["modo"] == financeiro.AUTOMATICO else 0, horizontal=True,
                        format_func=lambda m: "Manual (só alerta)" if m == financeiro.MANUAL
                        else "Automático (bloqueia e desbloqueia sozinho)")
        dias = st.number_input("Dias de atraso para bloquear / alertar", min_value=1, max_value=365,
                               value=int(v["dias"]), step=1)
        st.caption("No automático, o Hub confere o Honorários a cada 30 minutos: bloqueia quando a cobrança "
                   "vencida mais antiga passa desse limite e libera sozinho quando o pagamento é confirmado. "
                   "Bloqueio feito à mão não é desfeito automaticamente.")
        if st.form_submit_button("Salvar regra"):
            financeiro.definir_regra_bloqueio(eid, modo, int(dias))
            st.session_state["fin_flash"] = f"Regra de bloqueio de {nome} salva."
            st.rerun()

    cob_esc = [c for c in cobr_todas if v["cliente_id"] and c.get("clienteId") == v["cliente_id"]]
    atraso = financeiro.maior_atraso(cob_esc)

    # --- bloqueio
    st.subheader("Acesso ao Hub")
    sit = financeiro.situacao_bloqueio(eid)
    if sit["bloqueado"]:
        quando = sit["em"].astimezone(_tz()).strftime("%d/%m/%Y %H:%M") if sit["em"] else ""
        st.error(f"🔒 **{nome}** está bloqueado desde {quando} (por {sit['por'] or '—'})."
                 + (f" Motivo: {sit['motivo']}" if sit["motivo"] else ""))
        if st.button("🔓 Desbloquear acesso", type="primary", key="fin_desbloq"):
            financeiro.definir_bloqueio(eid, False)
            auth.registrar_acesso(usuario, eid, "Financeiro: escritório desbloqueado")
            st.session_state["fin_flash"] = f"Acesso de {nome} liberado."
            st.rerun()
    else:
        st.success(f"✅ **{nome}** está com o acesso liberado.")
        if atraso >= int(v["dias"]):
            st.warning(f"⚠️ Cobrança vencida há {atraso} dias (limite: {v['dias']}). Avalie o bloqueio.")
        with st.form("fin_bloq_form"):
            motivo = st.text_input("Motivo (aparece para o escritório, opcional)",
                                   value=f"Cobrança vencida há {atraso} dias" if atraso else "",
                                   placeholder="Ex.: boleto de novembro em aberto")
            st.caption(f"Os usuários de {nome} vão ver só o aviso com o WhatsApp {financeiro.WHATSAPP_ROTULO} "
                       "e a aba Financeiro. Os programas do PC também param.")
            if st.form_submit_button("🔒 Bloquear acesso", type="primary"):
                financeiro.definir_bloqueio(eid, True, motivo, por=usuario)
                auth.registrar_acesso(usuario, eid, "Financeiro: escritório bloqueado")
                st.session_state["fin_flash"] = f"Acesso de {nome} bloqueado."
                st.rerun()

    # --- cobranças do Honorários (recolhível)
    if v["cliente_id"]:
        ab_esc = [c for c in cob_esc if c.get("situacao") in ("aberto", "vencido")]
        resumo_esc = (f"{len(ab_esc)} em aberto · {_moeda(sum(float(c.get('valor') or 0) for c in ab_esc))}"
                      if ab_esc else "nada em aberto")
        with st.expander(f"📄 Cobranças no Honorários · {v['cliente_nome']} — {resumo_esc} ({len(cob_esc)} no total)"):
            if not cob_esc:
                st.caption("Nenhuma cobrança em aberto ou nos últimos 12 meses.")
            for i, c in enumerate(sorted(cob_esc, key=lambda c: c["vencimento"] or dt.date.min, reverse=True)):
                _cartao_cobranca(c, f"adm{i}")

    # --- novo boleto (abre ao clicar)
    with st.expander("➕ Publicar boleto avulso (fora do Honorários)"):
        with st.form("fin_boleto_form", clear_on_submit=True):
            c = st.columns([2, 1, 1])
            descricao = c[0].text_input("Descrição", placeholder="Mensalidade Hub - 12/2026")
            vencimento = c[1].date_input("Vencimento", value=dt.date.today() + dt.timedelta(days=10), format="DD/MM/YYYY")
            valor = c[2].number_input("Valor (R$)", min_value=0.0, step=10.0, format="%.2f")
            linha = st.text_input("Linha digitável ou PIX copia e cola (opcional)")
            pdf = st.file_uploader("Boleto em PDF (opcional se tiver a linha digitável)", type=["pdf"])
            if st.form_submit_button("Publicar boleto", type="primary"):
                if not pdf and not linha.strip():
                    st.error("Envie o PDF do boleto ou informe a linha digitável.")
                else:
                    try:
                        financeiro.adicionar_boleto(eid, vencimento, descricao, valor or None, linha,
                                                    pdf.getvalue() if pdf else None, pdf.name if pdf else "", usuario)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.session_state["fin_flash"] = f"Boleto publicado para {nome}."
                        st.rerun()

    # --- boletos publicados no Hub (recolhível)
    boletos = financeiro.listar_boletos(eid)
    ab_hub = [b for b in boletos if b["status"] == financeiro.ABERTO]
    with st.expander(f"🧾 Boletos avulsos de {nome} — {len(ab_hub)} em aberto ({len(boletos)} no total)"):
        if not boletos:
            st.caption("Nenhum boleto publicado.")
        for b in boletos:
            with st.container(border=True):
                c = st.columns([2.2, 1.1, 1.1, 1.1, 1, 1, 0.6])
                c[0].markdown(f"**{html.escape(b['descricao'] or 'Boleto')}**")
                c[1].write(f"{b['vencimento']:%d/%m/%Y}")
                c[2].write(_moeda(b["valor"]))
                c[3].write(_situacao(b))
                if b["tem_arquivo"]:
                    c[4].link_button("PDF", _link_boleto(b))
                if b["status"] == financeiro.ABERTO:
                    if c[5].button("Marcar pago", key=f"fin_pago_{b['id']}"):
                        financeiro.definir_status_boleto(b["id"], True)
                        st.rerun()
                elif c[5].button("Reabrir", key=f"fin_reab_{b['id']}"):
                    financeiro.definir_status_boleto(b["id"], False)
                    st.rerun()
                if c[6].button("🗑️", key=f"fin_rem_{b['id']}", help="Remover boleto"):
                    financeiro.remover_boleto(b["id"])
                    st.rerun()


def _tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo("America/Sao_Paulo")
