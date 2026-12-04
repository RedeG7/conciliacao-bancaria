"""Dados de uma NFS-e nacional e dos seus eventos a partir do XML (leiaute
SNNFSe v1.01: NFSe/infNFSe, DPS/infDPS). Busca pelo nome local das tags, sem
depender de namespace."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

# Anexo II - eventos de NFS-e (código categoria/autor/ambiente/sequência)
EVENTOS = {
    "101101": "Cancelamento",
    "105102": "Cancelamento por substituição",
    "101103": "Solicitação de análise fiscal para cancelamento",
    "105104": "Cancelamento deferido por análise fiscal",
    "105105": "Cancelamento indeferido por análise fiscal",
    "202201": "Confirmação do prestador",
    "203202": "Confirmação do tomador",
    "204203": "Confirmação do intermediário",
    "205204": "Confirmação tácita",
    "202205": "Rejeição do prestador",
    "203206": "Rejeição do tomador",
    "204207": "Rejeição do intermediário",
    "205208": "Anulação da rejeição",
    "305101": "Cancelamento por ofício",
    "305102": "Bloqueio por ofício",
    "305103": "Desbloqueio por ofício",
}
CANCELAM = {"101101", "105104", "305101"}
SUBSTITUEM = {"105102"}

# opSimpNac do leiaute
OPCAO_SIMPLES = {"1": "Não optante", "2": "MEI", "3": "Simples Nacional (ME/EPP)"}


@lru_cache(maxsize=1)
def tabelas() -> dict:
    """Lista de serviços nacional (cTribNac) e lista NBS do Anexo B."""
    return json.loads((Path(__file__).parent / "tabelas.json").read_text(encoding="utf-8"))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _filho(no: Optional[ET.Element], *caminho: str) -> Optional[ET.Element]:
    for parte in caminho:
        if no is None:
            return None
        no = next((f for f in no if _local(f.tag) == parte), None)
    return no


def _texto(no: Optional[ET.Element], *caminho: str) -> str:
    alvo = _filho(no, *caminho)
    return (alvo.text or "").strip() if alvo is not None else ""


def _numero(txt: str) -> Optional[float]:
    try:
        return float(txt) if txt else None
    except ValueError:
        return None


def _doc(no: Optional[ET.Element]) -> str:
    return _texto(no, "CNPJ") or _texto(no, "CPF") or _texto(no, "NIF")


def _seguro(xml: bytes) -> ET.Element:
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", xml[:4096], re.IGNORECASE):
        raise ValueError("XML com DOCTYPE/ENTITY recusado por segurança")
    return ET.fromstring(xml)


def competencia_de(data_iso: str) -> str:
    """'2026-09-15' -> '09/2026'."""
    m = re.match(r"(\d{4})-(\d{2})", data_iso or "")
    return f"{m.group(2)}/{m.group(1)}" if m else ""


def ler_nfse(xml: bytes, cnpj_empresa: str = "") -> dict:
    """Resumo da NFS-e. `papel` é EMITIDA (a empresa é a prestadora),
    RECEBIDA (tomadora) ou INTERMEDIARIO, em relação a cnpj_empresa."""
    raiz = _seguro(xml)
    nfse = raiz if _local(raiz.tag) == "NFSe" else next((n for n in raiz.iter() if _local(n.tag) == "NFSe"), None)
    inf = _filho(nfse, "infNFSe")
    if inf is None:
        raise ValueError("não é XML de NFS-e nacional (falta NFSe/infNFSe)")
    dps = _filho(inf, "DPS", "infDPS")
    emit = _filho(inf, "emit")
    prest = _filho(dps, "prest")
    toma = _filho(dps, "toma")
    interm = _filho(dps, "interm")
    cserv = _filho(dps, "serv", "cServ")
    prestador_doc = _doc(emit) or _doc(prest)
    tomador_doc = _doc(toma)
    cnpj = re.sub(r"\D", "", cnpj_empresa or "")
    if cnpj and prestador_doc == cnpj:
        papel = "EMITIDA"
    elif cnpj and tomador_doc == cnpj:
        papel = "RECEBIDA"
    elif cnpj and _doc(interm) == cnpj:
        papel = "INTERMEDIARIO"
    else:
        papel = "EMITIDA" if not tomador_doc else "RECEBIDA"
    dcompet = _texto(dps, "dCompet")
    return {
        "chave": re.sub(r"^NFS", "", inf.get("Id") or ""),
        "numero": _texto(inf, "nNFSe"),
        "dh_emissao": _texto(dps, "dhEmi") or _texto(inf, "dhProc"),
        "competencia": competencia_de(dcompet) or competencia_de(_texto(dps, "dhEmi")),
        "papel": papel,
        "prestador_doc": prestador_doc,
        "prestador_nome": _texto(emit, "xNome") or _texto(prest, "xNome"),
        "tomador_doc": tomador_doc,
        "tomador_nome": _texto(toma, "xNome"),
        "ctribnac": _texto(cserv, "cTribNac"),
        "nbs": re.sub(r"\D", "", _texto(cserv, "cNBS")),
        "descricao": _texto(cserv, "xDescServ"),
        "valor_servico": _numero(_texto(dps, "valores", "vServPrest", "vServ")) or _numero(_texto(inf, "valores", "vLiq")),
        "valor_iss": _numero(_texto(inf, "valores", "vISSQN")),
        # retenções federais da DPS (valores/trib/tribFed): IRRF e CP (INSS).
        # Sem a tag = sem retenção (0, não None: None marca nota antiga a reler)
        "valor_ir": _numero(_texto(dps, "valores", "trib", "tribFed", "vRetIRRF")) or 0.0,
        "valor_inss": _numero(_texto(dps, "valores", "trib", "tribFed", "vRetCP")) or 0.0,
        "op_simples": _texto(prest, "regTrib", "opSimpNac"),
        "reg_ap_ibscbs": _texto(prest, "regTrib", "regApIBSCBSSN"),
        "reg_especial": _texto(prest, "regTrib", "regEspTrib"),
        "municipio": _texto(inf, "xLocIncid") or _texto(inf, "xLocEmi"),
    }


def ler_evento(xml: bytes) -> dict:
    """{'chave', 'codigo', 'descricao', 'data'} do XML de evento. O código vem
    do nome do grupo do evento (ex.: <e101101>) ou de tpEvento."""
    raiz = _seguro(xml)
    codigo = ""
    for no in raiz.iter():
        m = re.fullmatch(r"e(\d{6})", _local(no.tag))
        if m:
            codigo = m.group(1)
            break
    if not codigo:
        tp = next((n for n in raiz.iter() if _local(n.tag) == "tpEvento"), None)
        codigo = re.sub(r"\D", "", (tp.text or "") if tp is not None else "")
    chave_no = next((n for n in raiz.iter() if _local(n.tag) == "chNFSe"), None)
    data_no = next((n for n in raiz.iter() if _local(n.tag) in ("dhEvento", "dhProc")), None)
    return {
        "chave": (chave_no.text or "").strip() if chave_no is not None else "",
        "codigo": codigo,
        "descricao": EVENTOS.get(codigo, f"Evento {codigo}" if codigo else "Evento"),
        "data": (data_no.text or "").strip() if data_no is not None else "",
    }


def situacao_por_eventos(codigos: list[str]) -> str:
    if any(c in SUBSTITUEM for c in codigos):
        return "SUBSTITUIDA"
    if any(c in CANCELAM for c in codigos):
        return "CANCELADA"
    return "NORMAL"


def alerta_nbs(nota: dict) -> str:
    """Conferência do NBS da nota (vazio = sem alerta)."""
    nbs = nota.get("nbs") or ""
    if not nbs:
        return "Nota sem código NBS"
    if nbs not in tabelas()["nbs"]:
        return f"NBS {nbs} não existe na lista NBS oficial"
    return ""


def descricao_ctribnac(codigo: str) -> str:
    return tabelas()["ctribnac"].get((codigo or "").zfill(6), "")


def descricao_nbs(codigo: str) -> str:
    return tabelas()["nbs"].get(codigo or "", "")


def regime(nota: dict) -> str:
    """Regime do prestador, pelo grupo regTrib da DPS:
    opSimpNac 1 = R Normal; 2 = SN MEI; 3 = Simples, e aí regApIBSCBSSN diz
    se IBS/CBS vão pelo Simples (SN Normal), pelo regime regular por opção
    (SN Híbrido) ou o IBS por fora por excesso de sublimite (SN Sublimite);
    4 = opção pelo Simples pendente. Notas antes da Reforma (sem
    regApIBSCBSSN) do Simples contam como SN Normal."""
    op = nota.get("op_simples") or ""
    if op == "1":
        return "R Normal"
    if op == "2":
        return "SN MEI"
    if op == "3":
        return {"3": "SN Híbrido", "2": "SN Sublimite"}.get(nota.get("reg_ap_ibscbs") or "", "SN Normal")
    if op == "4":
        return "SN Pendente"
    return "Não informado"


def para_json(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False)
