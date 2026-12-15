# -*- coding: utf-8 -*-
"""Diagnóstico do Domínio para o agente Domínio IA (etapa 0 do modo "o Claude
planeja, o agente executa").

Lê o que o Windows enxerga da janela do Domínio pela acessibilidade
(pywinauto, backends "uia" e "win32") e devolve um resumo + a árvore de
controles. Serve para saber se dá para achar menus, campos e botões pelo nome,
como faz o RPA NF GO, ou se o Domínio só aparece como imagem (aplicativo
remoto), caso em que o agente continua no modo de prints.

Não clica, não digita e não lê o valor dos campos: só o tipo, o nome e a
posição dos controles. Nomes são cortados em 80 caracteres.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from typing import Callable, Optional

TITULO_DOMINIO = re.compile(r"dom[ií]nio", re.IGNORECASE)
# janelas de aplicativo remoto (RemoteApp/RDP): o Windows local só vê a imagem
CLASSES_REMOTAS = ("RAIL_WINDOW", "TscShellContainerClass", "RAIL")
LIMITE_CONTROLES = 3000
PROFUNDIDADE_MAX = 30
TAM_NOME = 80


def _seguro(fn, padrao=None):
    try:
        return fn()
    except Exception:  # controles somem ou recusam a pergunta no meio da leitura
        return padrao


def _ret(info) -> list:
    r = _seguro(lambda: info.rectangle)
    if r is None:
        return []
    return [int(_seguro(lambda: r.left, 0)), int(_seguro(lambda: r.top, 0)),
            int(_seguro(lambda: r.right, 0)), int(_seguro(lambda: r.bottom, 0))]


def arvore(raiz, limite: int = LIMITE_CONTROLES, profundidade: int = PROFUNDIDADE_MAX) -> tuple[list, bool]:
    """Percorre os controles a partir de um element_info do pywinauto.
    Retorna (lista de controles, cortou_no_limite)."""
    saida: list = []
    pilha = [(raiz, 0)]
    while pilha:
        if len(saida) >= limite:
            return saida, True
        info, nivel = pilha.pop()
        saida.append({
            "nivel": nivel,
            "tipo": str(_seguro(lambda: info.control_type, "") or ""),
            "nome": str(_seguro(lambda: info.name, "") or "")[:TAM_NOME],
            "id": str(_seguro(lambda: info.automation_id, "") or "")[:TAM_NOME],
            "classe": str(_seguro(lambda: info.class_name, "") or "")[:TAM_NOME],
            "ret": _ret(info),
            "ativo": bool(_seguro(lambda: info.enabled, True)),
        })
        if nivel >= profundidade:
            continue
        filhos = _seguro(lambda: list(info.children()), []) or []
        for f in reversed(filhos):
            pilha.append((f, nivel + 1))
    return saida, False


def resumo(uia: list, win32: list, janelas: list) -> dict:
    tipos = Counter(c["tipo"] or "(sem tipo)" for c in uia)
    classes = Counter(c["classe"] or "(sem classe)" for c in win32)
    com_nome = [c for c in uia if c["nome"].strip()]
    menus = [c["nome"] for c in uia if c["tipo"] == "MenuItem" and c["nome"].strip()][:40]
    botoes = [c["nome"] for c in uia if c["tipo"] == "Button" and c["nome"].strip()][:60]
    campos = sum(1 for c in uia if c["tipo"] in ("Edit", "ComboBox"))
    remoto = any(any(r in (j.get("classe") or "") for r in CLASSES_REMOTAS) for j in janelas if j.get("dominio"))
    if not any(j.get("dominio") for j in janelas):
        veredito = "Nenhuma janela do Domínio aberta: abra o Domínio numa tela comum e rode de novo."
    elif remoto or len(uia) <= 3:
        veredito = ("O Windows só enxerga a imagem do Domínio (aplicativo remoto ou sem acessibilidade): "
                    "o agente precisa continuar no modo de prints.")
    elif menus and campos:
        veredito = ("Bom sinal: menus e campos aparecem pelo nome. Dá para o agente executar comandos "
                    "sem prints na maior parte do caminho.")
    else:
        veredito = ("Parcial: o Windows enxerga a janela, mas poucos menus ou campos têm nome. "
                    "Precisa olhar a árvore para decidir.")
    return {
        "veredito": veredito,
        "controles_uia": len(uia),
        "controles_win32": len(win32),
        "com_nome": len(com_nome),
        "tipos": dict(tipos.most_common(25)),
        "classes_win32": dict(classes.most_common(25)),
        "menus": menus,
        "botoes": botoes,
        "campos": campos,
        "remoto": remoto,
    }


def _janelas(desktop) -> list:
    saida = []
    for w in _seguro(lambda: desktop.windows(), []) or []:
        info = _seguro(lambda: w.element_info)
        if info is None:
            continue
        titulo = str(_seguro(lambda: info.name, "") or "")
        saida.append({
            "titulo": titulo[:TAM_NOME],
            "classe": str(_seguro(lambda: info.class_name, "") or ""),
            "handle": int(_seguro(lambda: info.handle, 0) or 0),
            "dominio": bool(TITULO_DOMINIO.search(titulo)),
            "_info": info,
        })
    return saida


def inspecionar(desktop_uia=None, desktop_win32=None, log: Callable[[str], None] = print,
                relogio: Callable[[], float] = time.monotonic) -> dict:
    """Lê a(s) janela(s) do Domínio. Os desktops vêm de fora nos testes."""
    if desktop_uia is None or desktop_win32 is None:
        from pywinauto import Desktop
        desktop_uia = desktop_uia or Desktop(backend="uia")
        desktop_win32 = desktop_win32 or Desktop(backend="win32")
    inicio = relogio()
    janelas = _janelas(desktop_uia)
    alvo = [j for j in janelas if j["dominio"]][:2]
    log(f"Janelas abertas: {len(janelas)}; do Domínio: {len(alvo)}")
    uia: list = []
    win32: list = []
    cortou = False
    for j in alvo:
        log(f"Lendo a janela \"{j['titulo']}\"...")
        controles, c1 = arvore(j["_info"])
        uia.extend(controles)
        w32 = _seguro(lambda: desktop_win32.window(handle=j["handle"]).element_info) if j["handle"] else None
        if w32 is not None:
            controles32, c2 = arvore(w32)
            win32.extend(controles32)
            cortou = cortou or c2
        cortou = cortou or c1
    # das outras janelas (navegador, e-mail...) vai só a classe, nunca o título
    lista = [{"titulo": j["titulo"] if j["dominio"] else "", "classe": j["classe"], "dominio": j["dominio"]} for j in janelas]
    return {
        "versao": 1,
        "segundos": round(relogio() - inicio, 1),
        "janelas": lista,
        "resumo": resumo(uia, win32, lista),
        "cortou_no_limite": cortou,
        "uia": uia,
        "win32": win32,
    }
