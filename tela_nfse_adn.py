"""Tela do app NFS-e Nacional (ADN): certificado do escritório, empresas,
sincronização, notas por competência, ZIP (XML + PDF) e Excel.

Lógica em rpa/nfse_adn (cliente, leitura, banco, relatorios)."""

from __future__ import annotations

import io
import re
from datetime import date
from typing import Callable

import streamlit as st

from rpa import core as rpa_core
from rpa.nfse_adn import banco, leitura, relatorios

SITUACAO_ICONE = {"NORMAL": "", "CANCELADA": "❌ Cancelada", "SUBSTITUIDA": "🔁 Substituída"}


def _competencia_anterior() -> str:
    hoje = date.today()
    mes, ano = (hoje.month - 1, hoje.year) if hoje.month > 1 else (12, hoje.year - 1)
    return f"{mes:02d}/{ano}"


def _moeda(v) -> str:
    return f"R$ {float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _ler_planilha_empresas(conteudo: bytes) -> tuple[list[dict], list[str]]:
    """Colunas obrigatórias: Código da Empresa e CNPJ (Razão Social é aceita,
    mas não precisa). Devolve (empresas válidas, problemas por linha)."""
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(conteudo), data_only=True).active
    cab = {str(c.value).strip().lower(): i for i, c in enumerate(ws[1]) if c.value}

    def col(*nomes):
        return next((cab[n] for n in nomes if n in cab), None)

    i_cod, i_razao, i_cnpj = col("código da empresa", "codigo da empresa", "código", "codigo"), \
        col("razão social", "razao social"), col("cnpj", "cnpj/cpf")
    faltam = [nome for nome, i in (("Código da Empresa", i_cod), ("CNPJ", i_cnpj)) if i is None]
    if faltam:
        raise ValueError("A planilha precisa das colunas obrigatórias: " + " e ".join(faltam) + ".")
    saida, problemas, vistos = [], [], set()
    for n, linha in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        bruto_cnpj, cod = linha[i_cnpj], linha[i_cod]
        if (bruto_cnpj in (None, "")) and (cod in (None, "")):
            continue  # linha em branco
        cnpj = re.sub(r"\D", "", str(bruto_cnpj or ""))
        if isinstance(cod, float) and cod.is_integer():
            cod = int(cod)
        cod = str(cod or "").strip()
        if len(cnpj) != 14:
            problemas.append(f"linha {n}: CNPJ inválido ({bruto_cnpj or 'vazio'})")
            continue
        if not cod:
            problemas.append(f"linha {n}: falta o Código da Empresa (CNPJ {cnpj})")
            continue
        if cnpj in vistos:
            problemas.append(f"linha {n}: CNPJ {cnpj} repetido")
            continue
        vistos.add(cnpj)
        saida.append({"cnpj": cnpj, "codigo": cod,
                      "razao_social": str(linha[i_razao] or "").strip() if i_razao is not None else ""})
    return saida, problemas


def _bloco_certificado(escritorio_id: str, usuario: str) -> bool:
    st.subheader("1. Certificado A1 do escritório (procurador)")
    cred = rpa_core.tem_credencial(escritorio_id, banco.SISTEMA_CERTIFICADO)
    if cred:
        st.caption(f"✅ Certificado cadastrado — titular {cred['cnpj']} · atualizado em "
                   f"{cred['atualizado_em']:%d/%m/%Y %H:%M} por {cred['atualizado_por']}")
    else:
        st.warning("Cadastre o certificado A1 do escritório para baixar as notas.")
    st.caption(
        "O ADN aceita o certificado do escritório para consultar as notas de cada empresa desde que a "
        "empresa tenha dado **procuração** ao escritório no Portal de Serviços da Receita Federal "
        "(servicos.receitafederal.gov.br). Sem procuração, a empresa aparece com o erro E2245."
    )
    with st.expander("Cadastrar / trocar o certificado A1 (.pfx)"):
        with st.form("nfse_cert_form", clear_on_submit=True):
            titular = st.text_input("CNPJ/CPF do titular do certificado")
            arquivo = st.file_uploader("Certificado A1 (.pfx / .p12)", type=["pfx", "p12"])
            senha = st.text_input("Senha do certificado", type="password")
            salvar = st.form_submit_button("Salvar", type="primary")
        if salvar:
            if not titular.strip() or not arquivo or not senha:
                st.error("Informe o titular, o arquivo e a senha.")
            else:
                from cryptography.hazmat.primitives.serialization import pkcs12
                try:
                    pkcs12.load_key_and_certificates(arquivo.getvalue(), senha.encode("utf-8"))
                except ValueError:
                    st.error("Não consegui abrir o certificado: senha errada ou arquivo inválido.")
                else:
                    rpa_core.salvar_credencial_certificado(
                        escritorio_id, banco.SISTEMA_CERTIFICADO, re.sub(r"\D", "", titular),
                        arquivo.getvalue(), senha, usuario)
                    st.success("✅ Certificado salvo (criptografado).")
                    st.rerun()
    return bool(cred)


def _bloco_empresas(escritorio_id: str) -> list[dict]:
    st.subheader("2. Empresas")
    empresas = banco.listar_empresas(escritorio_id)
    with st.expander(f"Empresas cadastradas ({len(empresas)}) — enviar planilha / remover", expanded=not empresas):
        st.link_button("📥 Baixar planilha modelo (.xlsx)", "/api/modelo-planilha/nfse_adn")
        up = st.file_uploader("Planilha de empresas (.xlsx): Código da Empresa e CNPJ (obrigatórios)",
                              type=["xlsx"], key="nfse_planilha")
        st.caption("O nome da empresa vem sozinho: do cadastro de clientes do Hub ou das próprias notas baixadas. "
                   "Coloque todas as empresas que deram procuração ao escritório; as que ainda não deram "
                   "aparecem como \"sem procuração\" depois de sincronizar.")
        substituir = st.checkbox("Substituir a lista atual (em vez de somar)", value=False)
        if up and st.button("Salvar empresas da planilha", type="primary"):
            try:
                lidas, problemas = _ler_planilha_empresas(up.getvalue())
            except Exception as exc:
                st.error(str(exc))
            else:
                qtd = banco.salvar_empresas(escritorio_id, lidas, substituir=substituir) if lidas else 0
                st.session_state["nfse_planilha_msg"] = (qtd, problemas)
                st.rerun()
        msg = st.session_state.pop("nfse_planilha_msg", None)
        if msg:
            st.success(f"✅ {msg[0]} empresa(s) salva(s).")
            if msg[1]:
                st.warning(f"{len(msg[1])} linha(s) ficaram de fora:\n\n" + "\n".join(f"- {p}" for p in msg[1][:50]))
        for e in empresas:
            c = st.columns([1, 4, 2, 1])
            c[0].write(e["codigo"] or "—")
            c[1].write(e["razao_social"] or "(nome vem na sincronização)")
            c[2].write(e["cnpj"])
            if c[3].button("🗑️", key=f"nfse_rem_{e['cnpj']}", help="Remover"):
                banco.remover_empresa(escritorio_id, e["cnpj"])
                st.rerun()
    return empresas


def _bloco_sincronizar(escritorio_id: str, usuario: str, empresas: list[dict], tem_cert: bool) -> None:
    st.subheader("3. Baixar notas do ADN")
    sync = banco.situacao_sync(escritorio_id)
    rodando = bool(sync and sync["status"] == "RODANDO" and (sync["parado_ha"] or 0) < banco.TRAVA_EXPIRA_S)

    @st.fragment(run_every=5 if rodando else None)
    def _andamento() -> None:
        s = banco.situacao_sync(escritorio_id)
        if not s:
            st.caption("Nenhuma sincronização ainda.")
            return
        rot = {"RODANDO": "🔄 Baixando…", "CONCLUIDO": "✅ Concluído", "ERRO": "⚠️ Terminou com erro"}
        st.caption(f"{rot.get(s['status'], s['status'])} · iniciado em {s['iniciado_em']:%d/%m/%Y %H:%M} "
                   f"por {s['pedido_por']}")
        st.code(s["mensagem"] or "", language=None)
        if s["status"] != "RODANDO" and rodando:
            st.rerun()

    c1, c2 = st.columns([1, 3])
    pode = tem_cert and empresas and not rodando
    if c1.button("🔄 Sincronizar agora", type="primary", disabled=not pode):
        if banco.iniciar_sincronizacao(escritorio_id, usuario):
            st.rerun()
        else:
            st.info("Já há uma sincronização em andamento.")
    c2.caption("Baixa só o que é novo desde a última vez (por NSU), para todas as empresas da lista: notas "
               "emitidas, recebidas e eventos (cancelamento, substituição, manifestação). A primeira vez pode "
               "demorar. Os PDFs (DANFSe) são gerados pelo gerador oficial da Receita.")
    _andamento()

    erros = [e for e in empresas if e.get("ultimo_erro")]
    if erros:
        with st.expander(f"⚠️ {len(erros)} empresa(s) com erro na última sincronização"):
            for e in erros:
                st.markdown(f"**{e['codigo']} - {e['razao_social']}** ({e['cnpj']}): {e['ultimo_erro']}")


def _bloco_notas(escritorio_id: str, empresas: list[dict]) -> None:
    st.subheader("4. Notas por competência")
    comps = banco.competencias(escritorio_id)
    padrao = _competencia_anterior()
    opcoes = sorted(set(comps) | {padrao}, key=lambda c: (c[3:], c[:2]), reverse=True)
    col_a, col_b, col_c = st.columns([1, 2, 1])
    comp = col_a.selectbox("Competência", opcoes, index=opcoes.index(padrao))
    mapa = {e["cnpj"]: e for e in empresas}
    escolha = col_b.multiselect("Empresas (vazio = todas)", list(mapa),
                                format_func=lambda c: f"{mapa[c]['codigo']} - {mapa[c]['razao_social'] or c}")
    papel = col_c.radio("Tipo", ["Todas", "Emitidas", "Recebidas"], horizontal=True)
    lista = banco.notas(escritorio_id, comp, escolha or None)
    if papel != "Todas":
        lista = [n for n in lista if (n["papel"] == "EMITIDA") == (papel == "Emitidas")]
    if not lista:
        st.info("Nenhuma nota nesta competência. Sincronize para baixar as novas.")
        return

    validas = [n for n in lista if n["situacao"] == "NORMAL"]
    emit = [n for n in validas if n["papel"] == "EMITIDA"]
    receb = [n for n in validas if n["papel"] != "EMITIDA"]
    m = st.columns(4)
    m[0].metric("Emitidas", len(emit), _moeda(sum(float(n["valor_servico"] or 0) for n in emit)))
    m[1].metric("Recebidas", len(receb), _moeda(sum(float(n["valor_servico"] or 0) for n in receb)))
    m[2].metric("Canceladas/substituídas", len(lista) - len(validas))
    m[3].metric("Alertas de NBS", relatorios.contar_alertas(lista))

    a1, a2 = st.columns(2)
    nome_comp = comp.replace("/", "")
    with a1:
        if st.button("📦 Preparar ZIP (XML + PDF)", key="nfse_zip_prep"):
            arqs = banco.arquivos(escritorio_id, [(n["cnpj_empresa"], n["chave"]) for n in lista])
            st.session_state["nfse_zip"] = (comp, relatorios.montar_zip(lista, arqs, mapa, comp))
        z = st.session_state.get("nfse_zip")
        if z and z[0] == comp:
            st.download_button("⬇️ Baixar ZIP", z[1], file_name=f"NFS-e {nome_comp}.zip", mime="application/zip")
    with a2:
        st.download_button(
            "📊 Exportar Excel (totais, NBS, cTribNac, regime, alertas)",
            relatorios.montar_excel(lista, mapa, comp), file_name=f"NFS-e {nome_comp}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    st.dataframe([{
        "Empresa": f"{mapa.get(n['cnpj_empresa'], {}).get('codigo', '')} - "
                   f"{mapa.get(n['cnpj_empresa'], {}).get('razao_social', n['cnpj_empresa'])}",
        "Tipo": "Emitida" if n["papel"] == "EMITIDA" else "Recebida",
        "Número": n["numero"], "Emissão": (n["dh_emissao"] or "")[:10],
        "Prestador": n["prestador_nome"], "Tomador": n["tomador_nome"],
        "cTribNac": n["ctribnac"], "NBS": n["nbs"],
        "Valor": _moeda(n["valor_servico"]), "ISS": _moeda(n["valor_iss"]),
        "Situação": SITUACAO_ICONE.get(n["situacao"], n["situacao"]) or "Normal",
        "Alerta NBS": leitura.alerta_nbs(n), "PDF": "✅" if n["tem_pdf"] else "—",
    } for n in lista], use_container_width=True, hide_index=True)


def render(cabecalho: Callable, pai: tuple, escritorio_id: str, usuario: str) -> None:
    cabecalho("🧾", "NFS-e Nacional (ADN)",
              "Notas de serviço emitidas e recebidas das empresas, baixadas do Ambiente de Dados Nacional.",
              pai=pai)
    banco.garantir_schema()
    tem_cert = _bloco_certificado(escritorio_id, usuario)
    st.divider()
    empresas = _bloco_empresas(escritorio_id)
    st.divider()
    _bloco_sincronizar(escritorio_id, usuario, empresas, tem_cert)
    st.divider()
    _bloco_notas(escritorio_id, empresas)
    st.divider()
    st.caption("Em breve nesta tela: manifestação (confirmar/rejeitar notas recebidas em lote) e emissão de NFS-e.")
