"""Financeiro dos escritórios clientes do Hub e bloqueio de acesso.

O super admin (RedeG7) bloqueia/desbloqueia o escritório e publica os
boletos (PDF, vencimento, valor, linha digitável). Escritório bloqueado:
os usuários dele entram no Hub mas só veem o aviso com o WhatsApp de
contato e a aba Financeiro - nenhum app, nem pela API (programas do PC e
logins únicos). O super admin nunca é bloqueado."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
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
        # vínculo com o cliente no Honorários Control e regra de bloqueio
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS honorarios_cliente_id INTEGER")
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS honorarios_cliente_nome TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS bloqueio_modo TEXT NOT NULL DEFAULT 'manual'")
        conn.execute("ALTER TABLE escritorios ADD COLUMN IF NOT EXISTS bloqueio_dias INTEGER NOT NULL DEFAULT 10")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS financeiro_config (
                chave TEXT PRIMARY KEY,
                valor TEXT NOT NULL DEFAULT ''
            )
        """)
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


# ---------------------------------------------------------------------------
# Integração com o Honorários Control
# ---------------------------------------------------------------------------
# As cobranças dos escritórios vêm da conta do Hub no Honorários (padrão
# "danielribeiro"). O Hub fala com o app pela rede interna do Docker
# (honorarios-app:5000) com o segredo compartilhado HONORARIOS_SSO_SECRET.

MANUAL, AUTOMATICO = "manual", "automatico"
POR_AUTOMATICO = "automático"
CONTA_PADRAO = "danielribeiro"


class IntegracaoErro(Exception):
    pass


def _api_url() -> str:
    return (os.environ.get("HONORARIOS_API_URL") or "http://honorarios-app:5000").rstrip("/")


def config(chave: str, padrao: str = "") -> str:
    with auth.conectar() as conn:
        r = conn.execute("SELECT valor FROM financeiro_config WHERE chave = %s", (chave,)).fetchone()
    return (r["valor"] if r else "") or padrao


def definir_config(chave: str, valor: str) -> None:
    with auth.conectar() as conn:
        conn.execute("""INSERT INTO financeiro_config (chave, valor) VALUES (%s, %s)
                        ON CONFLICT (chave) DO UPDATE SET valor = EXCLUDED.valor""", (chave, (valor or "").strip()))
        conn.commit()
    _cache.clear()


def conta_honorarios() -> str:
    return config("honorarios_conta", os.environ.get("HONORARIOS_CONTA_HUB") or CONTA_PADRAO)


_cache: dict = {}
_cache_lock = threading.Lock()


def _get(caminho: str, params: dict, ttl: int = 120):
    chave = (caminho, tuple(sorted(params.items())))
    with _cache_lock:
        c = _cache.get(chave)
        if c and time.time() - c[0] < ttl:
            return c[1]
    segredo = os.environ.get("HONORARIOS_SSO_SECRET", "")
    if not segredo:
        raise IntegracaoErro("Integração com o Honorários não configurada (HONORARIOS_SSO_SECRET).")
    url = f"{_api_url()}{caminho}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {segredo}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            dados = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        raise IntegracaoErro(f"Honorários respondeu {e.code}{': ' + msg if msg else ''}") from None
    except Exception as e:  # noqa: BLE001
        raise IntegracaoErro(f"Honorários fora do ar ({type(e).__name__}).") from None
    with _cache_lock:
        _cache[chave] = (time.time(), dados)
    return dados


def limpar_cache() -> None:
    with _cache_lock:
        _cache.clear()


def clientes_honorarios() -> list[dict]:
    """[{'id', 'nome', 'documento', 'ativo'}] da conta do Hub no Honorários."""
    return _get("/api/integracao-hub/clientes", {"conta": conta_honorarios()}, ttl=300)


def cobrancas_honorarios(cliente_ids: list[int]) -> list[dict]:
    """Cobranças (honorários e serviços avulsos) dos clientes: em aberto e dos últimos 12 meses."""
    ids = sorted({int(i) for i in cliente_ids if i})
    if not ids:
        return []
    lista = _get("/api/integracao-hub/cobrancas", {"conta": conta_honorarios(), "clientes": ",".join(map(str, ids))})
    for c in lista:
        c["vencimento"] = dt.date.fromisoformat(str(c["vencimento"])[:10]) if c.get("vencimento") else None
    return lista


def vinculos() -> dict:
    """{escritorio_id: {'cliente_id', 'cliente_nome', 'modo', 'dias'}}."""
    with auth.conectar() as conn:
        linhas = conn.execute("""SELECT id, honorarios_cliente_id, honorarios_cliente_nome, bloqueio_modo, bloqueio_dias
                                 FROM escritorios""").fetchall()
    return {l["id"]: {"cliente_id": l["honorarios_cliente_id"], "cliente_nome": l["honorarios_cliente_nome"] or "",
                      "modo": l["bloqueio_modo"] or MANUAL, "dias": int(l["bloqueio_dias"] or 10)} for l in linhas}


def vincular_cliente(escritorio_id: str, cliente_id: Optional[int], cliente_nome: str = "") -> None:
    with auth.conectar() as conn:
        conn.execute("UPDATE escritorios SET honorarios_cliente_id = %s, honorarios_cliente_nome = %s WHERE id = %s",
                     (cliente_id, (cliente_nome or "") if cliente_id else "", escritorio_id))
        conn.commit()


def definir_regra_bloqueio(escritorio_id: str, modo: str, dias: int) -> None:
    modo = AUTOMATICO if modo == AUTOMATICO else MANUAL
    with auth.conectar() as conn:
        conn.execute("UPDATE escritorios SET bloqueio_modo = %s, bloqueio_dias = %s WHERE id = %s",
                     (modo, max(1, min(int(dias or 10), 365)), escritorio_id))
        conn.commit()


def maior_atraso(cobrancas: list[dict], hoje: Optional[dt.date] = None) -> int:
    """Dias de atraso da cobrança vencida mais antiga (0 se nada vencido)."""
    hoje = hoje or dt.date.today()
    dias = [(hoje - c["vencimento"]).days for c in cobrancas
            if c.get("situacao") == "vencido" and c.get("vencimento") and c["vencimento"] < hoje]
    return max(dias, default=0)


def decidir_bloqueio(modo: str, dias_limite: int, atraso: int, bloqueado: bool, bloqueado_por: str) -> Optional[bool]:
    """True = bloquear, False = desbloquear, None = nada a fazer. Só o modo
    automático age; o desbloqueio automático só desfaz bloqueio automático."""
    if modo != AUTOMATICO:
        return None
    if atraso >= dias_limite and not bloqueado:
        return True
    if bloqueado and bloqueado_por == POR_AUTOMATICO and atraso < dias_limite:
        return False
    return None


def avaliar_bloqueios() -> dict:
    """Aplica a regra automática a todos os escritórios vinculados.
    Retorna {'bloqueados': [...], 'desbloqueados': [...], 'erro': str}."""
    res = {"bloqueados": [], "desbloqueados": [], "erro": ""}
    vinc = {e: v for e, v in vinculos().items() if v["cliente_id"] and v["modo"] == AUTOMATICO}
    if not vinc:
        return res
    limpar_cache()
    try:
        cobr = cobrancas_honorarios([v["cliente_id"] for v in vinc.values()])
    except IntegracaoErro as e:
        res["erro"] = str(e)  # sem dados não bloqueia nem desbloqueia ninguém
        return res
    for eid, v in vinc.items():
        atraso = maior_atraso([c for c in cobr if c.get("clienteId") == v["cliente_id"]])
        sit = situacao_bloqueio(eid)
        acao = decidir_bloqueio(v["modo"], v["dias"], atraso, sit["bloqueado"], sit["por"])
        if acao is True:
            definir_bloqueio(eid, True, f"Cobrança vencida há {atraso} dias", por=POR_AUTOMATICO)
            auth.registrar_acesso(POR_AUTOMATICO, eid, f"Financeiro: bloqueio automático ({atraso} dias de atraso)")
            res["bloqueados"].append(eid)
        elif acao is False:
            definir_bloqueio(eid, False)
            auth.registrar_acesso(POR_AUTOMATICO, eid, "Financeiro: desbloqueio automático (pagamento confirmado)")
            res["desbloqueados"].append(eid)
    return res


# ---------------------------------------------------------------------------
# Competência (mês de referência). A cobrança de um mês sai no mês seguinte:
# a competência "atual" é a do mês anterior.
# ---------------------------------------------------------------------------

def competencia_atual(hoje: Optional[dt.date] = None) -> str:
    hoje = hoje or dt.date.today()
    return (hoje.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")


def _mes_anterior(d: dt.date) -> str:
    return (d.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")


def competencia_cobranca(c: dict) -> str:
    """Competência (AAAA-MM) de uma cobrança do Honorários; sem ela, o mês
    anterior ao vencimento."""
    comp = str(c.get("competencia") or "")[:7]
    if re.match(r"^\d{4}-\d{2}$", comp):
        return comp
    return _mes_anterior(c["vencimento"]) if c.get("vencimento") else ""


def competencia_boleto(b: dict) -> str:
    """Competência de um boleto publicado no Hub: mês anterior ao vencimento."""
    return _mes_anterior(b["vencimento"]) if b.get("vencimento") else ""


def competencias_recentes(n: int = 12, hoje: Optional[dt.date] = None) -> list[str]:
    atual = dt.date.fromisoformat(competencia_atual(hoje) + "-01")
    saida = []
    for _ in range(n):
        saida.append(atual.strftime("%Y-%m"))
        atual = (atual - dt.timedelta(days=1)).replace(day=1)
    return saida
