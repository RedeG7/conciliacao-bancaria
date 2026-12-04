"""Tabelas, sincronização por NSU e consultas do app NFS-e Nacional (ADN).

Cada empresa tem a sua sequência de NSU no ADN; guardamos o último NSU lido
(nfse_cursor) e cada sincronização pede só o que veio depois. As notas ficam
em nfse_docs (XML + PDF), os eventos em nfse_eventos e a situação da nota
(normal/cancelada/substituída) é recalculada a cada evento novo.

A sincronização roda numa thread do próprio Hub (iniciar_sincronizacao), com
uma linha em nfse_sync por escritório servindo de trava e de andamento.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Callable, Optional

import auth
from rpa import core as rpa_core
from rpa.nfse_adn import leitura
from rpa.nfse_adn.cliente import ClienteADN, ErroADN

log = logging.getLogger(__name__)

SISTEMA_CERTIFICADO = "nfse_adn_certificado"
MAX_LOTES_POR_EMPRESA = 400        # 400 x 50 = 20 mil documentos por empresa numa rodada
TRAVA_EXPIRA_S = 15 * 60           # sincronização sem sinal de vida há 15 min = morreu (reinício do Hub)


def garantir_schema() -> None:
    with auth.conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nfse_empresas (
                escritorio_id TEXT NOT NULL,
                cnpj TEXT NOT NULL,
                codigo TEXT NOT NULL DEFAULT '',
                razao_social TEXT NOT NULL DEFAULT '',
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (escritorio_id, cnpj)
            )
        """)
        # removida pelo usuário: a busca nos clientes do Hub não traz de volta
        conn.execute("ALTER TABLE nfse_empresas ADD COLUMN IF NOT EXISTS ignorar BOOLEAN NOT NULL DEFAULT false")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nfse_cursor (
                escritorio_id TEXT NOT NULL,
                cnpj TEXT NOT NULL,
                ult_nsu BIGINT NOT NULL DEFAULT 0,
                sincronizado_em TIMESTAMPTZ,
                ultimo_erro TEXT NOT NULL DEFAULT '',
                tipo_consulta TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (escritorio_id, cnpj)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nfse_docs (
                escritorio_id TEXT NOT NULL,
                cnpj_empresa TEXT NOT NULL,
                chave TEXT NOT NULL,
                nsu BIGINT,
                papel TEXT NOT NULL,
                competencia TEXT NOT NULL DEFAULT '',
                dh_emissao TEXT NOT NULL DEFAULT '',
                numero TEXT NOT NULL DEFAULT '',
                prestador_doc TEXT NOT NULL DEFAULT '',
                prestador_nome TEXT NOT NULL DEFAULT '',
                tomador_doc TEXT NOT NULL DEFAULT '',
                tomador_nome TEXT NOT NULL DEFAULT '',
                ctribnac TEXT NOT NULL DEFAULT '',
                nbs TEXT NOT NULL DEFAULT '',
                descricao TEXT NOT NULL DEFAULT '',
                valor_servico NUMERIC,
                valor_iss NUMERIC,
                op_simples TEXT NOT NULL DEFAULT '',
                reg_especial TEXT NOT NULL DEFAULT '',
                municipio TEXT NOT NULL DEFAULT '',
                situacao TEXT NOT NULL DEFAULT 'NORMAL',
                eventos TEXT NOT NULL DEFAULT '',
                xml BYTEA NOT NULL,
                pdf BYTEA,
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (escritorio_id, cnpj_empresa, chave)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS nfse_docs_comp ON nfse_docs (escritorio_id, competencia)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nfse_eventos (
                escritorio_id TEXT NOT NULL,
                chave TEXT NOT NULL,
                codigo TEXT NOT NULL,
                descricao TEXT NOT NULL DEFAULT '',
                data TEXT NOT NULL DEFAULT '',
                xml BYTEA NOT NULL,
                recebido_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (escritorio_id, chave, codigo, data)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nfse_sync (
                escritorio_id TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'PARADO',
                iniciado_em TIMESTAMPTZ,
                atualizado_em TIMESTAMPTZ,
                pedido_por TEXT NOT NULL DEFAULT '',
                mensagem TEXT NOT NULL DEFAULT ''
            )
        """)
        # regApIBSCBSSN do prestador (SN Normal x SN Híbrido); NULL = nota
        # gravada antes da coluna existir, preenchida a partir do XML abaixo
        conn.execute("ALTER TABLE nfse_docs ADD COLUMN IF NOT EXISTS reg_ap_ibscbs TEXT")
        # IR (vRetIRRF) e INSS (vRetCP) retidos; NULL = nota gravada antes
        # das colunas existirem, preenchida a partir do XML abaixo
        conn.execute("ALTER TABLE nfse_docs ADD COLUMN IF NOT EXISTS valor_ir NUMERIC")
        conn.execute("ALTER TABLE nfse_docs ADD COLUMN IF NOT EXISTS valor_inss NUMERIC")
        conn.commit()
    _preencher_antigas()


def _preencher_antigas(lote: int = 2000) -> None:
    """Notas baixadas antes das colunas reg_ap_ibscbs, valor_ir e
    valor_inss: lê do XML guardado."""
    with auth.conectar() as conn:
        linhas = conn.execute(
            "SELECT escritorio_id, cnpj_empresa, chave, xml FROM nfse_docs "
            "WHERE reg_ap_ibscbs IS NULL OR valor_ir IS NULL OR valor_inss IS NULL LIMIT %s",
            (lote,)).fetchall()
        for l in linhas:
            try:
                n = leitura.ler_nfse(bytes(l["xml"]), l["cnpj_empresa"])
            except Exception:
                n = {"reg_ap_ibscbs": "", "valor_ir": 0, "valor_inss": 0}
            conn.execute("UPDATE nfse_docs SET reg_ap_ibscbs = %s, valor_ir = %s, valor_inss = %s "
                         "WHERE escritorio_id = %s AND cnpj_empresa = %s AND chave = %s",
                         (n["reg_ap_ibscbs"], n["valor_ir"], n["valor_inss"],
                          l["escritorio_id"], l["cnpj_empresa"], l["chave"]))
        conn.commit()


def _digitos(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


# ---------------------------------------------------------------------------
# Empresas
# ---------------------------------------------------------------------------

def salvar_empresas(escritorio_id: str, empresas: list[dict], substituir: bool = False) -> int:
    """empresas: [{'cnpj', 'codigo', 'razao_social'}]. Só CNPJ (14 dígitos)."""
    validas = [e for e in empresas if len(_digitos(e.get("cnpj"))) == 14]
    with auth.conectar() as conn:
        if substituir:
            conn.execute("UPDATE nfse_empresas SET ignorar = true WHERE escritorio_id = %s", (escritorio_id,))
        for e in validas:
            conn.execute("""
                INSERT INTO nfse_empresas (escritorio_id, cnpj, codigo, razao_social) VALUES (%s, %s, %s, %s)
                ON CONFLICT (escritorio_id, cnpj) DO UPDATE SET codigo = EXCLUDED.codigo,
                    razao_social = EXCLUDED.razao_social, ignorar = false
            """, (escritorio_id, _digitos(e["cnpj"]), str(e.get("codigo") or "").strip(),
                  str(e.get("razao_social") or "").strip()))
        conn.commit()
    return len(validas)


def remover_empresa(escritorio_id: str, cnpj: str) -> None:
    """Tira da lista (e a busca nos clientes do Hub não traz de volta; enviar
    a empresa de novo na planilha devolve)."""
    with auth.conectar() as conn:
        conn.execute("UPDATE nfse_empresas SET ignorar = true WHERE escritorio_id = %s AND cnpj = %s",
                     (escritorio_id, _digitos(cnpj)))
        conn.commit()


def importar_clientes_hub(escritorio_id: str) -> int:
    """Põe na lista todos os clientes do cadastro do Hub com CNPJ (14
    dígitos) que ainda não estão nela. Quem não deu procuração ao escritório
    aparece depois como 'sem procuração' (E2245). Devolve quantas entraram."""
    with auth.conectar() as conn:
        try:
            clientes = conn.execute(
                "SELECT nome, codigo_dominio, cnpj FROM clientes WHERE escritorio_id = %s", (escritorio_id,)
            ).fetchall()
        except Exception:  # sem a tabela de clientes
            conn.rollback()
            return 0
        novos = 0
        for c in clientes:
            cnpj = _digitos(c["cnpj"])
            if len(cnpj) != 14:
                continue
            r = conn.execute("""
                INSERT INTO nfse_empresas (escritorio_id, cnpj, codigo, razao_social) VALUES (%s, %s, %s, %s)
                ON CONFLICT (escritorio_id, cnpj) DO NOTHING
            """, (escritorio_id, cnpj, str(c["codigo_dominio"] or "").strip(), str(c["nome"] or "").strip()))
            novos += r.rowcount
        conn.commit()
    return novos


def listar_empresas(escritorio_id: str) -> list[dict]:
    with auth.conectar() as conn:
        return conn.execute("""
            SELECT e.cnpj, e.codigo, e.razao_social, c.ult_nsu, c.sincronizado_em, c.ultimo_erro, c.tipo_consulta
            FROM nfse_empresas e
            LEFT JOIN nfse_cursor c ON c.escritorio_id = e.escritorio_id AND c.cnpj = e.cnpj
            WHERE e.escritorio_id = %s AND NOT e.ignorar
            ORDER BY NULLIF(regexp_replace(e.codigo, '\\D', '', 'g'), '')::BIGINT NULLS LAST, e.razao_social
        """, (escritorio_id,)).fetchall()


# ---------------------------------------------------------------------------
# Gravação
# ---------------------------------------------------------------------------

def _gravar_nota(conn, escritorio_id: str, cnpj: str, nsu: int, xml: bytes) -> str:
    n = leitura.ler_nfse(xml, cnpj)
    conn.execute("""
        INSERT INTO nfse_docs (escritorio_id, cnpj_empresa, chave, nsu, papel, competencia, dh_emissao, numero,
            prestador_doc, prestador_nome, tomador_doc, tomador_nome, ctribnac, nbs, descricao,
            valor_servico, valor_iss, op_simples, reg_especial, municipio, xml, reg_ap_ibscbs, valor_ir, valor_inss)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (escritorio_id, cnpj_empresa, chave) DO UPDATE SET
            nsu = EXCLUDED.nsu, papel = EXCLUDED.papel, competencia = EXCLUDED.competencia,
            dh_emissao = EXCLUDED.dh_emissao, numero = EXCLUDED.numero,
            prestador_doc = EXCLUDED.prestador_doc, prestador_nome = EXCLUDED.prestador_nome,
            tomador_doc = EXCLUDED.tomador_doc, tomador_nome = EXCLUDED.tomador_nome,
            ctribnac = EXCLUDED.ctribnac, nbs = EXCLUDED.nbs, descricao = EXCLUDED.descricao,
            valor_servico = EXCLUDED.valor_servico, valor_iss = EXCLUDED.valor_iss,
            op_simples = EXCLUDED.op_simples, reg_especial = EXCLUDED.reg_especial,
            reg_ap_ibscbs = EXCLUDED.reg_ap_ibscbs, valor_ir = EXCLUDED.valor_ir, valor_inss = EXCLUDED.valor_inss,
            municipio = EXCLUDED.municipio, xml = EXCLUDED.xml, pdf = NULL, atualizado_em = now()
    """, (escritorio_id, cnpj, n["chave"], nsu, n["papel"], n["competencia"], n["dh_emissao"], n["numero"],
          n["prestador_doc"], n["prestador_nome"], n["tomador_doc"], n["tomador_nome"], n["ctribnac"],
          n["nbs"], n["descricao"], n["valor_servico"], n["valor_iss"], n["op_simples"], n["reg_especial"],
          n["municipio"], xml, n["reg_ap_ibscbs"], n["valor_ir"], n["valor_inss"]))
    return n["chave"]


def _gravar_evento(conn, escritorio_id: str, chave_lote: str, xml: bytes) -> str:
    ev = leitura.ler_evento(xml)
    chave = ev["chave"] or chave_lote
    conn.execute("""
        INSERT INTO nfse_eventos (escritorio_id, chave, codigo, descricao, data, xml)
        VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
    """, (escritorio_id, chave, ev["codigo"], ev["descricao"], ev["data"], xml))
    return chave


def atualizar_situacao(conn, escritorio_id: str, chaves: set) -> None:
    """Recalcula situação e lista de eventos das notas (PDF refeito depois,
    pra marca d'água de cancelada/substituída)."""
    for chave in chaves:
        evs = conn.execute(
            "SELECT codigo, descricao FROM nfse_eventos WHERE escritorio_id = %s AND chave = %s ORDER BY data",
            (escritorio_id, chave),
        ).fetchall()
        situacao = leitura.situacao_por_eventos([e["codigo"] for e in evs])
        conn.execute("""
            UPDATE nfse_docs SET situacao = %s, eventos = %s, pdf = CASE WHEN situacao = %s THEN pdf ELSE NULL END,
                atualizado_em = now()
            WHERE escritorio_id = %s AND chave = %s
        """, (situacao, " · ".join(e["descricao"] for e in evs), situacao, escritorio_id, chave))


# ---------------------------------------------------------------------------
# Sincronização
# ---------------------------------------------------------------------------

def sincronizar_empresa(cli: ClienteADN, escritorio_id: str, cnpj: str, log_fn: Callable[[str], None]) -> int:
    """Busca tudo depois do último NSU. Devolve quantos documentos novos."""
    cnpj = _digitos(cnpj)
    with auth.conectar() as conn:
        linha = conn.execute("SELECT ult_nsu FROM nfse_cursor WHERE escritorio_id = %s AND cnpj = %s",
                             (escritorio_id, cnpj)).fetchone()
    ult = int(linha["ult_nsu"]) if linha else 0
    novos = 0
    tipo_consulta = ""
    try:
        for _ in range(MAX_LOTES_POR_EMPRESA):
            resp = cli.distribuir(ult + 1, cnpj)
            tipo_consulta = resp["tipo_consulta"] or tipo_consulta
            docs = resp["docs"]
            if not docs:
                break
            with auth.conectar() as conn:
                mexidas: set = set()
                for d in docs:
                    try:
                        if "EVENTO" in d["tipo"]:
                            mexidas.add(_gravar_evento(conn, escritorio_id, d["chave"], d["xml"]))
                        else:
                            mexidas.add(_gravar_nota(conn, escritorio_id, cnpj, d["nsu"], d["xml"]))
                        novos += 1
                    except Exception as exc:  # um documento ruim não para a empresa
                        log_fn(f"   documento NSU {d['nsu']} ignorado: {exc}")
                atualizar_situacao(conn, escritorio_id, mexidas)
                ult = max([ult] + [d["nsu"] for d in docs])
                conn.execute("""
                    INSERT INTO nfse_cursor (escritorio_id, cnpj, ult_nsu, sincronizado_em, ultimo_erro, tipo_consulta)
                    VALUES (%s, %s, %s, now(), '', %s)
                    ON CONFLICT (escritorio_id, cnpj) DO UPDATE SET ult_nsu = EXCLUDED.ult_nsu,
                        sincronizado_em = now(), ultimo_erro = '', tipo_consulta = EXCLUDED.tipo_consulta
                """, (escritorio_id, cnpj, ult, tipo_consulta))
                conn.commit()
            _sinal(escritorio_id, f"{cnpj}: {novos} documento(s) novo(s)…")
        erro = ""
    except ErroADN as exc:
        erro = str(exc)
        log_fn("   ⛔ sem procuração" if exc.codigo == "E2245" else f"   ❌ {erro}")
    with auth.conectar() as conn:
        conn.execute("""
            INSERT INTO nfse_cursor (escritorio_id, cnpj, ult_nsu, sincronizado_em, ultimo_erro, tipo_consulta)
            VALUES (%s, %s, %s, now(), %s, %s)
            ON CONFLICT (escritorio_id, cnpj) DO UPDATE SET sincronizado_em = now(), ultimo_erro = EXCLUDED.ultimo_erro,
                tipo_consulta = CASE WHEN EXCLUDED.tipo_consulta <> '' THEN EXCLUDED.tipo_consulta ELSE nfse_cursor.tipo_consulta END
        """, (escritorio_id, cnpj, ult, erro, tipo_consulta))
        conn.commit()
    return novos


def gerar_pdfs_pendentes(escritorio_id: str, log_fn: Callable[[str], None], limite: int = 2000) -> int:
    """DANFSe das notas sem PDF pelo gerador oficial da Receita (serviço
    gerador-danfse do Hub). Sem o serviço, deixa pra depois."""
    import gerador_danfse
    if not gerador_danfse.disponivel():
        log_fn("   (gerador de DANFSe fora do ar — PDFs ficam para a próxima sincronização)")
        return 0
    situacao_num = {"NORMAL": 0, "SUBSTITUIDA": 1, "CANCELADA": 2}
    with auth.conectar() as conn:
        pendentes = conn.execute("""
            SELECT cnpj_empresa, chave, situacao, xml FROM nfse_docs
            WHERE escritorio_id = %s AND pdf IS NULL ORDER BY dh_emissao DESC LIMIT %s
        """, (escritorio_id, limite)).fetchall()
    feitos = 0
    for p in pendentes:
        try:
            pdf = gerador_danfse.gerar_pdf(bytes(p["xml"]), situacao_num.get(p["situacao"], 0))
        except Exception as exc:
            log_fn(f"   PDF da nota {p['chave'][-12:]} não gerado: {exc}")
            continue
        with auth.conectar() as conn:
            conn.execute("UPDATE nfse_docs SET pdf = %s WHERE escritorio_id = %s AND cnpj_empresa = %s AND chave = %s",
                         (pdf, escritorio_id, p["cnpj_empresa"], p["chave"]))
            conn.commit()
        feitos += 1
        if feitos % 50 == 0:
            _sinal(escritorio_id, f"PDFs: {feitos} de {len(pendentes)}…")
    return feitos


def _sinal(escritorio_id: str, mensagem: str) -> None:
    with auth.conectar() as conn:
        conn.execute("UPDATE nfse_sync SET atualizado_em = now(), mensagem = %s WHERE escritorio_id = %s",
                     (mensagem[-2000:], escritorio_id))
        conn.commit()


def sincronizar(escritorio_id: str, cnpjs: Optional[list[str]] = None,
                log_fn: Callable[[str], None] = print) -> dict:
    """Sincroniza as empresas do escritório (ou só `cnpjs`) com o A1 do
    escritório. Devolve {'novos', 'erros', 'pdfs'}."""
    cred = rpa_core.obter_credencial_certificado(escritorio_id, SISTEMA_CERTIFICADO)
    if not cred or not cred.get("pfx_bytes"):
        raise ErroADN("", "Cadastre o certificado A1 do escritório na tela NFS-e Nacional antes de sincronizar.")
    if not cnpjs:
        novos = importar_clientes_hub(escritorio_id)
        if novos:
            log_fn(f"{novos} cliente(s) do cadastro do Hub incluído(s) para testar a procuração")
    empresas = listar_empresas(escritorio_id)
    if cnpjs:
        alvo = {_digitos(c) for c in cnpjs}
        empresas = [e for e in empresas if e["cnpj"] in alvo]
    total, erros, sem_proc = 0, 0, 0
    with ClienteADN(cred["pfx_bytes"], cred["senha"]) as cli:
        log_fn(f"Certificado: {cli.titular or cred['cnpj']} · {len(empresas)} empresa(s)")
        for e in empresas:
            log_fn(f"▶ {e['codigo']} - {e['razao_social']} ({e['cnpj']})")
            antes = total
            total += sincronizar_empresa(cli, escritorio_id, e["cnpj"], log_fn)
            with auth.conectar() as conn:
                erro = conn.execute("SELECT ultimo_erro FROM nfse_cursor WHERE escritorio_id = %s AND cnpj = %s",
                                    (escritorio_id, e["cnpj"])).fetchone()
            if erro and erro["ultimo_erro"].startswith("E2245"):
                sem_proc += 1
            elif erro and erro["ultimo_erro"]:
                erros += 1
            else:
                log_fn(f"   ✅ {total - antes} documento(s) novo(s)")
    pdfs = gerar_pdfs_pendentes(escritorio_id, log_fn)
    if sem_proc:
        log_fn(f"{sem_proc} empresa(s) sem procuração para o certificado do escritório")
    return {"novos": total, "erros": erros, "sem_procuracao": sem_proc, "pdfs": pdfs}


def situacao_sync(escritorio_id: str) -> Optional[dict]:
    with auth.conectar() as conn:
        return conn.execute("""
            SELECT status, iniciado_em, atualizado_em, pedido_por, mensagem,
                   EXTRACT(EPOCH FROM now() - atualizado_em)::int AS parado_ha
            FROM nfse_sync WHERE escritorio_id = %s
        """, (escritorio_id,)).fetchone()


def iniciar_sincronizacao(escritorio_id: str, usuario: str, cnpjs: Optional[list[str]] = None,
                          em_segundo_plano: bool = True) -> bool:
    """Dispara a sincronização (numa thread, ou aqui mesmo com
    em_segundo_plano=False). False se já há uma rodando."""
    with auth.conectar() as conn:
        atual = conn.execute(
            "SELECT status, EXTRACT(EPOCH FROM now() - atualizado_em)::int AS parado_ha FROM nfse_sync "
            "WHERE escritorio_id = %s FOR UPDATE", (escritorio_id,)).fetchone()
        if atual and atual["status"] == "RODANDO" and (atual["parado_ha"] or 0) < TRAVA_EXPIRA_S:
            return False
        conn.execute("""
            INSERT INTO nfse_sync (escritorio_id, status, iniciado_em, atualizado_em, pedido_por, mensagem)
            VALUES (%s, 'RODANDO', now(), now(), %s, 'Começando…')
            ON CONFLICT (escritorio_id) DO UPDATE SET status = 'RODANDO', iniciado_em = now(), atualizado_em = now(),
                pedido_por = EXCLUDED.pedido_por, mensagem = 'Começando…'
        """, (escritorio_id, usuario))
        conn.commit()

    def _rodar() -> None:
        linhas: list[str] = []

        def _log(txt: str) -> None:
            linhas.append(txt)
            _sinal(escritorio_id, "\n".join(linhas[-60:]))

        status = "CONCLUIDO"
        try:
            r = sincronizar(escritorio_id, cnpjs, _log)
            _log(f"\nTerminado: {r['novos']} documento(s) novo(s), {r['pdfs']} PDF(s) gerado(s), "
                 f"{r['sem_procuracao']} empresa(s) sem procuração, {r['erros']} empresa(s) com erro.")
            if r["erros"]:
                status = "ERRO"
        except Exception as exc:
            log.exception("sincronização NFS-e %s", escritorio_id)
            _log(f"\n❌ {exc}")
            status = "ERRO"
        with auth.conectar() as conn:
            conn.execute("UPDATE nfse_sync SET status = %s, atualizado_em = now() WHERE escritorio_id = %s",
                         (status, escritorio_id))
            conn.commit()

    if em_segundo_plano:
        threading.Thread(target=_rodar, name=f"nfse-sync-{escritorio_id}", daemon=True).start()
    else:
        _rodar()
    return True


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------

_COLUNAS = ("cnpj_empresa, chave, nsu, papel, competencia, dh_emissao, numero, prestador_doc, prestador_nome, "
            "tomador_doc, tomador_nome, ctribnac, nbs, descricao, valor_servico, valor_iss, "
            "COALESCE(valor_ir, 0) AS valor_ir, COALESCE(valor_inss, 0) AS valor_inss, op_simples, "
            "reg_especial, COALESCE(reg_ap_ibscbs, '') AS reg_ap_ibscbs, municipio, situacao, eventos, "
            "(pdf IS NOT NULL) AS tem_pdf")


def notas(escritorio_id: str, competencia: str, cnpjs: Optional[list[str]] = None) -> list[dict]:
    with auth.conectar() as conn:
        linhas = conn.execute(
            f"SELECT {_COLUNAS} FROM nfse_docs WHERE escritorio_id = %s AND competencia = %s "
            "ORDER BY cnpj_empresa, papel, dh_emissao", (escritorio_id, competencia)).fetchall()
    if cnpjs:
        alvo = {_digitos(c) for c in cnpjs}
        linhas = [n for n in linhas if n["cnpj_empresa"] in alvo]
    return linhas


def competencias(escritorio_id: str) -> list[str]:
    with auth.conectar() as conn:
        linhas = conn.execute(
            "SELECT DISTINCT competencia FROM nfse_docs WHERE escritorio_id = %s AND competencia <> ''",
            (escritorio_id,)).fetchall()
    return sorted((l["competencia"] for l in linhas), key=lambda c: (c[3:], c[:2]), reverse=True)


def arquivos(escritorio_id: str, chaves: list[tuple[str, str]]) -> dict:
    """{(cnpj, chave): (xml, pdf|None)}."""
    saida = {}
    with auth.conectar() as conn:
        for cnpj, chave in chaves:
            r = conn.execute("SELECT xml, pdf FROM nfse_docs WHERE escritorio_id = %s AND cnpj_empresa = %s AND chave = %s",
                             (escritorio_id, cnpj, chave)).fetchone()
            if r:
                saida[(cnpj, chave)] = (bytes(r["xml"]), bytes(r["pdf"]) if r["pdf"] else None)
    return saida


def resumo_por_cnpj(escritorio_id: str, cnpjs: list[str], competencia: str) -> dict:
    """{cnpj: {'emitidas': n, 'valor_emitidas', 'recebidas', 'valor_recebidas', 'canceladas'}} -
    usado na grade do REST/DMS pra conferir com a prefeitura."""
    alvo = {_digitos(c) for c in cnpjs if _digitos(c)}
    if not alvo or not competencia:
        return {}
    saida: dict = {}
    for n in notas(escritorio_id, competencia, list(alvo)):
        r = saida.setdefault(n["cnpj_empresa"], {"emitidas": 0, "valor_emitidas": 0.0, "recebidas": 0,
                                                "valor_recebidas": 0.0, "canceladas": 0})
        if n["situacao"] != "NORMAL":
            r["canceladas"] += 1
            continue
        tipo = "emitidas" if n["papel"] == "EMITIDA" else "recebidas"
        r[tipo] += 1
        r[f"valor_{tipo}"] += float(n["valor_servico"] or 0)
    return saida


def tem_notas(escritorio_id: str) -> bool:
    with auth.conectar() as conn:
        return conn.execute("SELECT 1 FROM nfse_docs WHERE escritorio_id = %s LIMIT 1", (escritorio_id,)).fetchone() is not None


def esperar(segundos: float) -> None:  # pragma: no cover - separado pra teste
    time.sleep(segundos)


# ---------------------------------------------------------------------------
# Sincronização automática (laço na API, ver api.py)
# ---------------------------------------------------------------------------

INTERVALO_AUTO_S = 15 * 60
USUARIO_AUTO = "automático (a cada 15 min)"


def escritorios_para_sincronizar() -> list[str]:
    """Escritórios que já sincronizaram uma vez, têm o certificado cadastrado
    e cuja última sincronização começou há 15 minutos ou mais (e não está
    rodando)."""
    with auth.conectar() as conn:
        linhas = conn.execute("""
            SELECT escritorio_id FROM nfse_sync
            WHERE iniciado_em <= now() - make_interval(secs => %s)
              AND (status <> 'RODANDO' OR atualizado_em <= now() - make_interval(secs => %s))
            ORDER BY iniciado_em
        """, (INTERVALO_AUTO_S, TRAVA_EXPIRA_S)).fetchall()
    import financeiro  # escritório bloqueado no Financeiro não sincroniza sozinho
    return [l["escritorio_id"] for l in linhas
            if rpa_core.tem_credencial(l["escritorio_id"], SISTEMA_CERTIFICADO)
            and not financeiro.esta_bloqueado(l["escritorio_id"])]


def sincronizar_automaticos() -> int:
    """Uma rodada do laço: sincroniza, um de cada vez, os escritórios
    vencidos. Devolve quantos rodaram."""
    garantir_schema()
    feitos = 0
    for esc in escritorios_para_sincronizar():
        try:
            if iniciar_sincronizacao(esc, USUARIO_AUTO, em_segundo_plano=False):
                feitos += 1
        except Exception:  # um escritório com problema não para os outros
            log.exception("sincronização automática NFS-e %s", esc)
    return feitos


def proxima_automatica(escritorio_id: str):
    """Quando roda a próxima sincronização automática (None se ainda não
    houve a primeira)."""
    with auth.conectar() as conn:
        r = conn.execute("SELECT iniciado_em + make_interval(secs => %s) AS prox FROM nfse_sync WHERE escritorio_id = %s",
                         (INTERVALO_AUTO_S, escritorio_id)).fetchone()
    return r["prox"] if r else None
