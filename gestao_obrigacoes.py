"""Gestão de Obrigações do próprio Hub (dentro do app Controle de Obrigações).

Diferente de obrigacoes.py (cópia somente-leitura do Acessórias), aqui o Hub
é o dono dos dados, no mesmo desenho do Acessórias:

- Regimes tributários: cada regime tem a sua lista de obrigações.
- Empresas: CNPJ, razão, regime, contatos (com os departamentos de que cada
  contato recebe documentos). As obrigações da empresa = as do regime + as
  avulsas da empresa - as que foram desligadas só nela.
- Obrigações: departamento, responsável, regra de prazo por mês, competência
  de referência, multa, e o LAYOUT de leitura (palavras-chave que identificam
  o PDF) e o caminho onde o documento é salvo no PC.
- Lista de entregas: gerada por mês para cada empresa × obrigação.

Robô (pasta monitorada): o agente do PC (attended_worker/gui_obrigacoes.py)
olha a pasta a cada 5 segundos e manda cada PDF para o Hub
(POST /api/obrigacoes/documentos). O Hub lê o texto, acha a empresa pelo
CNPJ, a obrigação pelo layout (só entre as obrigações do regime da empresa)
e a competência; se a regra não bastar e a IA estiver ligada, a Claude
sugere. Identificado: envia o PDF por e-mail (SMTP do escritório) aos
contatos da empresa e dá baixa na entrega. O que ficar em dúvida vai para a
fila "Documentos recebidos" para alguém conferir. A resposta diz ao agente
para onde mover o arquivo (caminho da obrigação, mantendo a estrutura).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import smtplib
import ssl
import unicodedata
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

import auth
from rpa import core as rpa_core

log = logging.getLogger(__name__)

FUSO = ZoneInfo("America/Sao_Paulo")

# ---------------------------------------------------------------- constantes

PENDENTE = "pendente"
ENTREGUE = "entregue"
DISPENSADA = "dispensada"
STATUS_ENTREGA = {PENDENTE: "Pendente", ENTREGUE: "Entregue", DISPENSADA: "Dispensada"}

# documentos recebidos
DOC_ENVIADO = "enviado"            # identificado, e-mail enviado e baixa dada
DOC_BAIXADO = "baixado"            # identificado e baixa dada, sem e-mail (obrigação não envia / sem contato)
DOC_CONFERIR = "conferir"          # não deu para identificar com segurança
DOC_ERRO_ENVIO = "erro_envio"      # identificado, mas o e-mail falhou (sem baixa)
DOC_DUPLICADO = "duplicado"        # mesmo arquivo já recebido
DOC_DESCARTADO = "descartado"
DOC_AGENDADO = "agendado"          # identificado e baixa dada; o e-mail sai no envio agrupado do departamento
STATUS_DOC = {DOC_ENVIADO: "Enviado e baixado", DOC_BAIXADO: "Baixado (sem e-mail)",
              DOC_AGENDADO: "Baixado, e-mail agendado",
              DOC_CONFERIR: "Conferir", DOC_ERRO_ENVIO: "Erro no e-mail", DOC_DUPLICADO: "Duplicado",
              DOC_DESCARTADO: "Descartado"}

# competência de referência (relativa ao mês do vencimento)
COMPETENCIAS = {
    "mes_anterior": "Mês anterior",
    "dois_meses_antes": "2 meses antes",
    "tres_meses_antes": "3 meses antes",
    "trimestre_anterior": "Trimestre anterior",
    "ano_anterior": "Ano anterior",
    "ano_atual": "Ano atual",
    "mesmo_mes": "Mês atual",
    "mes_seguinte": "Mês seguinte",
}
# dia que cai em fim de semana/feriado
NAO_UTIL = {"antecipar": "Antecipar para o dia útil anterior", "postergar": "Postergar para o próximo dia útil",
            "manter": "Manter a data"}

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro",
         "Outubro", "Novembro", "Dezembro"]

REGIMES_PADRAO = ["Simples Nacional Serviço", "Simples Nacional Comércio", "Simples Nacional Mista",
                  "Lucro Presumido", "Lucro Real", "MEI - Micro Empreendedor Individual", "Imune/Isenta",
                  "Domésticas CEI", "CAEPF - Produtor Rural"]

ASSUNTO_PADRAO = "{obrigacao} - {empresa} - competência {competencia}"
CORPO_PADRAO = ("Olá,\n\nSegue em anexo {obrigacao} da empresa {empresa} (CNPJ {cnpj}), competência {competencia}"
                "{vencimento_txt}.\n\nQualquer dúvida, estamos à disposição.\n\n{escritorio}")

CAMINHO_PADRAO = r"{empresa_codigo} - {empresa}\{departamento}\{ano}\{mes}"


# envio dos e-mails por departamento (como no Acessórias)
_DIAS_SEMANA = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
ENVIOS = {"imediato": "Na hora (um e-mail por documento)", "hora": "De hora em hora (agrupado)",
          "proximo_dia": "No próximo dia (agrupado)",
          **{f"sem_{i}": f"Toda {d}" if i < 5 else f"Todo {d}" for i, d in enumerate(_DIAS_SEMANA)},
          **{f"du_{n}": f"{n}° dia útil do mês" for n in range(1, 21)},
          "manual": "Somente envio manual"}
HORA_ENVIO = 8  # envios agendados por dia saem às 8h
TITULO_VENC_PADRAO = "Guia pgto [ObrMininome] - [EmpresaCli] - Vencimento: [VctoDoc]"
TITULO_SEM_VENC_PADRAO = "Documento [ObrMininome] - [EmpresaCli] - competência [CompDoc]"
TITULO_AGRUPADO_PADRAO = "Documentos do dpto [NomeDpto] - [EmpresaCli]"
CORPO_AGRUPADO_PADRAO = ("Olá [NomeCli], sou [NomeResp] da [Office], tudo bem?\n\n"
                         "Segue em anexo a lista de documentos da empresa [EmpresaCli] do [NomeDpto]:\n\n"
                         "- [ObrNome] · competência [CompDoc] · vencimento [VctoDoc] · [LinkDoc] [Cmts]\n\n"
                         "Qualquer dúvida, por favor entre em contato.\nAtenciosamente, [NomeResp] | [Office]\n\n"
                         "[SigMail]")
# variáveis no jeito do Acessórias: [Var] -> chave de variaveis()
VARIAVEIS_COLCHETE = {
    "NomeCli": "nome_cli", "NomeCompCli": "nome_comp_cli", "NomeResp": "responsavel", "NCompResp": "responsavel",
    "Office": "escritorio", "NomeDpto": "departamento", "EmpresaCli": "empresa", "EmpresaID": "empresa_codigo",
    "EmpresaCNPJ": "cnpj", "EmpresaGrupo": "grupo", "EmpresaFantasia": "fantasia", "VctoDoc": "vencimento",
    "PgtoDoc": "vencimento", "CompDoc": "competencia", "LinkDoc": "arquivo", "Cmts": "comentario",
    "LogoEmpresa": "vazio", "SigMail": "assinatura", "ObrNome": "obrigacao", "ObrMininome": "mininome"}
_POR_DOCUMENTO = ("VctoDoc", "PgtoDoc", "CompDoc", "LinkDoc", "Cmts", "ObrNome", "ObrMininome", "{obrigacao}",
                  "{mininome}", "{competencia}", "{vencimento}", "{arquivo}", "{comentario}")


class ErroGestao(Exception):
    """Mensagem pronta para a tela."""


# ---------------------------------------------------------------- texto

def sem_acento(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


def so_digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def formatar_cnpj(texto) -> str:
    d = so_digitos(texto)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return str(texto or "")


def competencia_txt(c: Optional[date]) -> str:
    return c.strftime("%m/%Y") if c else ""


def data_br(d) -> str:
    if not d:
        return ""
    if isinstance(d, datetime):
        return d.astimezone(FUSO).strftime("%d/%m/%Y %H:%M")
    return d.strftime("%d/%m/%Y")


def lista_palavras(texto: str) -> list[str]:
    """Palavras-chave do layout: uma por linha ou separadas por vírgula/;."""
    return [p.strip() for p in re.split(r"[\n,;]+", texto or "") if p.strip()]


# ---------------------------------------------------------------- calendário

def _pascoa(ano: int) -> date:
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mes = (h + l_ - 7 * m + 114) // 31
    dia = (h + l_ - 7 * m + 114) % 31 + 1
    return date(ano, mes, dia)


def feriados_nacionais(ano: int) -> set[date]:
    fixos = [(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)]
    p = _pascoa(ano)
    moveis = [p - timedelta(days=48), p - timedelta(days=47), p - timedelta(days=2), p + timedelta(days=60)]
    return {date(ano, m, d) for m, d in fixos} | set(moveis)


def dia_util(d: date, extras: Iterable[date] = (), sabado_util: bool = False) -> bool:
    if d.weekday() == 6 or (d.weekday() == 5 and not sabado_util):
        return False
    return d not in feriados_nacionais(d.year) and d not in set(extras)


def _ultimo_dia(ano: int, mes: int) -> int:
    return ((date(ano + (mes == 12), mes % 12 + 1, 1)) - timedelta(days=1)).day


def calcular_prazo(regra: Optional[str], ano: int, mes: int, nao_util: str = "antecipar",
                   sabado_util: bool = False, extras: Iterable[date] = ()) -> Optional[date]:
    """Regras: '' / None = não tem; 'du:N' = N-ésimo dia útil; 'ult' = último
    dia útil; 'dia:N' = todo dia N (ajustado se não for útil)."""
    regra = (regra or "").strip()
    if not regra:
        return None
    extras = set(extras)
    if regra == "ult":
        d = date(ano, mes, _ultimo_dia(ano, mes))
        while not dia_util(d, extras, sabado_util):
            d -= timedelta(days=1)
        return d
    tipo, _, n = regra.partition(":")
    n = int(n or 0)
    if tipo == "du":
        d, cont = date(ano, mes, 1), 0
        while d.month == mes:
            if dia_util(d, extras, sabado_util):
                cont += 1
                if cont == n:
                    return d
            d += timedelta(days=1)
        return calcular_prazo("ult", ano, mes, nao_util, sabado_util, extras)
    if tipo == "dia":
        d = date(ano, mes, min(n, _ultimo_dia(ano, mes)))
        if nao_util == "manter":
            return d
        passo = -1 if nao_util == "antecipar" else 1
        while not dia_util(d, extras, sabado_util):
            d += timedelta(days=passo)
        return d
    raise ValueError(f"Regra de prazo inválida: {regra}")


def rotulo_regra(regra: Optional[str]) -> str:
    regra = (regra or "").strip()
    if not regra:
        return "Não tem"
    if regra == "ult":
        return "Último dia útil"
    tipo, _, n = regra.partition(":")
    return f"{n}º dia útil" if tipo == "du" else f"Todo dia {int(n):02d}"


OPCOES_REGRA = [""] + [f"du:{i}" for i in range(1, 21)] + ["ult"] + [f"dia:{i}" for i in range(1, 32)]


def somar_meses(d: date, meses: int) -> date:
    total = d.year * 12 + d.month - 1 + meses
    return date(total // 12, total % 12 + 1, 1)


def competencia_de(ref: str, ano: int, mes: int) -> date:
    """Competência (1º dia do mês) a partir do mês do vencimento."""
    base = date(ano, mes, 1)
    if ref == "mesmo_mes":
        return base
    if ref == "dois_meses_antes":
        return somar_meses(base, -2)
    if ref == "tres_meses_antes":
        return somar_meses(base, -3)
    if ref == "mes_seguinte":
        return somar_meses(base, 1)
    if ref == "trimestre_anterior":
        inicio_tri = date(ano, ((mes - 1) // 3) * 3 + 1, 1)
        return somar_meses(inicio_tri, -1)  # último mês do trimestre anterior
    if ref == "ano_anterior":
        return date(ano - 1, 12, 1)
    if ref == "ano_atual":
        return date(ano, 1, 1)
    return somar_meses(base, -1)


# ---------------------------------------------------------------- leitura do PDF

_RE_CNPJ = re.compile(r"(?<!\d)(\d{2}[.\s]?\d{3}[.\s]?\d{3}[/\s]?\d{4}[-\s]?\d{2})(?!\d)")
_RE_CPF = re.compile(r"(?<!\d)(\d{3}\.\d{3}\.\d{3}-\d{2})(?!\d)")
_RE_COMP = re.compile(
    r"(?:compet[eê]ncia|per[ií]odo\s+de\s+apura[cç][aã]o|refer[eê]ncia|\bp\.?\s?a\.?)\s*[:\-]?\s*"
    r"(\d{1,2})\s*[/\-.]\s*(\d{4})", re.I)
_RE_MES_ANO = re.compile(r"(?<!\d)(0[1-9]|1[0-2])\s*[/\-._]\s*(20\d{2})(?!\d)")
_MESES_NOME = {sem_acento(m): i + 1 for i, m in enumerate(MESES)}
_RE_MES_NOME = re.compile(r"\b(" + "|".join(_MESES_NOME) + r")\s*(?:de\s*)?[/\-]?\s*(20\d{2})\b", re.I)


def cnpj_valido(d: str) -> bool:
    if len(d) != 14 or len(set(d)) == 1:
        return False
    def dv(base, pesos):
        s = sum(int(a) * b for a, b in zip(base, pesos)) % 11
        return "0" if s < 2 else str(11 - s)
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    d1 = dv(d[:12], p1)
    return d[12] == d1 and d[13] == dv(d[:12] + d1, [6] + p1)


def documentos_no_texto(texto: str) -> list[str]:
    """CNPJs válidos (14 dígitos) e CPFs formatados, na ordem em que aparecem."""
    vistos: list[str] = []
    for m in _RE_CNPJ.finditer(texto or ""):
        d = so_digitos(m.group(1))
        if cnpj_valido(d) and d not in vistos:
            vistos.append(d)
    for m in _RE_CPF.finditer(texto or ""):
        d = so_digitos(m.group(1))
        if d not in vistos:
            vistos.append(d)
    return vistos


def competencias_no_texto(texto: str) -> list[date]:
    """Competências candidatas: primeiro as rotuladas (Competência, Período de
    apuração, PA), depois MM/AAAA soltos e mês por extenso."""
    saida: list[date] = []

    def add(m: int, a: int):
        if 1 <= m <= 12 and 2000 <= a <= 2100:
            c = date(a, m, 1)
            if c not in saida:
                saida.append(c)
    t = texto or ""
    for m in _RE_COMP.finditer(t):
        add(int(m.group(1)), int(m.group(2)))
    for m in _RE_MES_NOME.finditer(sem_acento(t)):
        add(_MESES_NOME[m.group(1).lower()], int(m.group(2)))
    for m in _RE_MES_ANO.finditer(t):
        add(int(m.group(1)), int(m.group(2)))
    return saida


def pontuar_layout(texto_norm: str, layout: dict) -> int:
    """Quanto o texto bate com o layout da obrigação. 0 = não é ela.
    layout: palavras (todas precisam aparecer), alternativas (ao menos uma,
    se houver), excluir (nenhuma pode aparecer)."""
    obrig = [sem_acento(p) for p in lista_palavras(layout.get("palavras") or "")]
    alts = [sem_acento(p) for p in lista_palavras(layout.get("alternativas") or "")]
    excl = [sem_acento(p) for p in lista_palavras(layout.get("excluir") or "")]
    if not obrig and not alts:
        return 0  # sem layout: só a IA ou a conferência manual identificam
    if any(p in texto_norm for p in excl):
        return 0
    if any(p not in texto_norm for p in obrig):
        return 0
    acertos_alt = sum(1 for p in alts if p in texto_norm)
    if alts and not acertos_alt:
        return 0
    # mais palavras exigidas = layout mais específico = ganha no empate
    return 10 * len(obrig) + acertos_alt + sum(len(p) for p in obrig) // 10


def identificar(texto: str, nome_arquivo: str, empresas: list[dict], obrigacoes_por_empresa: dict,
                pendentes: list[dict]) -> dict:
    """Regras (sem IA). empresas: [{id, cnpj}]; obrigacoes_por_empresa:
    {empresa_id: [obrigação com layout]}; pendentes: entregas pendentes
    [{id, empresa_id, obrigacao_id, competencia}].
    Devolve {empresa_id, obrigacao_id, competencia, entrega_id, motivo, ok}."""
    tudo = f"{nome_arquivo}\n{texto or ''}"
    res = {"empresa_id": None, "obrigacao_id": None, "competencia": None, "entrega_id": None, "ok": False,
           "motivo": ""}
    por_doc = {e["cnpj"]: e for e in empresas if e.get("cnpj")}
    achados = [por_doc[d] for d in documentos_no_texto(tudo) if d in por_doc]
    if not achados:
        res["motivo"] = "Nenhum CNPJ/CPF de empresa cadastrada no documento"
        return res
    norm = sem_acento(tudo)
    melhores = []  # (pontos, empresa, obrigação)
    for emp in achados:
        for ob in obrigacoes_por_empresa.get(emp["id"], []):
            pts = pontuar_layout(norm, ob)
            if pts:
                melhores.append((pts, emp, ob))
    if not melhores:
        res["empresa_id"] = achados[0]["id"] if len(achados) == 1 else None
        res["motivo"] = "Empresa encontrada, mas o texto não bate com o layout de nenhuma obrigação do regime dela"
        return res
    melhores.sort(key=lambda x: -x[0])
    topo = [m for m in melhores if m[0] == melhores[0][0]]
    if len({(m[1]["id"], m[2]["id"]) for m in topo}) > 1:
        res["motivo"] = "Mais de uma obrigação bate com o documento: " + ", ".join(
            sorted({m[2]["nome"] for m in topo}))
        return res
    _, emp, ob = topo[0]
    res["empresa_id"], res["obrigacao_id"] = emp["id"], ob["id"]
    pend = [p for p in pendentes if p["empresa_id"] == emp["id"] and p["obrigacao_id"] == ob["id"]]
    comps = competencias_no_texto(tudo)
    escolhida = next((p for c in comps for p in pend if p["competencia"] == c), None)
    if escolhida is None and len(pend) == 1 and not comps:
        escolhida = pend[0]
    if escolhida is None and comps:
        res["competencia"] = comps[0]
        res["motivo"] = (f"{ob['nome']}: não há entrega pendente na competência {competencia_txt(comps[0])}")
        return res
    if escolhida is None:
        res["motivo"] = f"{ob['nome']}: não deu para saber a competência (pendentes: {len(pend)})"
        return res
    res.update(competencia=escolhida["competencia"], entrega_id=escolhida["id"], ok=True,
               motivo="Identificado pelo layout da obrigação")
    return res


def extrair_texto_pdf(conteudo: bytes, max_paginas: int = 10) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages[:max_paginas])
    except Exception:  # noqa: BLE001 - PDF quebrado/escaneado: segue sem texto
        log.info("pdfplumber não leu o PDF", exc_info=True)
        return ""


# ---------------------------------------------------------------- caminho e e-mail

_RE_INVALIDO = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _limpa_pasta(t: str) -> str:
    return _RE_INVALIDO.sub(" ", str(t or "")).strip().rstrip(".") or "_"


def variaveis(empresa: dict, obrigacao: dict, competencia: Optional[date], prazo: Optional[date] = None,
              escritorio: str = "") -> dict:
    comp = competencia or date.today().replace(day=1)
    return {
        "empresa": empresa.get("razao") or "", "fantasia": empresa.get("fantasia") or empresa.get("razao") or "",
        "empresa_codigo": empresa.get("codigo") or "", "cnpj": formatar_cnpj(empresa.get("cnpj")),
        "cnpj_numeros": so_digitos(empresa.get("cnpj")), "regime": empresa.get("regime") or "",
        "obrigacao": obrigacao.get("nome") or "", "mininome": obrigacao.get("mininome") or obrigacao.get("nome") or "",
        "departamento": obrigacao.get("departamento") or "", "competencia": competencia_txt(comp),
        "ano": f"{comp.year}", "mes": f"{comp.month:02d}", "mes_nome": MESES[comp.month - 1],
        "vencimento": data_br(prazo), "vencimento_txt": f", vencimento {data_br(prazo)}" if prazo else "",
        "escritorio": escritorio, "responsavel": obrigacao.get("responsavel") or "",
        "comentario": obrigacao.get("comentario_padrao") or "", "grupo": empresa.get("grupo") or "",
        "nome_cli": "", "nome_comp_cli": "", "arquivo": "", "assinatura": escritorio, "vazio": "",
    }


class _Seguro(dict):
    def __missing__(self, chave):
        return "{" + chave + "}"


def preencher(modelo: str, vars_: dict) -> str:
    """Troca {variavel} e também as variáveis do Acessórias em colchetes ([EmpresaCli]...)."""
    t = re.sub(r"\[([A-Za-z]+)\]", lambda m: str(vars_.get(VARIAVEIS_COLCHETE[m.group(1)], "")) if m.group(1) in
               VARIAVEIS_COLCHETE else m.group(0), modelo or "")
    try:
        return t.format_map(_Seguro(vars_))
    except (ValueError, IndexError):  # chave solta no texto: deixa como está
        return t


def preencher_agrupado(modelo: str, vars_docs: list[dict]) -> str:
    """Corpo agrupado: as linhas com variável do documento ([VctoDoc],
    [LinkDoc], [ObrNome]...) repetem uma vez para cada documento."""
    saida = []
    for linha in (modelo or "").split("\n"):
        if any(v in linha for v in _POR_DOCUMENTO):
            saida.extend(preencher(linha, v).rstrip() for v in vars_docs)
        else:
            saida.append(preencher(linha, vars_docs[0]))
    return "\n".join(saida)


def destino_relativo(obrigacao: dict, vars_: dict, nome_arquivo: str) -> str:
    """Caminho (relativo à pasta de destino do agente) para onde o PDF vai,
    com barras invertidas. Cada pedaço vira nome de pasta válido."""
    modelo = obrigacao.get("caminho") or CAMINHO_PADRAO
    pastas = [_limpa_pasta(preencher(p, vars_)) for p in re.split(r"[\\/]+", modelo) if p.strip()]
    mini = obrigacao.get("mininome_arquivo") or ""
    nome = _limpa_pasta(preencher(mini, vars_)) + ".pdf" if mini.strip() else _limpa_pasta(nome_arquivo)
    return "\\".join(pastas + [nome])


def destinatarios(contatos: list[dict], departamento: str) -> list[str]:
    """Contatos que recebem: os marcados para o departamento da obrigação ou
    para todos (lista de departamentos vazia)."""
    alvo = sem_acento(departamento)
    saida = []
    for c in contatos:
        if not c.get("recebe", True) or not (c.get("email") or "").strip():
            continue
        deps = [sem_acento(d) for d in (c.get("departamentos") or [])]
        if deps and alvo not in deps:
            continue
        for e in re.split(r"[;,\s]+", c["email"]):
            if "@" in e and e.lower() not in [s.lower() for s in saida]:
                saida.append(e.strip())
    return saida


# ---------------------------------------------------------------- banco

def garantir_schema() -> None:
    with auth.conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_regimes (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                nome TEXT NOT NULL,
                UNIQUE (escritorio_id, nome)
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_obrigacoes (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                nome TEXT NOT NULL,
                mininome TEXT,
                departamento TEXT,
                responsavel TEXT,
                tipo TEXT NOT NULL DEFAULT 'O',
                prazos JSONB NOT NULL DEFAULT '{}',
                competencia_ref TEXT NOT NULL DEFAULT 'mes_anterior',
                nao_util TEXT NOT NULL DEFAULT 'antecipar',
                sabado_util BOOLEAN NOT NULL DEFAULT FALSE,
                lembrar_dias INTEGER NOT NULL DEFAULT 5,
                multa BOOLEAN NOT NULL DEFAULT FALSE,
                envia_email BOOLEAN NOT NULL DEFAULT TRUE,
                palavras TEXT,
                alternativas TEXT,
                excluir TEXT,
                caminho TEXT,
                mininome_arquivo TEXT,
                comentario_padrao TEXT,
                ativa BOOLEAN NOT NULL DEFAULT TRUE,
                origem TEXT NOT NULL DEFAULT 'hub',
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (escritorio_id, nome)
            )""")
        for col in ("tempo_previsto INTEGER NOT NULL DEFAULT 0", "lembrar_uteis BOOLEAN NOT NULL DEFAULT FALSE",
                    "exigir_robo BOOLEAN NOT NULL DEFAULT FALSE", "alerta_guia BOOLEAN NOT NULL DEFAULT TRUE"):
            conn.execute(f"ALTER TABLE obg_obrigacoes ADD COLUMN IF NOT EXISTS {col}")
        conn.execute("ALTER TABLE obg_regimes ADD COLUMN IF NOT EXISTS ativo BOOLEAN NOT NULL DEFAULT TRUE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_regime_obrigacoes (
                regime_id BIGINT NOT NULL REFERENCES obg_regimes(id) ON DELETE CASCADE,
                obrigacao_id BIGINT NOT NULL REFERENCES obg_obrigacoes(id) ON DELETE CASCADE,
                PRIMARY KEY (regime_id, obrigacao_id)
            )""")
        conn.execute("ALTER TABLE obg_regime_obrigacoes ADD COLUMN IF NOT EXISTS tempo_previsto INTEGER")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_empresas (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                codigo TEXT,
                cnpj TEXT NOT NULL,
                razao TEXT NOT NULL,
                fantasia TEXT,
                regime_id BIGINT REFERENCES obg_regimes(id) ON DELETE SET NULL,
                grupo TEXT,
                cidade TEXT,
                uf TEXT,
                ativa BOOLEAN NOT NULL DEFAULT TRUE,
                observacao TEXT,
                origem TEXT NOT NULL DEFAULT 'hub',
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (escritorio_id, cnpj)
            )""")
        for col in ("endereco TEXT", "numero TEXT", "complemento TEXT", "cep TEXT", "bairro TEXT", "telefone TEXT",
                    "website TEXT", "nire TEXT", "insc_municipal TEXT", "insc_municipal_data DATE",
                    "ie_isenta BOOLEAN NOT NULL DEFAULT FALSE", "inscricoes_estaduais JSONB NOT NULL DEFAULT '[]'",
                    "outros_ids TEXT"):
            conn.execute(f"ALTER TABLE obg_empresas ADD COLUMN IF NOT EXISTS {col}")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_contatos (
                id BIGSERIAL PRIMARY KEY,
                empresa_id BIGINT NOT NULL REFERENCES obg_empresas(id) ON DELETE CASCADE,
                nome TEXT,
                cargo TEXT,
                email TEXT,
                celular TEXT,
                departamentos TEXT[] NOT NULL DEFAULT '{}',
                recebe BOOLEAN NOT NULL DEFAULT TRUE
            )""")
        # ajustes da empresa sobre a lista do regime: incluir (avulsa) ou excluir
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_empresa_obrigacoes (
                empresa_id BIGINT NOT NULL REFERENCES obg_empresas(id) ON DELETE CASCADE,
                obrigacao_id BIGINT NOT NULL REFERENCES obg_obrigacoes(id) ON DELETE CASCADE,
                incluir BOOLEAN NOT NULL,
                PRIMARY KEY (empresa_id, obrigacao_id)
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_entregas (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                empresa_id BIGINT NOT NULL REFERENCES obg_empresas(id) ON DELETE CASCADE,
                obrigacao_id BIGINT NOT NULL REFERENCES obg_obrigacoes(id) ON DELETE CASCADE,
                competencia DATE NOT NULL,
                prazo DATE,
                status TEXT NOT NULL DEFAULT 'pendente',
                entregue_em TIMESTAMPTZ,
                entregue_por TEXT,
                protocolo TEXT,
                comentario TEXT,
                justificativa TEXT,
                documento_id BIGINT,
                email_para TEXT,
                email_enviado_em TIMESTAMPTZ,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (empresa_id, obrigacao_id, competencia)
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS obg_entregas_prazo ON obg_entregas (escritorio_id, prazo)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_documentos (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                nome_arquivo TEXT NOT NULL,
                caminho_origem TEXT,
                sha256 TEXT NOT NULL,
                tamanho INTEGER,
                conteudo BYTEA,
                texto TEXT,
                origem TEXT NOT NULL DEFAULT 'agente',
                enviado_por TEXT,
                recebido_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                status TEXT NOT NULL,
                metodo TEXT,
                motivo TEXT,
                empresa_id BIGINT REFERENCES obg_empresas(id) ON DELETE SET NULL,
                obrigacao_id BIGINT REFERENCES obg_obrigacoes(id) ON DELETE SET NULL,
                competencia DATE,
                entrega_id BIGINT REFERENCES obg_entregas(id) ON DELETE SET NULL,
                destino TEXT,
                email_para TEXT,
                email_erro TEXT,
                processado_em TIMESTAMPTZ
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS obg_documentos_esc ON obg_documentos (escritorio_id, recebido_em)")
        conn.execute("CREATE INDEX IF NOT EXISTS obg_documentos_sha ON obg_documentos (escritorio_id, sha256)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_feriados (
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                data DATE NOT NULL,
                descricao TEXT,
                PRIMARY KEY (escritorio_id, data)
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_config (
                escritorio_id TEXT PRIMARY KEY REFERENCES escritorios(id),
                smtp_host TEXT,
                smtp_porta INTEGER NOT NULL DEFAULT 587,
                smtp_seguranca TEXT NOT NULL DEFAULT 'starttls',
                smtp_usuario TEXT,
                smtp_senha_cifrada BYTEA,
                remetente_nome TEXT,
                remetente_email TEXT,
                copia TEXT,
                assunto TEXT,
                corpo TEXT,
                enviar_automatico BOOLEAN NOT NULL DEFAULT TRUE,
                usar_ia BOOLEAN NOT NULL DEFAULT TRUE,
                atualizado_por TEXT,
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now()
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_departamentos (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                nome TEXT NOT NULL,
                envio TEXT NOT NULL DEFAULT 'imediato',
                responder_para TEXT,
                gestores TEXT,
                titulo_venc TEXT,
                titulo_sem_venc TEXT,
                corpo_individual TEXT,
                titulo_agrupado TEXT,
                corpo_agrupado TEXT,
                atualizado_por TEXT,
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (escritorio_id, nome)
            )""")
        conn.execute("ALTER TABLE obg_documentos ADD COLUMN IF NOT EXISTS envio_previsto TIMESTAMPTZ")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS obg_base_conhecimento (
                id BIGSERIAL PRIMARY KEY,
                escritorio_id TEXT NOT NULL REFERENCES escritorios(id),
                descricao TEXT NOT NULL,
                obrigacao_id BIGINT REFERENCES obg_obrigacoes(id) ON DELETE SET NULL,
                obrigacao_nome TEXT,
                palavras TEXT,
                envia_email TEXT,
                copia_local BOOLEAN NOT NULL DEFAULT FALSE,
                reenviar TEXT,
                sem_demanda TEXT,
                ativo BOOLEAN NOT NULL DEFAULT TRUE,
                origem TEXT NOT NULL DEFAULT 'hub',
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (escritorio_id, descricao, obrigacao_nome)
            )""")
        conn.commit()


# ---------------------------------------------------------------- config

def _cifrar(t: str) -> bytes:
    return rpa_core._fernet().encrypt(t.encode("utf-8"))


def _decifrar(b) -> str:
    try:
        return rpa_core._fernet().decrypt(bytes(b)).decode("utf-8")
    except Exception:  # noqa: BLE001
        return ""


def obter_config(esc: str) -> dict:
    with auth.conectar() as conn:
        linha = conn.execute("SELECT * FROM obg_config WHERE escritorio_id = %s", (esc,)).fetchone()
    cfg = dict(linha) if linha else {"escritorio_id": esc, "smtp_host": "", "smtp_porta": 587,
                                     "smtp_seguranca": "starttls", "smtp_usuario": "", "smtp_senha_cifrada": None,
                                     "remetente_nome": "", "remetente_email": "", "copia": "", "assunto": "",
                                     "corpo": "", "enviar_automatico": True, "usar_ia": True}
    cfg["senha_salva"] = bool(cfg.pop("smtp_senha_cifrada", None))
    cfg["assunto"] = cfg.get("assunto") or ASSUNTO_PADRAO
    cfg["corpo"] = cfg.get("corpo") or CORPO_PADRAO
    return cfg


def salvar_config(esc: str, usuario: str, dados: dict, nova_senha: str = "") -> None:
    campos = ["smtp_host", "smtp_porta", "smtp_seguranca", "smtp_usuario", "remetente_nome", "remetente_email",
              "copia", "assunto", "corpo", "enviar_automatico", "usar_ia"]
    vals = [dados.get(c) for c in campos]
    with auth.conectar() as conn:
        conn.execute(f"""
            INSERT INTO obg_config (escritorio_id, {', '.join(campos)}, smtp_senha_cifrada, atualizado_por)
            VALUES (%s, {', '.join(['%s'] * len(campos))}, %s, %s)
            ON CONFLICT (escritorio_id) DO UPDATE SET
              {', '.join(f'{c} = EXCLUDED.{c}' for c in campos)},
              smtp_senha_cifrada = COALESCE(EXCLUDED.smtp_senha_cifrada, obg_config.smtp_senha_cifrada),
              atualizado_por = EXCLUDED.atualizado_por, atualizado_em = now()
        """, (esc, *vals, _cifrar(nova_senha) if nova_senha else None, usuario))
        conn.commit()


def _senha_smtp(esc: str) -> str:
    with auth.conectar() as conn:
        linha = conn.execute("SELECT smtp_senha_cifrada FROM obg_config WHERE escritorio_id = %s",
                             (esc,)).fetchone()
    return _decifrar(linha["smtp_senha_cifrada"]) if linha and linha["smtp_senha_cifrada"] else ""


def enviar_email(esc: str, para: list[str], assunto: str, corpo: str, anexos: list[tuple[str, bytes]],
                 cfg: Optional[dict] = None, _smtp=None, responder_para: str = "") -> str:
    """Envia pelo SMTP do escritório. Devolve o Message-ID."""
    cfg = cfg or obter_config(esc)
    if not cfg.get("smtp_host") or not cfg.get("remetente_email"):
        raise ErroGestao("E-mail não configurado (Gestão › Robô e e-mail)")
    if not para:
        raise ErroGestao("Empresa sem contato com e-mail para este departamento")
    msg = EmailMessage()
    msg["From"] = formataddr((cfg.get("remetente_nome") or "", cfg["remetente_email"]))
    msg["To"] = ", ".join(para)
    copia = [c.strip() for c in re.split(r"[;,\s]+", cfg.get("copia") or "") if "@" in c]
    if copia:
        msg["Cc"] = ", ".join(copia)
    msg["Subject"] = assunto
    rp = [c.strip() for c in re.split(r"[;,\s]+", responder_para or "") if "@" in c]
    if rp:
        msg["Reply-To"] = ", ".join(rp)
    msg["Message-ID"] = make_msgid()
    msg.set_content(corpo)
    for nome, dados in anexos:
        msg.add_attachment(dados, maintype="application", subtype="pdf", filename=nome)
    porta = int(cfg.get("smtp_porta") or 587)
    seg = cfg.get("smtp_seguranca") or "starttls"
    try:
        if _smtp is not None:
            servidor = _smtp
        elif seg == "ssl":
            servidor = smtplib.SMTP_SSL(cfg["smtp_host"], porta, timeout=60, context=ssl.create_default_context())
        else:
            servidor = smtplib.SMTP(cfg["smtp_host"], porta, timeout=60)
        with servidor as s:
            if seg == "starttls" and _smtp is None:
                s.starttls(context=ssl.create_default_context())
            usuario = cfg.get("smtp_usuario") or cfg["remetente_email"]
            senha = _senha_smtp(esc) if _smtp is None else ""
            if senha:
                s.login(usuario, senha)
            s.send_message(msg)
    except ErroGestao:
        raise
    except smtplib.SMTPAuthenticationError:
        raise ErroGestao("O servidor de e-mail recusou usuário/senha (use senha de app)") from None
    except (smtplib.SMTPException, OSError) as e:
        raise ErroGestao(f"Falha no envio do e-mail: {type(e).__name__}: {str(e)[:200]}") from None
    return msg["Message-ID"]


# ---------------------------------------------------------------- departamentos (envio dos e-mails)

def _depto_padrao(nome: str) -> dict:
    return {"id": None, "nome": nome, "envio": "imediato", "responder_para": "", "gestores": "", "titulo_venc": "",
            "titulo_sem_venc": "", "corpo_individual": "", "titulo_agrupado": "", "corpo_agrupado": ""}


def obter_departamento(esc: str, nome: str) -> dict:
    with auth.conectar() as conn:
        r = conn.execute("SELECT * FROM obg_departamentos WHERE escritorio_id = %s AND lower(nome) = lower(%s)",
                         (esc, (nome or "").strip())).fetchone()
    return {**_depto_padrao(nome), **{k: v for k, v in dict(r).items() if v is not None}} if r else _depto_padrao(nome)


def listar_departamentos(esc: str) -> list[dict]:
    """Os departamentos das obrigações (e os já configurados), com quantas
    obrigações e quantos e-mails na fila cada um tem."""
    with auth.conectar() as conn:
        cfgs = {r["nome"].lower(): dict(r) for r in conn.execute(
            "SELECT * FROM obg_departamentos WHERE escritorio_id = %s", (esc,)).fetchall()}
        qtd = {(r["departamento"] or "").lower(): (r["departamento"], r["n"]) for r in conn.execute(
            """SELECT departamento, COUNT(*) AS n FROM obg_obrigacoes WHERE escritorio_id = %s AND ativa
               AND COALESCE(departamento, '') <> '' GROUP BY departamento""", (esc,)).fetchall()}
        fila = {(r["departamento"] or "").lower(): r["n"] for r in conn.execute(
            """SELECT o.departamento, COUNT(*) AS n FROM obg_documentos d JOIN obg_obrigacoes o ON o.id = d.obrigacao_id
               WHERE d.escritorio_id = %s AND d.status = %s GROUP BY o.departamento""", (esc, DOC_AGENDADO)).fetchall()}
    nomes = {k: v[0] for k, v in qtd.items()} | {k: v["nome"] for k, v in cfgs.items()}
    saida = []
    for k, nome in sorted(nomes.items(), key=lambda x: sem_acento(x[1])):
        d = {**_depto_padrao(nome), **{a: b for a, b in cfgs.get(k, {}).items() if b is not None}}
        d.update(qtd_obrigacoes=qtd.get(k, (nome, 0))[1], na_fila=fila.get(k, 0))
        saida.append(d)
    return saida


def salvar_departamento(esc: str, usuario: str, dados: dict) -> None:
    nome = (dados.get("nome") or "").strip()
    if not nome:
        raise ErroGestao("Informe o nome do departamento")
    if dados.get("envio", "imediato") not in ENVIOS:
        raise ErroGestao("Escolha quando o e-mail sai")
    campos = ["envio", "responder_para", "gestores", "titulo_venc", "titulo_sem_venc", "corpo_individual",
              "titulo_agrupado", "corpo_agrupado"]
    vals = [(dados.get(c) or "").strip() or None for c in campos]
    vals[0] = vals[0] or "imediato"
    with auth.conectar() as conn:
        conn.execute(f"""
            INSERT INTO obg_departamentos (escritorio_id, nome, {', '.join(campos)}, atualizado_por)
            VALUES (%s, %s, {', '.join(['%s'] * len(campos))}, %s)
            ON CONFLICT (escritorio_id, nome) DO UPDATE SET {', '.join(f'{c} = EXCLUDED.{c}' for c in campos)},
                atualizado_por = EXCLUDED.atualizado_por, atualizado_em = now()""", (esc, nome, *vals, usuario))
        # o que já estava na fila passa a seguir o envio novo
        conn.execute("""UPDATE obg_documentos d SET envio_previsto = %s FROM obg_obrigacoes o
                        WHERE o.id = d.obrigacao_id AND d.escritorio_id = %s AND d.status = %s
                        AND lower(o.departamento) = lower(%s)""",
                     (proximo_envio(vals[0]) if vals[0] != "imediato" else _agora(), esc, DOC_AGENDADO, nome))
        conn.commit()


def _agora() -> datetime:
    return datetime.now(FUSO)


def proximo_envio(envio: str, agora: Optional[datetime] = None) -> Optional[datetime]:
    """Quando sai o próximo e-mail agrupado. None = só manual."""
    agora = agora or _agora()
    if envio == "manual":
        return None
    if envio in ("imediato", "hora"):
        return (agora + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0) if envio == "hora" else agora
    as8 = lambda d: datetime(d.year, d.month, d.day, HORA_ENVIO, tzinfo=FUSO)  # noqa: E731
    hoje = agora.date()
    if envio == "proximo_dia":
        return as8(hoje + timedelta(days=1))
    if envio.startswith("sem_"):
        alvo = int(envio[4:])
        d = hoje + timedelta(days=(alvo - hoje.weekday()) % 7)
        return as8(d) if as8(d) > agora else as8(d + timedelta(days=7))
    if envio.startswith("du_"):
        n = int(envio[3:])
        ano, mes = hoje.year, hoje.month
        for _ in range(2):
            uteis = [date(ano, mes, dd) for dd in range(1, _ultimo_dia(ano, mes) + 1)
                     if dia_util(date(ano, mes, dd), feriados_nacionais(ano))]
            d = uteis[min(n, len(uteis)) - 1]
            if as8(d) > agora:
                return as8(d)
            ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
        return as8(d)
    return agora


def modelo_individual(dep: dict, cfg: dict, tem_vencimento: bool) -> tuple[str, str]:
    """Assunto e corpo do e-mail de um documento: os do departamento, ou os
    gerais do escritório (Robô e e-mail) quando o departamento não tem."""
    titulo = dep.get("titulo_venc") if tem_vencimento else dep.get("titulo_sem_venc")
    return (titulo or cfg["assunto"]), (dep.get("corpo_individual") or cfg["corpo"])


def _vars_contato(vars_: dict, contatos: list[dict], para: list[str], cfg: dict, dep: Optional[dict] = None) -> None:
    c = next((c for c in contatos if any(p.lower() in (c.get("email") or "").lower() for p in para)), None)
    nome = (c or {}).get("nome") or ""
    vars_["nome_comp_cli"] = nome
    vars_["nome_cli"] = nome.split()[0].title() if nome else ""
    vars_["assinatura"] = cfg.get("remetente_nome") or vars_.get("escritorio") or ""
    if not vars_.get("responsavel"):  # obrigação sem responsável: gestor do departamento, senão o remetente
        gestor = next((g.strip() for g in ((dep or {}).get("gestores") or "").split(",") if g.strip()), "")
        vars_["responsavel"] = gestor or cfg.get("remetente_nome") or ""


def enviar_agendados(esc: str, ids: Optional[list[int]] = None, agora: Optional[datetime] = None,
                     _smtp=None) -> dict:
    """Manda os e-mails agrupados que já chegaram na hora (ou os ids
    pedidos, para 'Enviar agora'): um e-mail por empresa + departamento +
    destinatários, com todos os PDFs anexos."""
    agora = agora or _agora()
    cfg = obter_config(esc)
    with auth.conectar() as conn:
        if ids:
            docs = conn.execute("SELECT * FROM obg_documentos WHERE escritorio_id = %s AND status = %s AND id = ANY(%s)",
                                (esc, DOC_AGENDADO, list(ids))).fetchall()
        else:
            docs = conn.execute("""SELECT * FROM obg_documentos WHERE escritorio_id = %s AND status = %s
                                   AND envio_previsto IS NOT NULL AND envio_previsto <= %s ORDER BY id""",
                                (esc, DOC_AGENDADO, agora)).fetchall()
        if not docs:
            return {"emails": 0, "documentos": 0, "erros": 0}
        empresas, obs, _ = _contexto(conn, esc)
        nome_esc = (conn.execute("SELECT nome FROM escritorios WHERE id = %s", (esc,)).fetchone() or {}).get("nome", "")
    grupos: dict[tuple, list] = {}
    for d in docs:
        ob = next((o for o in obs.get(d["empresa_id"], []) if o["id"] == d["obrigacao_id"]), None)
        emp = next((e for e in empresas if e["id"] == d["empresa_id"]), None)
        if not ob or not emp:
            continue
        chave = (d["empresa_id"], (ob.get("departamento") or "").lower(), d["email_para"] or "")
        grupos.setdefault(chave, []).append((d, ob, emp))
    emails = erros = n_docs = 0
    for (eid, _dep, para_txt), itens in grupos.items():
        emp, ob0 = itens[0][2], itens[0][1]
        dep = obter_departamento(esc, ob0.get("departamento") or "")
        with auth.conectar() as conn:
            contatos = [dict(c) for c in conn.execute("SELECT * FROM obg_contatos WHERE empresa_id = %s",
                                                      (eid,)).fetchall()]
            prazos = {r["id"]: r["prazo"] for r in conn.execute(
                "SELECT id, prazo FROM obg_entregas WHERE id = ANY(%s)",
                ([d["entrega_id"] for d, _o, _e in itens if d["entrega_id"]],)).fetchall()}
        para = [p.strip() for p in para_txt.split(",") if "@" in p] or destinatarios(contatos, ob0.get("departamento") or "")
        vars_docs, anexos = [], []
        for d, ob, _e in itens:
            v = variaveis(emp, ob, d["competencia"], prazos.get(d["entrega_id"]), nome_esc)
            _vars_contato(v, contatos, para, cfg, dep)
            v["arquivo"] = (d["destino"] or d["nome_arquivo"]).rsplit("\\", 1)[-1]
            vars_docs.append(v)
            anexos.append((v["arquivo"], bytes(_conteudo(d["id"]))))
        assunto = preencher(dep.get("titulo_agrupado") or TITULO_AGRUPADO_PADRAO, vars_docs[0])
        corpo = preencher_agrupado(dep.get("corpo_agrupado") or CORPO_AGRUPADO_PADRAO, vars_docs)
        ids_grupo = [d["id"] for d, _o, _e in itens]
        try:
            enviar_email(esc, para, assunto, corpo, anexos, cfg, _smtp=_smtp,
                         responder_para=dep.get("responder_para") or "")
            emails += 1
            n_docs += len(ids_grupo)
            with auth.conectar() as conn:
                conn.execute("""UPDATE obg_documentos SET status = %s, email_para = %s, email_erro = NULL
                                WHERE id = ANY(%s)""", (DOC_ENVIADO, ", ".join(para), ids_grupo))
                conn.execute("""UPDATE obg_entregas SET email_para = %s, email_enviado_em = now()
                                WHERE id = ANY(%s)""", (", ".join(para), [d["entrega_id"] for d, _o, _e in itens
                                                                          if d["entrega_id"]]))
                conn.commit()
        except ErroGestao as e:
            erros += 1
            with auth.conectar() as conn:  # tenta de novo na próxima hora
                conn.execute("""UPDATE obg_documentos SET email_erro = %s, envio_previsto = %s WHERE id = ANY(%s)""",
                             (str(e)[:500], agora + timedelta(hours=1), ids_grupo))
                conn.commit()
    return {"emails": emails, "documentos": n_docs, "erros": erros}


def enviar_agendados_todos() -> int:
    """Laço da API: manda o que venceu em todos os escritórios."""
    with auth.conectar() as conn:
        escs = [r["escritorio_id"] for r in conn.execute(
            "SELECT DISTINCT escritorio_id FROM obg_documentos WHERE status = %s AND envio_previsto <= now()",
            (DOC_AGENDADO,)).fetchall()]
    total = 0
    for esc in escs:
        try:
            total += enviar_agendados(esc)["emails"]
        except Exception as e:  # noqa: BLE001 - um escritório não derruba os outros
            log.warning("envio agendado falhou (%s): %s", esc, e)
    return total


# ---------------------------------------------------------------- cadastros

def listar_regimes(esc: str) -> list[dict]:
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT r.*, (SELECT COUNT(*) FROM obg_regime_obrigacoes x WHERE x.regime_id = r.id) AS qtd_obrigacoes,
                   (SELECT COUNT(*) FROM obg_empresas e WHERE e.regime_id = r.id) AS qtd_empresas
              FROM obg_regimes r WHERE r.escritorio_id = %s ORDER BY r.nome""", (esc,)).fetchall()]


def garantir_regime(conn, esc: str, nome: str) -> Optional[int]:
    nome = (nome or "").strip()
    if not nome:
        return None
    linha = conn.execute("""INSERT INTO obg_regimes (escritorio_id, nome) VALUES (%s, %s)
                            ON CONFLICT (escritorio_id, nome) DO UPDATE SET nome = EXCLUDED.nome RETURNING id""",
                         (esc, nome)).fetchone()
    return linha["id"]


def criar_regimes_padrao(esc: str) -> None:
    with auth.conectar() as conn:
        for n in REGIMES_PADRAO:
            garantir_regime(conn, esc, n)
        conn.commit()


def salvar_regime(esc: str, nome: str, ativo: bool = True, regime_id: Optional[int] = None) -> int:
    nome = (nome or "").strip()
    if not nome:
        raise ErroGestao("Informe o nome do regime")
    with auth.conectar() as conn:
        try:
            if regime_id:
                linha = conn.execute("UPDATE obg_regimes SET nome = %s, ativo = %s WHERE id = %s AND escritorio_id = %s "
                                     "RETURNING id", (nome, bool(ativo), regime_id, esc)).fetchone()
            else:
                linha = conn.execute("INSERT INTO obg_regimes (escritorio_id, nome, ativo) VALUES (%s,%s,%s) RETURNING id",
                                     (esc, nome, bool(ativo))).fetchone()
        except Exception as e:  # noqa: BLE001
            if "unique" in str(e).lower():
                raise ErroGestao("Já existe um regime com esse nome") from None
            raise
        if not linha:
            raise ErroGestao("Regime não encontrado")
        conn.commit()
    return linha["id"]


def obrigacoes_regime_detalhe(esc: str, regime_id: int) -> list[dict]:
    """Obrigações do regime com departamento e tempo previsto (o do regime ou o da obrigação)."""
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT o.id, o.nome, o.departamento, o.ativa, x.tempo_previsto AS tempo_regime,
                   COALESCE(x.tempo_previsto, o.tempo_previsto, 0) AS tempo
              FROM obg_regime_obrigacoes x JOIN obg_obrigacoes o ON o.id = x.obrigacao_id
              JOIN obg_regimes r ON r.id = x.regime_id
             WHERE x.regime_id = %s AND r.escritorio_id = %s
             ORDER BY o.departamento NULLS LAST, o.nome""", (regime_id, esc)).fetchall()]


def vincular_regime(esc: str, regime_id: int, obrigacao_id: int, incluir: bool) -> None:
    with auth.conectar() as conn:
        if not conn.execute("SELECT 1 FROM obg_regimes WHERE id = %s AND escritorio_id = %s",
                            (regime_id, esc)).fetchone():
            raise ErroGestao("Regime não encontrado")
        if incluir:
            conn.execute("""INSERT INTO obg_regime_obrigacoes (regime_id, obrigacao_id)
                            SELECT %s, id FROM obg_obrigacoes WHERE id = %s AND escritorio_id = %s
                            ON CONFLICT DO NOTHING""", (regime_id, obrigacao_id, esc))
        else:
            conn.execute("DELETE FROM obg_regime_obrigacoes WHERE regime_id = %s AND obrigacao_id = %s",
                         (regime_id, obrigacao_id))
        conn.commit()


def tempo_no_regime(esc: str, regime_id: int, obrigacao_id: int, minutos: Optional[int]) -> None:
    with auth.conectar() as conn:
        conn.execute("""UPDATE obg_regime_obrigacoes x SET tempo_previsto = %s FROM obg_regimes r
                         WHERE r.id = x.regime_id AND r.escritorio_id = %s AND x.regime_id = %s
                           AND x.obrigacao_id = %s""", (minutos, esc, regime_id, obrigacao_id))
        conn.commit()


def obrigacoes_do_regime(esc: str, regime_id: int) -> list[int]:
    with auth.conectar() as conn:
        return [r["obrigacao_id"] for r in conn.execute(
            "SELECT obrigacao_id FROM obg_regime_obrigacoes WHERE regime_id = %s", (regime_id,)).fetchall()]


def salvar_regime_obrigacoes(esc: str, regime_id: int, obrigacao_ids: list[int]) -> None:
    with auth.conectar() as conn:
        if not conn.execute("SELECT 1 FROM obg_regimes WHERE id = %s AND escritorio_id = %s",
                            (regime_id, esc)).fetchone():
            raise ErroGestao("Regime não encontrado")
        conn.execute("DELETE FROM obg_regime_obrigacoes WHERE regime_id = %s", (regime_id,))
        for oid in obrigacao_ids:
            conn.execute("""INSERT INTO obg_regime_obrigacoes (regime_id, obrigacao_id)
                            SELECT %s, id FROM obg_obrigacoes WHERE id = %s AND escritorio_id = %s
                            ON CONFLICT DO NOTHING""", (regime_id, oid, esc))
        conn.commit()


def listar_obrigacoes(esc: str, so_ativas: bool = False) -> list[dict]:
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute(f"""
            SELECT o.*, (SELECT string_agg(r.nome, ', ' ORDER BY r.nome) FROM obg_regime_obrigacoes x
                          JOIN obg_regimes r ON r.id = x.regime_id WHERE x.obrigacao_id = o.id) AS regimes
              FROM obg_obrigacoes o WHERE o.escritorio_id = %s {'AND o.ativa' if so_ativas else ''}
             ORDER BY o.nome""", (esc,)).fetchall()]


_CAMPOS_OBRIG = ("nome", "mininome", "departamento", "responsavel", "tipo", "prazos", "competencia_ref", "nao_util",
                 "sabado_util", "lembrar_dias", "multa", "envia_email", "palavras", "alternativas", "excluir",
                 "caminho", "mininome_arquivo", "comentario_padrao", "ativa", "tempo_previsto", "lembrar_uteis",
                 "exigir_robo", "alerta_guia")


_PADRAO_OBRIG = {"tipo": "O", "prazos": {}, "competencia_ref": "mes_anterior", "nao_util": "antecipar",
                 "sabado_util": False, "lembrar_dias": 5, "multa": False, "envia_email": True, "ativa": True,
                 "tempo_previsto": 0, "lembrar_uteis": False, "exigir_robo": False, "alerta_guia": True}


def salvar_obrigacao(esc: str, dados: dict, obrigacao_id: Optional[int] = None) -> int:
    if not (dados.get("nome") or "").strip():
        raise ErroGestao("Informe o nome da obrigação")
    for regra in (dados.get("prazos") or {}).values():
        if regra:
            calcular_prazo(regra, 2026, 1)  # valida
    dados = {**_PADRAO_OBRIG, **{k: v for k, v in dados.items() if v is not None or k not in _PADRAO_OBRIG}}
    vals = [Jsonb(dados.get(c) or {}) if c == "prazos" else dados.get(c) for c in _CAMPOS_OBRIG]
    with auth.conectar() as conn:
        try:
            if obrigacao_id:
                linha = conn.execute(
                    f"UPDATE obg_obrigacoes SET {', '.join(f'{c} = %s' for c in _CAMPOS_OBRIG)}, atualizado_em = now() "
                    "WHERE id = %s AND escritorio_id = %s RETURNING id", (*vals, obrigacao_id, esc)).fetchone()
            else:
                linha = conn.execute(
                    f"INSERT INTO obg_obrigacoes (escritorio_id, {', '.join(_CAMPOS_OBRIG)}) "
                    f"VALUES (%s, {', '.join(['%s'] * len(_CAMPOS_OBRIG))}) RETURNING id", (esc, *vals)).fetchone()
        except Exception as e:  # noqa: BLE001
            if "unique" in str(e).lower():
                raise ErroGestao("Já existe uma obrigação com esse nome") from None
            raise
        conn.commit()
    if not linha:
        raise ErroGestao("Obrigação não encontrada")
    return linha["id"]


def listar_empresas(esc: str) -> list[dict]:
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT e.*, r.nome AS regime,
                   (SELECT COUNT(*) FROM obg_contatos c WHERE c.empresa_id = e.id) AS qtd_contatos,
                   (SELECT string_agg(c.email, ', ') FROM obg_contatos c WHERE c.empresa_id = e.id
                     AND c.recebe AND COALESCE(c.email, '') <> '') AS emails
              FROM obg_empresas e LEFT JOIN obg_regimes r ON r.id = e.regime_id
             WHERE e.escritorio_id = %s ORDER BY e.razao""", (esc,)).fetchall()]


def obter_empresa(esc: str, empresa_id: int) -> Optional[dict]:
    with auth.conectar() as conn:
        e = conn.execute("""SELECT e.*, r.nome AS regime FROM obg_empresas e
                            LEFT JOIN obg_regimes r ON r.id = e.regime_id
                            WHERE e.id = %s AND e.escritorio_id = %s""", (empresa_id, esc)).fetchone()
        if not e:
            return None
        e = dict(e)
        e["contatos"] = [dict(c) for c in conn.execute(
            "SELECT * FROM obg_contatos WHERE empresa_id = %s ORDER BY id", (empresa_id,)).fetchall()]
        e["ajustes"] = {r["obrigacao_id"]: r["incluir"] for r in conn.execute(
            "SELECT * FROM obg_empresa_obrigacoes WHERE empresa_id = %s", (empresa_id,)).fetchall()}
    return e


CAMPOS_EMPRESA = ("codigo", "razao", "fantasia", "regime_id", "grupo", "cidade", "uf", "ativa", "observacao",
                  "endereco", "numero", "complemento", "cep", "bairro", "telefone", "website", "nire",
                  "insc_municipal", "insc_municipal_data", "ie_isenta", "inscricoes_estaduais", "outros_ids")


def _ies(lista) -> list[dict]:
    """Inscrições estaduais: [{ie, data (AAAA-MM-DD), uf}] sem linhas vazias."""
    saida = []
    for x in lista or []:
        ie = str(x.get("ie") or "").strip()
        if not ie:
            continue
        d = x.get("data")
        if isinstance(d, (date, datetime)):
            d = d.strftime("%Y-%m-%d")
        saida.append({"ie": ie[:30], "data": str(d or "")[:10] or None, "uf": str(x.get("uf") or "").strip().upper()[:2]})
    return saida


def salvar_empresa(esc: str, dados: dict, empresa_id: Optional[int] = None) -> int:
    cnpj = so_digitos(dados.get("cnpj"))
    if len(cnpj) not in (11, 14):
        raise ErroGestao("CNPJ/CPF inválido")
    if not (dados.get("razao") or "").strip():
        raise ErroGestao("Informe a razão social")
    campos = tuple(c for c in CAMPOS_EMPRESA if c in dados or c in ("codigo", "razao", "fantasia", "regime_id",
                                                                    "grupo", "cidade", "uf", "ativa", "observacao"))
    vals = [dados.get(c, True) if c == "ativa" else
            Jsonb(_ies(dados.get(c))) if c == "inscricoes_estaduais" else
            bool(dados.get(c)) if c == "ie_isenta" else dados.get(c) for c in campos]
    with auth.conectar() as conn:
        try:
            if empresa_id:
                linha = conn.execute(
                    f"UPDATE obg_empresas SET cnpj = %s, {', '.join(f'{c} = %s' for c in campos)}, "
                    "atualizado_em = now() WHERE id = %s AND escritorio_id = %s RETURNING id",
                    (cnpj, *vals, empresa_id, esc)).fetchone()
            else:
                linha = conn.execute(
                    f"INSERT INTO obg_empresas (escritorio_id, cnpj, {', '.join(campos)}) "
                    f"VALUES (%s, %s, {', '.join(['%s'] * len(campos))}) RETURNING id", (esc, cnpj, *vals)).fetchone()
        except Exception as e:  # noqa: BLE001
            if "unique" in str(e).lower():
                raise ErroGestao("Já existe uma empresa com esse CNPJ/CPF") from None
            raise
        if not linha:
            raise ErroGestao("Empresa não encontrada")
        eid = linha["id"]
        if "contatos" in dados:
            conn.execute("DELETE FROM obg_contatos WHERE empresa_id = %s", (eid,))
            for c in dados["contatos"]:
                if not (c.get("nome") or c.get("email")):
                    continue
                conn.execute("""INSERT INTO obg_contatos (empresa_id, nome, cargo, email, celular, departamentos,
                                recebe) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                             (eid, c.get("nome"), c.get("cargo"), (c.get("email") or "").strip() or None,
                              c.get("celular"), list(c.get("departamentos") or []), bool(c.get("recebe", True))))
        if "ajustes" in dados:
            conn.execute("DELETE FROM obg_empresa_obrigacoes WHERE empresa_id = %s", (eid,))
            for oid, incluir in dados["ajustes"].items():
                conn.execute("""INSERT INTO obg_empresa_obrigacoes (empresa_id, obrigacao_id, incluir)
                                SELECT %s, id, %s FROM obg_obrigacoes WHERE id = %s AND escritorio_id = %s""",
                             (eid, bool(incluir), oid, esc))
        conn.commit()
    return eid


def obrigacoes_da_empresa(conn, esc: str, empresa_ids: Optional[list[int]] = None) -> dict[int, list[dict]]:
    """{empresa_id: [obrigações ativas]} = regime + incluídas - excluídas."""
    filtro = "AND e.id = ANY(%s)" if empresa_ids is not None else ""
    params = [esc] + ([empresa_ids] if empresa_ids is not None else [])
    linhas = conn.execute(f"""
        WITH base AS (
            SELECT e.id AS empresa_id, x.obrigacao_id FROM obg_empresas e
              JOIN obg_regime_obrigacoes x ON x.regime_id = e.regime_id
             WHERE e.escritorio_id = %s AND e.ativa {filtro}
            UNION
            SELECT a.empresa_id, a.obrigacao_id FROM obg_empresa_obrigacoes a
              JOIN obg_empresas e ON e.id = a.empresa_id
             WHERE e.escritorio_id = %s AND e.ativa AND a.incluir {filtro}
        )
        SELECT b.empresa_id, o.* FROM base b JOIN obg_obrigacoes o ON o.id = b.obrigacao_id AND o.ativa
         WHERE NOT EXISTS (SELECT 1 FROM obg_empresa_obrigacoes a WHERE a.empresa_id = b.empresa_id
                            AND a.obrigacao_id = b.obrigacao_id AND NOT a.incluir)
    """, params + params).fetchall()
    saida: dict[int, list[dict]] = {}
    for l in linhas:
        saida.setdefault(l["empresa_id"], []).append(dict(l))
    return saida


def qtd_empresas_por_obrigacao(esc: str) -> dict[int, int]:
    """{obrigacao_id: quantas empresas ativas entregam}."""
    cont: dict[int, int] = {}
    with auth.conectar() as conn:
        for obs in obrigacoes_da_empresa(conn, esc).values():
            for o in obs:
                cont[o["id"]] = cont.get(o["id"], 0) + 1
    return cont


def empresas_da_obrigacao(esc: str, obrigacao_id: int) -> list[dict]:
    """Empresas ativas que entregam a obrigação, com a origem (regime ou avulsa)."""
    with auth.conectar() as conn:
        ids = [eid for eid, obs in obrigacoes_da_empresa(conn, esc).items()
               if any(o["id"] == obrigacao_id for o in obs)]
        if not ids:
            return []
        return [dict(r) for r in conn.execute("""
            SELECT e.id, e.codigo, e.razao, e.fantasia, e.cnpj, e.cidade, e.uf, r.nome AS regime,
                   EXISTS (SELECT 1 FROM obg_regime_obrigacoes x WHERE x.regime_id = e.regime_id
                            AND x.obrigacao_id = %s) AS do_regime
              FROM obg_empresas e LEFT JOIN obg_regimes r ON r.id = e.regime_id
             WHERE e.id = ANY(%s) ORDER BY e.razao""", (obrigacao_id, ids)).fetchall()]


def vincular_empresa(esc: str, obrigacao_id: int, empresa_id: int, entrega: bool) -> None:
    """Liga (entrega=True) ou tira a obrigação da empresa, respeitando o regime:
    se vem do regime, tirar grava a exclusão; se é avulsa, tirar apaga o ajuste."""
    with auth.conectar() as conn:
        e = conn.execute("""SELECT e.id, EXISTS (SELECT 1 FROM obg_regime_obrigacoes x WHERE x.regime_id = e.regime_id
                                   AND x.obrigacao_id = %s) AS do_regime
                              FROM obg_empresas e WHERE e.id = %s AND e.escritorio_id = %s""",
                         (obrigacao_id, empresa_id, esc)).fetchone()
        ok = conn.execute("SELECT 1 FROM obg_obrigacoes WHERE id = %s AND escritorio_id = %s",
                          (obrigacao_id, esc)).fetchone()
        if not e or not ok:
            raise ErroGestao("Empresa ou obrigação não encontrada")
        conn.execute("DELETE FROM obg_empresa_obrigacoes WHERE empresa_id = %s AND obrigacao_id = %s",
                     (empresa_id, obrigacao_id))
        if entrega != e["do_regime"]:
            conn.execute("INSERT INTO obg_empresa_obrigacoes (empresa_id, obrigacao_id, incluir) VALUES (%s,%s,%s)",
                         (empresa_id, obrigacao_id, entrega))
        conn.commit()


def obrigacoes_cadastro_empresa(esc: str, empresa_id: int, hoje: date) -> list[dict]:
    """Obrigações da empresa para a tela de cadastro (como no Acessórias):
    as do regime (ativa = não excluída) + as avulsas, com o departamento e a
    contagem das entregas: ok (no prazo), atraso (entregue depois ou vencida
    sem entrega), vencendo (pendente com prazo em até 5 dias), futuras."""
    with auth.conectar() as conn:
        linhas = conn.execute("""
            WITH regime AS (
                SELECT x.obrigacao_id FROM obg_empresas e
                  JOIN obg_regime_obrigacoes x ON x.regime_id = e.regime_id
                 WHERE e.id = %(e)s AND e.escritorio_id = %(esc)s
            ), ajuste AS (
                SELECT obrigacao_id, incluir FROM obg_empresa_obrigacoes WHERE empresa_id = %(e)s
            )
            SELECT o.id, o.nome, o.mininome, o.departamento, o.responsavel, o.ativa AS obrig_ativa,
                   COALESCE((SELECT x.tempo_previsto FROM obg_regime_obrigacoes x JOIN obg_empresas e
                              ON e.regime_id = x.regime_id WHERE e.id = %(e)s AND x.obrigacao_id = o.id),
                            o.tempo_previsto) AS tempo_previsto,
                   (o.id IN (SELECT obrigacao_id FROM regime)) AS do_regime,
                   COALESCE((SELECT incluir FROM ajuste a WHERE a.obrigacao_id = o.id), TRUE) AS ativa
              FROM obg_obrigacoes o
             WHERE o.escritorio_id = %(esc)s
               AND (o.id IN (SELECT obrigacao_id FROM regime)
                    OR o.id IN (SELECT obrigacao_id FROM ajuste WHERE incluir))
             ORDER BY o.departamento NULLS LAST, o.nome""", {"e": empresa_id, "esc": esc}).fetchall()
        cont = {}
        for r in conn.execute("SELECT obrigacao_id, status, prazo, entregue_em FROM obg_entregas "
                              "WHERE empresa_id = %s AND escritorio_id = %s", (empresa_id, esc)).fetchall():
            c = cont.setdefault(r["obrigacao_id"], {"ok": 0, "atraso": 0, "vencendo": 0, "futuras": 0})
            prazo = r["prazo"]
            if r["status"] == DISPENSADA:
                c["ok"] += 1
            elif r["status"] == ENTREGUE:
                atrasou = prazo and r["entregue_em"] and r["entregue_em"].astimezone(FUSO).date() > prazo
                c["atraso" if atrasou else "ok"] += 1
            elif prazo and prazo < hoje:
                c["atraso"] += 1
            elif prazo and prazo <= hoje + timedelta(days=5):
                c["vencendo"] += 1
            else:
                c["futuras"] += 1
    vazio = {"ok": 0, "atraso": 0, "vencendo": 0, "futuras": 0}
    return [{**dict(l), **cont.get(l["id"], vazio)} for l in linhas]


def consultar_cnpj(cnpj: str, _get=None) -> dict:
    """Dados públicos do CNPJ (BrasilAPI; se falhar, publica.cnpj.ws):
    razao, fantasia, cidade, uf, email, telefone, simples, mei, socios."""
    num = so_digitos(cnpj)
    if len(num) != 14 or not cnpj_valido(num):
        raise ErroGestao("CNPJ inválido")
    if _get is None:
        import requests
        _get = requests.get
    erros = []
    try:
        r = _get(f"https://brasilapi.com.br/api/cnpj/v1/{num}", timeout=15)
        if r.status_code == 200:
            d = r.json()
            tipo = (d.get("descricao_tipo_de_logradouro") or "").strip()
            return {"cnpj": num, "razao": (d.get("razao_social") or "").strip(),
                    "fantasia": (d.get("nome_fantasia") or "").strip(),
                    "endereco": f"{tipo} {(d.get('logradouro') or '').strip()}".strip(),
                    "numero": str(d.get("numero") or "").strip(), "complemento": (d.get("complemento") or "").strip(),
                    "cep": so_digitos(d.get("cep")), "bairro": (d.get("bairro") or "").strip(),
                    "inscricoes_estaduais": [],
                    "cidade": (d.get("municipio") or "").strip().title(), "uf": (d.get("uf") or "").strip(),
                    "email": (d.get("email") or "").strip().lower(),
                    "telefone": (d.get("ddd_telefone_1") or "").strip(),
                    "simples": bool(d.get("opcao_pelo_simples")), "mei": bool(d.get("opcao_pelo_mei")),
                    "situacao": (d.get("descricao_situacao_cadastral") or "").strip(),
                    "socios": [{"nome": (q.get("nome_socio") or "").strip(),
                                "cargo": (q.get("qualificacao_socio") or "").strip()}
                               for q in d.get("qsa") or [] if q.get("nome_socio")]}
        if r.status_code == 404:
            raise ErroGestao("CNPJ não encontrado na Receita")
        erros.append(f"BrasilAPI {r.status_code}")
    except ErroGestao:
        raise
    except Exception as e:  # noqa: BLE001
        erros.append(f"BrasilAPI {type(e).__name__}")
    try:
        r = _get(f"https://publica.cnpj.ws/cnpj/{num}", timeout=15)
        if r.status_code == 200:
            d = r.json()
            est = d.get("estabelecimento") or {}
            simples = d.get("simples") or {}
            return {"cnpj": num, "razao": (d.get("razao_social") or "").strip(),
                    "fantasia": (est.get("nome_fantasia") or "").strip(),
                    "endereco": f"{est.get('tipo_logradouro') or ''} {est.get('logradouro') or ''}".strip(),
                    "numero": str(est.get("numero") or "").strip(), "complemento": (est.get("complemento") or "").strip(),
                    "cep": so_digitos(est.get("cep")), "bairro": (est.get("bairro") or "").strip(),
                    "inscricoes_estaduais": [
                        {"ie": i.get("inscricao_estadual"), "data": None,
                         "uf": ((i.get("estado") or {}).get("sigla") or "")}
                        for i in est.get("inscricoes_estaduais") or [] if i.get("inscricao_estadual") and i.get("ativo")],
                    "cidade": ((est.get("cidade") or {}).get("nome") or "").strip().title(),
                    "uf": ((est.get("estado") or {}).get("sigla") or "").strip(),
                    "email": (est.get("email") or "").strip().lower(),
                    "telefone": f"{est.get('ddd1') or ''}{est.get('telefone1') or ''}",
                    "simples": simples.get("simples") == "Sim", "mei": simples.get("mei") == "Sim",
                    "situacao": (est.get("situacao_cadastral") or "").strip(),
                    "socios": [{"nome": (q.get("nome") or "").strip(),
                                "cargo": ((q.get("qualificacao_socio") or {}).get("descricao") or "").strip()}
                               for q in d.get("socios") or [] if q.get("nome")]}
        if r.status_code == 404:
            raise ErroGestao("CNPJ não encontrado na Receita")
        erros.append(f"cnpj.ws {r.status_code}")
    except ErroGestao:
        raise
    except Exception as e:  # noqa: BLE001
        erros.append(f"cnpj.ws {type(e).__name__}")
    raise ErroGestao("Não consegui consultar o CNPJ agora (" + ", ".join(erros) + "). Tente de novo em instantes.")


def regime_sugerido(dados: dict, regimes: list[dict]) -> Optional[int]:
    """MEI -> regime MEI; Simples -> o único regime 'Simples...' (se houver só um)."""
    nomes = {r["id"]: sem_acento(r["nome"]) for r in regimes}
    if dados.get("mei"):
        ids = [i for i, n in nomes.items() if "mei" in n.split() or n.startswith("mei")]
        return ids[0] if len(ids) == 1 else None
    if dados.get("simples"):
        ids = [i for i, n in nomes.items() if n.startswith("simples")]
        return ids[0] if len(ids) == 1 else None
    return None


def feriados_escritorio(conn, esc: str) -> set[date]:
    return {r["data"] for r in conn.execute("SELECT data FROM obg_feriados WHERE escritorio_id = %s",
                                            (esc,)).fetchall()}


def gerar_entregas(esc: str, ano: int, mes: int) -> int:
    """Cria (sem duplicar) as entregas com vencimento em mês/ano para cada
    empresa ativa × obrigação do regime dela. Devolve quantas criou."""
    criadas = 0
    with auth.conectar() as conn:
        extras = feriados_escritorio(conn, esc)
        for empresa_id, obs in obrigacoes_da_empresa(conn, esc).items():
            for o in obs:
                regra = (o.get("prazos") or {}).get(str(mes))
                prazo = calcular_prazo(regra, ano, mes, o["nao_util"], o["sabado_util"], extras)
                if not prazo:
                    continue
                comp = competencia_de(o["competencia_ref"], ano, mes)
                r = conn.execute("""INSERT INTO obg_entregas (escritorio_id, empresa_id, obrigacao_id, competencia,
                                    prazo) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                                 (esc, empresa_id, o["id"], comp, prazo))
                criadas += r.rowcount or 0
        conn.commit()
    return criadas


MESES_GERADOS_A_FRENTE = 1  # além do mês corrente


def garantir_entregas(esc: str, hoje: Optional[date] = None) -> int:
    """Geração automática: cria (sem duplicar) as entregas do mês corrente e
    do próximo. Chamada pelo laço da API e ao abrir a Lista de Entregas."""
    base = (hoje or datetime.now(FUSO).date()).replace(day=1)
    return sum(gerar_entregas(esc, m.year, m.month)
               for m in (somar_meses(base, i) for i in range(MESES_GERADOS_A_FRENTE + 1)))


def garantir_entregas_todos(hoje: Optional[date] = None) -> int:
    """Laço da API: gera as entregas do mês em todos os escritórios."""
    with auth.conectar() as conn:
        escs = [r["escritorio_id"] for r in conn.execute(
            "SELECT DISTINCT escritorio_id FROM obg_empresas WHERE ativa").fetchall()]
    total = 0
    for esc in escs:
        try:
            total += garantir_entregas(esc, hoje)
        except Exception as e:  # noqa: BLE001 - um escritório não derruba os outros
            log.warning("geração automática de entregas falhou (%s): %s", esc, e)
    return total


def buscar_entregas(esc: str, prazo_ini: Optional[date] = None, prazo_fim: Optional[date] = None,
                    comp_ini: Optional[date] = None, comp_fim: Optional[date] = None,
                    status: Optional[list[str]] = None, baixa_ini: Optional[date] = None,
                    baixa_fim: Optional[date] = None, empresa_id: Optional[int] = None) -> list[dict]:
    """Lista de Entregas com os filtros do Acessórias (todos opcionais)."""
    cond, par = ["t.escritorio_id = %s"], [esc]
    for campo, op, v in (("t.prazo", ">=", prazo_ini), ("t.prazo", "<=", prazo_fim),
                         ("t.competencia", ">=", comp_ini), ("t.competencia", "<=", comp_fim),
                         ("(t.entregue_em AT TIME ZONE 'America/Sao_Paulo')::date", ">=", baixa_ini),
                         ("(t.entregue_em AT TIME ZONE 'America/Sao_Paulo')::date", "<=", baixa_fim),
                         ("t.empresa_id", "=", empresa_id)):
        if v is not None:
            cond.append(f"{campo} {op} %s")
            par.append(v)
    if status:
        cond.append("t.status = ANY(%s)")
        par.append(list(status))
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute(f"""
            SELECT t.*, e.razao AS empresa, e.cnpj, e.codigo AS empresa_codigo, o.nome AS obrigacao,
                   o.departamento, o.responsavel, o.multa, o.exigir_robo, d.nome_arquivo
              FROM obg_entregas t JOIN obg_empresas e ON e.id = t.empresa_id
              JOIN obg_obrigacoes o ON o.id = t.obrigacao_id
              LEFT JOIN obg_documentos d ON d.id = t.documento_id
             WHERE {' AND '.join(cond)}
             ORDER BY t.prazo NULLS LAST, e.razao, o.nome""", par).fetchall()]


def listar_entregas(esc: str, ini: date, fim: date, status: Optional[list[str]] = None) -> list[dict]:
    filtro = "AND t.status = ANY(%s)" if status else ""
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute(f"""
            SELECT t.*, e.razao AS empresa, e.cnpj, e.codigo AS empresa_codigo, o.nome AS obrigacao,
                   o.departamento, o.responsavel, o.multa, o.exigir_robo, d.nome_arquivo
              FROM obg_entregas t JOIN obg_empresas e ON e.id = t.empresa_id
              JOIN obg_obrigacoes o ON o.id = t.obrigacao_id
              LEFT JOIN obg_documentos d ON d.id = t.documento_id
             WHERE t.escritorio_id = %s AND t.prazo BETWEEN %s AND %s {filtro}
             ORDER BY t.prazo, e.razao, o.nome""", [esc, ini, fim] + ([status] if status else [])).fetchall()]


def situacao_entrega(t: dict, hoje: date) -> str:
    if t["status"] == ENTREGUE:
        return "Entregue" + (" com atraso" if t.get("entregue_em") and t.get("prazo")
                             and t["entregue_em"].astimezone(FUSO).date() > t["prazo"] else "")
    if t["status"] == DISPENSADA:
        return "Dispensada"
    if t.get("prazo") and t["prazo"] < hoje:
        return "Atrasada"
    return "Pendente"


def dar_baixa(esc: str, entrega_id: int, usuario: str, protocolo: str = "", comentario: str = "",
              documento_id: Optional[int] = None, email_para: str = "", conn=None) -> None:
    def _f(c):
        r = c.execute("""UPDATE obg_entregas SET status = 'entregue', entregue_em = now(), entregue_por = %s,
                         protocolo = COALESCE(NULLIF(%s, ''), protocolo), comentario = COALESCE(NULLIF(%s, ''),
                         comentario), documento_id = COALESCE(%s, documento_id),
                         email_para = COALESCE(NULLIF(%s, ''), email_para),
                         email_enviado_em = CASE WHEN %s <> '' THEN now() ELSE email_enviado_em END
                         WHERE id = %s AND escritorio_id = %s""",
                      (usuario, protocolo, comentario, documento_id, email_para, email_para, entrega_id, esc))
        if not r.rowcount:
            raise ErroGestao("Entrega não encontrada")
    if conn is not None:
        _f(conn)
        return
    with auth.conectar() as c:
        _f(c)
        c.commit()


def dispensar(esc: str, entrega_id: int, usuario: str, justificativa: str) -> None:
    if not (justificativa or "").strip():
        raise ErroGestao("Informe a justificativa")
    with auth.conectar() as conn:
        conn.execute("""UPDATE obg_entregas SET status = 'dispensada', justificativa = %s, entregue_por = %s,
                        entregue_em = now() WHERE id = %s AND escritorio_id = %s""",
                     (justificativa, usuario, entrega_id, esc))
        conn.commit()


def baixar_em_lote(esc: str, ids: list[int], usuario: str, justificativa: str, dispensar: bool = False) -> dict:
    """Dá baixa (ou dispensa) em várias entregas com uma só justificativa.
    Só mexe nas que ainda estão pendentes; na baixa, pula as obrigações que
    exigem o documento. Devolve {feitas, exigem_documento}."""
    justificativa = (justificativa or "").strip()
    if not justificativa:
        raise ErroGestao("Informe a justificativa")
    ids = [int(i) for i in ids]
    if not ids:
        raise ErroGestao("Selecione ao menos uma entrega")
    with auth.conectar() as conn:
        exigem = 0 if dispensar else conn.execute("""
            SELECT COUNT(*) AS n FROM obg_entregas t JOIN obg_obrigacoes o ON o.id = t.obrigacao_id
             WHERE t.escritorio_id = %s AND t.id = ANY(%s) AND t.status = 'pendente' AND o.exigir_robo""",
                                                  (esc, ids)).fetchone()["n"]
        feitas = conn.execute("""
            UPDATE obg_entregas t SET status = %s, justificativa = %s, entregue_por = %s, entregue_em = now()
              FROM obg_obrigacoes o
             WHERE o.id = t.obrigacao_id AND t.escritorio_id = %s AND t.id = ANY(%s) AND t.status = 'pendente'
               AND (%s OR o.exigir_robo IS NOT TRUE)""",
                              (DISPENSADA if dispensar else ENTREGUE, justificativa, usuario, esc, ids,
                               dispensar)).rowcount
        conn.commit()
    return {"feitas": feitas, "exigem_documento": exigem}


def reabrir(esc: str, entrega_id: int) -> None:
    with auth.conectar() as conn:
        conn.execute("""UPDATE obg_entregas SET status = 'pendente', entregue_em = NULL, entregue_por = NULL
                        WHERE id = %s AND escritorio_id = %s""", (entrega_id, esc))
        conn.commit()


# ---------------------------------------------------------------- importação do Acessórias

def _candidatas(p: date) -> set[str]:
    """Regras de prazo que dão exatamente a data p."""
    cand = set()
    if p == calcular_prazo("ult", p.year, p.month):
        cand.add("ult")
    for n in range(1, 21):
        if calcular_prazo(f"du:{n}", p.year, p.month) == p:
            cand.add(f"du:{n}")
            break
    for n in range(p.day, min(p.day + 5, 32)):
        if calcular_prazo(f"dia:{n}", p.year, p.month, "antecipar") == p:
            cand.add(f"dia:{n}")
    return cand


def _melhor(votos: dict[str, int]) -> str:
    # "todo dia N" ganha empate e, entre eles, o maior N (o dia antecipado é o que cai no fim de semana)
    return max(votos, key=lambda c: (votos[c], c.startswith("dia"), int(c.split(":")[1]) if ":" in c else 0))


def _deduzir_regra(prazos: list[date], geral: Optional[str] = None) -> str:
    """Regra de prazo de um mês; a regra mais comum da obrigação (geral)
    vale se servir para as datas deste mês."""
    if not prazos:
        return ""
    if geral and all(geral in _candidatas(p) for p in prazos):
        return geral
    votos: dict[str, int] = {}
    for p in prazos:
        for c in _candidatas(p):
            votos[c] = votos.get(c, 0) + 1
    return _melhor(votos) if votos else ""


def deduzir_obrigacoes(entregas: list[dict]) -> list[dict]:
    """Definições de obrigações a partir das entregas copiadas do Acessórias
    (obr_entregas): departamento, responsável, multa, prazo por mês e
    competência de referência."""
    grupos: dict[str, list[dict]] = {}
    for e in entregas:
        if e.get("tipo") not in (None, "", "O") or not e.get("nome"):
            continue
        grupos.setdefault(e["nome"].strip(), []).append(e)
    saida = []
    for nome, ents in grupos.items():
        por_mes: dict[int, list[date]] = {}
        refs: dict[str, int] = {}
        for e in ents:
            if not e.get("prazo"):
                continue
            por_mes.setdefault(e["prazo"].month, []).append(e["prazo"])
            comp = _ler_competencia(e.get("competencia"))
            if comp:
                dif = (e["prazo"].year * 12 + e["prazo"].month) - (comp.year * 12 + comp.month)
                ref = {0: "mesmo_mes", 1: "mes_anterior", 2: "dois_meses_antes"}.get(dif)
                if ref is None and comp.month == 12 and comp.year == e["prazo"].year - 1:
                    ref = "ano_anterior"
                if ref:
                    refs[ref] = refs.get(ref, 0) + 1

        def mais(campo):
            cont: dict = {}
            for e in ents:
                if e.get(campo):
                    cont[e[campo]] = cont.get(e[campo], 0) + 1
            return max(cont, key=cont.get) if cont else None
        votos: dict[str, int] = {}
        for ps in por_mes.values():
            for p in ps:
                for c in _candidatas(p):
                    votos[c] = votos.get(c, 0) + 1
        geral = _melhor(votos) if votos else None
        saida.append({
            "nome": nome, "departamento": mais("departamento_nome") or "", "responsavel": mais("resp_prazo") or "",
            "multa": any(e.get("multa") for e in ents),
            "prazos": {str(m): _deduzir_regra(ps, geral) for m, ps in por_mes.items()},
            "competencia_ref": max(refs, key=refs.get) if refs else "mes_anterior",
            "cnpjs": sorted({e["cnpj"] for e in ents if e.get("cnpj")}),
        })
    return saida


def _ler_competencia(v) -> Optional[date]:
    t = str(v or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})", t) or None
    if m:
        return date(int(m.group(1)), int(m.group(2)), 1)
    m = re.match(r"^(\d{1,2})/(\d{4})", t)
    if m:
        return date(int(m.group(2)), int(m.group(1)), 1)
    return None


def importar_acessorias(esc: str, conector=None, progresso=None) -> dict:
    """Traz do Acessórias: empresas (com regime e contatos), obrigações
    (deduzidas das entregas já sincronizadas) e a lista de obrigações de
    cada regime (as que estão ativas na maioria das empresas do regime;
    as demais entram como avulsas na empresa). Não apaga nada do Hub e não
    sobrescreve layout/caminho já preenchidos."""
    import obrigacoes as ob_acess
    conector = conector or ob_acess.ConectorAcessorias(ob_acess.token(esc))
    avisar = progresso or (lambda _t: None)
    cont = {"empresas": 0, "contatos": 0, "obrigacoes": 0, "regimes": 0}

    avisar("Lendo empresas e contatos do Acessórias...")
    empresas = list(conector._paginas("companies/ListAll/", {"contacts": True, "obligations": True}))

    with auth.conectar() as conn:
        entregas = [dict(r) for r in conn.execute(
            "SELECT nome, tipo, departamento_nome, resp_prazo, multa, prazo, competencia, cnpj FROM obr_entregas "
            "WHERE escritorio_id = %s", (esc,)).fetchall()]
    defs = deduzir_obrigacoes(entregas)

    with auth.conectar() as conn:
        avisar(f"Gravando {len(defs)} obrigações...")
        ids_obrig: dict[str, int] = {}
        for d in defs:
            linha = conn.execute("""
                INSERT INTO obg_obrigacoes (escritorio_id, nome, departamento, responsavel, multa, prazos,
                                            competencia_ref, origem)
                VALUES (%s,%s,%s,%s,%s,%s,%s,'acessorias')
                ON CONFLICT (escritorio_id, nome) DO UPDATE SET
                    departamento = COALESCE(NULLIF(obg_obrigacoes.departamento, ''), EXCLUDED.departamento),
                    responsavel = COALESCE(NULLIF(obg_obrigacoes.responsavel, ''), EXCLUDED.responsavel)
                RETURNING id""", (esc, d["nome"], d["departamento"], d["responsavel"], d["multa"],
                                  Jsonb(d["prazos"]), d["competencia_ref"])).fetchone()
            ids_obrig[sem_acento(d["nome"])] = linha["id"]
            cont["obrigacoes"] += 1

        avisar(f"Gravando {len(empresas)} empresas...")
        ativas_por_empresa: dict[int, set[int]] = {}
        regime_de: dict[int, int] = {}
        for e in empresas:
            cnpj = so_digitos(e.get("Identificador"))
            if len(cnpj) not in (11, 14):
                continue
            regime_id = garantir_regime(conn, esc, ob_acess.sem_html(e.get("Regime")) or "Indefinido")
            linha = conn.execute("""
                INSERT INTO obg_empresas (escritorio_id, codigo, cnpj, razao, fantasia, regime_id, grupo, uf, ativa,
                                          origem)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'acessorias')
                ON CONFLICT (escritorio_id, cnpj) DO UPDATE SET razao = EXCLUDED.razao,
                    fantasia = EXCLUDED.fantasia, regime_id = COALESCE(obg_empresas.regime_id, EXCLUDED.regime_id),
                    codigo = COALESCE(obg_empresas.codigo, EXCLUDED.codigo), ativa = EXCLUDED.ativa,
                    atualizado_em = now()
                RETURNING id, (xmax = 0) AS nova""",
                (esc, str(e.get("ID") or "") or None, cnpj, ob_acess.sem_html(e.get("Razao")) or cnpj,
                 ob_acess.sem_html(e.get("Fantasia")) or None, regime_id,
                 ob_acess.sem_html(e.get("GrupoDeEmpresas")) or None, e.get("UF") or None,
                 str(e.get("Status") or "A").strip().upper()[:1] != "I")).fetchone()
            eid = linha["id"]
            regime_de[eid] = regime_id
            cont["empresas"] += 1
            contatos = [c for c in (e.get("ContatosNaEmpresa") or []) if isinstance(c, dict)]
            if contatos and not conn.execute("SELECT 1 FROM obg_contatos WHERE empresa_id = %s LIMIT 1",
                                             (eid,)).fetchone():
                for c in contatos:
                    email = (c.get("E-mail") or c.get("Email") or "").strip()
                    if not (c.get("Nome") or email):
                        continue
                    conn.execute("INSERT INTO obg_contatos (empresa_id, nome, email, celular) VALUES (%s,%s,%s,%s)",
                                 (eid, c.get("Nome"), email or None, c.get("Celular")))
                    cont["contatos"] += 1
            ativas = set()
            for o in e.get("Obrigacoes") or []:
                if not isinstance(o, dict) or "inativa" in sem_acento(o.get("Status")):
                    continue
                oid = ids_obrig.get(sem_acento(ob_acess.sem_html(o.get("Nome"))))
                if oid:
                    ativas.add(oid)
            ativas_por_empresa[eid] = ativas

        avisar("Montando as obrigações de cada regime...")
        por_regime: dict[int, list[int]] = {}
        for eid, rid in regime_de.items():
            por_regime.setdefault(rid, []).append(eid)
        for rid, eids in por_regime.items():
            cont_ob: dict[int, int] = {}
            for eid in eids:
                for oid in ativas_por_empresa.get(eid, ()):
                    cont_ob[oid] = cont_ob.get(oid, 0) + 1
            do_regime = {oid for oid, n in cont_ob.items() if n * 2 >= len(eids)}
            ja = {r["obrigacao_id"] for r in conn.execute(
                "SELECT obrigacao_id FROM obg_regime_obrigacoes WHERE regime_id = %s", (rid,)).fetchall()}
            if not ja:  # não mexe em regime já configurado no Hub
                for oid in do_regime:
                    conn.execute("INSERT INTO obg_regime_obrigacoes VALUES (%s,%s) ON CONFLICT DO NOTHING",
                                 (rid, oid))
                ja = do_regime
                cont["regimes"] += 1
            for eid in eids:
                if conn.execute("SELECT 1 FROM obg_empresa_obrigacoes WHERE empresa_id = %s LIMIT 1",
                                (eid,)).fetchone():
                    continue
                ativas = ativas_por_empresa.get(eid, set())
                if not ativas:
                    continue
                for oid in ativas - ja:
                    conn.execute("INSERT INTO obg_empresa_obrigacoes VALUES (%s,%s,TRUE)", (eid, oid))
                for oid in ja - ativas:
                    conn.execute("INSERT INTO obg_empresa_obrigacoes VALUES (%s,%s,FALSE)", (eid, oid))
        conn.commit()
    return cont


# ---------------------------------------------------------------- base de conhecimento
# Cada item é um "tipo de documento" (como a Base de conhecimento do
# Acessórias): uma descrição, a obrigação a que ele corresponde e as palavras
# que reconhecem o PDF. Serve de layout extra e de contexto para a IA.

_SEM_DEMANDA = {"cria", "ignora"}
_SIM_NAO = {"sim", "nao"}


def palavras_da_descricao(descricao: str) -> str:
    """'[BALANCETE] Balancete (Fiscal - Questor)' -> 'Balancete'."""
    t = re.sub(r"\[[^\]]*\]", " ", descricao or "")
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -")
    return t or (descricao or "").strip()


def _item_base(desc, ob, env, cop, reenv, sem) -> dict:
    return {"descricao": desc.strip()[:500], "obrigacao_nome": ob.strip()[:300], "envia_email": env.strip()[:40],
            "copia_local": sem_acento(cop).strip() == "sim", "reenviar": reenv.strip()[:60],
            "sem_demanda": sem.strip()[:20], "palavras": palavras_da_descricao(desc)}


def ler_base_acessorias(texto: str) -> list[dict]:
    """Lê a lista da Base de conhecimento do Acessórias (texto copiado da
    página, ou planilha colada com colunas separadas por tab): descrição,
    obrigação, envia e-mail, cópia local, ao reenviar, sem demanda."""
    saida, vistos = [], set()

    def add(item):
        k = (sem_acento(item["descricao"]), sem_acento(item["obrigacao_nome"]))
        if item["descricao"] and item["obrigacao_nome"] and k not in vistos:
            vistos.add(k)
            saida.append(item)

    linhas = [l.strip() for l in (texto or "").replace("\r", "").split("\n")]
    for l in linhas:  # planilha colada
        partes = [x.strip() for x in l.split("\t")]
        partes = [x for x in partes if x] if len(partes) >= 6 else []
        if len(partes) >= 6 and sem_acento(partes[-1]) in _SEM_DEMANDA:
            add(_item_base(*partes[-6:]))
    if saida:
        return saida
    for i, l in enumerate(linhas):  # texto da página: pula o filtro e o cabeçalho
        if sem_acento(l) == "sem demanda":
            linhas = linhas[i + 1:]
            break
    # cada registro: descrição, uma ou mais obrigações, envia, cópia, ao reenviar, sem demanda
    L = [l for l in linhas if l]
    ini = 0
    for k in range(4, len(L)):
        if not (sem_acento(L[k]) in _SEM_DEMANDA and sem_acento(L[k - 2]) in _SIM_NAO and k - 3 > ini):
            continue
        if k + 1 < len(L) and sem_acento(L[k + 1]) in _SEM_DEMANDA and sem_acento(L[k - 1]) in _SIM_NAO:
            continue  # aqui é o "Ao reenviar: Ignora"; o registro acaba na próxima linha
        desc, obs = L[ini], L[ini + 1:k - 3]
        for ob in obs:
            add(_item_base(desc, ob, L[k - 3], L[k - 2], L[k - 1], L[k]))
        ini = k + 1
    return saida


def _mapa_obrigacoes(conn, esc: str) -> dict[str, int]:
    mapa = {}
    for r in conn.execute("SELECT id, nome, mininome FROM obg_obrigacoes WHERE escritorio_id = %s ORDER BY ativa, id",
                          (esc,)).fetchall():
        for n in (r["mininome"], r["nome"]):
            if n:
                mapa[sem_acento(n).strip()] = r["id"]
    return mapa


def importar_base_conhecimento(esc: str, texto: str) -> dict:
    """Grava os itens lidos (atualiza os que já existem, sem mexer nas
    palavras que o escritório ajustou) e liga cada um à obrigação de mesmo
    nome no Hub."""
    itens = ler_base_acessorias(texto)
    if not itens:
        raise ErroGestao("Não achei itens da base de conhecimento nesse texto. Abra a Base de conhecimento no "
                         "Acessórias, filtre 'Com alguma obrigação correspondente', mostre todos os registros, "
                         "copie a página inteira (Ctrl+A, Ctrl+C) e cole aqui.")
    novos = atualizados = ligados = 0
    sem_ob: set[str] = set()
    with auth.conectar() as conn:
        mapa = _mapa_obrigacoes(conn, esc)
        for it in itens:
            oid = mapa.get(sem_acento(it["obrigacao_nome"]).strip())
            if oid:
                ligados += 1
            else:
                sem_ob.add(it["obrigacao_nome"])
            r = conn.execute("""
                INSERT INTO obg_base_conhecimento (escritorio_id, descricao, obrigacao_id, obrigacao_nome, palavras,
                    envia_email, copia_local, reenviar, sem_demanda, origem)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'acessorias')
                ON CONFLICT (escritorio_id, descricao, obrigacao_nome) DO UPDATE SET
                    obrigacao_id = COALESCE(EXCLUDED.obrigacao_id, obg_base_conhecimento.obrigacao_id),
                    envia_email = EXCLUDED.envia_email, copia_local = EXCLUDED.copia_local,
                    reenviar = EXCLUDED.reenviar, sem_demanda = EXCLUDED.sem_demanda, atualizado_em = now()
                RETURNING (xmax = 0) AS novo""",
                (esc, it["descricao"], oid, it["obrigacao_nome"], it["palavras"], it["envia_email"],
                 it["copia_local"], it["reenviar"], it["sem_demanda"])).fetchone()
            if r["novo"]:
                novos += 1
            else:
                atualizados += 1
        conn.commit()
    return {"lidos": len(itens), "novos": novos, "atualizados": atualizados, "ligados": ligados,
            "sem_obrigacao": sorted(sem_ob)}


def religar_base(esc: str) -> int:
    """Liga à obrigação de mesmo nome os itens que ainda estão sem vínculo
    (útil depois de cadastrar obrigações)."""
    n = 0
    with auth.conectar() as conn:
        mapa = _mapa_obrigacoes(conn, esc)
        for r in conn.execute("SELECT id, obrigacao_nome FROM obg_base_conhecimento WHERE escritorio_id = %s "
                              "AND obrigacao_id IS NULL", (esc,)).fetchall():
            oid = mapa.get(sem_acento(r["obrigacao_nome"]).strip())
            if oid:
                conn.execute("UPDATE obg_base_conhecimento SET obrigacao_id = %s WHERE id = %s", (oid, r["id"]))
                n += 1
        conn.commit()
    return n


def listar_base(esc: str) -> list[dict]:
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT b.*, o.nome AS obrigacao, o.departamento FROM obg_base_conhecimento b
            LEFT JOIN obg_obrigacoes o ON o.id = b.obrigacao_id
            WHERE b.escritorio_id = %s ORDER BY b.descricao""", (esc,)).fetchall()]


def salvar_item_base(esc: str, dados: dict, item_id: Optional[int] = None) -> int:
    desc = (dados.get("descricao") or "").strip()
    if not desc:
        raise ErroGestao("Informe a descrição do documento")
    palavras = (dados.get("palavras") or "").strip() or palavras_da_descricao(desc)
    oid = dados.get("obrigacao_id") or None
    with auth.conectar() as conn:
        nome_ob = (conn.execute("SELECT nome FROM obg_obrigacoes WHERE id = %s AND escritorio_id = %s",
                                (oid, esc)).fetchone() or {}).get("nome") if oid else None
        vals = (desc[:500], oid, nome_ob, palavras, bool(dados.get("ativo", True)))
        try:
            if item_id:
                conn.execute("""UPDATE obg_base_conhecimento SET descricao = %s, obrigacao_id = %s,
                                obrigacao_nome = COALESCE(%s, obrigacao_nome), palavras = %s, ativo = %s,
                                atualizado_em = now() WHERE id = %s AND escritorio_id = %s""",
                             (*vals, item_id, esc))
            else:
                item_id = conn.execute("""INSERT INTO obg_base_conhecimento (escritorio_id, descricao, obrigacao_id,
                                          obrigacao_nome, palavras, ativo) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                                       (esc, *vals)).fetchone()["id"]
            conn.commit()
        except Exception as e:  # noqa: BLE001
            if "unique" in str(e).lower() or "duplicate" in str(e).lower():
                raise ErroGestao("Esse documento já está ligado a essa obrigação") from e
            raise
    return item_id


def excluir_item_base(esc: str, item_id: int) -> None:
    with auth.conectar() as conn:
        conn.execute("DELETE FROM obg_base_conhecimento WHERE id = %s AND escritorio_id = %s", (item_id, esc))
        conn.commit()


def _base_por_obrigacao(conn, esc: str) -> dict[int, list[dict]]:
    saida: dict[int, list[dict]] = {}
    for r in conn.execute("""SELECT id, descricao, obrigacao_id, palavras FROM obg_base_conhecimento
                             WHERE escritorio_id = %s AND ativo AND obrigacao_id IS NOT NULL""", (esc,)).fetchall():
        saida.setdefault(r["obrigacao_id"], []).append(dict(r))
    return saida


def identificar_pela_base(texto: str, nome_arquivo: str, empresas: list[dict], obrigacoes_por_empresa: dict,
                          pendentes: list[dict], base: dict) -> dict:
    """Como identificar(), mas usando as palavras de cada documento da base
    de conhecimento como layout da obrigação a que ele está ligado."""
    obs2 = {}
    for eid, lista in obrigacoes_por_empresa.items():
        obs2[eid] = [{**o, "palavras": b["palavras"], "alternativas": "", "excluir": o.get("excluir") or "",
                      "_base": b["descricao"]}
                     for o in lista for b in base.get(o["id"], []) if (b.get("palavras") or "").strip()]
    res = identificar(texto, nome_arquivo, empresas, obs2, pendentes)
    if res.get("obrigacao_id"):
        norm = sem_acento(f"{nome_arquivo}\n{texto or ''}")
        docs = [o for o in obs2.get(res["empresa_id"], []) if o["id"] == res["obrigacao_id"]
                and pontuar_layout(norm, o)]
        docs.sort(key=lambda o: -pontuar_layout(norm, o))
        res["base"] = docs[0]["_base"] if docs else None
        if res.get("ok"):
            res["motivo"] = f"Identificado pela base de conhecimento ({res['base']})"
    return res


def _base_que_bate(texto: str, nome: str, base: dict, oid) -> Optional[str]:
    norm = sem_acento(f"{nome}\n{texto or ''}")
    melhor = sorted(((pontuar_layout(norm, {"palavras": b["palavras"]}), b["descricao"])
                     for b in base.get(oid, []) if b.get("palavras")), reverse=True)
    return melhor[0][1] if melhor and melhor[0][0] else None


# ---------------------------------------------------------------- PDF modelo da obrigação

_TIPOS_DOC = ("comprovante", "guia", "documento de arrecadacao", "declaracao", "recibo", "extrato", "certidao",
              "darf", "das ", "dae", "relatorio", "demonstrativo", "balancete", "balanco", "folha", "holerite",
              "nota fiscal", "situacao cadastral", "protocolo", "notificacao", "aviso", "termo",
              "contrato", "alvara", "licenca", "parcelamento", "resumo", "livro", "apuracao", "fgts", "previdencia")


def sugerir_layout(texto: str, nome_arquivo: str = "") -> dict:
    """Do PDF modelo tira o título do documento (o que identifica o TIPO,
    não a empresa) para usar como 'Precisa ter TODAS'.
    Devolve {titulo, palavras}."""
    linhas = []
    for l in (texto or "").splitlines()[:40]:
        l = re.sub(r"\s+", " ", l).strip(" -:|")
        letras = sum(ch.isalpha() for ch in l)
        if 8 <= len(l) <= 90 and letras >= 0.7 * len(l.replace(" ", "")) and not re.search(r"\d{3,}", l):
            linhas.append(l)
    tipo = [l for l in linhas if any(t in sem_acento(l) + " " for t in _TIPOS_DOC)]
    escolha = tipo[:1] or linhas[:1]
    if not escolha and nome_arquivo:
        escolha = [re.sub(r"[_\-]+", " ", nome_arquivo.rsplit(".", 1)[0]).strip()]
    return {"titulo": escolha[0] if escolha else "", "palavras": "\n".join(sem_acento(l) for l in escolha)}


def salvar_layout(esc: str, obrigacao_id: int, palavras: str) -> None:
    with auth.conectar() as conn:
        conn.execute("UPDATE obg_obrigacoes SET palavras = %s, atualizado_em = now() WHERE id = %s "
                     "AND escritorio_id = %s", (palavras or None, obrigacao_id, esc))
        conn.commit()


def vincular_pdf_modelo(esc: str, obrigacao_id: int, nome_arquivo: str, palavras: str, titulo: str) -> int:
    """Guarda o PDF modelo na base de conhecimento, ligado à obrigação."""
    desc = f"[MODELO] {titulo or nome_arquivo} ({nome_arquivo})"[:500]
    with auth.conectar() as conn:
        nome_ob = (conn.execute("SELECT nome FROM obg_obrigacoes WHERE id = %s AND escritorio_id = %s",
                                (obrigacao_id, esc)).fetchone() or {}).get("nome")
        if not nome_ob:
            raise ErroGestao("Salve a obrigação antes de vincular o PDF")
        r = conn.execute("""
            INSERT INTO obg_base_conhecimento (escritorio_id, descricao, obrigacao_id, obrigacao_nome, palavras, origem)
            VALUES (%s,%s,%s,%s,%s,'modelo')
            ON CONFLICT (escritorio_id, descricao, obrigacao_nome) DO UPDATE SET palavras = EXCLUDED.palavras,
                obrigacao_id = EXCLUDED.obrigacao_id, ativo = TRUE, atualizado_em = now()
            RETURNING id""", (esc, desc, obrigacao_id, nome_ob, palavras)).fetchone()
        conn.commit()
    return r["id"]


# ---------------------------------------------------------------- IA

MODELO_IA = "claude-opus-5-5"

_ESQUEMA_IA = {
    "type": "object",
    "properties": {
        "cnpj": {"type": "string", "description": "CNPJ/CPF (só números) da empresa CLIENTE a quem o documento "
                                                  "pertence, escolhido da lista; vazio se não souber"},
        "obrigacao_id": {"type": "integer", "description": "id da obrigação da lista; 0 se não souber"},
        "competencia": {"type": "string", "description": "competência MM/AAAA; vazio se não souber"},
        "confianca": {"type": "string", "enum": ["alta", "media", "baixa"]},
        "motivo": {"type": "string"},
    },
    "required": ["cnpj", "obrigacao_id", "competencia", "confianca", "motivo"],
    "additionalProperties": False,
}


def identificar_com_ia(chave: str, texto: str, nome_arquivo: str, candidatos: list[dict], obrigacoes: list[dict],
                       base: Optional[dict] = None, _cliente=None) -> Optional[dict]:
    """Pede à Claude a empresa, obrigação e competência. Só devolve com
    confiança alta (o resto vai para conferência)."""
    import anthropic
    cliente = _cliente or anthropic.Anthropic(api_key=chave, timeout=90, max_retries=2)
    lista_emp = "\n".join(f"- {formatar_cnpj(c['cnpj'])} | {c['razao']} | regime: {c.get('regime') or '-'}"
                          for c in candidatos[:60])
    base = base or {}

    def _docs(oid):
        ds = [b["descricao"] for b in base.get(oid, [])][:8]
        return f" — documentos desta obrigação na base de conhecimento: {'; '.join(ds)}" if ds else ""

    lista_ob = "\n".join(f"- id {o['id']}: {o['nome']} (depto {o.get('departamento') or '-'}){_docs(o['id'])}"
                         for o in obrigacoes[:300])
    prompt = (
        "Você identifica documentos fiscais/trabalhistas de um escritório de contabilidade (guias como DARF, DAS, "
        "DAE, FGTS, recibos, declarações, folha). Diga a qual empresa cliente, obrigação e competência este PDF "
        "pertence. Use só empresas e obrigações das listas. A obrigação precisa ser do regime da empresa. Se o "
        "documento trouxer o CNPJ do escritório de contabilidade, ignore-o: queremos o cliente. Na dúvida, "
        "confiança baixa. Quando a obrigação traz os documentos da base de conhecimento do escritório, compare a "
        "descrição deles (tipo do documento e sistema que o gera) com o PDF.\n\n"
        f"Empresas candidatas:\n{lista_emp or '(nenhuma: procure pelo nome)'}\n\nObrigações possíveis:\n{lista_ob}\n\n"
        f"Nome do arquivo: {nome_arquivo}\n\nTexto do PDF:\n{(texto or '')[:20000]}")
    resp = cliente.messages.create(
        model=MODELO_IA, max_tokens=4000, output_config={"effort": "low", "format": {
            "type": "json_schema", "schema": _ESQUEMA_IA}},
        messages=[{"role": "user", "content": prompt}])
    if resp.stop_reason == "refusal":
        return None
    txt = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        dados = json.loads(txt)
    except ValueError:
        return None
    return dados if dados.get("confianca") == "alta" else {**dados, "_baixa": True}


def _chave_ia(esc: str) -> str:
    try:
        import admissoes_canais
        info = admissoes_canais.leitura_do_agente(esc)
        return info.get("chave", "") if info.get("leitura") == admissoes_canais.CLAUDE else ""
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------- processamento de documento

def receber_documento(esc: str, nome_arquivo: str, conteudo: bytes, usuario: str, origem: str = "agente",
                      caminho_origem: str = "", _ia=None, _smtp=None) -> dict:
    """Entrada do robô e do upload manual. Grava, identifica, envia e dá
    baixa. Devolve {id, status, motivo, destino, empresa, obrigacao, competencia}."""
    if not conteudo or conteudo[:4] != b"%PDF":
        raise ErroGestao("O arquivo não é um PDF")
    if len(conteudo) > 30 * 1024 * 1024:
        raise ErroGestao("PDF maior que 30 MB")
    sha = hashlib.sha256(conteudo).hexdigest()
    with auth.conectar() as conn:
        dup = conn.execute("""SELECT id, status, destino FROM obg_documentos WHERE escritorio_id = %s AND sha256 = %s
                              AND status IN ('enviado', 'baixado') ORDER BY id LIMIT 1""", (esc, sha)).fetchone()
    if dup:
        return {"id": dup["id"], "status": DOC_DUPLICADO, "motivo": "Este arquivo já foi enviado antes",
                "destino": dup["destino"]}
    texto = extrair_texto_pdf(conteudo)
    with auth.conectar() as conn:
        doc_id = conn.execute("""
            INSERT INTO obg_documentos (escritorio_id, nome_arquivo, caminho_origem, sha256, tamanho, conteudo, texto,
                                        origem, enviado_por, status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'conferir') RETURNING id""",
            (esc, nome_arquivo[:300], caminho_origem[:500] or None, sha, len(conteudo), conteudo, texto[:200000],
             origem, usuario)).fetchone()["id"]
        conn.commit()
    return processar_documento(esc, doc_id, usuario, _ia=_ia, _smtp=_smtp)


def _contexto(conn, esc: str) -> tuple[list[dict], dict, list[dict]]:
    empresas = [dict(r) for r in conn.execute(
        """SELECT e.id, e.cnpj, e.razao, e.fantasia, e.codigo, r.nome AS regime FROM obg_empresas e
           LEFT JOIN obg_regimes r ON r.id = e.regime_id WHERE e.escritorio_id = %s AND e.ativa""",
        (esc,)).fetchall()]
    obs = obrigacoes_da_empresa(conn, esc)
    pend = [dict(r) for r in conn.execute(
        "SELECT id, empresa_id, obrigacao_id, competencia, prazo FROM obg_entregas WHERE escritorio_id = %s "
        "AND status = 'pendente'", (esc,)).fetchall()]
    return empresas, obs, pend


def processar_documento(esc: str, doc_id: int, usuario: str, manual: Optional[dict] = None, _ia=None,
                        _smtp=None) -> dict:
    """Identifica (regra -> IA) ou usa a escolha manual {empresa_id,
    obrigacao_id, competencia}; com tudo certo, envia e dá baixa."""
    cfg = obter_config(esc)
    with auth.conectar() as conn:
        doc = conn.execute("SELECT * FROM obg_documentos WHERE id = %s AND escritorio_id = %s",
                           (doc_id, esc)).fetchone()
        if not doc:
            raise ErroGestao("Documento não encontrado")
        empresas, obs, pend = _contexto(conn, esc)
        base = _base_por_obrigacao(conn, esc)
    texto = doc["texto"] or ""
    metodo = "manual" if manual else "regra"
    if manual:
        res = {"empresa_id": manual["empresa_id"], "obrigacao_id": manual["obrigacao_id"],
               "competencia": manual["competencia"], "ok": True, "motivo": f"Conferido por {usuario}"}
        if manual["obrigacao_id"] not in [o["id"] for o in obs.get(manual["empresa_id"], [])]:
            raise ErroGestao("Essa obrigação não é do regime desta empresa (ajuste o cadastro da empresa)")
        ent = next((p for p in pend if p["empresa_id"] == res["empresa_id"]
                    and p["obrigacao_id"] == res["obrigacao_id"] and p["competencia"] == res["competencia"]), None)
        res["entrega_id"] = ent["id"] if ent else None
    else:
        res, metodo = _identificar_tudo(esc, texto, doc["nome_arquivo"], empresas, obs, pend, base,
                                        bool(cfg.get("usar_ia")), _ia)

    if res.get("ok") and not res.get("entrega_id"):
        # competência sem entrega gerada: cria (a obrigação é do regime da empresa)
        o = next(o for o in obs.get(res["empresa_id"], []) if o["id"] == res["obrigacao_id"])
        with auth.conectar() as conn:
            linha = conn.execute("""
                INSERT INTO obg_entregas (escritorio_id, empresa_id, obrigacao_id, competencia, prazo)
                VALUES (%s,%s,%s,%s,NULL) ON CONFLICT (empresa_id, obrigacao_id, competencia)
                DO UPDATE SET competencia = EXCLUDED.competencia RETURNING id, status""",
                (esc, res["empresa_id"], res["obrigacao_id"], res["competencia"])).fetchone()
            conn.commit()
        res["entrega_id"] = linha["id"]

    empresa = next((e for e in empresas if e["id"] == res.get("empresa_id")), None)
    obrig = next((o for o in obs.get(res.get("empresa_id"), []) if o["id"] == res.get("obrigacao_id")), None)
    status, destino, email_para, email_erro, envio_previsto = DOC_CONFERIR, None, "", None, None
    if res.get("ok") and empresa and obrig:
        with auth.conectar() as conn:
            ent = conn.execute("SELECT * FROM obg_entregas WHERE id = %s", (res["entrega_id"],)).fetchone()
            contatos = [dict(c) for c in conn.execute("SELECT * FROM obg_contatos WHERE empresa_id = %s",
                                                      (empresa["id"],)).fetchall()]
            nome_esc = (conn.execute("SELECT nome FROM escritorios WHERE id = %s", (esc,)).fetchone() or {}).get(
                "nome", "")
        vars_ = variaveis(empresa, obrig, res["competencia"], ent["prazo"] if ent else None, nome_esc)
        destino = destino_relativo(obrig, vars_, doc["nome_arquivo"])
        para = destinatarios(contatos, obrig.get("departamento") or "")
        enviar = obrig.get("envia_email", True) and cfg.get("enviar_automatico", True)
        dep = obter_departamento(esc, obrig.get("departamento") or "")
        if enviar and para and dep["envio"] != "imediato":
            status, email_para = DOC_AGENDADO, ", ".join(para)
            envio_previsto = proximo_envio(dep["envio"])
        elif enviar and para:
            _vars_contato(vars_, contatos, para, cfg, dep)
            vars_["arquivo"] = destino.rsplit("\\", 1)[-1]
            assunto, corpo = modelo_individual(dep, cfg, bool(ent and ent["prazo"]))
            try:
                enviar_email(esc, para, preencher(assunto, vars_), preencher(corpo, vars_),
                             [(vars_["arquivo"], bytes(_conteudo(doc_id)))], cfg, _smtp=_smtp,
                             responder_para=dep.get("responder_para") or "")
                email_para = ", ".join(para)
                status = DOC_ENVIADO
            except ErroGestao as e:
                email_erro, status = str(e), DOC_ERRO_ENVIO
        else:
            status = DOC_BAIXADO
            if enviar and not para:
                email_erro = "Empresa sem contato com e-mail para o departamento " + (obrig.get("departamento") or "")
        if status in (DOC_ENVIADO, DOC_BAIXADO, DOC_AGENDADO):
            dar_baixa(esc, res["entrega_id"], f"{usuario} (robô)" if not manual else usuario,
                      comentario=f"Documento {doc['nome_arquivo']}", documento_id=doc_id,
                      email_para=email_para if status == DOC_ENVIADO else "")
    with auth.conectar() as conn:
        conn.execute("""UPDATE obg_documentos SET status = %s, metodo = %s, motivo = %s, empresa_id = %s,
                        obrigacao_id = %s, competencia = %s, entrega_id = %s, destino = %s, email_para = %s,
                        email_erro = %s, envio_previsto = %s, processado_em = now() WHERE id = %s""",
                     (status, metodo if res.get("ok") else None, res.get("motivo"), res.get("empresa_id"),
                      res.get("obrigacao_id"), res.get("competencia"), res.get("entrega_id"), destino,
                      email_para or None, email_erro, envio_previsto, doc_id))
        conn.commit()
    if status == DOC_AGENDADO:
        res["motivo"] = ("E-mail agendado: " + (ENVIOS.get(dep["envio"], dep["envio"]).lower()
                         + (f", previsto para {data_br(envio_previsto)}" if envio_previsto else "")))
    return {"id": doc_id, "status": status, "motivo": email_erro or res.get("motivo"), "destino": destino,
            "empresa": empresa["razao"] if empresa else None, "obrigacao": obrig["nome"] if obrig else None,
            "competencia": competencia_txt(res.get("competencia"))}


def _tentar_ia(chave, texto, nome, res_regra, empresas, obs, pend, _ia=None, base=None) -> Optional[dict]:
    achados = set(documentos_no_texto(f"{nome}\n{texto}"))
    candidatos = [e for e in empresas if e["cnpj"] in achados] or empresas
    ids_cand = {e["id"] for e in candidatos}
    obs_cand = {o["id"]: o for eid in ids_cand for o in obs.get(eid, [])}
    try:
        extra = [{k: v for k, v in base.items() if k in obs_cand}] if base else []
        dados = (_ia or identificar_com_ia)(chave, texto, nome, candidatos, list(obs_cand.values()), *extra)
    except Exception as e:  # noqa: BLE001 - IA fora do ar: fica para conferência
        log.warning("IA falhou: %s", e)
        return {**res_regra, "motivo": f"{res_regra['motivo']} (IA indisponível: {type(e).__name__})"}
    if not dados:
        return None
    emp = next((e for e in candidatos if e["cnpj"] == so_digitos(dados.get("cnpj"))), None)
    comp = _ler_competencia(dados.get("competencia"))
    oid = dados.get("obrigacao_id") or 0
    if dados.get("_baixa") or not emp or not comp or oid not in [o["id"] for o in obs.get(emp["id"], [])]:
        return {**res_regra, "motivo": f"{res_regra['motivo']}. IA: {dados.get('motivo') or 'sem certeza'}"}
    ent = next((p for p in pend if p["empresa_id"] == emp["id"] and p["obrigacao_id"] == oid
                and p["competencia"] == comp), None)
    return {"empresa_id": emp["id"], "obrigacao_id": oid, "competencia": comp,
            "entrega_id": ent["id"] if ent else None, "ok": True, "motivo": f"IA: {dados.get('motivo')}"}


def _identificar_tudo(esc, texto, nome, empresas, obs, pend, base, usar_ia, _ia=None) -> tuple[dict, str]:
    """Layout da obrigação -> base de conhecimento -> IA. Devolve (resultado, método)."""
    res = identificar(texto, nome, empresas, obs, pend)
    if res["ok"]:
        return res, "regra"
    if base:
        r2 = identificar_pela_base(texto, nome, empresas, obs, pend, base)
        if r2["ok"]:
            return r2, "base"
        if r2.get("obrigacao_id") and not res.get("obrigacao_id"):
            res = r2  # a base achou a obrigação, só faltou a competência
    if usar_ia:
        chave = _chave_ia(esc) if _ia is None else "teste"
        if chave:
            r3 = _tentar_ia(chave, texto, nome, res, empresas, obs, pend, _ia, base) or res
            if r3.get("ok"):
                return r3, "ia"
            res = r3
    return res, "regra"


METODOS = {"regra": "Layout da obrigação", "base": "Base de conhecimento", "ia": "IA", "manual": "Conferido"}


def consultar_documentos(esc: str, arquivos: list[tuple[str, bytes]], usar_ia: bool = True, _ia=None) -> list[dict]:
    """Só consulta (não grava, não envia, não dá baixa): para cada PDF diz se
    o Hub reconhece, por qual caminho, a empresa, a obrigação, o documento da
    base de conhecimento e a competência."""
    if len(arquivos) > 30:
        raise ErroGestao("Mande no máximo 30 PDFs por vez")
    with auth.conectar() as conn:
        empresas, obs, pend = _contexto(conn, esc)
        base = _base_por_obrigacao(conn, esc)
        nomes_ob = {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, nome, departamento FROM obg_obrigacoes WHERE escritorio_id = %s", (esc,)).fetchall()}
    saida = []
    for nome, conteudo in arquivos:
        item = {"arquivo": nome, "reconhecido": False, "metodo": "", "empresa": "", "cnpj": "", "obrigacao": "",
                "departamento": "", "base": "", "competencia": "", "entrega": "", "motivo": "", "texto": ""}
        if not conteudo or conteudo[:4] != b"%PDF":
            saida.append({**item, "motivo": "O arquivo não é um PDF"})
            continue
        texto = extrair_texto_pdf(conteudo)
        item["texto"] = texto[:4000]
        if not texto.strip():
            item["motivo"] = "PDF sem texto (imagem escaneada): "
        res, metodo = _identificar_tudo(esc, texto, nome, empresas, obs, pend, base, usar_ia, _ia)
        emp = next((e for e in empresas if e["id"] == res.get("empresa_id")), None)
        ob = nomes_ob.get(res.get("obrigacao_id"))
        ent = next((p for p in pend if res.get("entrega_id") and p["id"] == res["entrega_id"]), None)
        item.update(
            reconhecido=bool(res.get("ok")), metodo=METODOS.get(metodo, metodo) if res.get("ok") else "",
            empresa=emp["razao"] if emp else "", cnpj=formatar_cnpj(emp["cnpj"]) if emp else "",
            obrigacao=ob["nome"] if ob else "", departamento=(ob or {}).get("departamento") or "",
            base=res.get("base") or (_base_que_bate(texto, nome, base, res.get("obrigacao_id")) or ""),
            competencia=competencia_txt(res.get("competencia")),
            entrega=(f"Pendente, prazo {data_br(ent['prazo'])}" if ent and ent.get("prazo") else
                     "Pendente" if ent else ("Sem entrega pendente (será criada ao enviar)" if res.get("ok") else "")),
            motivo=item["motivo"] + (res.get("motivo") or ""))
        saida.append(item)
    return saida


def _conteudo(doc_id: int) -> bytes:
    with auth.conectar() as conn:
        return bytes(conn.execute("SELECT conteudo FROM obg_documentos WHERE id = %s", (doc_id,)).fetchone()[
            "conteudo"])


def conteudo_documento(esc: str, doc_id: int) -> tuple[str, bytes]:
    with auth.conectar() as conn:
        linha = conn.execute("SELECT nome_arquivo, conteudo FROM obg_documentos WHERE id = %s AND escritorio_id = %s",
                             (doc_id, esc)).fetchone()
    if not linha:
        raise ErroGestao("Documento não encontrado")
    return linha["nome_arquivo"], bytes(linha["conteudo"])


def listar_documentos(esc: str, status: Optional[list[str]] = None, limite: int = 500) -> list[dict]:
    filtro = "AND d.status = ANY(%s)" if status else ""
    with auth.conectar() as conn:
        return [dict(r) for r in conn.execute(f"""
            SELECT d.id, d.nome_arquivo, d.caminho_origem, d.recebido_em, d.status, d.metodo, d.motivo, d.competencia,
                   d.destino, d.email_para, d.email_erro, d.enviado_por, d.empresa_id, d.obrigacao_id,
                   d.envio_previsto, o.departamento,
                   e.razao AS empresa, e.cnpj, o.nome AS obrigacao
              FROM obg_documentos d LEFT JOIN obg_empresas e ON e.id = d.empresa_id
              LEFT JOIN obg_obrigacoes o ON o.id = d.obrigacao_id
             WHERE d.escritorio_id = %s {filtro} ORDER BY d.recebido_em DESC LIMIT {int(limite)}""",
            [esc] + ([status] if status else [])).fetchall()]


def descartar_documento(esc: str, doc_id: int) -> None:
    with auth.conectar() as conn:
        conn.execute("UPDATE obg_documentos SET status = 'descartado' WHERE id = %s AND escritorio_id = %s",
                     (doc_id, esc))
        conn.commit()


def destino_do_documento(esc: str, doc_id: int) -> Optional[str]:
    with auth.conectar() as conn:
        linha = conn.execute("SELECT destino, status FROM obg_documentos WHERE id = %s AND escritorio_id = %s",
                             (doc_id, esc)).fetchone()
    return linha["destino"] if linha and linha["status"] in (DOC_ENVIADO, DOC_BAIXADO) else None


def resumo(esc: str, hoje: date) -> dict:
    with auth.conectar() as conn:
        r = conn.execute("""
            SELECT COUNT(*) FILTER (WHERE status = 'pendente' AND prazo >= %s) AS pendentes,
                   COUNT(*) FILTER (WHERE status = 'pendente' AND prazo < %s) AS atrasadas,
                   COUNT(*) FILTER (WHERE status = 'entregue' AND date_trunc('month', prazo) = date_trunc('month', %s::date))
                     AS entregues_mes,
                   COUNT(*) FILTER (WHERE status = 'pendente' AND prazo BETWEEN %s AND %s + 5) AS vencem_5d
              FROM obg_entregas WHERE escritorio_id = %s""", (hoje, hoje, hoje, hoje, hoje, esc)).fetchone()
        conferir = conn.execute("SELECT COUNT(*) AS n FROM obg_documentos WHERE escritorio_id = %s AND status IN "
                                "('conferir', 'erro_envio')", (esc,)).fetchone()["n"]
    return {**dict(r), "conferir": conferir}
