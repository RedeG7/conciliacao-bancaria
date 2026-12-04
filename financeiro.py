"""Financeiro dos escritórios clientes do Hub e bloqueio de acesso.

O super admin (RedeG7) bloqueia/desbloqueia o escritório e publica os
boletos (PDF, vencimento, valor, linha digitável). Escritório bloqueado:
os usuários dele entram no Hub mas só veem o aviso com o WhatsApp de
contato e a aba Financeiro - nenhum app, nem pela API (programas do PC e
logins únicos). O super admin nunca é bloqueado."""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse
from typing import Optional

import auth

WHATSAPP_CONTATO = "5562992771254"
WHATSAPP_ROTULO = "(62) 99277-1254"
TAMANHO_MAX_BOLETO = 10 * 1024 * 1024

ABERTO, PAGO = "ABERTO", "PAGO"


def garantir_schema() -> None:
    with auth.conectar() as conn:
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS bloqueado BOOLEAN NOT NULL DEFAULT false")
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS bloqueado_motivo TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS bloqueado_em TIMESTAMPTZ")
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS bloqueado_por TEXT NOT NULL DEFAULT ''")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS financeiro_boletos (
                id SERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id) ON DELETE CASCADE,
                descricao TEXT NOT NULL DEFAULT '',
                vencimento DATE NOT NULL,
                valor NUMERIC(14, 2),
                linha_digitavel TEXT NOT NULL DEFAULT '',
                nome_arquivo TEXT NOT NULL DEFAULT '',
                arquivo BYTEA,
                status TEXT NOT NULL DEFAULT 'ABERTO',
                pago_em TIMESTAMPTZ,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                criado_por TEXT NOT NULL DEFAULT ''
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS financeiro_boletos_esc ON financeiro_boletos (escritorio_id, vencimento)")
        conn.commit()


# ---------------------------------------------------------------------------
# Bloqueio
# ---------------------------------------------------------------------------

def situacao_bloqueio(escritorio_id: str) -> dict:
    """{'bloqueado', 'motivo', 'em', 'por'} do escritório."""
    with auth.conectar() as conn:
        r = conn.execute(
            "SELECT bloqueado, bloqueado_motivo, bloqueado_em, bloqueado_por FROM escritorios WHERE id = %s",
            (escritorio_id or "",)).fetchone()
    if not r:
        return {"bloqueado": False, "motivo": "", "em": None, "por": ""}
    return {"bloqueado": bool(r["bloqueado"]), "motivo": r["bloqueado_motivo"] or "",
            "em": r["bloqueado_em"], "por": r["bloqueado_por"] or ""}


def esta_bloqueado(escritorio_id: str) -> bool:
    return situacao_bloqueio(escritorio_id)["bloqueado"]


def usuario_bloqueado(dados: dict) -> bool:
    """O usuário (dict de auth) está barrado? Super admin nunca."""
    if not dados or dados.get("papel") == auth.PAPEL_SUPER_GLOBAL:
        return False
    return esta_bloqueado(dados.get("escritorio_id") or "")


def definir_bloqueio(escritorio_id: str, bloqueado: bool, motivo: str = "", por: str = "") -> None:
    with auth.conectar() as conn:
        conn.execute("""
            UPDATE escritorios SET bloqueado = %s, bloqueado_motivo = %s,
                bloqueado_em = CASE WHEN %s THEN now() ELSE NULL END, bloqueado_por = %s
            WHERE id = %s
        """, (bloqueado, (motivo or "").strip() if bloqueado else "", bloqueado, por if bloqueado else "",
              escritorio_id))
        conn.commit()


def mensagem_bloqueio() -> str:
    return (f"O acesso deste escritório ao Hub está bloqueado. Entre em contato pelo WhatsApp "
            f"{WHATSAPP_ROTULO} para regularizar.")


def link_whatsapp(escritorio_nome: str = "") -> str:
    texto = "Olá! O acesso ao Hub RedeG7" + (f" do escritório {escritorio_nome}" if escritorio_nome else "") + \
        " está bloqueado. Podem me ajudar?"
    return f"https://wa.me/{WHATSAPP_CONTATO}?text={urllib.parse.quote(texto)}"


# ---------------------------------------------------------------------------
# Boletos
# ---------------------------------------------------------------------------

def adicionar_boleto(escritorio_id: str, vencimento: dt.date, descricao: str = "", valor: Optional[float] = None,
                     linha_digitavel: str = "", arquivo: Optional[bytes] = None, nome_arquivo: str = "",
                     por: str = "") -> int:
    if arquivo is not None:
        if len(arquivo) > TAMANHO_MAX_BOLETO:
            raise ValueError("Arquivo do boleto maior que 10 MB.")
        if not arquivo.startswith(b"%PDF"):
            raise ValueError("O boleto precisa ser um PDF.")
    with auth.conectar() as conn:
        r = conn.execute("""
            INSERT INTO financeiro_boletos (escritorio_id, descricao, vencimento, valor, linha_digitavel,
                nome_arquivo, arquivo, criado_por)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """, (escritorio_id, (descricao or "").strip(), vencimento, valor, (linha_digitavel or "").strip(),
              re.sub(r'[\\/:*?"<>|]+', " ", nome_arquivo or "").strip()[:120], arquivo, por)).fetchone()
        conn.commit()
    return int(r["id"])


def listar_boletos(escritorio_id: Optional[str] = None) -> list[dict]:
    """Boletos (sem o PDF) do escritório, ou de todos com None. Em aberto
    primeiro, por vencimento."""
    filtro, params = ("WHERE b.escritorio_id = %s", (escritorio_id,)) if escritorio_id else ("", ())
    with auth.conectar() as conn:
        linhas = conn.execute(f"""
            SELECT b.id, b.escritorio_id, e.nome AS escritorio_nome, b.descricao, b.vencimento, b.valor,
                   b.linha_digitavel, b.nome_arquivo, (b.arquivo IS NOT NULL) AS tem_arquivo, b.status,
                   b.pago_em, b.criado_em
            FROM financeiro_boletos b JOIN escritorios e ON e.id = b.escritorio_id
            {filtro}
            ORDER BY (b.status = 'PAGO'), b.vencimento DESC, b.id DESC
        """, params).fetchall()
    hoje = dt.date.today()
    for l in linhas:
        l["vencido"] = l["status"] == ABERTO and l["vencimento"] < hoje
    return linhas


def arquivo_boleto(boleto_id: int) -> Optional[dict]:
    """{'escritorio_id', 'nome_arquivo', 'arquivo'} (None se não existe)."""
    with auth.conectar() as conn:
        return conn.execute(
            "SELECT escritorio_id, nome_arquivo, arquivo, vencimento FROM financeiro_boletos WHERE id = %s",
            (boleto_id,)).fetchone()


def definir_status_boleto(boleto_id: int, pago: bool) -> None:
    with auth.conectar() as conn:
        conn.execute("UPDATE financeiro_boletos SET status = %s, pago_em = CASE WHEN %s THEN now() END WHERE id = %s",
                     (PAGO if pago else ABERTO, pago, boleto_id))
        conn.commit()


def remover_boleto(boleto_id: int) -> None:
    with auth.conectar() as conn:
        conn.execute("DELETE FROM financeiro_boletos WHERE id = %s", (boleto_id,))
        conn.commit()


def resumo_por_escritorio() -> dict:
    """{escritorio_id: {'abertos', 'vencidos', 'valor_aberto'}}."""
    with auth.conectar() as conn:
        linhas = conn.execute("""
            SELECT escritorio_id, count(*) AS abertos,
                   count(*) FILTER (WHERE vencimento < CURRENT_DATE) AS vencidos,
                   COALESCE(sum(valor), 0) AS valor_aberto
            FROM financeiro_boletos WHERE status = 'ABERTO' GROUP BY escritorio_id
        """).fetchall()
    return {l["escritorio_id"]: l for l in linhas}
