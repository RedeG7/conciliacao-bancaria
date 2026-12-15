"""Diagnóstico do Domínio (attended_worker/dominioia_inspecao.py) com uma árvore falsa."""

from __future__ import annotations

import dominioia_inspecao as insp


class Ret:
    def __init__(self, l, t, r, b):
        self.left, self.top, self.right, self.bottom = l, t, r, b


class Info:
    def __init__(self, tipo="", nome="", classe="", filhos=(), handle=0, quebra=False):
        self.control_type, self.name, self.class_name = tipo, nome, classe
        self.automation_id, self.enabled, self.handle = "", True, handle
        self.rectangle = Ret(0, 0, 10, 10)
        self._filhos, self._quebra = list(filhos), quebra

    def children(self):
        if self._quebra:
            raise RuntimeError("sumiu")
        return self._filhos


class Janela:
    def __init__(self, info):
        self.element_info = info


class Desktop:
    def __init__(self, janelas, por_handle=None):
        self._j, self._h = janelas, por_handle or {}

    def windows(self):
        return [Janela(i) for i in self._j]

    def window(self, handle):
        return Janela(self._h[handle])


def dominio_com_menus():
    return Info("Window", "Domínio Folha - Versão 10.6", "FNWND3125", handle=7, filhos=[
        Info("MenuBar", "Aplicativo", filhos=[Info("MenuItem", "Controle"), Info("MenuItem", "Relatórios")]),
        Info("Pane", "", filhos=[Info("Edit", "Competência"), Info("Button", "OK"), Info("Pane", quebra=True)]),
    ])


def test_le_menus_campos_e_botoes():
    outra = Info("Window", "Caixa de entrada - fulano@cliente.com", "Chrome_WidgetWin_1", handle=9)
    d = insp.inspecionar(Desktop([outra, dominio_com_menus()]),
                         Desktop([], {7: Info("", "Domínio Folha", "FNWND3125", filhos=[Info("", "", "pbdw125")])}),
                         log=lambda _t: None)
    r = d["resumo"]
    assert r["menus"] == ["Controle", "Relatórios"]
    assert r["botoes"] == ["OK"] and r["campos"] == 1
    assert r["veredito"].startswith("Bom sinal")
    assert r["classes_win32"]["pbdw125"] == 1
    # das outras janelas não vai o título (pode ter dado de cliente)
    assert [j["titulo"] for j in d["janelas"]] == ["", "Domínio Folha - Versão 10.6"]
    assert all("_info" not in j and "handle" not in j for j in d["janelas"])


def test_aplicativo_remoto_e_sem_dominio():
    remoto = Info("Window", "Domínio Folha (Remoto)", "RAIL_WINDOW", handle=3)
    d = insp.inspecionar(Desktop([remoto]), Desktop([], {3: Info()}), log=lambda _t: None)
    assert d["resumo"]["remoto"] and "só enxerga a imagem" in d["resumo"]["veredito"]
    d = insp.inspecionar(Desktop([Info("Window", "Bloco de notas", "Notepad")]), Desktop([]), log=lambda _t: None)
    assert d["resumo"]["veredito"].startswith("Nenhuma janela do Domínio")


def test_limite_de_controles():
    grande = Info("Window", "Domínio Escrita Fiscal", handle=1, filhos=[Info("Text", f"t{i}") for i in range(50)])
    itens, cortou = insp.arvore(grande, limite=10)
    assert len(itens) == 10 and cortou
    assert all(len(c["nome"]) <= insp.TAM_NOME for c in itens)
