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


def _lista_boletos_cliente(escritorio_id: str) -> None:
    boletos = financeiro.listar_boletos(escritorio_id)
    if not boletos:
        st.info("Nenhum boleto disponível no momento.")
        return
    abertos = [b for b in boletos if b["status"] == financeiro.ABERTO]
    if abertos:
        m = st.columns(3)
        m[0].metric("Boletos em aberto", len(abertos))
        m[1].metric("Vencidos", sum(1 for b in abertos if b["vencido"]))
        m[2].metric("Valor em aberto", _moeda(sum(float(b["valor"] or 0) for b in abertos)))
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
    num = {"Boletos em aberto", "Vencidos", "Valor em aberto"}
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
    resumo = financeiro.resumo_por_escritorio()

    linhas = []
    for eid, e in sorted(escritorios.items(), key=lambda x: x[1]["nome"].lower()):
        r = resumo.get(eid, {})
        linhas.append({
            "Escritório": e["nome"], "Acesso": "🔒 Bloqueado" if financeiro.esta_bloqueado(eid) else "✅ Liberado",
            "Boletos em aberto": r.get("abertos", 0), "Vencidos": r.get("vencidos", 0),
            "Valor em aberto": _moeda(r.get("valor_aberto", 0)),
        })
    _tabela_fixa(linhas)

    ids = sorted(escritorios, key=lambda i: escritorios[i]["nome"].lower())
    eid = st.selectbox("Escritório", ids, format_func=lambda i: f"{escritorios[i]['nome']} ({i})", key="fin_esc")
    if not eid:
        return
    nome = escritorios[eid]["nome"]

    if (msg := st.session_state.pop("fin_flash", None)):
        st.success(msg)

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
        with st.form("fin_bloq_form"):
            motivo = st.text_input("Motivo (aparece para o escritório, opcional)",
                                   placeholder="Ex.: boleto de novembro em aberto")
            st.caption(f"Os usuários de {nome} vão ver só o aviso com o WhatsApp {financeiro.WHATSAPP_ROTULO} "
                       "e a aba Financeiro. Os programas do PC também param.")
            if st.form_submit_button("🔒 Bloquear acesso", type="primary"):
                financeiro.definir_bloqueio(eid, True, motivo, por=usuario)
                auth.registrar_acesso(usuario, eid, "Financeiro: escritório bloqueado")
                st.session_state["fin_flash"] = f"Acesso de {nome} bloqueado."
                st.rerun()

    # --- novo boleto
    st.subheader("Publicar boleto")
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

    # --- boletos do escritório
    st.subheader(f"Boletos de {nome}")
    boletos = financeiro.listar_boletos(eid)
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
