# -*- coding: utf-8 -*-
"""Executor do passo a passo do Domínio IA (agente 1.8+), sem o Claude.

O servidor manda a lista de passos já com as variáveis trocadas (código da
empresa, competência, pasta da tarefa). O agente executa um por um direto no
Windows, como o RPA NF GO: acha menus, botões e campos pelo nome (pywinauto) e
usa o teclado. Ao servidor vão só os marcos: passo feito, pedido de
aprovação, arquivo para enviar, "travou" (com print) e "fim".

Se um passo não dá certo (campo não encontrado, janela que não abriu), o
agente avisa "travou" com o print: o servidor para a tarefa ou, se o passo a
passo diz "o Claude resolve", o Claude assume dali em diante no modo de prints.

Duas partes:
- rodar_roteiro(): a ordem dos passos e a conversa com o servidor (testada
  fora do Windows, com um executor falso);
- DominioWindows: o que cada tipo de passo faz na tela (só no Windows).
"""

from __future__ import annotations

import base64
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Callable, Optional

ESPERA_APROVACAO_S = 10
TEMPO_ACHAR_S = 8          # procura um menu, botão ou campo por até isso
TEMPO_CONFERIR_S = 5
TEMPO_ESPERAR_MAX_S = 60
TEMPO_SALVAR_S = 45        # o Domínio pode demorar para gerar o PDF
RITMO_S = 0.3              # depois de cada passo, para o Domínio desenhar a tela
TITULO_DOMINIO = re.compile(r"dom[ií]nio", re.IGNORECASE)
NOMES_MODULO = {
    "folha": ("folha",),
    "fiscal": ("escrita fiscal", "fiscal"),
    "contabil": ("contabilidade", "contabil"),
}


class Travou(Exception):
    """O passo não deu certo; a mensagem vai para a tela da tarefa."""


def solto(s: str) -> str:
    """Para comparar textos da tela: sem acento, maiúsculas, pontuação nem tipo de traço."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normal(s)).split())


def tem_texto(tela: str, alvo: str) -> bool:
    return solto(alvo) in solto(tela)


def eh_janela_do_agente(titulo: str) -> bool:
    """Janelas do próprio programa: "Agente Domínio IA — v2.0", "Login Agente Domínio IA"."""
    return "agente dominio ia" in normal(titulo)


def normal(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.replace("&", "")
    return re.sub(r"\s+", " ", s).strip().rstrip(":").strip().lower()


# ---------------------------------------------------------------------------
# ordem dos passos e conversa com o servidor
# ---------------------------------------------------------------------------

_ONDE = re.compile(r"^(.*?)\s*\(([^()]*\b(canto|superior|inferior|topo|rodape|baixo|cima|esquerd[oa]|direit[oa]|centro|meio)\b[^()]*)\)\s*$")


def separar_onde(texto: str):
    """"Solicitações (canto inferior direito)" -> ("Solicitações", "canto inferior direito")."""
    m = _ONDE.match(normal(texto))
    if not m:
        return texto.strip(), ""
    corte = texto.rfind("(")
    return texto[:corte].strip(), texto[corte + 1:].rstrip().rstrip(")").strip()


def regiao(onde: str):
    o = normal(onde)
    vert = "baixo" if re.search(r"inferior|rodape|baixo", o) else "cima" if re.search(r"superior|topo|cima", o) else ""
    horiz = "direita" if "direit" in o else "esquerda" if "esquerd" in o else ""
    return vert, horiz


def _na_faixa(lado: str, pos: float) -> bool:
    if lado in ("baixo", "direita"):
        return pos >= 0.6
    if lado in ("cima", "esquerda"):
        return pos <= 0.4
    return True


def _b64(dados: Optional[bytes]) -> Optional[str]:
    return base64.b64encode(dados).decode() if dados else None


def rodar_roteiro(ctx, pasta: Path, resposta: dict, enviar: Callable[[dict], dict],
                  executor, ler_arquivo: Callable, espera_arquivo_s: float = 10) -> dict:
    """Executa os passos a partir de resposta["de"]. Devolve a próxima resposta do
    servidor que o laço normal trata (fim, ou "executar" quando o Claude assume),
    ou {"acao": "parado"} se o operador parou o agente."""
    passos = list(resposta.get("passos") or [])
    total = len(passos)
    i = int(resposta.get("de") or 0)
    # regras "Se aparecer" valem para a tarefa toda: começa do zero e, ao retomar, refaz as anteriores
    if hasattr(executor, "reiniciar"):
        executor.reiniciar([p for p in passos[:i] if p.get("tipo") == "se_aparecer"])

    def foto() -> Optional[str]:
        try:
            return _b64(executor.print())
        except Exception:
            return None

    while i < total:
        if ctx.parar.is_set():
            return {"acao": "parado"}
        p = passos[i]
        ctx.log(f"  passo {p.get('numero', i + 1)}/{total}: {str(p.get('texto', ''))[:120]}")
        tipo = p.get("tipo")
        if tipo == "aprovar":
            r = enviar({"evento": "aprovar", "passo": i, "imagem": foto()})
            avisou = False
            while r.get("acao") == "aguardar":
                if not avisou:
                    ctx.log(f"  {str(r.get('motivo') or 'aguardando aprovação')[:200]}")
                    avisou = True
                ctx.dormir(ESPERA_APROVACAO_S)
                if ctx.parar.is_set():
                    return {"acao": "parado"}
                r = enviar({"evento": "aprovar", "passo": i})
        elif tipo == "enviar":
            nome = str(p.get("valor") or "")
            dados, erro = ler_arquivo(pasta, nome)
            espera = 0.0
            while dados is None and espera < espera_arquivo_s:
                ctx.dormir(1)
                espera += 1
                dados, erro = ler_arquivo(pasta, nome)
            if dados is None:
                r = enviar({"evento": "travou", "passo": i, "motivo": erro or f"{nome} não está na pasta da tarefa", "imagem": foto()})
            else:
                r = enviar({"evento": "arquivo", "passo": i, "arquivo": _b64(dados)})
                ctx.log(f"  enviado: {nome}")
        else:
            inicio = time.monotonic()
            try:
                executor.executar(p)
            except Exception as exc:  # Travou, controle que sumiu, FailSafe do pyautogui...
                motivo = str(exc) if isinstance(exc, Travou) else f"{type(exc).__name__}: {exc}"
                ctx.log(f"  travou: {motivo[:200]}")
                return enviar({"evento": "travou", "passo": i, "motivo": motivo[:500], "imagem": foto()})
            ctx.log(f"  ok em {time.monotonic() - inicio:.1f} s")
            r = enviar({"evento": "andamento", "passo": i, "duracao_ms": int((time.monotonic() - inicio) * 1000)})
        if r.get("acao") != "continuar":
            return r
        i = int(r.get("de", i + 1))
    return enviar({"evento": "fim", "passo": total - 1, "imagem": foto()})


# ---------------------------------------------------------------------------
# o que cada passo faz no Windows
# ---------------------------------------------------------------------------

def _seguro(fn, padrao=None):
    try:
        return fn()
    except Exception:
        return padrao


class DominioWindows:
    """Passos na tela do Domínio com pywinauto (UIA e win32) e o teclado."""

    def __init__(self, tela, dormir: Callable[[float], None] = time.sleep, ritmo: float = RITMO_S):
        import ctypes

        import pyautogui
        from pywinauto import Desktop

        self._tela = tela
        self._gui = pyautogui
        self._uia = Desktop(backend="uia")
        self._w32 = Desktop(backend="win32")
        self._user32 = ctypes.windll.user32
        self._dormir = dormir
        self._ritmo = ritmo
        self._regras: list = []      # "Se aparecer: texto = botão"
        self._tratando = False
        self.log: Callable[[str], None] = lambda _t: None

    # -- utilidades --------------------------------------------------------
    def print(self) -> bytes:
        return self._tela.screenshot_png()

    def _teclas(self, *combo: str) -> None:
        from tela import teclas
        self._gui.hotkey(*teclas("+".join(combo)))
        self._dormir(0.15)

    def _digitar(self, texto: str) -> None:
        self._tela._digitar(texto)  # acentos e ç pelo send_keys do pywinauto

    def _janela_ativa(self):
        h = self._user32.GetForegroundWindow()
        return self._uia.window(handle=h) if h else None

    def _principal(self):
        cache = getattr(self, "_cache_principal", None)
        if cache and time.monotonic() - cache[0] < 3 and _seguro(lambda: cache[1].is_visible(), False):
            return cache[1]
        w = self._achar_principal()
        self._cache_principal = (time.monotonic(), w)
        return w

    def _achar_principal(self):
        candidatas = []
        for w in _seguro(lambda: self._uia.windows(), []) or []:
            titulo = _seguro(lambda: w.window_text(), "") or ""
            if not TITULO_DOMINIO.search(titulo) or not _seguro(lambda: w.is_visible(), False):
                continue
            if eh_janela_do_agente(titulo) or _seguro(lambda: w.process_id(), None) == os.getpid():
                continue  # a janela do próprio agente ("Agente Domínio IA") não é o Domínio
            candidatas.append((titulo, w))
        # prefere a que tem o nome de um módulo no título ("Domínio Folha - Versão ...")
        for titulo, w in candidatas:
            if any(n in normal(titulo) for nomes in NOMES_MODULO.values() for n in nomes):
                return w
        if candidatas:
            return candidatas[0][1]
        raise Travou("Não achei a janela do Domínio aberta nesta sessão.")

    def _janelas(self) -> list:
        saida = []
        ativa = _seguro(self._janela_ativa)
        if ativa is not None:
            saida.append(ativa)
        p = _seguro(self._principal)
        if p is not None and (ativa is None or _seguro(lambda: p.handle) != _seguro(lambda: ativa.handle)):
            saida.append(p)
        return saida

    def _achar(self, nome: str, tipos: tuple, tempo: float = TEMPO_ACHAR_S, contem: bool = True):
        alvo = normal(nome)
        fim = time.monotonic() + tempo
        while True:
            parecido = None
            for janela in self._janelas():
                # a própria janela também conta (um diálogo que já está em primeiro plano)
                for el in [janela] + self._elementos(janela, tipos):
                    info = el.element_info
                    if tipos and _seguro(lambda: info.control_type) not in tipos:
                        continue
                    n = normal(_seguro(lambda: info.name, "") or "")
                    if not n:
                        continue
                    if n == alvo:
                        return el
                    if contem and parecido is None and alvo in n:
                        parecido = el
            if parecido is not None:
                return parecido
            if time.monotonic() >= fim:
                return None
            self.tratar_avisos()  # um aviso conhecido pode estar escondendo o que procuro
            self._dormir(0.5)

    @staticmethod
    def _elementos(janela, tipos: tuple) -> list:
        """Descendentes só dos tipos pedidos: a busca filtrada é feita pelo próprio Windows
        (bem mais rápida que listar a tela inteira e conferir um por um)."""
        if tipos:
            try:
                saida = []
                for t in tipos:
                    saida += janela.descendants(control_type=t)
                return saida
            except Exception:
                pass
        return _seguro(lambda: janela.descendants(), []) or []

    def _textos_na_tela(self) -> str:
        """Textos da janela ativa, da principal e das outras janelas do Domínio (o portal do Onvio
        e outros diálogos podem abrir em janela separada, fora de foco), mais o título de todas."""
        partes = []
        vistas = set()
        janelas = list(self._janelas())
        pid = _seguro(lambda: janelas[-1].process_id(), None) if janelas else None
        for w in _seguro(lambda: self._uia.windows(), []) or []:
            titulo = _seguro(lambda: w.window_text(), "") or ""
            if not titulo or eh_janela_do_agente(titulo) or not _seguro(lambda: w.is_visible(), False):
                continue
            partes.append(titulo)
            if pid is not None and _seguro(lambda: w.process_id(), None) == pid:
                janelas.append(w)
        for janela in janelas:
            h = _seguro(lambda: janela.handle, None)
            if h is not None and h in vistas:
                continue
            vistas.add(h)
            partes.append(_seguro(lambda: janela.window_text(), "") or "")
            for el in _seguro(lambda: janela.descendants(), []) or []:
                partes.append(_seguro(lambda: el.element_info.name, "") or "")
        return normal(" | ".join(partes))

    def _campo_do_rotulo(self, rotulo: str, tipos: tuple):
        """Campo pelo nome; se não tiver nome, o mais perto à direita (ou embaixo) do rótulo."""
        el = self._achar(rotulo, tipos, tempo=2, contem=False)
        if el is not None:
            return el
        texto = self._achar(rotulo, ("Text",), tempo=TEMPO_ACHAR_S)
        if texto is None:
            return None
        r = texto.rectangle()
        meio = (r.top + r.bottom) / 2
        melhor, dist = None, None
        for janela in self._janelas():
            for c in _seguro(lambda: janela.descendants(), []) or []:
                if _seguro(lambda: c.element_info.control_type) not in tipos:
                    continue
                cr = _seguro(lambda: c.rectangle())
                if cr is None or cr.right <= cr.left:
                    continue
                cmeio = (cr.top + cr.bottom) / 2
                if abs(cmeio - meio) <= max(12, (r.bottom - r.top)) and cr.left >= r.right - 8:
                    d = cr.left - r.right
                elif cr.top >= r.bottom - 4 and abs(cr.left - r.left) < 60:
                    d = 1000 + (cr.top - r.bottom)
                else:
                    continue
                if dist is None or d < dist:
                    melhor, dist = c, d
        return melhor

    def _limpar_e_digitar(self, el, valor: str) -> None:
        el.click_input()
        self._dormir(0.2)
        self._teclas("end")
        self._teclas("shift", "home")
        self._teclas("delete")
        self._digitar(valor)

    # -- "Se aparecer": avisos conhecidos resolvidos sem parar -----------------
    def reiniciar(self, regras: list) -> None:
        self._regras = []
        for p in regras:
            self._p_se_aparecer(p)

    def _p_se_aparecer(self, p: dict) -> None:
        texto, botao = normal(p.get("campo")), str(p.get("valor") or "").strip()
        if texto and botao:
            self._regras = getattr(self, "_regras", [])
            self._regras = [r for r in self._regras if r[0] != texto] + [(texto, botao)]

    def tratar_avisos(self) -> int:
        """Clica no botão de cada aviso conhecido que estiver na tela. Devolve quantos tratou."""
        if not getattr(self, "_regras", None) or getattr(self, "_tratando", False):
            return 0
        self._tratando = True
        tratados = 0
        try:
            for _ in range(3):  # um aviso pode abrir outro
                textos = self._textos_na_tela()
                regra = next((r for r in self._regras if tem_texto(textos, r[0])), None)
                if regra is None:
                    break
                botao = self._achar(regra[1], ("Button",), tempo=1, contem=False)
                if botao is not None:
                    botao.click_input()
                elif re.fullmatch(r"[a-z0-9]+(\+[a-z0-9]+){0,3}", regra[1].lower()):
                    self._teclas(regra[1])
                else:
                    break
                tratados += 1
                getattr(self, "log", print)(f"  aviso \"{regra[0]}\": {regra[1]}")
                self._dormir(0.8)
        finally:
            self._tratando = False
        return tratados

    # -- os passos -----------------------------------------------------------
    def executar(self, p: dict) -> None:
        fn = getattr(self, f"_p_{p.get('tipo')}", None)
        if fn is None:
            raise Travou(f"Tipo de passo desconhecido: {p.get('tipo')}")
        self.tratar_avisos()
        fn(p)
        self._dormir(self._ritmo)
        self.tratar_avisos()

    def _p_modulo(self, p: dict) -> None:
        titulo = normal(self._principal().window_text())
        nomes = NOMES_MODULO.get(p.get("valor"), ())
        if not any(n in titulo for n in nomes):
            raise Travou(f"O Domínio aberto não é o módulo pedido ({p.get('valor')}): o título da janela é \"{self._principal().window_text()[:80]}\".")

    def _troca_de_empresas(self, tempo: float):
        """A janela "Troca de empresas": no Domínio ela abre dentro da janela principal."""
        fim = time.monotonic() + tempo
        while True:
            el = self._achar("Troca de empresas", ("Window", "Pane", "Dialog"), tempo=0)
            if el is not None:
                return el
            for w in _seguro(lambda: self._uia.windows(), []) or []:  # janela separada, fora de foco
                if "troca de empresas" in normal(_seguro(lambda: w.window_text(), "") or ""):
                    return w
            if time.monotonic() >= fim:
                return None
            self._dormir(0.5)

    def _p_empresa(self, p: dict) -> None:
        codigo = str(p.get("valor") or "").strip()
        principal = self._principal()
        principal.set_focus()
        dlg = self._troca_de_empresas(tempo=0)
        if dlg is None:
            self._teclas("f8")  # troca de empresas
            dlg = self._troca_de_empresas(tempo=6)
        if dlg is None:
            raise Travou("A janela \"Troca de empresas\" não abriu com F8. Escreva no passo a passo o caminho (Menu, Preencher, Clicar).")
        # "Busca por: Código" e o campo logo abaixo
        opcao = _seguro(lambda: [r for r in dlg.descendants(control_type="RadioButton") if normal(r.window_text()) == "codigo"])
        if opcao and not _seguro(lambda: opcao[0].is_selected(), True):
            _seguro(lambda: opcao[0].click_input())
        campos = _seguro(lambda: dlg.descendants(control_type="Edit"), []) or []
        if campos:
            self._limpar_e_digitar(campos[0], codigo)
        else:  # sem campo pela acessibilidade: o cursor já abre no campo do código
            self._digitar(codigo)
        self._dormir(0.8)
        acessar = _seguro(lambda: [b for b in dlg.descendants(control_type="Button") if normal(b.window_text()) == "acessar"])
        if acessar:
            acessar[0].click_input()
        else:
            self._teclas("enter")
        fim = time.monotonic() + 15
        while self._troca_de_empresas(tempo=0) is not None:
            if time.monotonic() >= fim:
                raise Travou(f"A troca de empresas não aceitou o código {codigo} (empresa inativa, de outro módulo ou código errado?).")
            self._dormir(0.7)
        self._dormir(1.5)

    def _p_menu(self, p: dict) -> None:
        caminho = [str(x) for x in p.get("caminho") or []]
        principal = self._principal()
        principal.set_focus()
        try:
            self._w32.window(handle=principal.handle).menu_select("->".join(caminho))
            return
        except Exception:
            pass
        for parte in caminho:  # menus pela acessibilidade, um nível por vez
            item = self._achar(parte, ("MenuItem",), tempo=4)
            if item is None:
                self._teclas("esc")
                self._teclas("esc")
                raise Travou(f"Não achei o menu \"{parte}\" (caminho: {' > '.join(caminho)}).")
            item.click_input()
            self._dormir(0.35)

    def _p_clicar(self, p: dict) -> None:
        nome, onde = separar_onde(str(p.get("valor") or ""))
        tipos = ("Button", "MenuItem", "ListItem", "TabItem", "Hyperlink", "SplitButton", "TreeItem", "Text")
        el = self._achar(nome, tipos, tempo=TEMPO_ACHAR_S if not onde else 1.5)
        if el is None and onde:
            el = self._achar_na_regiao(nome, onde)
        if el is None:
            raise Travou(f"Não achei \"{nome}\"{f' ({onde})' if onde else ''} na tela para clicar.")
        el.click_input()

    def _achar_na_regiao(self, nome: str, onde: str):
        """Ícone sem nome: procura na parte da janela que o passo indicou (ex.: canto inferior direito),
        primeiro pela dica (tooltip) e, se houver um só botão sem nome ali, por ele."""
        alvo = normal(nome)
        vert, horiz = regiao(onde)
        janela = self._principal()
        r = _seguro(lambda: janela.rectangle())
        if r is None:
            return None
        larg, alt = max(1, r.right - r.left), max(1, r.bottom - r.top)
        dentro, sem_nome = [], []
        for j in self._janelas():
            for el in _seguro(lambda: j.descendants(), []) or []:
                if _seguro(lambda: el.element_info.control_type) not in ("Button", "Image", "Hyperlink", "SplitButton", "MenuItem", "Custom"):
                    continue
                e = _seguro(lambda: el.rectangle())
                if e is None or e.right <= e.left:
                    continue
                cx, cy = ((e.left + e.right) / 2 - r.left) / larg, ((e.top + e.bottom) / 2 - r.top) / alt
                if not (_na_faixa(vert, cy) and _na_faixa(horiz, cx)):
                    continue
                textos = normal(" ".join([_seguro(lambda: el.element_info.name, "") or "",
                                          _seguro(lambda: el.element_info.help_text, "") or "",
                                          _seguro(lambda: el.legacy_properties().get("Description", ""), "") or ""]))
                if alvo and alvo in textos:
                    dentro.append(el)
                elif not textos.strip():
                    sem_nome.append((cx, cy, el))
        if dentro:
            return dentro[0]
        if len(sem_nome) == 1:
            return sem_nome[0][2]
        if sem_nome and vert and horiz:  # o mais encostado no canto pedido
            def dist(t):
                return abs(t[0] - (1 if horiz == "direita" else 0)) + abs(t[1] - (1 if vert == "baixo" else 0))
            return min(sem_nome, key=dist)[2]
        return None

    def _p_preencher(self, p: dict) -> None:
        campo, valor = str(p.get("campo") or ""), str(p.get("valor") or "")
        el = self._campo_do_rotulo(campo, ("Edit", "ComboBox", "Document"))
        if el is None:
            raise Travou(f"Não achei o campo \"{campo}\".")
        self._limpar_e_digitar(el, valor)
        self._teclas("tab")

    def _p_selecionar(self, p: dict) -> None:
        campo, valor = str(p.get("campo") or ""), str(p.get("valor") or "")
        el = self._campo_do_rotulo(campo, ("ComboBox", "List", "Edit"))
        if el is None:
            raise Travou(f"Não achei a lista \"{campo}\".")
        try:
            el.select(valor)
            return
        except Exception:
            pass
        el.click_input()
        self._dormir(0.3)
        item = self._achar(valor, ("ListItem",), tempo=3)
        if item is not None:
            item.click_input()
            return
        self._digitar(valor)
        self._teclas("enter")

    def _marcar(self, p: dict, sim: bool) -> None:
        nome = str(p.get("valor") or "")
        el = self._achar(nome, ("CheckBox", "RadioButton"))
        if el is None:
            raise Travou(f"Não achei a opção \"{nome}\".")
        estado = _seguro(lambda: el.get_toggle_state())
        if estado is None:
            estado = _seguro(lambda: 1 if el.is_selected() else 0)
        if estado is None or bool(estado) != sim:
            el.click_input()

    def _p_marcar(self, p: dict) -> None:
        self._marcar(p, True)

    def _p_desmarcar(self, p: dict) -> None:
        self._marcar(p, False)

    def _p_tecla(self, p: dict) -> None:
        self._teclas(str(p.get("valor") or ""))

    def _p_esperar(self, p: dict) -> None:
        v = str(p.get("valor") or "").strip()
        if v.isdigit():
            self._dormir(min(int(v), TEMPO_ESPERAR_MAX_S))
            return
        fim = time.monotonic() + TEMPO_ESPERAR_MAX_S
        while not (tem_texto(self._titulos(), v) or tem_texto(self._textos_na_tela(), v)):
            if time.monotonic() >= fim:
                raise Travou(f"Esperei {TEMPO_ESPERAR_MAX_S} s e \"{v}\" não apareceu na tela.")
            self._dormir(0.5)

    def _titulos(self) -> str:
        """Só os títulos das janelas: conferência rápida antes de ler a tela inteira."""
        return " | ".join(_seguro(lambda: w.window_text(), "") or "" for w in _seguro(lambda: self._uia.windows(), []) or [])

    def _p_conferir(self, p: dict) -> None:
        v = str(p.get("valor") or "")
        fim = time.monotonic() + TEMPO_CONFERIR_S
        while not tem_texto(self._textos_na_tela(), v):
            if time.monotonic() >= fim:
                raise Travou(f"\"{v}\" não está na tela.")
            self._dormir(0.5)

    def _p_salvar(self, p: dict) -> None:
        caminho = str(p.get("valor") or "")
        destino = Path(caminho)
        dialogo = None
        fim = time.monotonic() + 15
        while dialogo is None:
            ativa = self._janela_ativa()
            if ativa is not None and _seguro(lambda: ativa.class_name()) == "#32770":
                dialogo = ativa
                break
            if time.monotonic() >= fim:
                raise Travou("A janela \"Salvar como\" não abriu.")
            self._dormir(0.5)
        nome = None
        for el in _seguro(lambda: dialogo.descendants(control_type="Edit"), []) or []:
            if _seguro(lambda: el.element_info.automation_id) == "1001":
                nome = el
                break
        if nome is None:
            edits = _seguro(lambda: dialogo.descendants(control_type="Edit"), []) or []
            nome = edits[0] if edits else None
        if nome is None:
            raise Travou("Não achei o campo Nome na janela Salvar como.")
        ok = False
        if _seguro(lambda: nome.set_edit_text(caminho) or True, False):
            ok = normal(_seguro(lambda: nome.get_value(), "") or _seguro(lambda: nome.window_text(), "")) == normal(caminho)
        if not ok:  # campo que não aceita texto direto: limpa pelo teclado (ctrl+a não funciona nele)
            self._limpar_e_digitar(nome, caminho)
        self._teclas("enter")
        self._dormir(1)
        # "deseja substituir?": o arquivo é da pasta da tarefa, pode substituir
        ativa = self._janela_ativa()
        if ativa is not None and _seguro(lambda: ativa.handle) != _seguro(lambda: dialogo.handle) and _seguro(lambda: ativa.class_name()) == "#32770":
            sim = self._achar("Sim", ("Button",), tempo=1, contem=False) or self._achar("Yes", ("Button",), tempo=1, contem=False)
            if sim is not None:
                sim.click_input()
        fim = time.monotonic() + TEMPO_SALVAR_S
        tamanho = -1
        while True:
            atual = destino.stat().st_size if destino.is_file() else -1
            if atual > 0 and atual == tamanho:
                return
            tamanho = atual
            if time.monotonic() >= fim:
                raise Travou(f"O arquivo {destino.name} não apareceu na pasta da tarefa.")
            self._dormir(1)

    def _p_fechar(self, p: dict) -> None:
        principal = self._principal()
        for _ in range(25):
            ativa = self._janela_ativa()
            if ativa is not None and _seguro(lambda: ativa.handle) != _seguro(lambda: principal.handle):
                self._teclas("esc")  # diálogo ou tela por cima da principal
                self._dormir(0.6)
                continue
            # telas internas (MDI) da janela principal
            mdi = _seguro(lambda: self._w32.window(handle=principal.handle).child_window(class_name="MDIClient").wrapper_object())
            filhas = [f for f in (_seguro(lambda: mdi.children(), []) or []) if _seguro(lambda: f.is_visible(), False)] if mdi else []
            if not filhas:
                return
            principal.set_focus()
            self._teclas("ctrl", "f4")
            self._dormir(0.6)
        raise Travou("Não consegui fechar todas as telas do Domínio.")
