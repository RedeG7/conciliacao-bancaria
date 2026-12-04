"""Acompanhamento automático dos protocolos do Hub Societário na JUCEG.

O andamento de um protocolo (GOP/GOB...) só aparece no Portal do Empreendedor
Goiano com login gov.br, então o Hub acompanha por dois caminhos, que se
completam:

- E-mail (API, uma vez por dia): o portal manda as mudanças do processo
  (exigência, deferimento...) para o e-mail do solicitante. O Hub lê essa
  caixa por IMAP, só leitura (não marca nada como lido), acha o processo pelo
  número do protocolo que aparece no e-mail e registra a situação.
- Portal com o certificado A1 do escritório (robô do servidor, rpa_worker):
  rpa/juceg/tarefa.py entra no gov.br com o certificado, abre o acompanhamento
  de cada protocolo e põe o texto da tela em soc_acomp_fila; a API
  (processar_fila) classifica aqui mesmo e registra.

Regras:
- Cada leitura vira uma linha em soc_acomp_eventos (fonte, situação, resumo,
  texto). A mesma mensagem/tela não é registrada duas vezes (chave).
- Andamento na linha do tempo do processo só quando a situação MUDA (a
  consulta diária sem novidade não enche a linha do tempo).
- Exigência e indeferimento passam o processo para Em exigência; em análise
  passa para Em análise; deferido/registrado conclui o processo. Processo
  encerrado (concluído/cancelado) não é mexido.
"""

from __future__ import annotations

import email
import email.header
import email.message
import email.utils
import hashlib
import html
import imaplib
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta
from typing import Callable, Optional

import auth
import societario as so

ROBO = "Acompanhamento automático"

FONTE_EMAIL = "email"
FONTE_PORTAL = "portal"
FONTES = {FONTE_EMAIL: "E-mail da JUCEG", FONTE_PORTAL: "Portal (certificado do escritório)"}

EXIGENCIA = "exigencia"
INDEFERIDO = "indeferido"
DEFERIDO = "deferido"
EM_ANALISE = "em_analise"
CANCELADO = "cancelado"
SEM_MUDANCA = "sem_mudanca"  # leu, mas não deu para dizer a situação
SITUACOES = {
    EXIGENCIA: "Em exigência",
    INDEFERIDO: "Indeferido",
    DEFERIDO: "Deferido / registrado",
    EM_ANALISE: "Em análise",
    CANCELADO: "Cancelado",
    SEM_MUDANCA: "Sem situação identificada",
}
# situação -> etapa do processo
ETAPA_DA_SITUACAO = {
    EXIGENCIA: so.EM_EXIGENCIA,
    INDEFERIDO: so.EM_EXIGENCIA,
    DEFERIDO: so.CONCLUIDO,
    EM_ANALISE: so.EM_ANALISE,
}
# etapas em que o processo está no órgão (entra na consulta diária) - a mesma
# lista está em rpa/juceg/tarefa.py (o worker não importa este módulo)
ETAPAS_ACOMPANHADAS = (so.PRONTO_PROTOCOLAR, so.PROTOCOLADO, so.EM_ANALISE, so.EM_EXIGENCIA)

# credencial do certificado A1 em rpa_credenciais (rpa/core.py)
SISTEMA_CERTIFICADO = "juceg_govbr"

# remetentes/assuntos que contam como e-mail do registro (o resto da caixa é ignorado)
FILTRO_PADRAO = "juceg, sigfacil, portaldoempreendedor, empreendedorgoiano, redesim, protocolo"
HORA_PADRAO = 7
DIAS_PRIMEIRA_LEITURA = 30
MAX_TEXTO = 6000

URL_ACOMPANHAR = "https://www.portaldoempreendedorgoiano.go.gov.br/redirect-discover-service/acompanhar/{protocolo}"


# ---------------------------------------------------------------- texto e situação


def _norm(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", t)


def chave_protocolo(protocolo: str) -> str:
    """Só letras e números, em maiúsculas (GOP 2610-849746 == gop2610849746)."""
    return re.sub(r"[^A-Z0-9]", "", (protocolo or "").upper())


# A ordem importa: "indeferido" contém "deferido"; "aguardando cumprimento de
# exigência" vem antes de "em análise" quando os dois aparecem.
_REGRAS = [
    (CANCELADO, r"\b(protocolo|processo|solicitacao) (foi )?cancelad|\bcancelamento do (protocolo|processo)\b"),
    (INDEFERIDO, r"\bindeferid"),
    (EXIGENCIA, r"\bexigencia|\bem exigencia|\bdevolvid[oa] (para|com) (correc|exig)|\bpendencias? (a|para) (cumprir|"
                r"sanar|corrigir)|\bcumprimento de exigencia"),
    (DEFERIDO, r"\bdeferid|\bregistrad[oa] (com sucesso|na junta)|\barquivad[oa] (com sucesso|na junta)|"
               r"\bprocesso (foi )?(concluido|finalizado|aprovado)|\bdeferimento\b|\bcnpj (foi )?(gerado|criado)"),
    (EM_ANALISE, r"\bem analise|\baguardando analise|\bem julgamento|\bdistribuid[oa] (para|ao) (analista|vogal)|"
                 r"\bem (fila|processo) de analise|\breingressad|\bprotocolad[oa] (com sucesso|na junta)"),
]
_REGRAS_RE = [(s, re.compile(r)) for s, r in _REGRAS]


def classificar(texto: str) -> str:
    """Situação do protocolo pelo texto (e-mail ou tela do portal)."""
    t = _norm(texto)
    for situacao, regra in _REGRAS_RE:
        if regra.search(t):
            return situacao
    return SEM_MUDANCA


def resumo(texto: str, situacao: str, limite: int = 280) -> str:
    """A frase do texto que mostra a situação (para a linha do tempo)."""
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+|\n+", texto or "") if f.strip()]
    regra = dict(_REGRAS_RE).get(situacao)
    if regra:
        for f in frases:
            if regra.search(_norm(f)):
                return f[:limite]
    return (frases[0] if frases else "")[:limite]


def protocolos_no_texto(texto: str, protocolos: dict[str, int]) -> list[int]:
    """Ids dos processos cujos protocolos aparecem no texto. `protocolos` é
    {chave_protocolo: processo_id}; a comparação ignora espaços e pontuação."""
    corrido = re.sub(r"[^A-Z0-9]", "", (texto or "").upper())
    achados = []
    for chave, pid in protocolos.items():
        if len(chave) >= 6 and chave in corrido and pid not in achados:
            achados.append(pid)
    return achados


# ---------------------------------------------------------------- banco


def garantir_schema() -> None:
    with auth.conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS soc_acomp_config (
                escritorio_id TEXT PRIMARY KEY REFERENCES escritorios(id),
                email_ativo BOOLEAN NOT NULL DEFAULT false,
                imap_host TEXT,
                imap_porta INTEGER NOT NULL DEFAULT 993,
                imap_usuario TEXT,
                imap_pasta TEXT NOT NULL DEFAULT 'INBOX',
                senha_cifrada BYTEA,
                filtro TEXT,
                hora INTEGER NOT NULL DEFAULT 7,
                ultima_leitura TIMESTAMPTZ,
                ultimo_resultado TEXT,
                ultimo_erro TEXT,
                atualizado_por TEXT,
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now()
            )""")
        # consulta no portal com o certificado (rpa/juceg/tarefa.py, no worker)
        for coluna in ("portal_ativo BOOLEAN NOT NULL DEFAULT false", "portal_hora INTEGER NOT NULL DEFAULT 7",
                       "portal_pedido_em TIMESTAMPTZ", "portal_ultima TIMESTAMPTZ", "portal_resultado TEXT",
                       "portal_erro TEXT", "portal_print BYTEA", "portal_texto TEXT"):
            conn.execute(f"ALTER TABLE soc_acomp_config ADD COLUMN IF NOT EXISTS {coluna}")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS soc_acomp_eventos (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                processo_id BIGINT NOT NULL REFERENCES soc_processos(id) ON DELETE CASCADE,
                fonte TEXT NOT NULL,
                chave TEXT NOT NULL,
                situacao TEXT NOT NULL,
                resumo TEXT,
                texto TEXT,
                assunto TEXT,
                recebido_em TIMESTAMPTZ,
                mudou_etapa BOOLEAN NOT NULL DEFAULT false,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now()
            )""")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS soc_acomp_eventos_chave "
                     "ON soc_acomp_eventos (escritorio_id, processo_id, fonte, chave)")
        conn.execute("CREATE INDEX IF NOT EXISTS soc_acomp_eventos_proc ON soc_acomp_eventos (processo_id, criado_em)")
        # telas lidas pelo worker, à espera da classificação (processar_fila)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS soc_acomp_fila (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                processo_id BIGINT NOT NULL REFERENCES soc_processos(id) ON DELETE CASCADE,
                texto TEXT NOT NULL,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                processado_em TIMESTAMPTZ
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS soc_acomp_fila_pend ON soc_acomp_fila (escritorio_id) "
                     "WHERE processado_em IS NULL")
        conn.commit()


def _cifrar(texto: str) -> bytes:
    from rpa import core as rpa_core
    return rpa_core._fernet().encrypt(texto.encode("utf-8"))


def _decifrar(dados) -> str:
    from rpa import core as rpa_core
    return rpa_core._fernet().decrypt(bytes(dados)).decode("utf-8")


_PADRAO_CFG = {"email_ativo": False, "imap_porta": 993, "imap_pasta": "INBOX", "hora": HORA_PADRAO,
               "portal_ativo": False, "portal_hora": HORA_PADRAO}


def obter_config(escritorio_id: str) -> dict:
    """Configuração do escritório, sem a senha nem o print (só se existem)."""
    with auth.conectar() as conn:
        linha = conn.execute("SELECT * FROM soc_acomp_config WHERE escritorio_id = %s", (escritorio_id,)).fetchone()
    cfg = {**_PADRAO_CFG, "escritorio_id": escritorio_id, **(dict(linha) if linha else {})}
    cfg["senha_salva"] = bool(cfg.pop("senha_cifrada", None))
    cfg["tem_print"] = bool(cfg.pop("portal_print", None))
    cfg["filtro"] = cfg.get("filtro") or FILTRO_PADRAO
    return cfg


def print_do_portal(escritorio_id: str) -> Optional[bytes]:
    with auth.conectar() as conn:
        linha = conn.execute("SELECT portal_print FROM soc_acomp_config WHERE escritorio_id = %s",
                             (escritorio_id,)).fetchone()
    return bytes(linha["portal_print"]) if linha and linha["portal_print"] else None


def salvar_config(escritorio_id: str, usuario: str, *, email_ativo: bool, imap_host: str, imap_usuario: str,
                  senha: str = "", imap_porta: int = 993, imap_pasta: str = "INBOX", filtro: str = "",
                  hora: int = HORA_PADRAO) -> dict:
    """Leitura de e-mail. Senha em branco mantém a que já estava salva."""
    imap_host, imap_usuario = (imap_host or "").strip(), (imap_usuario or "").strip()
    hora = min(23, max(0, int(hora)))
    with auth.conectar() as conn:
        antes = conn.execute("SELECT senha_cifrada FROM soc_acomp_config WHERE escritorio_id = %s",
                             (escritorio_id,)).fetchone()
        cifrada = _cifrar(senha) if senha else (antes["senha_cifrada"] if antes else None)
        if email_ativo and not (imap_host and imap_usuario and cifrada):
            raise ValueError("Para ligar a leitura, informe o servidor IMAP, o e-mail e a senha.")
        conn.execute("""
            INSERT INTO soc_acomp_config (escritorio_id, email_ativo, imap_host, imap_porta, imap_usuario, imap_pasta,
                senha_cifrada, filtro, hora, atualizado_por, atualizado_em)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (escritorio_id) DO UPDATE SET email_ativo = EXCLUDED.email_ativo,
                imap_host = EXCLUDED.imap_host, imap_porta = EXCLUDED.imap_porta,
                imap_usuario = EXCLUDED.imap_usuario, imap_pasta = EXCLUDED.imap_pasta,
                senha_cifrada = EXCLUDED.senha_cifrada, filtro = EXCLUDED.filtro, hora = EXCLUDED.hora,
                atualizado_por = EXCLUDED.atualizado_por, atualizado_em = now()
        """, (escritorio_id, email_ativo, imap_host or None, int(imap_porta or 993), imap_usuario or None,
              (imap_pasta or "INBOX").strip(), cifrada, (filtro or "").strip() or None, hora, usuario))
        conn.commit()
    return obter_config(escritorio_id)


# ---------------------------------------------------------------- portal com certificado A1


def ler_certificado(pfx: bytes, senha: str) -> dict:
    """Confere o .pfx e a senha antes de guardar. Retorna {'titular', 'validade'}.
    ValueError se a senha estiver errada ou o arquivo não for um certificado."""
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    try:
        _, cert, _ = pkcs12.load_key_and_certificates(pfx, (senha or "").encode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - senha errada, arquivo corrompido ou algoritmo não suportado
        raise ValueError("Senha do certificado errada ou arquivo que não é um certificado A1 (.pfx/.p12).") from exc
    if cert is None:
        raise ValueError("O arquivo não tem certificado.")
    nomes = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    validade = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after
    return {"titular": nomes[0].value if nomes else cert.subject.rfc4514_string(), "validade": validade.date()}


def salvar_certificado(escritorio_id: str, usuario: str, pfx: bytes, senha: str) -> dict:
    """Guarda o certificado A1 (cifrado, em rpa_credenciais) para o worker."""
    from rpa import core as rpa_core
    info = ler_certificado(pfx, senha)
    if info["validade"] < date.today():
        raise ValueError(f"Certificado vencido em {so.data_br(info['validade'])}.")
    rpa_core.salvar_credencial_certificado(escritorio_id, SISTEMA_CERTIFICADO, info["titular"][:200], pfx, senha,
                                           usuario)
    return info


def certificado_salvo(escritorio_id: str) -> Optional[dict]:
    """{'titular', 'atualizado_em', 'atualizado_por'} sem decifrar nada."""
    with auth.conectar() as conn:
        linha = conn.execute(
            "SELECT cnpj AS titular, atualizado_em, atualizado_por FROM rpa_credenciais "
            "WHERE escritorio_id = %s AND sistema = %s AND certificado_pfx IS NOT NULL",
            (escritorio_id, SISTEMA_CERTIFICADO)).fetchone()
    return dict(linha) if linha else None


def remover_certificado(escritorio_id: str) -> None:
    with auth.conectar() as conn:
        conn.execute("DELETE FROM rpa_credenciais WHERE escritorio_id = %s AND sistema = %s",
                     (escritorio_id, SISTEMA_CERTIFICADO))
        conn.execute("UPDATE soc_acomp_config SET portal_ativo = false WHERE escritorio_id = %s", (escritorio_id,))
        conn.commit()


def salvar_config_portal(escritorio_id: str, usuario: str, *, ativo: bool, hora: int = HORA_PADRAO) -> dict:
    if ativo and not certificado_salvo(escritorio_id):
        raise ValueError("Cadastre o certificado digital A1 antes de ligar a consulta no portal.")
    hora = min(23, max(0, int(hora)))
    with auth.conectar() as conn:
        conn.execute("""
            INSERT INTO soc_acomp_config (escritorio_id, portal_ativo, portal_hora, atualizado_por, atualizado_em)
            VALUES (%s, %s, %s, %s, now())
            ON CONFLICT (escritorio_id) DO UPDATE SET portal_ativo = EXCLUDED.portal_ativo,
                portal_hora = EXCLUDED.portal_hora, atualizado_por = EXCLUDED.atualizado_por, atualizado_em = now()
        """, (escritorio_id, ativo, hora, usuario))
        conn.commit()
    return obter_config(escritorio_id)


def pedir_consulta_portal(escritorio_id: str) -> None:
    """Botão "Testar agora": o worker roda na próxima volta (até ~1 minuto)."""
    if not certificado_salvo(escritorio_id):
        raise ValueError("Cadastre o certificado digital A1 primeiro.")
    with auth.conectar() as conn:
        conn.execute("""
            INSERT INTO soc_acomp_config (escritorio_id, portal_pedido_em) VALUES (%s, now())
            ON CONFLICT (escritorio_id) DO UPDATE SET portal_pedido_em = now()
        """, (escritorio_id,))
        conn.commit()


def processar_fila(escritorio_id: Optional[str] = None) -> int:
    """Classifica e registra as telas que o worker leu. Retorna quantas."""
    sql = "SELECT * FROM soc_acomp_fila WHERE processado_em IS NULL"
    args: list = []
    if escritorio_id:
        sql += " AND escritorio_id = %s"
        args.append(escritorio_id)
    with auth.conectar() as conn:
        pendentes = [dict(l) for l in conn.execute(sql + " ORDER BY id", args).fetchall()]
    for item in pendentes:
        try:
            registrar_leitura(item["escritorio_id"], item["processo_id"], FONTE_PORTAL, item["texto"],
                              chave=f"fila:{item['id']}")
        except ValueError:
            pass  # processo apagado no meio do caminho
        with auth.conectar() as conn:
            conn.execute("UPDATE soc_acomp_fila SET processado_em = now() WHERE id = %s", (item["id"],))
            conn.commit()
    return len(pendentes)


# ---------------------------------------------------------------- processos e leituras


def processos_acompanhados(escritorio_id: str) -> list[dict]:
    """Processos no órgão com protocolo (o que a consulta diária olha)."""
    with auth.conectar() as conn:
        linhas = conn.execute("""
            SELECT id, numero, tipo, empresa_nome, cnpj, etapa, protocolo, responsavel
            FROM soc_processos
            WHERE escritorio_id = %s AND etapa = ANY(%s) AND COALESCE(protocolo, '') <> ''
            ORDER BY id
        """, (escritorio_id, list(ETAPAS_ACOMPANHADAS))).fetchall()
    return [dict(l) for l in linhas]


def listar_eventos(escritorio_id: str, processo_id: Optional[int] = None, limite: int = 100) -> list[dict]:
    sql = ("SELECT e.*, p.numero, p.empresa_nome, p.protocolo FROM soc_acomp_eventos e "
           "JOIN soc_processos p ON p.id = e.processo_id WHERE e.escritorio_id = %s")
    args: list = [escritorio_id]
    if processo_id:
        sql += " AND e.processo_id = %s"
        args.append(processo_id)
    sql += " ORDER BY e.criado_em DESC, e.id DESC LIMIT %s"
    args.append(limite)
    with auth.conectar() as conn:
        return [dict(l) for l in conn.execute(sql, args).fetchall()]


def ultimas_leituras(escritorio_id: str) -> dict[int, dict]:
    """Última leitura de cada processo ({processo_id: evento}), para as telas."""
    with auth.conectar() as conn:
        linhas = conn.execute("""
            SELECT DISTINCT ON (processo_id) processo_id, fonte, situacao, resumo, criado_em, recebido_em
            FROM soc_acomp_eventos WHERE escritorio_id = %s
            ORDER BY processo_id, criado_em DESC, id DESC
        """, (escritorio_id,)).fetchall()
    return {l["processo_id"]: dict(l) for l in linhas}


def _ultima_situacao(conn, processo_id: int) -> Optional[str]:
    linha = conn.execute("SELECT situacao FROM soc_acomp_eventos WHERE processo_id = %s AND situacao <> %s "
                         "ORDER BY COALESCE(recebido_em, criado_em) DESC, id DESC LIMIT 1",
                         (processo_id, SEM_MUDANCA)).fetchone()
    return linha["situacao"] if linha else None


def registrar_leitura(escritorio_id: str, processo_id: int, fonte: str, texto: str, *, chave: str = "",
                      assunto: str = "", recebido_em: Optional[datetime] = None) -> dict:
    """Uma leitura do protocolo (e-mail ou tela do portal). Classifica, guarda
    e, se a situação mudou, registra o andamento e muda a etapa.
    Retorna {'situacao', 'novo', 'andamento', 'etapa'}."""
    if fonte not in FONTES:
        raise ValueError("Fonte inválida.")
    texto = (texto or "").strip()[:MAX_TEXTO]
    situacao = classificar(f"{assunto}\n{texto}")
    frase = resumo(f"{assunto}\n{texto}" if assunto else texto, situacao)
    # sem chave: a mesma tela no mesmo dia conta uma vez só
    chave = chave or (date.today().isoformat() + ":" + hashlib.sha1(_norm(texto).encode()).hexdigest()[:16])
    with auth.conectar() as conn:
        p = conn.execute("SELECT * FROM soc_processos WHERE id = %s AND escritorio_id = %s",
                         (processo_id, escritorio_id)).fetchone()
        if not p:
            raise ValueError("Processo não encontrado.")
        anterior = _ultima_situacao(conn, processo_id)
        linha = conn.execute("""
            INSERT INTO soc_acomp_eventos (escritorio_id, processo_id, fonte, chave, situacao, resumo, texto, assunto,
                recebido_em)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (escritorio_id, processo_id, fonte, chave) DO NOTHING RETURNING id
        """, (escritorio_id, processo_id, fonte, chave[:300], situacao, frase or None, texto or None,
              (assunto or "")[:300] or None, recebido_em)).fetchone()
        conn.commit()
    saida = {"situacao": situacao, "novo": bool(linha), "andamento": False, "etapa": p["etapa"]}
    if not linha or situacao == SEM_MUDANCA or situacao == anterior or p["etapa"] in so.ENCERRADAS:
        return saida
    etapa = ETAPA_DA_SITUACAO.get(situacao)
    if etapa == p["etapa"]:
        etapa = None
    titulo = f"JUCEG: {SITUACOES[situacao].lower()}"
    texto_and = (f"{frase}\n\n" if frase else "") + f"Lido automaticamente: {FONTES[fonte]}."
    so.registrar_andamento(escritorio_id, processo_id, ROBO, titulo, texto_and, etapa=etapa, lembrar=False)
    if etapa:
        with auth.conectar() as conn:
            conn.execute("UPDATE soc_acomp_eventos SET mudou_etapa = true WHERE id = %s", (linha["id"],))
            conn.commit()
    saida.update(andamento=True, etapa=etapa or p["etapa"])
    return saida


# ---------------------------------------------------------------- e-mail (IMAP)


def _decodificar(valor) -> str:
    if not valor:
        return ""
    partes = []
    for pedaco, cod in email.header.decode_header(str(valor)):
        if isinstance(pedaco, bytes):
            try:
                partes.append(pedaco.decode(cod or "utf-8", errors="replace"))
            except LookupError:
                partes.append(pedaco.decode("latin-1", errors="replace"))
        else:
            partes.append(pedaco)
    return "".join(partes).strip()


def _html_para_texto(conteudo: str) -> str:
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", conteudo)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", t)).strip()


def texto_da_mensagem(msg: email.message.Message) -> str:
    """Corpo em texto (prefere text/plain; senão o HTML sem as tags)."""
    simples, html_ = [], []
    for parte in msg.walk() if msg.is_multipart() else [msg]:
        if parte.get_content_maintype() == "multipart" or parte.get_filename():
            continue
        tipo = parte.get_content_type()
        if tipo not in ("text/plain", "text/html"):
            continue
        dados = parte.get_payload(decode=True) or b""
        try:
            conteudo = dados.decode(parte.get_content_charset() or "utf-8", errors="replace")
        except LookupError:
            conteudo = dados.decode("latin-1", errors="replace")
        (simples if tipo == "text/plain" else html_).append(conteudo)
    if simples and any(s.strip() for s in simples):
        return "\n".join(simples).strip()
    return "\n".join(_html_para_texto(h) for h in html_).strip()


def _do_registro(remetente: str, assunto: str, corpo: str, filtro: str) -> bool:
    termos = [_norm(t).strip() for t in re.split(r"[,;\n]", filtro or FILTRO_PADRAO) if t.strip()]
    alvo = _norm(f"{remetente} {assunto} {corpo[:2000]}")
    return any(t in alvo for t in termos)


def _data_imap(d: date) -> str:  # IMAP exige mês em inglês; strftime depende do locale
    meses = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{d.day:02d}-{meses[d.month - 1]}-{d.year}"


def _pasta_imap(pasta: str) -> str:
    return f'"{pasta}"' if " " in pasta and not pasta.startswith('"') else pasta


class ConectorImap:
    """Lê as mensagens da pasta desde uma data, só leitura (não marca como lida)."""

    def __init__(self, host: str, porta: int, usuario: str, senha: str, pasta: str = "INBOX", timeout: int = 60):
        self.host, self.porta, self.usuario, self.senha, self.pasta, self.timeout = \
            host, porta, usuario, senha, pasta or "INBOX", timeout

    def mensagens(self, desde: date) -> list:
        imap = imaplib.IMAP4_SSL(self.host, self.porta, timeout=self.timeout)
        try:
            imap.login(self.usuario, self.senha)
            tipo, _ = imap.select(_pasta_imap(self.pasta), readonly=True)
            if tipo != "OK":
                raise RuntimeError(f"Pasta \"{self.pasta}\" não encontrada na caixa de e-mail.")
            _, dados = imap.search(None, "SINCE", _data_imap(desde))
            saida = []
            for num in (dados[0] or b"").split():
                _, partes = imap.fetch(num, "(BODY.PEEK[])")
                for p in partes:
                    if isinstance(p, tuple):
                        saida.append(email.message_from_bytes(p[1]))
            return saida
        finally:
            try:
                imap.logout()
            except Exception:  # noqa: BLE001
                pass


def _conector_padrao(cfg: dict, senha: str) -> ConectorImap:
    return ConectorImap(cfg["imap_host"], int(cfg.get("imap_porta") or 993), cfg["imap_usuario"], senha,
                        cfg.get("imap_pasta") or "INBOX")


_travas: dict[str, threading.Lock] = {}
_trava_geral = threading.Lock()


def _trava(escritorio_id: str) -> threading.Lock:
    with _trava_geral:
        return _travas.setdefault(escritorio_id, threading.Lock())


def ler_emails(escritorio_id: str, conector=None, agora: Optional[datetime] = None) -> dict:
    """Uma rodada de leitura da caixa do escritório. Retorna o resumo
    {'lidas', 'do_registro', 'leituras', 'andamentos', 'sem_processo'}."""
    agora = agora or so._agora()
    trava = _trava(escritorio_id)
    if not trava.acquire(blocking=False):
        raise RuntimeError("Já existe uma leitura em andamento para este escritório.")
    try:
        return _ler_emails(escritorio_id, conector, agora)
    finally:
        trava.release()


def _data_msg(m) -> Optional[datetime]:
    try:
        return email.utils.parsedate_to_datetime(m.get("Date"))
    except (TypeError, ValueError):
        return None


def _ler_emails(escritorio_id: str, conector, agora: datetime) -> dict:
    cfg = obter_config(escritorio_id)
    try:
        if conector is None:
            with auth.conectar() as conn:
                linha = conn.execute("SELECT senha_cifrada FROM soc_acomp_config WHERE escritorio_id = %s",
                                     (escritorio_id,)).fetchone()
            if not (cfg.get("imap_host") and cfg.get("imap_usuario") and linha and linha["senha_cifrada"]):
                raise ValueError("Leitura de e-mail não configurada.")
            conector = _conector_padrao(cfg, _decifrar(linha["senha_cifrada"]))
        ultima = cfg.get("ultima_leitura")
        desde = (ultima.astimezone(so.FUSO).date() - timedelta(days=2)) if ultima else \
            (agora.date() - timedelta(days=DIAS_PRIMEIRA_LEITURA))
        por_protocolo = {chave_protocolo(p["protocolo"]): p["id"] for p in processos_acompanhados(escritorio_id)}
        res = {"lidas": 0, "do_registro": 0, "leituras": 0, "andamentos": 0, "sem_processo": 0}
        # mais antigas primeiro: a última situação é a que fica
        mensagens = sorted(conector.mensagens(desde),
                           key=lambda m: (_data_msg(m) or datetime(1970, 1, 1, tzinfo=so.FUSO)).timestamp())
        for msg in mensagens:
            res["lidas"] += 1
            assunto, remetente = _decodificar(msg.get("Subject")), _decodificar(msg.get("From"))
            corpo = texto_da_mensagem(msg)
            if not _do_registro(remetente, assunto, corpo, cfg["filtro"]):
                continue
            res["do_registro"] += 1
            pids = protocolos_no_texto(f"{assunto}\n{corpo}", por_protocolo)
            if not pids:
                res["sem_processo"] += 1
                continue
            mid = (msg.get("Message-ID") or "").strip() or \
                hashlib.sha1(f"{msg.get('Date')}|{assunto}|{corpo[:500]}".encode()).hexdigest()
            for pid in pids:
                r = registrar_leitura(escritorio_id, pid, FONTE_EMAIL, corpo, chave=mid, assunto=assunto,
                                      recebido_em=_data_msg(msg))
                res["leituras"] += int(r["novo"])
                res["andamentos"] += int(r["andamento"])
        texto = (f"{res['lidas']} e-mail(s) lido(s), {res['do_registro']} do registro, "
                 f"{res['andamentos']} andamento(s) registrado(s).")
        _gravar_resultado(escritorio_id, agora, texto, "")
        return res
    except Exception as exc:
        _gravar_resultado(escritorio_id, agora, None, _mensagem_erro(exc))
        raise


def _mensagem_erro(exc: Exception) -> str:
    if isinstance(exc, imaplib.IMAP4.error):
        return "O servidor de e-mail recusou o login (confira e-mail e senha; no Gmail/Outlook use senha de app)."
    if isinstance(exc, (ValueError, RuntimeError)):
        return str(exc)
    return f"Falha ao ler os e-mails ({type(exc).__name__}). Confira o servidor e a porta."


def _gravar_resultado(escritorio_id: str, agora: datetime, resultado: Optional[str], erro: str) -> None:
    with auth.conectar() as conn:
        conn.execute("""
            INSERT INTO soc_acomp_config (escritorio_id, ultima_leitura, ultimo_resultado, ultimo_erro)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (escritorio_id) DO UPDATE SET
                ultima_leitura = CASE WHEN %s THEN soc_acomp_config.ultima_leitura ELSE EXCLUDED.ultima_leitura END,
                ultimo_resultado = COALESCE(EXCLUDED.ultimo_resultado, soc_acomp_config.ultimo_resultado),
                ultimo_erro = EXCLUDED.ultimo_erro
        """, (escritorio_id, None if erro else agora, resultado, erro or None, bool(erro)))
        conn.commit()


def deve_ler_hoje(cfg: dict, agora: datetime) -> bool:
    """Uma vez por dia, a partir da hora configurada."""
    if not cfg.get("email_ativo"):
        return False
    local = agora.astimezone(so.FUSO)
    if local.hour < int(cfg.get("hora") or HORA_PADRAO):
        return False
    ultima = cfg.get("ultima_leitura")
    # depois de um erro a leitura não conta como feita: tenta de novo na próxima volta do laço
    return not (ultima and ultima.astimezone(so.FUSO).date() >= local.date())


_ultima_tentativa: dict[str, datetime] = {}


def ler_todos(agora: Optional[datetime] = None, conector_de: Optional[Callable[[str], object]] = None) -> None:
    """Chamado pelo laço da API: processa a fila do portal e lê a caixa dos
    escritórios que chegaram na hora (depois de um erro, espera 1 hora)."""
    agora = agora or so._agora()
    try:
        processar_fila()
    except Exception as exc:  # noqa: BLE001
        print(f"[societario] fila do portal falhou: {type(exc).__name__}", flush=True)
    with auth.conectar() as conn:
        escritorios = [l["escritorio_id"] for l in conn.execute(
            "SELECT escritorio_id FROM soc_acomp_config WHERE email_ativo").fetchall()]
    for esc in escritorios:
        try:
            cfg = obter_config(esc)
            if not deve_ler_hoje(cfg, agora):
                continue
            tentou = _ultima_tentativa.get(esc)
            if cfg.get("ultimo_erro") and tentou and agora - tentou < timedelta(hours=1):
                continue
            _ultima_tentativa[esc] = agora
            ler_emails(esc, conector_de(esc) if conector_de else None, agora)
        except Exception as exc:  # noqa: BLE001 - um escritório não derruba os outros
            print(f"[societario] leitura de e-mail falhou ({esc}): {type(exc).__name__}", flush=True)


def testar_conexao(cfg: dict, senha: str = "", escritorio_id: str = "") -> str:
    """Abre a caixa e conta as mensagens dos últimos 7 dias (botão Testar)."""
    if not senha and escritorio_id:
        with auth.conectar() as conn:
            linha = conn.execute("SELECT senha_cifrada FROM soc_acomp_config WHERE escritorio_id = %s",
                                 (escritorio_id,)).fetchone()
        senha = _decifrar(linha["senha_cifrada"]) if linha and linha["senha_cifrada"] else ""
    if not (cfg.get("imap_host") and cfg.get("imap_usuario") and senha):
        raise ValueError("Informe o servidor IMAP, o e-mail e a senha.")
    try:
        n = len(_conector_padrao(cfg, senha).mensagens(date.today() - timedelta(days=7)))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(_mensagem_erro(exc)) from exc
    return f"Conectou. {n} mensagem(ns) nos últimos 7 dias na pasta {cfg.get('imap_pasta') or 'INBOX'}."
