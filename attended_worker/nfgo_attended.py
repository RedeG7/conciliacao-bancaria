#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RPA NF GO no PC do escritório (ATTENDED) - download dos XMLs de NF-e
(Entrada e Saída) da SEFAZ-GO, empresa por empresa, a partir da execução
criada no Hub.

Por que no PC e não no servidor: o formulário "Consulta de Notas
Recebidas" tem a verificação da Cloudflare, que no Chrome/Edge do
escritório passa sozinha ("Sucesso!") e no navegador do servidor pede
"Verify you are human" - testado: nem o clique de uma pessoa repassado
pela tela do Hub liberou.

Mesmo modelo do programa do ISS Net (issnet_attended.py): a PESSOA abre o
Edge pelo programa e faz o caminho até o formulário (certificado do
escritório > Acesso Restrito > Baixar XML NFE > nova autenticação com CPF
e senha). Daí em diante o programa só mecaniza os cliques DENTRO dessa
mesma janela, via Windows UI Automation (pywinauto "uia") - não usa
Playwright/CDP nem nenhum protocolo de automação de navegador. A senha da
SEFAZ nunca passa pelo programa. Se a verificação da Cloudflare pedir
clique, quem está no PC clica; o programa só espera.

Por consulta (empresa x Entrada/Saída), seguindo o roteiro do escritório:
  Período (1º ao último dia da competência da execução) > Inscrição
  Estadual > Tipo de notas > Pesquisar > lê o total de notas + print >
  Baixar todos os arquivos > Baixar documentos e eventos > Baixar >
  (o portal enfileira; quando aparece "Baixar XML" no topo, clica) >
  arquivo da pasta Downloads vira ENTRADA_MMAAAA.zip / SAIDA_MMAAAA.zip em
  <pasta>/RPA NF GO/<código - empresa>/<MMAAAA>/ENTRADA|SAIDA/ > Nova
  consulta.

AINDA NÃO TESTADO AO VIVO (escrito a partir dos prints do escritório e dos
padrões já confirmados no ISS Net). Os nomes de botões vieram dos prints;
a árvore de acessibilidade real pode trazer variações - o log da janela
mostra o passo exato onde parar.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from pywinauto import Desktop

sys.path.insert(0, str(Path(__file__).resolve().parent))  # hub_api
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # rpa.sefazgo_nfe.arquivos (regras puras)

import hub_api  # noqa: E402
from rpa.sefazgo_nfe import arquivos  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

MODULO = "sefazgo_nfe"
# Entrada do programa: SEMPRE a página de login com CPF e Senha do Portal de
# Aplicações e Serviços (indicada pelo escritório). Antes abria
# www.sefaz.go.gov.br/netaccess/.../acessoRestrito/ - a entrada antiga POR
# CERTIFICADO: ela pedia o certificado no Edge e levava a outro portal em vez
# do login (era o "sai e entra em outro portal" ao iniciar a 3.7).
URL_LOGIN = "https://portal.sefaz.go.gov.br/portalsefaz-apps/auth/login-form"
URL_ACESSO_RESTRITO = URL_LOGIN  # nome antigo, mantido para quem importa

TIMEOUT_PADRAO_S = 20
TIMEOUT_PESQUISA_S = 120
TIMEOUT_FILA_DOWNLOAD_S = 15 * 60   # o portal enfileira o pacote ("pode demorar alguns minutos")
TIMEOUT_VERIFICACAO_S = 5 * 60      # tempo pra pessoa clicar na verificação, se ela pedir
TIMEOUT_PENDENTE_S = 10 * 60        # pedido pendente, no fim da empresa (inclui entrar de novo se a sessão caiu)

TEXTOS_TIPO = {"ENTRADA": ["Entrada"], "SAIDA": ["Saída", "Saida"]}


class ErroAttended(Exception):
    """Falha numa consulta - marca só ela e segue pra próxima."""


class ErroFatal(ErroAttended):
    """Falha que impede continuar o lote (janela/sessão perdida): o programa
    para e o restante volta pro Hub como erro (aparece o Reprocessar)."""


class ErroParado(ErroAttended):
    """Botão Parar do programa ou Cancelar no Hub - interrompe na hora,
    inclusive no meio das esperas longas (fila de download do portal)."""


_PARADA = {"fn": None, "cancelado_hub": False}


def _definir_parada(fn) -> None:
    _PARADA.update(fn=fn, cancelado_hub=False)
    _REINICIOS["vezes"] = 0


def _checar_parada() -> None:
    if _PARADA["cancelado_hub"]:
        raise ErroParado("Cancelado pelo usuário no Hub")
    fn = _PARADA["fn"]
    if fn is not None and fn():
        raise ErroParado("Parado no programa do PC")


# ---------------------------------------------------------------------------
# Janela e elementos (UI Automation)
# ---------------------------------------------------------------------------

_TITULO_JANELA = r".*(Secretaria de Estado|Economia|Nota Fiscal Eletr|SEFAZ|Portal de Aplica|Acesso Restrito).*Edge.*"


# Perfil PRÓPRIO do Edge para o robô (pasta separada do Edge do dia a dia):
# sem favoritos, sem senhas salvas, sem as páginas de inicialização e abas
# restauradas da pessoa. No Edge do dia a dia, abrir o Edge fechado
# restaurava as abas/páginas de inicialização dela (ex.: login da AR Soluti
# numa aba ao lado do portal) e o balão "Senhas salvas" cobria a Senha.
# Também roda num processo só dele, então --force-renderer-accessibility
# vale sempre (no Edge já aberto da pessoa a flag era ignorada).
PERFIL_EDGE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "RPAFiscalSefazGO" / "PerfilEdge"
# onde o Edge do robô grava o .zip (sem perguntar): o programa pega dali e
# move para a pasta da empresa (Pasta onde salvar > RPA NF GO > empresa >
# MMAAAA > ENTRADA|SAIDA). Pasta conhecida = não depende da Downloads do
# Windows (OneDrive, outro disco) nem da janela "Salvar como".
PASTA_BAIXANDO = PERFIL_EDGE.parent / "Baixando"


def _configurar_downloads_do_perfil() -> None:
    """Preferências do perfil do robô: download direto em PASTA_BAIXANDO,
    sem perguntar onde salvar, e gerenciador de senhas / preenchimento
    automático DESLIGADOS (v3.12: o Edge trocava o CPF digitado por um login
    guardado e abria o balão "Senhas salvas"). Só mexe nessas chaves (o
    resto do arquivo fica como o Edge deixou); os logins guardados em si
    não são lidos nem apagados. Só vale para o perfil do robô, não para o
    Edge do dia a dia da pessoa."""
    import json
    try:
        PASTA_BAIXANDO.mkdir(parents=True, exist_ok=True)
        pref = PERFIL_EDGE / "Default" / "Preferences"
        pref.parent.mkdir(parents=True, exist_ok=True)
        try:
            dados = json.loads(pref.read_text(encoding="utf-8")) if pref.exists() else {}
        except Exception:
            dados = {}
        antes = json.dumps(dados, sort_keys=True)
        dados.setdefault("download", {}).update(
            default_directory=str(PASTA_BAIXANDO), prompt_for_download=False, directory_upgrade=True)
        dados.setdefault("savefile", {})["default_directory"] = str(PASTA_BAIXANDO)
        # sem oferecer/preencher senhas nem formulários no perfil do robô
        dados["credentials_enable_service"] = False
        dados["credentials_enable_autosignin"] = False
        dados.setdefault("profile", {})["password_manager_enabled"] = False
        dados.setdefault("autofill", {}).update(enabled=False, profile_enabled=False, credit_card_enabled=False)
        if json.dumps(dados, sort_keys=True) != antes:
            pref.write_text(json.dumps(dados), encoding="utf-8")
    except Exception:
        pass


def _comando_edge(url: str) -> list:
    return ["cmd", "/c", "start", "", "msedge", f"--user-data-dir={PERFIL_EDGE}", "--no-first-run",
            "--no-default-browser-check", "--disable-sync", "--new-window", "--force-renderer-accessibility", url]


def abrir_portal(esperar: bool = True) -> None:
    """Abre o Edge do robô (perfil próprio, JANELA PRÓPRIA) com acessibilidade
    ligada (sem isso o conteúdo da página não aparece pra UI Automation),
    direto na página de login do portal (URL_LOGIN). esperar: guarda qual
    janela nova apareceu - é a janela do robô, a única que ele fecha."""
    robo_aberto = _janela_robo() is not None
    _ULTIMA_JANELA.update(handle=None, robo=None, pid_robo=None)
    try:
        PERFIL_EDGE.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    if not robo_aberto:
        _configurar_downloads_do_perfil()  # downloads + sem senhas salvas; com o Edge do robô fechado (senão ele regrava o arquivo)
    antes = _handles_edge()
    pids_antes = {_pid_janela(w) for w in _janelas_edge()} - {None}
    subprocess.Popen(_comando_edge(URL_LOGIN), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not esperar:
        return
    # A janela do robô é a janela NOVA de um processo do Edge que não existia
    # antes (o perfil próprio roda num processo separado do Edge da pessoa).
    # Uma janela nova do processo do Edge da pessoa (ex.: ela abriu uma
    # janela agora) não conta. Sem saber o processo (pid), fica a janela nova.
    prazo = time.time() + 45
    while time.time() < prazo:
        novas = [w for w in _janelas_edge() if getattr(w, "handle", None) not in antes]
        do_robo = [w for w in novas if _pid_janela(w) is not None and _pid_janela(w) not in pids_antes]
        sem_pid = [w for w in novas if _pid_janela(w) is None]
        escolhida = (do_robo or sem_pid or [None])[0]
        if escolhida is not None:
            _ULTIMA_JANELA.update(handle=escolhida.handle, robo=escolhida.handle, pid_robo=_pid_janela(escolhida))
            return
        time.sleep(0.5)


_ULTIMA_JANELA = {"handle": None, "robo": None, "pid_robo": None}


def _pid_janela(w):
    """Processo da janela (None se não deu pra ler)."""
    try:
        pid = w.element_info.process_id
        return int(pid) if pid else None
    except Exception:
        return None


def _handles_edge() -> set:
    handles = set()
    for w in _janelas_edge():
        try:
            handles.add(w.handle)
        except Exception:
            pass
    return handles


def _janela_robo():
    """Janela do Edge que o PRÓPRIO programa abriu (None se não tem/fechou)."""
    h = _ULTIMA_JANELA.get("robo")
    if not h:
        return None
    try:
        win = Desktop(backend="uia").window(handle=h)
        if win.exists(timeout=0):
            return win.wrapper_object()
    except Exception:
        pass
    # a janela fechou, mas o Edge do robô (mesmo processo) tem outra
    pid = _ULTIMA_JANELA.get("pid_robo")
    if pid:
        outra = next((w for w in _janelas_edge() if _pid_janela(w) == pid), None)
        if outra is not None:
            _ULTIMA_JANELA["robo"] = outra.handle
            return outra
    _ULTIMA_JANELA["robo"] = None
    return None


def _eh_janela_robo(win) -> bool:
    robo = _janela_robo()
    return robo is not None and win is not None and getattr(win, "handle", None) == robo.handle


def _janela_portal():
    """Janela do Edge no portal, ou None (sem erro). Se o título não bate
    (sessão expirada / tela de login / erro do portal trocam o título da
    aba), usa a MESMA janela do Edge achada antes, pelo handle - antes isso
    virava "Não achei a janela do Edge" (ErroFatal) e parava o lote.
    A janela que o próprio programa abriu (perfil do robô) vem primeiro."""
    robo = _janela_robo()
    if robo is not None:
        _ULTIMA_JANELA["handle"] = robo.handle
        return robo
    try:
        candidatas = Desktop(backend="uia").windows(title_re=_TITULO_JANELA)
    except Exception:
        candidatas = []
    if candidatas:
        # o título casa com qualquer site com "Economia"/"SEFAZ" no nome: fica
        # com a janela cuja aba está MESMO no portal (pelo endereço); depois a
        # janela já usada; só então a primeira
        escolhida = next((w for w in candidatas if _no_portal(w) is True), None)
        if escolhida is None and _ULTIMA_JANELA["handle"]:
            escolhida = next((w for w in candidatas if getattr(w, "handle", None) == _ULTIMA_JANELA["handle"]), None)
        escolhida = escolhida or candidatas[0]
        try:
            _ULTIMA_JANELA["handle"] = escolhida.handle
        except Exception:
            pass
        return escolhida
    if _ULTIMA_JANELA["handle"]:
        try:
            win = Desktop(backend="uia").window(handle=_ULTIMA_JANELA["handle"])
            if win.exists(timeout=0):
                return win.wrapper_object()
        except Exception:
            pass
    return None


# endereços do portal (Acesso Restrito, Baixar XML NF-e, verificação da
# Cloudflare dele...). Fora disso o programa NÃO digita credencial nenhuma.
# só a SEFAZ-GO: portal.sefaz (login), www.sefaz (menu do Acesso Restrito) e
# nfeweb.sefaz (Consulta de Notas Recebidas). Antes valia qualquer .go.gov.br
# (ex.: o site da Economia), e o programa não percebia que tinha saído.
_HOSTS_PORTAL = (".sefaz.go.gov.br",)


class ErroForaDoPortal(ErroAttended):
    """A aba do Edge saiu do portal da SEFAZ-GO (clique errado, favorito,
    outra aba - ex.: login da AR Soluti). O navegador é fechado e reaberto
    no portal, e a consulta é refeita."""


def _url_atual(win) -> str:
    """Endereço da aba ativa, lido da barra de endereço do Edge pela
    acessibilidade ("" se não deu pra ler)."""
    for nome in ("Barra de endereços e de pesquisa", "Address and search bar"):
        el = _achar_rapido(win, nome, tipo="Edit")
        if el is not None:
            return _valor(el)
    try:
        for e in win.descendants(control_type="Edit")[:6]:
            n = _texto(e).lower()
            if "endere" in n or "address" in n:
                return _valor(e)
    except Exception:
        pass
    return ""


def _host(url: str) -> str:
    m = re.match(r"(?i)^\s*(?:[a-z][a-z0-9+.-]*://)?([^/:?#\s]+)", url or "")
    return (m.group(1) if m else "").lower()


def _no_portal(win) -> "bool | None":
    """True/False pelo endereço da aba; None se não deu pra ler o endereço."""
    url = _url_atual(win)
    if not url:
        return None
    h = _host(url)
    if not h or url.lower().startswith(("edge://", "about:")):
        return None  # aba nova/em branco: não é "outro site"
    return any(h == d.lstrip(".") or h.endswith(d) for d in _HOSTS_PORTAL)


def _checar_fora_do_portal(win) -> None:
    if _no_portal(win) is False:
        raise ErroForaDoPortal(f"[portal] a aba saiu do portal da SEFAZ-GO (está em {_host(_url_atual(win))})")


_REINICIOS = {"vezes": 0}
MAX_REINICIOS_NAVEGADOR = 5  # por lote - evita ficar fechando/abrindo sem fim


def _no_portal_robo() -> bool:
    w = _janela_portal()
    return w is not None and _no_portal(w) is True


def reiniciar_navegador(log, motivo: str = "") -> None:
    """Saiu do portal (página errada): sai dela e abre a página de login.
    1. Aba errada a mais na janela do robô -> fecha SÓ essa aba (Ctrl+W).
    2. Senão, abre a página de login na própria aba (endereço na barra).
    3. Não voltou -> fecha a janela do ROBÔ (nunca a janela do dia a dia da
       pessoa) e abre uma janela nova na página de login.
    Daí preparar_portal faz a autenticação com o CPF/senha do Hub (só na
    página do portal) e volta à Consulta de Notas Recebidas."""
    _REINICIOS["vezes"] += 1
    if _REINICIOS["vezes"] > MAX_REINICIOS_NAVEGADOR:
        raise ErroFatal(f"Já saí de página errada {MAX_REINICIOS_NAVEGADOR} vezes neste lote e o Edge continua "
                        "saindo do portal — confira o Edge e clique em Iniciar.")
    log(f"  ↻ {motivo or 'saiu do portal'} — saindo da página errada e abrindo a página de login da SEFAZ-GO...")
    _login_de_novo_esperado()
    win = _janela_robo()
    if win is not None:
        if len(_descendentes(win, "TabItem")) > 1:
            try:
                win.set_focus()
                time.sleep(0.3)
                win.type_keys("^w", set_foreground=True)
                time.sleep(2)
            except Exception:
                pass
            if _no_portal_robo():
                log("  → fechei a aba errada — a aba do portal continua")
                return
        if _navegar_para(URL_LOGIN) and _esperar(_no_portal_robo, 15, 1):
            log("  → abri a página de login da SEFAZ-GO na janela do robô")
            return
        try:
            win.close()
        except Exception:
            pass
        # "Fechar todas as guias?" do Edge
        def _fechou():
            b = _achar_rapido(win, "Fechar tudo") or _achar_rapido(win, "Close all")
            if b is not None:
                _acionar(b)
            try:
                return not win.exists(timeout=0)
            except Exception:
                return True
        if not _esperar(_fechou, 15, 0.5):
            log("  ⚠️  a janela do robô não fechou sozinha — abrindo uma janela nova mesmo assim")
    _ULTIMA_JANELA.update(handle=None, robo=None, pid_robo=None)
    time.sleep(2)
    abrir_portal()
    time.sleep(4)
    log("  → abri uma janela nova do Edge na página de login da SEFAZ-GO")


def _login_de_novo_esperado() -> None:
    """O próprio programa abriu a página de login (Edge reaberto, sessão
    expirada): pedir CPF/senha de novo é esperado, não "senha recusada".
    Sem isso, reabrir o Edge logo depois de um login caía na trava de 60 s
    ("pediu a senha de novo logo depois de autenticar") e não entrava mais."""
    _ULTIMA_AUTENTICACAO["quando"] = 0.0


def conectar_janela():
    """Janela do Edge no portal. Sempre chame de novo depois de navegar - o
    pywinauto re-resolve pelo título (mesma lição do ISS Net)."""
    win = _janela_portal()
    if win is None:
        raise ErroFatal(
            "Não achei a janela do Edge no portal da SEFAZ. Abra pelo botão 'Abrir portal no Edge', "
            "faça o login e deixe aberta a tela 'Consulta de Notas Recebidas'."
        )
    try:
        win.set_focus()
        win.maximize()
    except Exception:
        pass
    time.sleep(0.3)
    _checar_fora_do_portal(win)
    return win


def _edge_na_frente() -> None:
    """Garante o Edge do portal em primeiro plano ANTES de digitar: as
    teclas vão pra janela que estiver na frente - se a pessoa clicou no
    programa (pra ler o Andamento), a IE ia parar lá ("o campo não aceitou
    ... ficou ''")."""
    win = _janela_portal()
    if win is None:
        return
    try:
        import ctypes
        if ctypes.windll.user32.GetForegroundWindow() == win.handle:
            return
    except Exception:
        pass
    try:
        win.set_focus()
        time.sleep(0.25)
    except Exception:
        pass


def _portal_na_frente(win) -> bool:
    """A janela do portal está MESMO em primeiro plano (as teclas vão pra
    ela)? Tenta trazer; False se outra janela continuou na frente. Sem
    como saber (fora do Windows), True."""
    try:
        import ctypes
        u32 = ctypes.windll.user32
    except Exception:
        return True
    for _ in range(2):
        try:
            if u32.GetForegroundWindow() == win.handle:
                return True
            win.set_focus()
            time.sleep(0.3)
        except Exception:
            pass
    try:
        return u32.GetForegroundWindow() == win.handle
    except Exception:
        return True


def _sem_icone(texto: str) -> str:
    """Tira os ícones de fonte (Font Awesome: caracteres de "uso privado",
    U+E000-U+F8FF) e espaços das pontas. No portal o botão de login se
    chama " Autenticar" (ícone de cadeado antes) - com o ícone, o nome
    nunca batia com "Autenticar" e o programa não achava o botão."""
    import unicodedata
    return "".join(c for c in (texto or "") if unicodedata.category(c) != "Co").strip()


def _texto(el) -> str:
    try:
        return _sem_icone(el.window_text() or "")
    except Exception:
        return ""


def _descendentes(win, tipo: str) -> list:
    try:
        return win.descendants(control_type=tipo)
    except Exception:
        return []


def _todos_os_textos(win) -> str:
    partes = [_texto(t) for t in _descendentes(win, "Text")]
    return "\n".join(p for p in partes if p)


def _eh_tela_historico(textos: str) -> bool:
    """Tela "Histórico de Download de XMLs" (título no singular; o botão do
    formulário é "Histórico de Downloads de XMLs"). Antes só "histórico de
    downloads" contava: no histórico sem linhas legíveis o programa achava
    que tinha saído dele e navegava pra fora no meio da espera."""
    t = (textos or "").lower()
    return "histórico de download" in t or "historico de download" in t


def _achar(win, textos: list[str], tipos=("Button", "Hyperlink", "ListItem", "Text"), exato=False):
    """Primeiro elemento cujo texto bate (sem acento/caixa). Pula itens do
    menu lateral do Acesso Restrito ("::" na frente) - ver ISS Net: o menu
    lateral tem itens com o mesmo texto, cobertos por outros elementos."""
    alvos = [t.lower() for t in textos]
    for tipo in tipos:
        for el in _descendentes(win, tipo):
            nome = _texto(el)
            if not nome or nome.startswith("::"):
                continue
            n = nome.lower()
            if any((n == a) if exato else (a in n) for a in alvos):
                return el
    return None


def _acionar(el) -> None:
    """invoke() (ação do controle pela API de acessibilidade, sem depender
    de coordenada/scroll/foco) - lição do ISS Net; clique só como reserva."""
    try:
        el.invoke()
    except Exception:
        try:
            el.select()
        except Exception:
            el.click_input()


def _esperar(condicao, timeout: float, intervalo: float = 0.5):
    prazo = time.time() + timeout
    while time.time() < prazo:
        _checar_parada()
        resultado = condicao()
        if resultado:
            return resultado
        time.sleep(intervalo)
    return None


def _edits_abaixo_do_rotulo(win, padrao: str) -> list:
    """Campos Edit na faixa logo abaixo (ou ao lado) do texto do rótulo,
    ordenados da esquerda pra direita - o "Período" tem dois (inicial e
    final) sem rótulo próprio, e o rótulo da IE não está ligado ao campo."""
    rx = re.compile(padrao, re.I)
    rotulo = next((t for t in _descendentes(win, "Text") if rx.search(_texto(t))), None)
    if rotulo is None:
        return []
    r = rotulo.rectangle()
    campos = []
    for e in _descendentes(win, "Edit"):
        try:
            re_ = e.rectangle()
        except Exception:
            continue
        if -10 <= re_.top - r.top <= 70 and re_.right > r.left - 20:
            campos.append(e)
    campos.sort(key=lambda e: (e.rectangle().top, e.rectangle().left))
    return campos


_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro"]
_MESES_EN = ["january", "february", "march", "april", "may", "june", "july", "august",
             "september", "october", "november", "december"]


def _mes_do_texto(texto: str):
    """'Setembro 2026' / 'set 2026' / 'September 2026' -> (9, 2026)."""
    t = texto.lower().replace("marco", "março")
    m = re.search(r"([a-zç]+)\.?\s*(?:de\s*)?(\d{4})", t)
    if not m:
        return None
    nome, ano = m.group(1), int(m.group(2))
    for lista in (_MESES, _MESES_EN):
        for i, mes in enumerate(lista):
            if len(nome) >= 3 and mes.startswith(nome[:3]):
                return i + 1, ano
    return None


def _escolher_no_calendario(win, edit, data: str, log) -> None:
    """Campo de data que não aceita digitação: abre o calendário do campo,
    navega até o mês e clica no dia. Dias repetidos na grade (fim do mês
    anterior / começo do seguinte): dia <= 15 pega o de cima, > 15 o de baixo."""
    dia, mes, ano = (int(x) for x in data.split("/"))
    _edge_na_frente()
    try:
        edit.click_input()
    except Exception:
        edit.set_focus()
    time.sleep(0.6)
    for _ in range(36):
        w = conectar_janela()
        cab = None
        for tipo in ("Text", "Button", "Header", "HeaderItem", "Custom", "DataItem"):
            for el in _descendentes(w, tipo):
                mm = _mes_do_texto(_texto(el))
                if mm and len(_texto(el)) <= 30:
                    cab = (el, mm)
                    break
            if cab:
                break
        if cab is None:
            raise ErroAttended("[data] não achei o calendário do campo de data")
        el_cab, (m_atual, a_atual) = cab
        if (a_atual, m_atual) == (ano, mes):
            break
        voltar = (a_atual, m_atual) > (ano, mes)
        nomes = ["«", "‹", "<", "anterior", "prev", "previous", "ant"] if voltar else ["»", "›", ">", "próximo", "proximo", "next", "próx"]
        rc = el_cab.rectangle()
        botao = None
        for tipo in ("Button", "Hyperlink", "Text", "Custom", "HeaderItem", "DataItem"):
            for el in _descendentes(w, tipo):
                n = _texto(el).lower()
                if n in nomes or any(n.startswith(x) for x in nomes if len(x) > 2):
                    r = el.rectangle()
                    if abs(r.top - rc.top) <= 25:
                        botao = el
                        break
            if botao:
                break
        if botao is None:
            raise ErroAttended(f"[data] não achei a seta do calendário pra ir até {mes:02d}/{ano}")
        try:
            botao.click_input()
        except Exception:
            _acionar(botao)
        time.sleep(0.4)
    else:
        raise ErroAttended(f"[data] o calendário não chegou em {mes:02d}/{ano}")

    rc = el_cab.rectangle()
    candidatos = []
    for tipo in ("DataItem", "Button", "Text", "Hyperlink", "Custom", "ListItem"):
        for el in _descendentes(w, tipo):
            if _texto(el) != str(dia):
                continue
            try:
                r = el.rectangle()
            except Exception:
                continue
            if r.top > rc.bottom - 2 and rc.left - 200 <= r.left <= rc.right + 200 and r.top - rc.bottom < 400:
                candidatos.append(el)
        if candidatos:
            break
    if not candidatos:
        raise ErroAttended(f"[data] não achei o dia {dia} no calendário")
    candidatos.sort(key=lambda e: (e.rectangle().top, e.rectangle().left))
    alvo = candidatos[0] if dia <= 15 else candidatos[-1]
    alvo.click_input()
    time.sleep(0.4)
    log(f"  (data {data} escolhida no calendário)")


def _data_pelo_teclado(win, edit, data: str, log) -> None:
    """Calendário (jQuery datepicker) pelo TECLADO, com o foco no campo -
    funciona com o campo somente leitura e não usa a barra de endereço:
    Ctrl+Home = hoje; PgUp/PgDn = mês anterior/seguinte; Ctrl+←/→ = dia
    anterior/seguinte; Enter = escolhe o dia marcado."""
    import calendar
    import datetime as _dt
    dia, mes, ano = (int(x) for x in data.split("/"))
    alvo = _dt.date(ano, mes, dia)
    atual = _dt.date.today()
    teclas = ["^{HOME}"]
    # PgUp/PgDn mantêm o dia (limitado ao fim do mês), como o datepicker faz
    while (atual.year, atual.month) != (alvo.year, alvo.month):
        para_tras = (atual.year, atual.month) > (alvo.year, alvo.month)
        m, a = (atual.month - 1, atual.year) if para_tras else (atual.month + 1, atual.year)
        if m == 0:
            m, a = 12, a - 1
        elif m == 13:
            m, a = 1, a + 1
        atual = _dt.date(a, m, min(atual.day, calendar.monthrange(a, m)[1]))
        teclas.append("{PGUP}" if para_tras else "{PGDN}")
    diff = (alvo - atual).days
    teclas += ["^{RIGHT}" if diff > 0 else "^{LEFT}"] * abs(diff)
    _edge_na_frente()
    try:
        edit.click_input()
    except Exception:
        edit.set_focus()
    time.sleep(0.5)
    edit.type_keys("".join(teclas) + "{ENTER}", pause=0.03, set_foreground=False)
    time.sleep(0.4)
    if re.sub(r"\D", "", _valor(edit)) != re.sub(r"\D", "", data):
        raise ErroAttended(f"[data] o teclado do calendário não colocou {data} (ficou '{_valor(edit)}')")
    log(f"  (data {data} escolhida pelo teclado do calendário)")


def _colar(texto: str, win) -> bool:
    """Põe o texto na área de transferência, cola (Ctrl+V) e devolve o que
    a pessoa tinha copiado antes. False se não deu (aí digita)."""
    try:
        import ctypes
        from ctypes import wintypes
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        k32.GlobalAlloc.restype = wintypes.HGLOBAL
        k32.GlobalLock.restype = ctypes.c_void_p
        u32.GetClipboardData.restype = wintypes.HANDLE
        CF_UNICODETEXT = 13

        def _ler() -> "str | None":
            if not u32.OpenClipboard(None):
                return None
            try:
                h = u32.GetClipboardData(CF_UNICODETEXT)
                if not h:
                    return None
                ptr = k32.GlobalLock(h)
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    k32.GlobalUnlock(h)
            finally:
                u32.CloseClipboard()

        def _gravar(t: str) -> bool:
            dados = ctypes.create_unicode_buffer(t)
            tamanho = ctypes.sizeof(dados)
            h = k32.GlobalAlloc(0x0002, tamanho)  # GMEM_MOVEABLE
            ptr = k32.GlobalLock(h)
            ctypes.memmove(ptr, dados, tamanho)
            k32.GlobalUnlock(h)
            if not u32.OpenClipboard(None):
                return False
            try:
                u32.EmptyClipboard()
                return bool(u32.SetClipboardData(CF_UNICODETEXT, h))
            finally:
                u32.CloseClipboard()

        anterior = _ler()
        if not _gravar(texto):
            return False
        win.type_keys("^v", set_foreground=False)
        time.sleep(0.3)
        if anterior is not None:
            _gravar(anterior)
        return True
    except Exception:
        return False


def _datas_pela_pagina(win, data_inicial: str, data_final: str, log) -> None:
    """ÚLTIMO RECURSO (calendário, teclado e digitação falharam): põe as
    datas pela barra de endereço DESTA aba com um javascript: - é o "código
    na URL" que aparecia antes de cada data. Antes era o 2º passo, e tinha
    dois defeitos: (1) só achava campos que JÁ tinham uma data (campo vazio
    ficava de fora e nada mudava); (2) se o Edge não rodasse o código, o
    Enter fazia uma busca e a aba saía do portal. Agora acha os campos do
    datepicker mesmo vazios e, se a aba sair do portal, volta (Alt+←)."""
    codigo = (
        "javascript:void(function(){var a=['%s','%s'];"
        "var L=[].filter.call(document.querySelectorAll('input'),function(e){"
        "return e.offsetParent!==null&&(/hasDatepicker/.test(e.className)"
        "||/^[0-9]{2}.[0-9]{2}.[0-9]{4}$/.test(e.value))});"
        "var s=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;"
        "L.slice(0,2).forEach(function(e,i){var r=e.readOnly;e.readOnly=false;"
        "try{if(window.jQuery&&jQuery(e).hasClass('hasDatepicker'))jQuery(e).datepicker('setDate',a[i])}catch(x){}"
        "s.call(e,a[i]);['input','change','keyup','blur'].forEach(function(t){"
        "e.dispatchEvent(new Event(t,{bubbles:true}))});e.readOnly=r})}())"
    ) % (data_inicial, data_final)
    log("  ⚠️  calendário e digitação não pegaram as datas — último recurso: colocando pela barra de endereço")
    try:
        _edge_na_frente()
        win.set_focus()
        win.type_keys("^l", set_foreground=False)  # barra de endereço
        time.sleep(0.4)
        # "javascript:" digitado (o Edge tira esse prefixo só do que é COLADO)
        # e o resto colado - instantâneo, em vez de ~600 teclas
        win.type_keys("javascript:", pause=0.01, set_foreground=False)
        if _colar(codigo[len("javascript:"):], win):
            pass
        else:
            win.type_keys(_literal(codigo[len("javascript:"):]), with_spaces=True, pause=0.002, set_foreground=False)
        win.type_keys("{DELETE}{ENTER}", set_foreground=False)  # {DELETE}: tira o autocompletar
        time.sleep(0.8)
        # o Edge deixa o texto digitado na barra (ele não navega) até algo
        # resetar: Esc devolve o endereço da página e o foco volta pra ela
        win.type_keys("{ESC}{ESC}", set_foreground=False)
        time.sleep(0.5)
        w = _janela_portal()
        if w is None or not no_formulario(w):
            # o Edge tratou o texto como busca/endereço e saiu do formulário
            log("  ⚠️  a aba saiu do formulário depois da barra de endereço — voltando (Alt+←)")
            try:
                (w or win).type_keys("%{LEFT}", set_foreground=False)
                time.sleep(2)
            except Exception:
                pass
            return
        titulo = _achar(win, ["Consulta de Notas Recebidas"], tipos=("Text",))
        if titulo is not None:
            try:
                titulo.click_input()
            except Exception:
                pass
        log(f"  (datas {data_inicial} a {data_final} colocadas direto na página)")
    except Exception as exc:
        log(f"  ⚠️  não consegui colocar as datas pela página: {exc}")


def _salvar_diagnostico_calendario(win) -> None:
    """Árvore da janela com o calendário aberto (Documentos\\RPA NF GO -
    calendario.txt) - pra ajustar a escolha pelo calendário se ela falhar."""
    try:
        destino = Path.home() / "Documents" / "RPA NF GO - calendario.txt"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(arvore_da_janela(win, limite=2500), encoding="utf-8")
    except Exception:
        pass


def _preencher_data(win, edit, data: str, log, com_calendario: bool = True) -> None:
    """Data no formato do portal (01/09/2026). Digitação primeiro (sem Esc,
    que em alguns calendários desfaz o valor; Tab confirma), depois apagando
    com Backspace, valor pela acessibilidade e, por fim, pelo calendário."""
    digitos = re.sub(r"\D", "", data)

    def ok() -> bool:
        return re.sub(r"\D", "", _valor(edit)) == digitos

    tentativas = [
        ("^a{DELETE}", data), ("^a{DELETE}", digitos),
        ("{END}" + "{BACKSPACE}" * 12, data), ("{END}" + "{BACKSPACE}" * 12, digitos),
    ]
    for limpar, texto in tentativas:
        try:
            _edge_na_frente()
            edit.set_focus()
            time.sleep(0.2)
            edit.type_keys(limpar, pause=0.02, set_foreground=False)
            edit.type_keys(_literal(texto), pause=0.04, set_foreground=False)
            time.sleep(0.2)
            edit.type_keys("{TAB}", set_foreground=False)
            time.sleep(0.4)
        except Exception:
            pass
        if ok():
            return
    try:
        edit.set_edit_text(data)
        time.sleep(0.3)
    except Exception:
        pass
    if ok():
        return
    antes = _valor(edit)
    if not com_calendario:
        raise ErroAttended(f"[data] a digitação não pegou {data} (ficou '{antes}')")
    _escolher_no_calendario(win, edit, data, log)
    if not ok():
        raise ErroAttended(f"[data] o campo não aceitou {data} (ficou '{_valor(edit)}'; antes '{antes}')")


def _marcar_opcao(win, textos: list[str]) -> bool:
    """Radio "Entrada"/"Saída": no portal o texto fica AO LADO do botão e o
    radio não tem nome próprio (por isso "Saída não encontrada" no 1º
    teste). Tenta pelo nome; senão acha o texto e marca o radio da mesma
    linha mais perto à esquerda; por último clica no próprio texto."""
    alvos = [t.lower() for t in textos]
    for el in _descendentes(win, "RadioButton"):
        if _texto(el).lower() in alvos:
            _acionar(el)
            return True
    rotulo = next((t for t in _descendentes(win, "Text") if _texto(t).lower() in alvos), None)
    if rotulo is None:
        return False
    rr = rotulo.rectangle()
    meio = (rr.top + rr.bottom) / 2
    radios = []
    for el in _descendentes(win, "RadioButton"):
        try:
            r = el.rectangle()
        except Exception:
            continue
        if abs((r.top + r.bottom) / 2 - meio) <= 15 and r.right <= rr.left + 5:
            radios.append((rr.left - r.right, el))
    if radios:
        radio = min(radios, key=lambda x: x[0])[1]
        _acionar(radio)
        try:
            if radio.is_selected():
                return True
        except Exception:
            return True
        radio.click_input()
        return True
    rotulo.click_input()
    return True


def _opcao_marcada(win, textos: list[str]) -> bool:
    """Confere se o radio do texto ficou marcado (quando dá pra saber)."""
    alvos = [t.lower() for t in textos]
    rotulo = next((t for t in _descendentes(win, "Text") if _texto(t).lower() in alvos), None)
    for el in _descendentes(win, "RadioButton"):
        try:
            nome = _texto(el).lower()
            if nome in alvos:
                return bool(el.is_selected())
            if rotulo is not None and not nome:
                rr, r = rotulo.rectangle(), el.rectangle()
                if abs((r.top + r.bottom) / 2 - (rr.top + rr.bottom) / 2) <= 15 and 0 <= rr.left - r.right <= 40:
                    return bool(el.is_selected())
        except Exception:
            continue
    return True  # não deu pra conferir - segue


def _fechar_calendario(win) -> None:
    """Esc + clique no título do formulário (área neutra) - o calendário das
    datas cobre a IE e o Tipo de notas."""
    _edge_na_frente()
    try:
        win.type_keys("{ESC}", set_foreground=False)
    except Exception:
        pass
    titulo = _achar(win, ["Consulta de Notas Recebidas"], tipos=("Text",))
    if titulo is not None:
        try:
            titulo.click_input()
        except Exception:
            pass
    time.sleep(0.3)


def _valor(edit) -> str:
    try:
        return edit.get_value() or ""
    except Exception:
        try:
            return edit.window_text() or ""
        except Exception:
            return ""


def _preencher(edit, valor: str) -> None:
    """Digita e confere; se o campo recusar a digitação (calendário/máscara),
    tenta só os dígitos e por fim põe o valor pela API de acessibilidade."""
    digitos = re.sub(r"\D", "", valor)

    def ok() -> bool:
        return re.sub(r"\D", "", _valor(edit)) == digitos

    # 1º foco pela acessibilidade (funciona mesmo com o calendário cobrindo
    # o campo - foi o que fez a IE ficar vazia no 1º teste), 2º clique
    for focar in ("foco", "clique"):
        for texto in (valor, digitos):
            try:
                _edge_na_frente()
                if focar == "foco":
                    edit.set_focus()
                else:
                    edit.click_input()
                time.sleep(0.2)
                edit.type_keys("^a{DELETE}", pause=0.02, set_foreground=False)
                edit.type_keys(texto, with_spaces=True, pause=0.03, set_foreground=False)
                time.sleep(0.3)
                edit.type_keys("{ESC}", set_foreground=False)  # fecha o autocompletar do Edge
            except Exception:
                pass
            if ok():
                return
    try:
        edit.set_edit_text(valor)
    except Exception:
        pass
    if not ok():
        raise ErroAttended(f"[preencher] o campo não aceitou '{valor}' (ficou '{_valor(edit)}')")


# ---------------------------------------------------------------------------
# Formulário "Consulta de Notas Recebidas"
# ---------------------------------------------------------------------------

def no_formulario(win) -> bool:
    textos = _todos_os_textos(win)
    return "Inscrição Estadual" in textos and ("Tipo de notas" in textos or "Consulta de Notas" in textos)


def garantir_formulario(win, timeout: float = TIMEOUT_PADRAO_S, log=print):
    """Volta pro formulário (Nova consulta) se estiver no resultado; se
    sumiu (sessão caiu / pediu nova autenticação), refaz o caminho com
    preparar_portal; só é fatal se nem assim voltar."""
    if no_formulario(win):
        return win
    botao = _achar(win, ["Nova consulta", "Nova Consulta", "Nova pesquisa"])
    if botao is None and (_eh_tela_historico(_todos_os_textos(win)) or _linhas_historico(win)):
        # depois do download o portal fica no "Histórico de Download de XMLs"
        botao = _achar(win, ["Voltar"], tipos=("Hyperlink", "Button", "Text"), exato=True)
    if botao is not None:
        _acionar(botao)
    win2 = _esperar(lambda: (lambda w: w if no_formulario(w) else None)(conectar_janela()), timeout, 1)
    if win2 is None:
        win2 = preparar_portal(log, timeout=TIMEOUT_CHEGAR_FORMULARIO_S)
    if win2 is None:
        raise ErroFatal(
            "A tela 'Consulta de Notas Recebidas' não está aberta no Edge (sessão expirada?). Faça o "
            "caminho de novo até ela (Acesso Restrito > Baixar XML NFE) e clique em Iniciar."
        )
    return win2


TIMEOUT_CHEGAR_FORMULARIO_S = 15 * 60  # tempo máximo até chegar no formulário
_PASSOS_ATE_FORMULARIO = [
    # (textos do botão/link, rótulo pro log) - clicados sozinhos quando aparecem
    (["Baixar XML NFE", "Baixar XML NF-e"], "Baixar XML NFE"),
    (["Acesso Restrito"], "Acesso Restrito"),
    # sessão expirada: o portal mostra o aviso com um link/botão pra entrar de novo
    # (só detecta: o programa ABRE a página de login pelo endereço, não clica
    # no link - "Certificado Digital" saiu: era a entrada por certificado)
    (["Efetuar login", "Fazer login", "Entrar novamente", "Acessar novamente"], "Entrar de novo"),
    (["Home"], "Home"),  # último recurso: volta pro menu do Acesso Restrito
]
REABRIR_ACESSO_RESTRITO_S = 90  # parado numa tela desconhecida por esse tempo -> abre o Acesso Restrito de novo

# CPF/senha do Acesso Restrito cadastrados no Hub (tela do RPA NF GO) - só
# em memória enquanto o programa roda; usados na "nova autenticação"
# certificado: nome do titular (pessoa ou empresa) cadastrado no Hub - é
# por ele que o certificado é escolhido na janela do Edge (nunca o 1º da lista)
_CREDENCIAL = {"cpf": "", "senha": "", "certificado": ""}
_ULTIMA_AUTENTICACAO = {"quando": 0.0, "falhou": False}


def definir_credencial(cpf: str, senha: str, certificado: str = "") -> None:
    _CREDENCIAL.update(cpf=re.sub(r"\D", "", cpf or ""), senha=senha or "", certificado=(certificado or "").strip())
    _ULTIMA_AUTENTICACAO.update(quando=0.0, falhou=False)
    _AVISO_CERTIFICADO.update(quando=0.0, confirmados=[])


def _literal(texto: str) -> str:
    """type_keys trata + ^ % ~ ( ) { } [ ] como comandos - escapa pra
    digitar a senha exatamente como ela é."""
    return "".join(f"{{{c}}}" if c in "+^%~(){}[]" else c for c in texto)


def _janelas_edge() -> list:
    try:
        return [w for w in Desktop(backend="uia").windows(class_name="Chrome_WidgetWin_1")
                if "edge" in (w.window_text() or "").lower()]
    except Exception:
        return []


# certificados que o Windows/Edge listam mas não servem pro portal (vêm
# antes do certificado da pessoa na lista - era o que o OK/Enter pegava)
_CERT_IGNORAR = ("ms-organization", "microsoft", "windows hello", "localhost")
_AVISO_CERTIFICADO = {"quando": 0.0, "confirmados": []}
_TITULOS_JANELA_CERTIFICADO = ("selecionar um certificado", "selecione um certificado", "select a certificate")
MAX_CERTIFICADOS_POR_JANELA_S = (3, 5 * 60)  # 3 janelas de certificado em 5 min = loop: para de confirmar


def _sem_acento(texto: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in t if not unicodedata.combining(c)).upper()


def _janelas_certificado() -> list:
    """Janela "Selecionar um certificado para autenticação" do Edge (dentro
    da janela do Edge ou como janela própria)."""
    achadas = []
    candidatos = []
    for janela in _janelas_edge():
        try:
            candidatos += [janela] + janela.descendants(control_type="Window")
        except Exception:
            continue
    try:
        candidatos += Desktop(backend="uia").windows()
    except Exception:
        pass
    for dlg in candidatos:
        # título da própria janela do certificado - não a janela do Edge
        # cujo título de aba fale em "Certificado Digital"
        t = _texto(dlg).lower()
        if any(x in t for x in _TITULOS_JANELA_CERTIFICADO) and dlg not in achadas:
            achadas.append(dlg)
    return achadas


def _texto_item(item) -> str:
    """Texto da linha da lista (titular + emissor + série, nas células)."""
    partes = [_texto(item)]
    try:
        partes += [_texto(c) for c in item.descendants()]
    except Exception:
        pass
    return " | ".join(p for p in partes if p)


def _itens_certificado(dlg) -> list:
    for tipo in ("DataItem", "ListItem", "TreeItem"):
        itens = [it for it in _descendentes(dlg, tipo) if _texto_item(it)]
        if itens:
            return itens
    return []


def _escolher_certificado(textos: list[str]) -> tuple[int | None, str]:
    """Índice do certificado certo na lista e o motivo (pro log).

    1. Nome do titular cadastrado no Hub (pessoa ou empresa) - sem acento/caixa.
    2. Sem nome no Hub: o CPF de acesso do Hub no certificado (e-CPF traz
       "NOME:CPF" no titular).
    3. Sem os dois: o único certificado que sobra tirando os do Windows
       (MS-Organization-Access etc.).
    Nada disso -> None: NÃO confirma (o 1º da lista é o errado)."""
    nome = _sem_acento(_CREDENCIAL["certificado"])
    if nome:
        for i, t in enumerate(textos):
            if nome in _sem_acento(t):
                return i, f"titular '{_CREDENCIAL['certificado']}' cadastrado no Hub"
        return None, (f"o certificado '{_CREDENCIAL['certificado']}' (cadastrado no Hub) não está na lista do Edge "
                      "— instale-o no Windows ou confira o nome no Hub")
    cpf = _CREDENCIAL["cpf"]
    if len(cpf) == 11:
        for i, t in enumerate(textos):
            if cpf in re.sub(r"\D", "", t):
                return i, "CPF de acesso do Hub no certificado"
    validos = [i for i, t in enumerate(textos) if not any(x in t.lower() for x in _CERT_IGNORAR)]
    if len(validos) == 1:
        return validos[0], "único certificado de pessoa/empresa na lista"
    return None, ("mais de um certificado na lista e nenhum titular cadastrado no Hub — cadastre o nome do titular "
                  "em RPA NF GO > Credenciais > Certificado")


def _selecionar_item(item) -> None:
    try:
        item.select()
    except Exception:
        try:
            item.click_input()
        except Exception:
            pass
    time.sleep(0.4)


def _item_selecionado(item) -> bool:
    try:
        return bool(item.is_selected())
    except Exception:
        return True  # sem como conferir (alguns Edge não expõem): confia no select


def _confirmar_certificado(log) -> bool:
    """Janela "Selecionar um certificado" do Edge: escolhe o certificado
    pelo titular (ver _escolher_certificado) e só então clica OK. Antes
    clicava OK no que o Edge deixava marcado - o 1º da lista, um
    MS-Organization-Access - e o portal recusava: loop "Entrar de novo" ->
    certificado -> mensagem/Voltar até parar."""
    for dlg in _janelas_certificado():
        ok = _achar(dlg, ["OK"], tipos=("Button",), exato=True)
        if ok is None:
            continue
        agora = time.time()
        recentes = [t for t in _AVISO_CERTIFICADO["confirmados"] if agora - t < MAX_CERTIFICADOS_POR_JANELA_S[1]]
        _AVISO_CERTIFICADO["confirmados"] = recentes
        if len(recentes) >= MAX_CERTIFICADOS_POR_JANELA_S[0]:
            if agora - _AVISO_CERTIFICADO["quando"] > 120:
                _AVISO_CERTIFICADO["quando"] = agora
                log("  ⚠️  O portal pediu o certificado várias vezes seguidas — não vou confirmar de novo sozinho. "
                    "Escolha o certificado na janela do Edge (ou entre com CPF e senha na página).")
            return False
        itens = _itens_certificado(dlg)
        textos = [_texto_item(it) for it in itens]
        indice, motivo = _escolher_certificado(textos)
        if indice is None:
            if agora - _AVISO_CERTIFICADO["quando"] > 120:
                _AVISO_CERTIFICADO["quando"] = agora
                lista = "; ".join(t.split(" | ")[0] for t in textos) or "(lista não lida)"
                log(f"  ⚠️  Janela do certificado aberta, mas não vou escolher sozinho: {motivo}. "
                    f"Certificados na lista: {lista}. Escolha no Edge e clique OK.")
            return False
        item = itens[indice]
        _selecionar_item(item)
        if not _item_selecionado(item):
            _selecionar_item(item)
        if not _item_selecionado(item):
            log("  ⚠️  Não consegui marcar o certificado certo na lista — escolha no Edge e clique OK.")
            return False
        _acionar(ok)
        _AVISO_CERTIFICADO["confirmados"].append(agora)
        log(f"  → escolhi o certificado '{textos[indice].split(' | ')[0]}' ({motivo}) e confirmei")
        time.sleep(2)
        return True
    return False


_NOMES_BARRA_ENDERECO = ("barra de endereços e de pesquisa", "address and search bar")
_BOTOES_LOGIN = ["Autenticar", "Entrar", "Acessar", "Login"]


def _eh_barra_endereco(edit) -> bool:
    """Barra de endereço do Edge (é um Edit da janela, fora da página)."""
    try:
        if (edit.element_info.class_name or "") == "OmniboxViewViews":
            return True
    except Exception:
        pass
    return _texto(edit).lower() in _NOMES_BARRA_ENDERECO


def _edits_da_pagina(win) -> list:
    """Campos Edit SÓ do conteúdo da página (dentro do Document da aba),
    nunca da barra de endereço/pesquisa do Edge. Antes o login pegava o 1º
    Edit da janela inteira - a barra de endereço - e o CPF ia parar lá,
    na frente da URL ("Por favor informe um CPF válido" no portal)."""
    docs = []
    for d in _descendentes(win, "Document"):
        try:
            r = d.rectangle()
            docs.append(((r.right - r.left) * (r.bottom - r.top), d))
        except Exception:
            continue
    if docs:
        pagina = max(docs, key=lambda x: x[0])[1]
        campos = _descendentes(pagina, "Edit")
    else:
        campos = _descendentes(win, "Edit")
    return [e for e in campos if not _eh_barra_endereco(e)]


def _botao_login(win):
    """Botão Autenticar/Entrar da página (nome exato; senão começando com
    ele - ex.: "AUTENTICAR" com ícone, "Entrar »")."""
    botao = _achar(win, _BOTOES_LOGIN, tipos=("Button",), exato=True)
    if botao is not None:
        return botao
    alvos = [b.lower() for b in _BOTOES_LOGIN]
    for el in _descendentes(win, "Button"):
        n = _texto(el).lower()
        if n and any(n.startswith(a) for a in alvos):
            return el
    return None


def _formulario_login(win) -> bool:
    """Página com os campos CPF e Senha (portalsefaz-apps/auth/login-form ou
    "nova autenticação")."""
    return any(_eh_senha(e) for e in _edits_da_pagina(win))


def _tela_autenticacao(win, textos: str) -> bool:
    t = textos.lower()
    if "consulta de notas" in t:
        return False
    if "nova autentica" in t:
        return True
    if not _formulario_login(win):
        return False
    # campo de senha na página + botão de login, ou o endereço/textos de login
    return (_botao_login(win) is not None or "login-form" in _url_atual(win).lower()
            or ("cpf" in t and "senha" in t))


def _eh_senha(edit) -> bool:
    try:
        if bool(edit.element_info.element.CurrentIsPassword):
            return True
    except Exception:
        pass
    # reserva: alguns Edge não expõem IsPassword - o nome do campo diz
    n = _texto(edit).lower()
    return "senha" in n or "password" in n


def _campo_cpf(edits: list, senha):
    """Campo CPF da página: pelo nome/dica ("CPF", "usuário", "login");
    senão o campo de texto logo ACIMA (ou à esquerda) do de senha."""
    outros = [e for e in edits if e is not senha and not _eh_senha(e)]
    for e in outros:
        n = _texto(e).lower()
        if any(x in n for x in ("cpf", "usuário", "usuario", "login")):
            return e
    try:
        rs = senha.rectangle()
        antes = [e for e in outros if e.rectangle().top <= rs.top + 5]
        if antes:
            return max(antes, key=lambda e: (e.rectangle().top, e.rectangle().left))
    except Exception:
        pass
    return outros[0] if outros else None


def _foco_na_barra_endereco(win) -> bool:
    try:
        from pywinauto.uia_defines import IUIA
        from pywinauto.uia_element_info import UIAElementInfo
        from pywinauto.controls.uiawrapper import UIAWrapper
        el = IUIA().iuia.GetFocusedElement()
        return el is not None and _eh_barra_endereco(UIAWrapper(UIAElementInfo(el)))
    except Exception:
        return False


_NOMES_BALAO_SENHAS = ("senhas salvas", "saved passwords", "gerenciar senhas", "manage passwords",
                       "senha salva", "saved password")
_BOTOES_FECHAR_BALAO = ("fechar", "close", "x", "×")


def _fechar_balao_senhas(campo=None) -> bool:
    """Balão "Senhas salvas" do Edge (abre embaixo do campo CPF com os logins
    guardados e cobre o campo Senha): fecha no X do próprio balão e manda
    Esc no campo. O conteúdo do balão (CPFs/usuários guardados) não é lido
    nem vai pro log - só o nome do balão e do botão. True se achou o balão.

    NUNCA passe o campo CPF aqui: o CPF do portal tem máscara (jquery
    inputmask, undoOnEscape) e Esc nele desfaz o que foi digitado - o campo
    volta ao valor de quando ganhou o foco, ou seja, VAZIO. Era isso que
    apagava o CPF ao ir para a senha (v3.9 a 3.11). O Esc vai só no campo
    Senha, que não tem máscara."""
    achou = False
    janelas = []
    try:
        janelas = [w for w in Desktop(backend="uia").windows()
                   if (w.element_info.class_name or "").startswith("Chrome_WidgetWin")]
    except Exception:
        pass
    for janela in janelas:
        try:
            nomes = [(el, _texto(el).lower()) for el in janela.descendants()
                     if el.element_info.control_type in ("Pane", "Group", "Window", "Text", "List", "Custom")]
        except Exception:
            continue
        for el, n in nomes:
            if not any(b in n for b in _NOMES_BALAO_SENHAS):
                continue
            achou = True
            # sobe até o contêiner do balão e clica no X dele
            alvo = el
            for _ in range(4):
                try:
                    botoes = [b for b in alvo.descendants(control_type="Button")
                              if _texto(b).lower() in _BOTOES_FECHAR_BALAO]
                except Exception:
                    botoes = []
                if botoes:
                    try:
                        _acionar(botoes[0])
                    except Exception:
                        pass
                    break
                try:
                    alvo = alvo.parent()
                except Exception:
                    break
                if alvo is None:
                    break
            break
        if achou:
            break
    if campo is not None:
        try:
            campo.type_keys("{ESC}", set_foreground=False)
        except Exception:
            pass
    time.sleep(0.3)
    return achou


def _focar_campo(edit, sem_clique: bool = False) -> None:
    """Foco no campo da PÁGINA (clique nele; set_focus como reserva) e
    confere que o foco não ficou na barra de endereço. sem_clique: só
    set_focus (campo Senha: um clique ali podia cair no balão "Senhas
    salvas" do Edge e escolher um login guardado)."""
    try:
        if sem_clique:
            edit.set_focus()
        else:
            edit.click_input()
    except Exception:
        try:
            edit.set_focus()
        except Exception:
            edit.click_input()
    time.sleep(0.25)
    if _foco_na_barra_endereco(_janela_portal() or edit):
        edit.set_focus()
        time.sleep(0.25)


def _digitar_conferindo(edit, texto: str, so_digitos: bool = False) -> bool:
    """Digita no campo da página e confere que o valor ficou NELE (duas
    tentativas). so_digitos: compara só os números (o campo pode pôr máscara)."""
    def ok() -> bool:
        v = _valor(edit)
        return (re.sub(r"\D", "", v) == re.sub(r"\D", "", texto)) if so_digitos else v == texto
    if ok():
        return True
    for _ in range(2):
        try:
            _focar_campo(edit)
            if _foco_na_barra_endereco(_janela_portal() or edit):
                return False  # nunca digita credencial na barra de endereço
            edit.type_keys("^a{DELETE}", set_foreground=False)
            if so_digitos:
                # campo com máscara (CPF): só os números, sem pressa, e
                # espera a máscara terminar de formatar antes de conferir
                edit.type_keys(re.sub(r"\D", "", texto), pause=0.08, set_foreground=False)
                time.sleep(0.6)
            else:
                edit.type_keys(_literal(texto), pause=0.03, set_foreground=False)
                time.sleep(0.3)
        except Exception:
            pass
        if ok():
            return True
    return False


def _cpf_no_campo(cpf) -> bool:
    """O campo CPF tem os 11 dígitos do CPF do Hub? (não loga o valor)"""
    return re.sub(r"\D", "", _valor(cpf)) == re.sub(r"\D", "", _CREDENCIAL["cpf"])


def _digitar_senha(senha) -> None:
    """Foco na Senha sem clique (o clique podia cair no balão), fecha o
    balão (Esc só aqui, no campo Senha) e digita a senha do Hub."""
    _focar_campo(senha, sem_clique=True)
    _fechar_balao_senhas(senha)  # ao focar a Senha o balão pode abrir de novo
    senha.type_keys("^a{DELETE}", set_foreground=False)
    senha.type_keys(_literal(_CREDENCIAL["senha"]), with_spaces=True, pause=0.03, set_foreground=False)
    _fechar_balao_senhas(senha)


def _autenticar(win, log) -> None:
    """Tela "Este módulo requer nova autenticação com seu CPF e Senha":
    preenche com o CPF/senha cadastrados no Hub e clica em Autenticar.
    Só UMA tentativa por vez (senha errada repetida pode bloquear o
    acesso); se voltar a pedir logo em seguida, para e avisa."""
    if not _CREDENCIAL["senha"]:
        if not _ULTIMA_AUTENTICACAO["falhou"]:
            log("  ⚠️  O portal pediu CPF e senha, mas não há credencial cadastrada no Hub "
                "(RPA NF GO > Credenciais). Preencha na janela do Edge ou cadastre no Hub.")
            _ULTIMA_AUTENTICACAO["falhou"] = True
        return
    if _ULTIMA_AUTENTICACAO["falhou"]:
        return
    if time.time() - _ULTIMA_AUTENTICACAO["quando"] < 60:
        log("  ⚠️  O portal pediu a senha de novo logo depois de autenticar — confira o CPF/senha "
            "cadastrados no Hub. Não vou tentar de novo sozinho (evita bloquear o acesso).")
        _ULTIMA_AUTENTICACAO["falhou"] = True
        return
    # CPF/senha do Hub SÓ na página do portal da SEFAZ-GO - nunca em outro
    # site (ex.: login da AR Soluti aberto por engano numa aba)
    no_portal = _no_portal(win)
    if no_portal is False or (no_portal is None and not re.match(_TITULO_JANELA, _texto(win) or "")):
        log("  ⚠️  Página de login FORA do portal da SEFAZ-GO — não vou digitar CPF/senha aqui.")
        return
    # CPF/senha só na janela que o PRÓPRIO programa abriu (perfil do robô,
    # sem senhas salvas). No Edge do dia a dia da pessoa (perfil "Pessoal")
    # o preenchimento automático dela trocava o CPF e a senha.
    if not _eh_janela_robo(win):
        log("  ⚠️  Esta página de login está no Edge do dia a dia (não é o Edge do robô) — "
            "não vou digitar CPF/senha nela.")
        return
    edits = _edits_da_pagina(win)
    senha = next((e for e in edits if _eh_senha(e)), None)
    if senha is None:
        log("  ⚠️  Não achei o campo de senha na página de login — preencha no Edge.")
        return
    cpf = _campo_cpf(edits, senha)
    _edge_na_frente()
    if not _portal_na_frente(win):
        log("  ⚠️  Outra janela ficou na frente do Edge do robô — não vou digitar CPF/senha "
            "(as teclas iriam para ela). Tento de novo em seguida.")
        return
    if _CREDENCIAL["cpf"]:
        if cpf is None:
            log("  ⚠️  Não achei o campo CPF na página de login — não vou digitar nada (preencha no Edge).")
            _ULTIMA_AUTENTICACAO["falhou"] = True
            return
        if not _digitar_conferindo(cpf, _CREDENCIAL["cpf"], so_digitos=True):
            log("  ⚠️  O campo CPF não ficou com o CPF do Hub — não vou enviar a senha. Preencha no Edge.")
            _ULTIMA_AUTENTICACAO["falhou"] = True
            return
    # o Edge abre o balão "Senhas salvas" embaixo do CPF, por cima da Senha.
    # Fecha pelo X (sem Esc no CPF: a máscara do campo apagaria o CPF) e o
    # Esc, se precisar, vai no campo Senha depois do foco.
    if _fechar_balao_senhas():
        log("  → balão 'Senhas salvas' do Edge aberto — fechei antes da senha")
    try:
        if not _portal_na_frente(win):
            log("  ⚠️  Outra janela ficou na frente do Edge do robô — não vou digitar a senha.")
            return
        _digitar_senha(senha)
    except Exception as exc:
        log(f"  ⚠️  Não consegui digitar a senha: {exc}")
        return
    if cpf is not None and _CREDENCIAL["cpf"] and not _cpf_no_campo(cpf):
        # o CPF sumiu (ou foi trocado por um login guardado do Edge) depois
        # da senha: redigita o CPF e a senha UMA vez e confere de novo.
        # O valor do campo nunca vai pro log.
        log("  → o CPF do campo ficou vazio/diferente depois da senha — digitando CPF e senha de novo")
        ok = _digitar_conferindo(cpf, _CREDENCIAL["cpf"], so_digitos=True)
        _fechar_balao_senhas()
        if ok:
            try:
                _digitar_senha(senha)
            except Exception as exc:
                log(f"  ⚠️  Não consegui digitar a senha: {exc}")
                return
        if not (ok and _cpf_no_campo(cpf)):
            log("  ⚠️  O CPF não permaneceu no campo depois de digitar a senha (tentei 2 vezes) — "
                "não vou enviar. Preencha no Edge.")
            _ULTIMA_AUTENTICACAO["falhou"] = True
            return
        log("  ✔ CPF conferido de novo no campo")
    if _foco_na_barra_endereco(win):
        log("  ⚠️  O foco foi para a barra de endereço — não vou enviar. Preencha no Edge.")
        _ULTIMA_AUTENTICACAO["falhou"] = True
        return
    botao = _botao_login(win)
    if botao is not None:
        _acionar(botao)
    else:
        senha.type_keys("{ENTER}", set_foreground=False)
    log("  → nova autenticação enviada com o CPF/senha do Hub — aguardando o portal...")
    # Espera a tela de autenticação SAIR antes de seguir. Antes eram 3 s
    # fixos: com o portal lento a mesma tela ainda estava lá, contava como
    # "pediu a senha de novo" e o programa nunca mais autenticava sozinho no
    # lote (era o que impedia voltar depois que a sessão expirava).
    def _saiu():
        w = _janela_portal()
        return w is not None and not _tela_autenticacao(w, _todos_os_textos(w))
    if _esperar(_saiu, TIMEOUT_AUTENTICACAO_S, 1):
        _ULTIMA_AUTENTICACAO["quando"] = time.time()
        log("  ✔ nova autenticação aceita")
    else:
        _ULTIMA_AUTENTICACAO["falhou"] = True
        log(f"  ⚠️  Depois de {TIMEOUT_AUTENTICACAO_S} s o portal continua pedindo CPF e senha — confira os dados "
            "cadastrados no Hub. Não vou tentar de novo sozinho (evita bloquear o acesso); preencha no Edge.")


_ULTIMO_VOLTAR = {"quando": 0.0}
TIMEOUT_AUTENTICACAO_S = 45


def _sem_permissao(textos: str) -> bool:
    t = (textos or "").lower()
    return "não tem permissão" in t or "nao tem permissao" in t


class ErroSemPermissao(ErroAttended):
    """O portal respondeu "Você não tem permissão para acessar esta página"
    (às vezes junto com "Sem Resultados!") - NÃO é consulta sem movimento."""


def _voltar_se_sem_permissao(win, textos: str, log, qualquer_mensagem: bool = False) -> bool:
    """Mensagem de Atenção / "Você não tem permissão para acessar esta
    página" com opção Voltar: clica em Voltar (volta pra tela anterior).
    qualquer_mensagem=True: em qualquer tela que não seja menu/formulário/
    histórico/login (chamado só quando nada mais conhecido foi achado)."""
    t = textos.lower()
    if not qualquer_mensagem and not ("não tem permissão" in t or "nao tem permissao" in t
                                      or "atenção" in t or "atencao" in t):
        return False
    if not _sem_permissao(textos) and (
            arquivos.sem_resultado(textos) or "consulta de notas" in t or _eh_tela_historico(textos)):
        # "Sem Resultados!" sozinho também vem com Atenção - é resultado, não
        # erro. Com "não tem permissão" junto (print do escritório), volta.
        return False
    if time.time() - _ULTIMO_VOLTAR["quando"] < 20:  # nunca fica indo e voltando
        return False
    voltar = _achar(win, ["Voltar"], tipos=("Button", "Hyperlink", "Text"), exato=True)
    if voltar is None:
        return False
    _ULTIMO_VOLTAR["quando"] = time.time()
    _acionar(voltar)
    log("  → a página mostrou uma mensagem — cliquei em Voltar")
    return True


def preparar_portal(log=print, deve_parar=None, timeout: float = TIMEOUT_CHEGAR_FORMULARIO_S):
    """Garante o Edge na tela "Consulta de Notas Recebidas".

    - Edge não aberto no portal -> abre sozinho (Acesso Restrito).
    - Janela do certificado -> escolhe o certificado pelo titular do Hub e confirma.
    - "Este módulo requer nova autenticação" -> CPF/senha do Hub + Autenticar.
    - Card "Acesso Restrito" / "Baixar XML NFE" -> clica.
    - "Verify you are human" -> espera a pessoa (nunca clica).
    Chegou no formulário -> devolve a janela."""
    win = _janela_portal()
    if win is not None and _no_portal(win) is not False and no_formulario(win):
        return conectar_janela()
    if _janela_robo() is None:
        # sem a janela do robô (a da pessoa só serve se já estiver no
        # formulário, visto acima): abre a página de login no Edge do robô -
        # não mexe nas janelas da pessoa (favoritos, senhas salvas, outras abas)
        log("Abrindo a página de login do portal da SEFAZ-GO no Edge do robô...")
        abrir_portal()
        if _esperar(lambda: (lambda w: w is not None and _no_portal(w) is True)(_janela_portal()), 30, 1) is None:
            log("  ⚠️  a janela do portal ainda não apareceu — sigo esperando")

    log("Indo até a tela 'Consulta de Notas Recebidas'...")
    ultimo_clique: dict = {}
    avisou_verificacao = False
    abriu_robo, avisou_robo = 0, False
    prazo = time.time() + timeout
    ultimo_progresso = time.time()   # último clique/autenticação que fez a página andar
    reabriu = 0
    while time.time() < prazo:
        if deve_parar and deve_parar():
            raise ErroParado("Parado antes de começar.")
        _checar_parada()
        _confirmar_certificado(log)
        win = _janela_portal()
        if win is not None and _no_portal(win) is False:
            reiniciar_navegador(log, f"a aba está fora do portal ({_host(_url_atual(win))})")
            ultimo_progresso = time.time()
            continue
        if win is not None:
            if no_formulario(win):
                log("✔ Tela 'Consulta de Notas Recebidas' aberta — começando.")
                return conectar_janela()
            textos = _todos_os_textos(win)
            if _tela_autenticacao(win, textos):
                if not _eh_janela_robo(win):
                    # a página de login achada é do Edge da pessoa: abre (de
                    # novo) o Edge do robô e entra por ele
                    if abriu_robo < 3:
                        abriu_robo += 1
                        log("  → a página de login aberta é do Edge do dia a dia — abrindo o Edge do robô "
                            "(sem senhas salvas) para entrar por ele")
                        abrir_portal()
                        _esperar(lambda: _janela_robo() is not None, 30, 1)
                    elif not avisou_robo:
                        avisou_robo = True
                        log("  ⚠️  Não consegui abrir o Edge do robô — não vou digitar CPF/senha no Edge do "
                            "dia a dia. Feche o Edge e clique em Iniciar de novo.")
                    time.sleep(2)
                    continue
                _autenticar(win, log)
                ultimo_progresso = time.time()
                time.sleep(2)
                continue
            if "verify you are human" in textos.lower():
                if not avisou_verificacao:
                    log("  ⚠️  A Cloudflare pediu confirmação: clique em 'Verify you are human' no Edge.")
                    avisou_verificacao = True
                ultimo_progresso = time.time()
                time.sleep(2)
                continue
            if _voltar_se_sem_permissao(win, textos, log):
                time.sleep(2)
                continue
            clicou = False
            pagina_de_login = _formulario_login(win)
            for textos_botao, rotulo in _PASSOS_ATE_FORMULARIO:
                if rotulo == "Entrar de novo" and pagina_de_login:
                    # página com CPF e Senha: entra por eles (como antes), nunca
                    # pelo link "Certificado Digital" - era o loop do certificado
                    continue
                if rotulo == "Home":
                    # tela desconhecida (mensagem qualquer): Voltar antes do Home
                    if _voltar_se_sem_permissao(win, textos, log, qualquer_mensagem=True):
                        clicou = True
                        break
                el = _achar(win, textos_botao, tipos=("Hyperlink", "Button", "ListItem"))
                if el is not None and rotulo == "Entrar de novo":
                    if time.time() - ultimo_clique.get(rotulo, 0) > 20:
                        ultimo_clique[rotulo] = time.time()
                        log("  → sessão expirada — abrindo a página de login do portal")
                        _login_de_novo_esperado()
                        if not _navegar_para(URL_LOGIN):
                            abrir_portal()
                        clicou = True
                    break
                # não repete o mesmo clique antes de a página ter tempo de abrir
                if el is not None and time.time() - ultimo_clique.get(rotulo, 0) > 10:
                    try:
                        _acionar(el)
                        ultimo_clique[rotulo] = time.time()
                        log(f"  → cliquei em '{rotulo}'")
                        clicou = True
                    except Exception:
                        pass
                    break
            if clicou:
                ultimo_progresso = time.time()
                time.sleep(2)
                continue
        # nada conhecido na tela (aviso de sessão expirada sem link, página de
        # erro, aba em branco): abre o Acesso Restrito de novo na mesma janela
        if time.time() - ultimo_progresso > REABRIR_ACESSO_RESTRITO_S and reabriu < 3:
            reabriu += 1
            ultimo_progresso = time.time()
            log("  ↻ tela sem caminho conhecido (sessão expirada?) — abrindo a página de login do portal de novo...")
            _login_de_novo_esperado()
            if not _navegar_para(URL_LOGIN):
                abrir_portal()
            time.sleep(3)
            continue
        time.sleep(2)
    raise ErroFatal(f"Passaram {int(timeout // 60)} minutos sem chegar na tela 'Consulta de Notas Recebidas'. "
                    "Clique em Iniciar de novo quando ela estiver aberta.")


def _navegar_para(url: str) -> bool:
    """Digita o endereço na barra do Edge do portal (Ctrl+L) - mesma janela,
    mesma sessão do certificado. False se não achou a janela."""
    win = _janela_portal()
    if win is None:
        return False
    try:
        win.set_focus()
        time.sleep(0.3)
        win.type_keys("^l", set_foreground=True)
        time.sleep(0.3)
        win.type_keys(_literal(url) + "{ENTER}", pause=0.01, set_foreground=False)
        return True
    except Exception:
        return False


def _aguardar_verificacao(win, log) -> None:
    """Verificação da Cloudflare: no Edge do escritório passa sozinha. Se
    pedir clique, AVISA e espera a pessoa clicar - o programa nunca clica
    nela."""
    def estado():
        textos = _todos_os_textos(conectar_janela()).lower()
        if "sucesso" in textos or "success" in textos:
            return "ok"
        if "verify you are human" in textos or "verifique se você é humano" in textos or "confirme que" in textos:
            return "pede"
        return None

    situacao = _esperar(estado, 20, 1)
    if situacao in ("ok", None):
        return  # passou, ou o quadro não aparece na árvore de acessibilidade (segue; o Pesquisar dirá)
    log("  ⚠️  A Cloudflare pediu confirmação: clique em 'Verify you are human' na janela do Edge.")
    if _esperar(lambda: estado() == "ok", TIMEOUT_VERIFICACAO_S, 2) is None:
        raise ErroAttended("[consulta] ninguém confirmou a verificação da Cloudflare a tempo")


def pesquisar(win, data_inicial: str, data_final: str, ie: str, tipo: str, log):
    periodo = _edits_abaixo_do_rotulo(win, r"^\s*Per[ií]odo")
    if len(periodo) < 2:
        raise ErroAttended("[consulta] campos do Período (data inicial/final) não encontrados")
    campos_ie = _edits_abaixo_do_rotulo(win, r"^\s*Inscri[çc][ãa]o\s+Estadual")
    if not campos_ie:
        raise ErroAttended("[consulta] campo Inscrição Estadual não encontrado")
    campo_ie = campos_ie[0]

    # IE e Tipo ANTES das datas: o calendário das datas abre por cima deles
    _fechar_calendario(win)
    _preencher(campo_ie, ie)
    if not _marcar_opcao(win, TEXTOS_TIPO[tipo]):
        raise ErroAttended(f"[consulta] opção '{TEXTOS_TIPO[tipo][0]}' (Tipo de notas) não encontrada")
    # "Modelo da NF-e" já vem "Todos" (prints do escritório) - não mexe

    # datas: campos somente leitura com calendário -> primeiro direto na
    # página; digitação/calendário só se ainda não pegou
    def _datas_ok() -> bool:
        return all(re.sub(r"\D", "", _valor(c)) == re.sub(r"\D", "", d)
                   for c, d in ((periodo[0], data_inicial), (periodo[1], data_final)))

    if not _datas_ok():
        # cada data: calendário com o mouse (como uma pessoa faz) > teclado
        # do calendário > digitação. Nada disso usa a barra de endereço.
        # Antes, a 1ª falha do calendário pulava direto pro javascript: na
        # barra de endereço (o "código na URL" antes da data).
        for campo, data in ((periodo[0], data_inicial), (periodo[1], data_final)):
            for metodo in (_escolher_no_calendario, _data_pelo_teclado,
                           lambda w, c, d, lg: _preencher_data(w, c, d, lg, com_calendario=False)):
                if re.sub(r"\D", "", _valor(campo)) == re.sub(r"\D", "", data):
                    break
                try:
                    metodo(win, campo, data, log)
                except ErroParado:
                    raise
                except Exception as exc:
                    log(f"  ({exc})")
                    if metodo is _escolher_no_calendario:
                        _salvar_diagnostico_calendario(win)
                finally:
                    _fechar_calendario(win)
        if not _datas_ok():
            _datas_pela_pagina(win, data_inicial, data_final, log)  # último recurso
    win = conectar_janela()
    periodo = _edits_abaixo_do_rotulo(win, r"^\s*Per[ií]odo") or periodo

    # confere tudo de novo (a página pode apagar campo ao perder o foco)
    for campo, valor in ((periodo[0], data_inicial), (periodo[1], data_final), (campo_ie, ie)):
        if re.sub(r"\D", "", _valor(campo)) != re.sub(r"\D", "", valor):
            if campo is campo_ie:
                _preencher(campo, valor)
            else:
                _preencher_data(win, campo, valor, log)
            _fechar_calendario(win)
    log(f"  Período {_valor(periodo[0])} a {_valor(periodo[1])} · IE {_valor(campo_ie)} · {TEXTOS_TIPO[tipo][0]}")
    if not _opcao_marcada(win, TEXTOS_TIPO[tipo]):
        _marcar_opcao(win, TEXTOS_TIPO[tipo])

    _aguardar_verificacao(win, log)

    botao = _achar(conectar_janela(), ["Pesquisar", "Consultar"], tipos=("Button",))
    if botao is None:
        raise ErroAttended("[consulta] botão 'Pesquisar' não encontrado")
    _acionar(botao)

    def resultado():
        w = conectar_janela()
        textos = _todos_os_textos(w)
        if _sem_permissao(textos):
            return "sem_permissao"
        if _achar(w, ["Baixar todos"]) is not None or arquivos.sem_resultado(textos):
            return w
        return None

    win = _esperar(resultado, TIMEOUT_PESQUISA_S, 1.5)
    if win is None:
        raise ErroAttended("[consulta] o resultado da pesquisa não apareceu a tempo")
    if win == "sem_permissao":
        # "Sem Resultados!" + "Você não tem permissão..." não é sem movimento:
        # Voltar e a consulta é refeita (ver processar_consulta)
        w = conectar_janela()
        _ULTIMO_VOLTAR["quando"] = 0.0
        _voltar_se_sem_permissao(w, _todos_os_textos(w), log)
        raise ErroSemPermissao("[consulta] o portal respondeu 'Você não tem permissão para acessar esta página'")
    return win


def print_da_janela(win) -> bytes:
    imagem = win.capture_as_image()
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG")
    return buffer.getvalue()


def arvore_da_janela(win, limite: int = 4000) -> str:
    """Lista dos elementos da janela como a automação enxerga (tipo, nome,
    id, posição) - pra ajustar o programa a partir do PC de verdade."""
    linhas = [f"janela: {_texto(win)}"]
    try:
        for i, el in enumerate(win.descendants()):
            if i >= limite:
                linhas.append(f"... (parou em {limite} elementos)")
                break
            try:
                info = el.element_info
                r = info.rectangle
                linhas.append(
                    f"{info.control_type:<12} | nome='{(info.name or '')[:120]}' | id='{info.automation_id}' "
                    f"| classe='{info.class_name}' | ({r.left},{r.top},{r.right},{r.bottom})"
                )
            except Exception:
                continue
    except Exception as exc:
        linhas.append(f"(erro lendo a árvore: {exc})")
    return "\n".join(linhas)


def print_do_erro() -> "bytes | None":
    """Print da tela no momento do erro (janela do Edge; sem ela, a tela
    inteira) - vai pra grade do Hub ("Tela do erro") e pra pasta _ERROS.
    Nunca levanta: um erro ao tirar o print não pode esconder o erro real."""
    try:
        win = _janela_portal()
        if win is not None:
            return print_da_janela(win)
    except Exception:
        pass
    try:
        from PIL import ImageGrab
        buffer = io.BytesIO()
        ImageGrab.grab(all_screens=True).save(buffer, format="PNG")
        return buffer.getvalue()
    except Exception:
        return None


def _guardar_print_erro(pasta_raiz: Path, empresa: dict, competencia: dict, png: "bytes | None", erro: str = "") -> "Path | None":
    """Print + texto do erro + árvore de elementos da janela, em
    RPA NF GO/_ERROS/<MMAAAA>/ (mesmo nome, .png e .txt)."""
    try:
        pasta = pasta_raiz / arquivos.PASTA_RAIZ / "_ERROS" / arquivos.competencia_pasta(competencia["mm_aaaa"])
        pasta.mkdir(parents=True, exist_ok=True)
        base = f"{empresa['codigo']}_{(empresa.get('obrigacao') or '').upper()}_{time.strftime('%Y%m%d_%H%M%S')}"
        if png:
            (pasta / f"{base}.png").write_bytes(png)
        win = _janela_portal()
        arvore = arvore_da_janela(win) if win is not None else "(janela do portal não encontrada)"
        (pasta / f"{base}.txt").write_text(f"ERRO: {erro}\n\n{arvore}", encoding="utf-8")
        return pasta
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Download (fila do portal + pasta Downloads)
# ---------------------------------------------------------------------------

def _pastas_download() -> list[Path]:
    """Onde o Edge pode salvar: pasta Downloads do Windows (pode estar em
    outro disco/OneDrive), a pasta configurada no próprio Edge (Configurações
    > Downloads > Local) e a Downloads do perfil."""
    pastas = [PASTA_BAIXANDO, Path.home() / "Downloads"]
    try:
        import ctypes
        from ctypes import wintypes
        import uuid
        guid = uuid.UUID("{374DE290-123F-4565-9164-39C4925E467B}")  # FOLDERID_Downloads

        class _GUID(ctypes.Structure):
            _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]
        g = _GUID(guid.fields[0], guid.fields[1], guid.fields[2], (ctypes.c_ubyte * 8)(*guid.bytes[8:]))
        caminho = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(caminho)) == 0:
            pastas.append(Path(caminho.value))
            ctypes.windll.ole32.CoTaskMemFree(caminho)
    except Exception:
        pass
    try:
        import json
        dados = Path.home() / "AppData" / "Local" / "Microsoft" / "Edge" / "User Data"
        for pref in list(PERFIL_EDGE.glob("*/Preferences")) + list(dados.glob("*/Preferences")):
            try:
                d = json.loads(pref.read_text(encoding="utf-8", errors="ignore"))
                pasta = (d.get("download") or {}).get("default_directory")
                if pasta:
                    pastas.append(Path(pasta))
            except Exception:
                continue
    except Exception:
        pass
    unicas = []
    for p in pastas:
        if p.exists() and p not in unicas:
            unicas.append(p)
    return unicas or [Path.home() / "Downloads"]


def _novo_arquivo_downloads(pastas, referencia: float, nome_esperado: str = ""):
    """Arquivo .zip/.xml novo (mtime >= referencia) com tamanho estável, em
    qualquer das pastas. Com nome_esperado (o "Arquivo" da linha do
    histórico do portal), só aceita esse arquivo - o Edge pode acrescentar
    " (1)" se já existir um igual."""
    if isinstance(pastas, Path):
        pastas = [pastas]
    candidatos = []
    base = Path(nome_esperado).stem.lower() if nome_esperado else ""
    for pasta in pastas:
        for padrao in ("*.zip", "*.xml"):
            try:
                candidatos += [p for p in pasta.glob(padrao) if p.stat().st_mtime >= referencia
                               and (not base or p.stem.lower().startswith(base))]
            except OSError:
                continue
    if not candidatos:
        return None
    candidato = max(candidatos, key=lambda p: p.stat().st_mtime)
    try:
        t1 = candidato.stat().st_size
        time.sleep(1.5)
        t2 = candidato.stat().st_size
    except OSError:
        return None
    return candidato if t1 > 0 and t1 == t2 else None


_DIAG_DOWNLOAD = {"erro": "", "desde": 0.0, "avisou": False}


def _achar_rapido(janela, nome: str, tipo: "str | None" = "Button"):
    """Elemento por NOME (+ tipo, se dado) com a busca nativa do Windows
    (UIA FindFirst) - não monta a página inteira elemento por elemento (era
    o que deixava lento procurar o "Salvar" na janela do Edge)."""
    try:
        from pywinauto.controls.uiawrapper import UIAWrapper
        from pywinauto.uia_defines import IUIA
        from pywinauto.uia_element_info import UIAElementInfo
        uia = IUIA()
        cond = uia.iuia.CreatePropertyCondition(uia.UIA_dll.UIA_NamePropertyId, nome)
        if tipo:
            cond = uia.iuia.CreateAndCondition(
                cond, uia.iuia.CreatePropertyCondition(uia.UIA_dll.UIA_ControlTypePropertyId,
                                                       uia.known_control_types[tipo]))
        raiz = janela.element_info.element if hasattr(janela, "element_info") else janela
        el = raiz.FindFirst(uia.tree_scope["descendants"], cond)
        return UIAWrapper(UIAElementInfo(el)) if el else None
    except Exception as exc:
        _DIAG_DOWNLOAD["erro"] = f"{type(exc).__name__}: {exc}"
        return None


def _botao_do_balao(janela, nome: str):
    """Botão do balão de download: busca nativa direto; senão acha o painel
    "Downloads" (pelo nome) e procura o botão só dentro dele (pequeno)."""
    botao = _achar_rapido(janela, nome)
    if botao is not None:
        return botao
    painel = _achar_rapido(janela, "Downloads", tipo=None)
    if painel is None:
        return None
    try:
        return next((b for b in painel.descendants(control_type="Button") if _texto(b) == nome), None)
    except Exception as exc:
        _DIAG_DOWNLOAD["erro"] = f"{type(exc).__name__}: {exc}"
        return None


def _janelas_do_edge():
    portal = _janela_portal()
    if portal is None:
        return []
    try:
        pid = portal.element_info.process_id
        outras = [j for j in Desktop(backend="uia").windows(process=pid) if j.handle != portal.handle]
    except Exception:
        outras = []
    return [portal] + outras  # o balão de Downloads pode ser da janela principal ou à parte


def _salvar_como_em(pasta: Path, log) -> bool:
    """Janela "Salvar como" do Windows: grava direto na pasta da empresa
    (campo Nome = caminho completo + nome sugerido) e confirma substituir
    se já existir. True se conseguiu."""
    dialogo = _esperar(lambda: next(iter(Desktop(backend="uia").windows(title_re="Salvar como|Save as")), None), 15, 0.5)
    if dialogo is None:
        return False
    try:
        campo = None
        for criterio in ({"auto_id": "1001", "control_type": "Edit"}, {"control_type": "Edit", "found_index": 0}):
            try:
                campo = dialogo.child_window(**criterio).wrapper_object()
                break
            except Exception:
                continue
        if campo is None:
            return False
        sugerido = Path(_valor(campo) or "download.zip").name
        pasta.mkdir(parents=True, exist_ok=True)
        campo.set_edit_text(str(pasta / sugerido))
        campo.type_keys("{ENTER}", set_foreground=False)
        time.sleep(1)
        # "já existe, deseja substituir?" -> Sim
        confirma = next(iter(Desktop(backend="uia").windows(title_re="Confirmar Salvar como|Confirm Save As")), None)
        if confirma is not None:
            sim = _achar_rapido(confirma, "Sim") or _achar_rapido(confirma, "Yes")
            if sim is not None:
                _acionar(sim)
        log(f"  (Salvar como → {pasta}\\{sugerido})")
        return True
    except Exception as exc:
        log(f"  ⚠️  Não consegui responder a janela 'Salvar como': {exc}")
        return False


def _aceitar_prompt_download(pasta_destino: Path, log) -> None:
    """Edge configurado pra perguntar o que fazer com cada download (balão
    "O que você quer fazer com ...zip? Abrir / Salvar como / Salvar", preso
    à janela do Edge): "Salvar como" e grava DIRETO na pasta da empresa;
    se a janela de salvar não abrir, "Salvar" (vai pra Downloads)."""
    if not _DIAG_DOWNLOAD["desde"]:
        _DIAG_DOWNLOAD.update(desde=time.time(), avisou=False, erro="")
    janelas = _janelas_do_edge()
    for janela in janelas:
        salvar_como = _botao_do_balao(janela, "Salvar como")
        if salvar_como is not None:
            log(f"  Edge perguntou onde salvar — Salvar como → {pasta_destino}")
            _acionar(salvar_como)
            if _salvar_como_em(pasta_destino, log):
                _DIAG_DOWNLOAD["desde"] = 0.0
                return
        salvar = _botao_do_balao(janela, "Salvar")
        if salvar is not None:
            _acionar(salvar)
            log("  (Edge perguntou o que fazer — cliquei em Salvar; o arquivo vai pra Downloads)")
            _DIAG_DOWNLOAD["desde"] = 0.0
            return
    # balão não encontrado: depois de 20 s avisa uma vez e guarda o que o
    # Windows mostra das janelas do Edge, pra ajustar
    if not _DIAG_DOWNLOAD["avisou"] and time.time() - _DIAG_DOWNLOAD["desde"] > 20:
        _DIAG_DOWNLOAD["avisou"] = True
        destino = Path.home() / "Documents" / "RPA NF GO - downloads.txt"
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(
                f"erro da busca: {_DIAG_DOWNLOAD['erro'] or '-'}\n\n"
                + "\n\n".join(arvore_da_janela(j, limite=1500) for j in janelas[:3]),
                encoding="utf-8")
        except Exception:
            pass
        log("  ⚠️  Ainda não achei os botões do balão de download do Edge "
            f"({_DIAG_DOWNLOAD['erro'] or 'sem erro'}) — se ele estiver aberto, clique em Salvar como. "
            f"Diagnóstico salvo em {destino}")


_RX_ARQUIVO_HISTORICO = re.compile(r"(\d+)_(\d{8})_(\d{8})_(\d+)\.zip", re.I)
_JA_BAIXADOS: set = set()   # arquivos do histórico já baixados nesta sessão (Entrada e Saída têm o mesmo prefixo)
INTERVALO_ATUALIZAR_HISTORICO_S = 20
TOLERANCIA_RELOGIO_S = 15 * 60  # diferença aceitável entre o relógio do PC e o da SEFAZ


def _linhas_historico(win) -> list[dict]:
    """Tabela "Histórico de Download de XMLs" (Situação | Arquivo | Data de
    Solicitação | Observações | Baixar XML), mais nova em cima. Monta as
    linhas pela posição na tela: o texto do arquivo
    (IE_ddmmaaaa_ddmmaaaa_N.zip) e, na mesma altura, a situação e o botão."""
    textos = []
    # "Em processamento..." vem numa barra verde (pode ser ProgressBar/Custom)
    for tipo in ("Text", "ProgressBar", "Custom", "DataItem", "Hyperlink"):
        for el in _descendentes(win, tipo):
            try:
                textos.append((_texto(el), el.rectangle()))
            except Exception:
                continue
    botoes = []
    for tipo in ("Button", "Hyperlink"):
        for el in _descendentes(win, tipo):
            if "baixar xml" in _texto(el).lower() and "nfe" not in _texto(el).lower():
                try:
                    botoes.append((el, el.rectangle()))
                except Exception:
                    continue
    linhas = []
    vistos = set()
    for texto, r in textos:
        m = _RX_ARQUIVO_HISTORICO.search(texto)
        if not m or (m.group(0).lower(), r.top // 6) in vistos:
            continue
        nome = m.group(0)
        vistos.add((nome.lower(), r.top // 6))
        meio = (r.top + r.bottom) / 2
        mesma_linha = [t for t, rt in textos if abs((rt.top + rt.bottom) / 2 - meio) <= 12]
        # Aguardando... -> Em processamento... -> Concluído (ou erro)
        situacao = next((t for t in mesma_linha if not _RX_ARQUIVO_HISTORICO.search(t)
                         and re.search(r"(?i)\b(aguardando|em processamento|processando|conclu|dispon|finaliz|"
                                       r"erro|falh|cancel|expir)", t)), "")
        quando = None
        for t in mesma_linha:
            md = re.match(r"(\d{2})/(\d{2})/(\d{4})\s+(\d{2}):(\d{2})(?::(\d{2}))?", t)
            if md:
                d, mo, a, h, mi, se = md.groups()
                try:
                    quando = time.mktime((int(a), int(mo), int(d), int(h), int(mi), int(se or 0), 0, 0, -1))
                except (OverflowError, ValueError):
                    quando = None
                break
        botao = min(
            ((b, abs((rb.top + rb.bottom) / 2 - meio)) for b, rb in botoes),
            key=lambda x: x[1], default=(None, 999),
        )
        el_botao = botao[0] if botao[1] <= 30 else None
        linhas.append({
            "arquivo": nome, "ie": m.group(1), "inicio": m.group(2), "fim": m.group(3),
            "situacao": situacao, "topo": r.top, "solicitado_em": quando,
            "botao": el_botao, "botao_ativo": el_botao is not None and _habilitado(el_botao),
        })
    linhas.sort(key=lambda l: l["topo"])
    return linhas


def _habilitado(el) -> bool:
    try:
        return bool(el.is_enabled())
    except Exception:
        return True


def _pronta(linha: dict) -> bool:
    """Linha do histórico pronta pra baixar: "Concluído"/"Disponível", ou -
    quando a situação vem só como ícone/barra sem texto pra acessibilidade -
    nenhuma situação de andamento e o "Baixar XML" da linha habilitado.
    Antes só o texto "Conclu..." contava: com a situação sem texto o
    programa esperava os 15 minutos inteiros com o pacote já pronto."""
    sit = linha["situacao"] or ""
    if re.search(r"(?i)\b(conclu|dispon|finaliz)", sit):
        return True
    if re.search(r"(?i)\b(aguardando|em processamento|processando)", sit):
        return False
    return linha.get("botao_ativo", False)


def _cancelar_reenvio(log) -> bool:
    """F5 numa página que veio de um envio de formulário abre o diálogo do
    Edge "Confirmar reenvio do formulário" - ele trava a página (a lista
    nunca atualizava) e o "Continuar" faria um pedido de download
    DUPLICADO. Cancela e devolve True pra trocar o F5 pelo caminho
    Voltar > Histórico de Downloads de XMLs."""
    for janela in _janelas_edge():
        try:
            candidatos = janela.descendants(control_type="Window")  # o diálogo, nunca a página
        except Exception:
            continue
        for dlg in candidatos:
            txt = (_texto(dlg) + " " + " ".join(_texto(t) for t in _descendentes(dlg, "Text")[:15])).lower()
            if "reenvi" not in txt and "resubmi" not in txt:
                continue
            cancelar = _achar(dlg, ["Cancelar", "Cancel"], tipos=("Button",), exato=True)
            if cancelar is not None:
                _acionar(cancelar)
                log("  (o F5 pediu pra reenviar o formulário — cancelei; atualizo pelo botão do histórico)")
                time.sleep(1)
                return True
    return False


def _atualizar_historico(w, log, estado: dict) -> None:
    """Atualiza a lista do histórico (não atualiza sozinha). F5; se o Edge
    pedir reenvio do formulário, cancela e passa a usar Voltar > botão
    "Histórico de Downloads de XMLs" (GET-safe, sem pedido duplicado)."""
    if not estado.get("sem_f5"):
        try:
            w.type_keys("{F5}")
        except Exception:
            pass
        time.sleep(2)
        if not _cancelar_reenvio(log):
            return
        estado["sem_f5"] = True
    voltar = _achar(w, ["Voltar"], tipos=("Hyperlink", "Button", "Text"), exato=True)
    if voltar is not None:
        _acionar(voltar)
        time.sleep(2)
    w2 = _janela_portal()
    if w2 is not None and no_formulario(w2):
        _abrir_historico(w2, log)


def _abrir_historico(win, log) -> bool:
    """Botão "Histórico de Downloads de XMLs" no fim do formulário (invoke
    não precisa rolar a página)."""
    botao = _achar(win, ["Histórico de Downloads", "Historico de Downloads", "Histórico de Download",
                         "Historico de Download"], tipos=("Button", "Hyperlink"))
    if botao is None:
        return False
    _acionar(botao)
    log("  → abri o 'Histórico de Downloads de XMLs'")
    time.sleep(3)
    return True


def _voltar_ao_historico(log) -> None:
    """Saiu da tela do histórico antes de baixar (sessão expirada, nova
    autenticação, outra página...): entra de novo (certificado, CPF/senha,
    Acesso Restrito > Baixar XML NFE) e abre "Histórico de Downloads de
    XMLs" (no fim do formulário). O pedido continua na fila do portal; se
    não der pra voltar agora, vira PENDENTE e é baixado no fim da empresa
    (antes era erro comum e o pedido já feito se perdia)."""
    log("  Saiu do histórico antes de baixar (sessão expirada?) — entrando de novo: "
        "Acesso Restrito > Baixar XML NFE > Histórico de Downloads de XMLs...")
    try:
        win = preparar_portal(log, timeout=TIMEOUT_CHEGAR_FORMULARIO_S)
    except ErroParado:
        raise
    except ErroAttended as exc:
        raise ErroDownloadPendente(f"[download] não consegui entrar de novo no portal para voltar ao histórico: {exc}") from exc
    if not _abrir_historico(win, log):
        raise ErroDownloadPendente("[download] entrei de novo, mas não achei o botão 'Histórico de Downloads de XMLs' "
                                   "no formulário")


_VISTOS: set = set()   # arquivos já vistos no histórico nesta sessão


class ErroDownloadPendente(ErroAttended):
    """O pedido foi feito, mas o arquivo não foi baixado a tempo - fica na
    lista pra baixar depois do histórico (ex.: Entrada, ao terminar a Saída)."""


class ErroPedidoRecusado(ErroAttended):
    """O portal marcou o pedido como erro/cancelado/expirado - não adianta
    esperar por ele no histórico."""


def _prefixo_pedido(ie: str, data_inicial: str, data_final: str) -> str:
    return "_".join(re.sub(r"\D", "", x) for x in (ie, data_inicial, data_final)).lower() + "_"


def baixar_todos(win, log, ie: str, data_inicial: str, data_final: str, pasta_destino: "Path | None" = None) -> Path:
    """Baixar todos os arquivos > Baixar documentos e eventos > Baixar. O
    portal cria uma linha no "Histórico de Downloads de XMLs" (Aguardando...
    -> Em processamento... -> Concluído); espera a linha DESTE pedido e
    baixa (ver _aguardar_e_baixar)."""
    prefixo = _prefixo_pedido(ie, data_inicial, data_final)
    antes = set(_VISTOS)  # o que já existia no histórico antes deste pedido
    referencia = time.time()

    botao = _achar(win, ["Baixar todos os arquivos", "Baixar todos"])
    if botao is None:
        raise ErroAttended("[download] 'Baixar todos os arquivos' não encontrado")
    _acionar(botao)
    time.sleep(2)

    win = conectar_janela()
    opcao = _achar(win, ["Baixar documentos e eventos", "Documentos e eventos"], tipos=("RadioButton", "Text", "ListItem"))
    if opcao is not None:
        _acionar(opcao)
        time.sleep(0.5)
    baixar = _achar(win, ["Baixar"], tipos=("Button",), exato=True)
    if baixar is None:
        raise ErroAttended("[download] botão 'Baixar' (documentos e eventos) não encontrado")
    _acionar(baixar)
    log("  Pedido de download enviado — aguardando a linha deste pedido no histórico do portal...")
    time.sleep(3)
    pedido = {"prefixo": prefixo, "referencia": referencia, "antes": antes}
    try:
        return _aguardar_e_baixar(prefixo, referencia, antes, log, TIMEOUT_FILA_DOWNLOAD_S, mais_recente=True,
                                  pasta_destino=pasta_destino)
    except ErroDownloadPendente as exc:
        exc.pedido = pedido
        raise
    except (ErroParado, ErroPedidoRecusado):
        raise
    except Exception as exc:
        # o pedido JÁ está na fila do portal (sessão caiu, janela trocou...):
        # não perde - volta ao histórico e baixa no fim da empresa
        novo = ErroDownloadPendente(f"[download] {exc} — o pedido já foi feito; tento baixar pelo histórico "
                                    "no fim da empresa")
        novo.pedido = pedido
        raise novo from exc


def _aguardar_e_baixar(prefixo: str, referencia: float, antes: set, log, timeout: float,
                       mais_recente: bool = True, pasta_destino: "Path | None" = None) -> Path:
    """No histórico, acha a linha do pedido: mesma IE/período, que NÃO
    estava no histórico antes do pedido (antes), pedida depois do clique
    (Data de Solicitação, com tolerância de relógio) e ainda não baixada.
    Entre as que sobrarem: mais_recente=True pega a última solicitada (o
    pedido atual); False pega a mais antiga (Entrada pendente, quando a
    Saída da mesma empresa já foi baixada). Espera Concluído (F5 a cada
    20 s), clica no Baixar XML da linha e espera o arquivo com esse nome."""
    pastas_download = _pastas_download()
    if pasta_destino is not None:
        pastas_download = [pasta_destino] + pastas_download  # "Salvar como" grava direto nela
    prazo = time.time() + timeout
    ultimo_refresh = time.time()
    ultima_volta = 0.0
    alvo = None
    situacao_anterior = ""
    estado_anterior = ""
    estado_refresh: dict = {}
    while time.time() < prazo:
        _checar_parada()
        w = _janela_portal()
        if w is not None and _no_portal(w) is False:
            reiniciar_navegador(log, f"saiu do portal esperando o download ({_host(_url_atual(w))})")
            ultima_volta = time.time()
            _voltar_ao_historico(log)  # o pedido já está na fila do portal - só baixar
            continue
        if w is None:
            # janela sumiu/trocou de título (sessão expirada): entra de novo e
            # volta ao histórico em vez de parar o lote inteiro (ErroFatal)
            if time.time() - ultima_volta > 45:
                ultima_volta = time.time()
                _voltar_ao_historico(log)
            else:
                time.sleep(3)
            continue
        textos_tela = _todos_os_textos(w)
        linhas = _linhas_historico(w)
        if not linhas and _voltar_se_sem_permissao(w, textos_tela, log):
            time.sleep(2)
            continue
        na_tela_historico = _eh_tela_historico(textos_tela)
        if not linhas and na_tela_historico:
            # está no histórico mas não leu as linhas (ainda carregando?) -
            # NÃO sai daqui; atualiza e tenta de novo
            if estado_anterior != "sem_linhas":
                log("  Histórico aberto, mas ainda sem linhas legíveis — atualizando...")
                estado_anterior = "sem_linhas"
        elif not linhas and time.time() - ultima_volta > 45:
            # fora do histórico: do formulário é só o botão; de outra tela
            # (sessão expirada, nova autenticação...) entra de novo e volta
            # ao histórico - o pedido continua na fila do portal
            ultima_volta = time.time()
            if not (no_formulario(w) and _abrir_historico(w, log)):
                _voltar_ao_historico(log)
            continue

        def _deste_pedido(l):
            return (l["arquivo"].lower().startswith(prefixo) and l["arquivo"] not in antes
                    and l["arquivo"] not in _JA_BAIXADOS
                    and (l["solicitado_em"] is None or l["solicitado_em"] >= referencia - TOLERANCIA_RELOGIO_S))
        candidatas = sorted((l for l in linhas if _deste_pedido(l)),
                            key=lambda l: (l["solicitado_em"] or 0, -l["topo"]), reverse=mais_recente)
        _VISTOS.update(l["arquivo"] for l in linhas)
        nossa = candidatas[0] if candidatas else None
        if linhas and nossa is None:
            desta = [l for l in linhas if l["arquivo"].lower().startswith(prefixo)]
            estado = f"{len(linhas)}|{len(desta)}"
            if estado != estado_anterior:
                log(f"  Histórico: {len(linhas)} linha(s), {len(desta)} desta IE/período — nenhuma nova deste "
                    "pedido ainda. Aguardando...")
                estado_anterior = estado
        if nossa is not None:
            rotulo_sit = nossa["situacao"] or ("botão Baixar XML habilitado" if nossa["botao_ativo"] else "?")
            if rotulo_sit != situacao_anterior:
                log(f"  Histórico: {nossa['arquivo']} — {rotulo_sit}")
                situacao_anterior = rotulo_sit
            if re.search(r"(?i)\b(erro|falh|cancel|expir)", nossa["situacao"]):
                raise ErroPedidoRecusado(f"[download] o portal marcou o pedido {nossa['arquivo']} como "
                                         f"'{nossa['situacao']}'")
            if _pronta(nossa):
                if nossa["botao"] is None:
                    if estado_anterior != "sem_botao:" + nossa["arquivo"]:
                        log(f"  ⚠️  {nossa['arquivo']} está pronto, mas não achei o 'Baixar XML' da linha — tentando de novo...")
                        estado_anterior = "sem_botao:" + nossa["arquivo"]
                else:
                    alvo = nossa
                    referencia_arquivo = time.time() - 5
                    # clique numa thread: se o Edge abrir a janela "Salvar como"
                    # (modal), o invoke() da UI Automation pode só voltar quando
                    # ela fechar - e quem fecha é o laço abaixo. Era o "trava
                    # na hora de clicar em Baixar XML".
                    import threading
                    threading.Thread(target=_acionar, args=(nossa["botao"],), daemon=True).start()
                    log(f"  Pacote pronto — baixando {nossa['arquivo']} (pedido de "
                        f"{time.strftime('%d/%m %H:%M:%S', time.localtime(nossa['solicitado_em'])) if nossa['solicitado_em'] else '?'})...")
                    break
        if time.time() - ultimo_refresh >= INTERVALO_ATUALIZAR_HISTORICO_S:
            _atualizar_historico(w, log, estado_refresh)  # a lista não atualiza sozinha
            ultimo_refresh = time.time()
            time.sleep(2)
            continue
        time.sleep(3)
    if alvo is None:
        raise ErroDownloadPendente(f"[download] a linha deste pedido ({prefixo}*.zip) não ficou pronta no "
                                   f"histórico em {int(timeout // 60)} min — tento baixar de novo no fim da empresa")

    _DIAG_DOWNLOAD.update(desde=0.0, avisou=False, erro="")
    inicio = time.time()
    prazo = inicio + 5 * 60
    avisou_nome = False
    while time.time() < prazo:
        _checar_parada()
        arquivo = _novo_arquivo_downloads(pastas_download, referencia_arquivo, alvo["arquivo"])
        if arquivo is None and time.time() - inicio > 60:
            # o portal pode servir o arquivo com outro nome que o da coluna
            # "Arquivo": depois de 1 min aceita o .zip novo que chegou após o clique
            arquivo = _novo_arquivo_downloads(pastas_download, referencia_arquivo)
            if arquivo is not None and not avisou_nome:
                log(f"  (o arquivo chegou como {arquivo.name}, não {alvo['arquivo']} — usando ele)")
                avisou_nome = True
        if arquivo is not None:
            _JA_BAIXADOS.add(alvo["arquivo"])
            try:
                w = _janela_portal()
                if w is not None:
                    w.type_keys("{ESC}")  # fecha o painel de Downloads do Edge
            except Exception:
                pass
            return arquivo
        _aceitar_prompt_download(pasta_destino or pastas_download[0], log)
        time.sleep(0.7)
    raise ErroDownloadPendente(f"[download] cliquei em Baixar XML de {alvo['arquivo']}, mas o arquivo não chegou em "
                               f"{', '.join(str(p) for p in pastas_download)} — confira a pasta de downloads do Edge")


# ---------------------------------------------------------------------------
# Uma consulta (empresa x tipo)
# ---------------------------------------------------------------------------

def processar_consulta(empresa: dict, competencia: dict, pasta_raiz: Path, log) -> dict:
    tipo = (empresa.get("obrigacao") or "").upper()
    if tipo not in TEXTOS_TIPO:
        raise ErroAttended(f"[fila] tipo de nota inválido: '{tipo}'")
    ie = empresa.get("inscricao_estadual") or ""
    if not ie:
        raise ErroAttended("[fila] empresa sem Inscrição Estadual na planilha")

    mm_aaaa = competencia["mm_aaaa"]
    pasta = pasta_raiz.joinpath(*arquivos.pasta_relativa(
        empresa["codigo"], empresa.get("razao_social") or "", mm_aaaa, tipo,
    ).split("/"))
    # a pasta da empresa só é criada quando há o que gravar (resultado da
    # pesquisa): antes era criada aqui e, se o portal falhasse antes do
    # resultado, ficava vazia - parecia que o download não salvava

    for tentativa in (1, 2, 3):
        try:
            win = _janela_portal()
            if win is None or _no_portal(win) is False:
                raise ErroForaDoPortal("[portal] a janela do Edge não está no portal da SEFAZ-GO")
            win = garantir_formulario(conectar_janela(), log=log)
            win = pesquisar(win, competencia["data_inicial"], competencia["data_final"], ie, tipo, log)
            break
        except ErroSemPermissao:
            if tentativa == 3:
                raise
            log("  ⚠️  O portal disse 'sem permissão' — cliquei em Voltar e vou refazer a consulta...")
            time.sleep(2)
        except ErroForaDoPortal as exc:
            if tentativa == 3:
                raise
            log(f"  ⚠️  {exc}")
            reiniciar_navegador(log, "saiu do portal no meio da consulta")
            preparar_portal(log)
            log(f"  ↻ refazendo a mesma consulta: IE {ie} · {competencia['data_inicial']} a "
                f"{competencia['data_final']} · {'Saída' if tipo == 'SAIDA' else 'Entrada'}")

    textos = _todos_os_textos(win)
    print_png = print_da_janela(win)
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / arquivos.nome_evidencia(tipo, mm_aaaa)).write_bytes(print_png)
    qtd_portal = arquivos.extrair_quantidade(textos)
    try:
        return _baixar_e_salvar(win, pasta, tipo, mm_aaaa, textos, print_png, qtd_portal, log,
                                ie, competencia["data_inicial"], competencia["data_final"])
    except ErroForaDoPortal as exc:
        # saiu do portal ANTES de pedir o download (o pedido não existe):
        # reabre e refaz a mesma consulta do começo, uma vez
        if getattr(processar_consulta, "_refazendo", False):
            raise
        log(f"  ⚠️  {exc}")
        reiniciar_navegador(log, "saiu do portal antes do pedido de download")
        preparar_portal(log)
        log("  ↻ refazendo a mesma consulta do começo (mesma empresa e período)...")
        processar_consulta._refazendo = True
        try:
            return processar_consulta(empresa, competencia, pasta_raiz, log)
        finally:
            processar_consulta._refazendo = False
    except Exception as exc:
        try:
            exc.parcial = {"evidencia_png": print_png, "qtd_notas_portal": qtd_portal}
        except Exception:
            pass
        raise


def _baixar_e_salvar(win, pasta: Path, tipo: str, mm_aaaa: str, textos: str, print_png: bytes, qtd_portal, log,
                     ie: str, data_inicial: str, data_final: str) -> dict:
    if arquivos.sem_resultado(textos) and not qtd_portal:
        return {"status": "CONCLUIDO", "movimento": "Sem movimento", "qtd_notas_portal": 0, "qtd_xml": 0,
                "evidencia_png": print_png, "zip_path": None, "observacao": "", "erro": ""}

    try:
        baixado = baixar_todos(win, log, ie, data_inicial, data_final, pasta_destino=pasta)
    except ErroDownloadPendente as exc:
        # pedido feito, arquivo não baixado: guarda o necessário pra baixar
        # depois do histórico (ver baixar_pendentes)
        exc.pendente = {**getattr(exc, "pedido", {}), "pasta": pasta, "tipo": tipo, "mm_aaaa": mm_aaaa,
                        "qtd_portal": qtd_portal, "print_png": print_png}
        raise
    return _salvar_zip(baixado, pasta, tipo, mm_aaaa, qtd_portal, print_png)


def _salvar_zip(baixado: Path, pasta: Path, tipo: str, mm_aaaa: str, qtd_portal, print_png: bytes) -> dict:
    try:
        zip_bytes = arquivos.padronizar_download(baixado.read_bytes(), baixado.name)
        contagem = arquivos.contar_xmls(zip_bytes)
    except arquivos.ArquivoInvalido as exc:
        raise ErroAttended(f"[download] {exc}") from exc

    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / arquivos.nome_zip(tipo, mm_aaaa)
    destino.write_bytes(zip_bytes)
    if not destino.exists() or destino.stat().st_size != len(zip_bytes):
        raise ErroAttended(f"[download] não consegui gravar {destino} — confira a pasta e o espaço em disco")
    try:
        baixado.unlink()
    except OSError:
        pass

    situacao, observacao = arquivos.conferir(qtd_portal, contagem)
    if contagem["eventos"]:
        observacao = (observacao + " " if observacao else "") + f"(+ {contagem['eventos']} XML(s) de evento)"
    return {
        "status": "ERRO" if situacao == "INCOMPLETO" else "CONCLUIDO",
        "movimento": "Com movimento",
        "qtd_notas_portal": qtd_portal,
        "qtd_xml": contagem["notas"],
        "evidencia_png": print_png,
        "zip_path": destino,
        "observacao": observacao,
        "erro": observacao if situacao == "INCOMPLETO" else "",
    }


def baixar_pendentes(pendentes: list, log) -> list:
    """Pedidos feitos mas não baixados (ex.: a Entrada demorou na fila e o
    programa seguiu pra Saída): com as duas consultas da empresa feitas,
    volta ao "Histórico de Downloads de XMLs" e baixa cada um - a linha mais
    ANTIGA desta IE/período que apareceu depois do pedido e não foi baixada
    (a da outra consulta já foi). Devolve [(pendente, resultado|None, erro|None)]."""
    saida = []
    for p in pendentes:
        tipo_txt = "Saída" if p["tipo"] == "SAIDA" else "Entrada"
        log(f"\n↻ Baixando a {tipo_txt} que ficou pendente ({p['prefixo']}*.zip)...")
        try:
            baixado = _aguardar_e_baixar(p["prefixo"], p["referencia"], p["antes"], log, TIMEOUT_PENDENTE_S,
                                         mais_recente=False, pasta_destino=p["pasta"])
            r = _salvar_zip(baixado, p["pasta"], p["tipo"], p["mm_aaaa"], p["qtd_portal"], p["print_png"])
            log(f"  ✅ {tipo_txt} baixada — SEFAZ: {r['qtd_notas_portal']} · XML no ZIP: {r['qtd_xml']} {r['observacao']}")
            saida.append((p, r, None))
        except ErroParado:
            raise
        except Exception as exc:
            log(f"  ❌ {tipo_txt} continua sem baixar: {exc}")
            saida.append((p, None, exc))
    return saida


_ORDEM_TIPO = {"ENTRADA": 0, "SAIDA": 1}


def ordenar_consultas(empresas: list[dict]) -> list[dict]:
    """Entrada e, logo em seguida, a Saída da MESMA empresa (pedido do
    escritório; até a 3.10 era Saída primeiro), mantendo a ordem das
    empresas da planilha. A fila do Hub vem por id (Entrada,
    Saída) e no Reprocessar pode vir só uma das duas ou fora de ordem."""
    primeira = {}
    for i, e in enumerate(empresas):
        primeira.setdefault(e.get("codigo"), i)
    return sorted(empresas, key=lambda e: (primeira[e.get("codigo")],
                                            _ORDEM_TIPO.get((e.get("obrigacao") or "").upper(), 9)))


def _competencia(mm_aaaa: str) -> dict:
    """Competência da execução (MM/AAAA); vazia = mês anterior ao de hoje
    (mesma regra do servidor: rodando em 10/2026, busca 09/2026)."""
    import calendar
    import datetime as _dt
    if not (mm_aaaa or "").strip():
        hoje = _dt.date.today()
        mes, ano = (hoje.month - 1, hoje.year) if hoje.month > 1 else (12, hoje.year - 1)
        mm_aaaa = f"{mes:02d}/{ano}"
    mes, ano = (int(x) for x in mm_aaaa.split("/"))
    ultimo = calendar.monthrange(ano, mes)[1]
    return {"mm_aaaa": mm_aaaa, "data_inicial": f"01/{mes:02d}/{ano}", "data_final": f"{ultimo:02d}/{mes:02d}/{ano}"}


# ---------------------------------------------------------------------------
# Gravação do passo a passo (diagnóstico)
# ---------------------------------------------------------------------------

def _pasta_gravacao() -> Path:
    desktop = Path.home() / "Desktop"
    base = desktop if desktop.exists() else Path.home()
    return base / f"RPA NF GO - gravacao {time.strftime('%Y-%m-%d %H-%M-%S')}"


def gravar_passo_a_passo(deve_parar, log=print) -> Path:
    """A pessoa faz o caminho no Edge do jeito dela e, a cada CLIQUE do
    mouse, o programa guarda: print da tela com uma marca vermelha onde
    clicou + o que o Windows diz que é aquele elemento (tipo, nome, id).
    É isso que mostra como os botões aparecem pra automação no PC de
    verdade - pra ajustar o programa sem adivinhar.

    Não grava teclado (senha nunca entra na gravação). Ao parar, salva
    também a árvore de elementos da janela do portal (arvore_janela.txt)
    e compacta tudo num .zip ao lado da pasta."""
    import ctypes
    import zipfile
    from PIL import ImageDraw, ImageGrab

    pasta = _pasta_gravacao()
    pasta.mkdir(parents=True, exist_ok=True)
    user32 = ctypes.windll.user32

    class _Ponto(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    def _titulo_frente() -> str:
        hwnd = user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value

    log(f"🎥 Gravando. Faça o passo a passo no Edge normalmente; cada clique vira um print.\n   Pasta: {pasta}")
    passos = (pasta / "passos.txt").open("w", encoding="utf-8")
    passos.write("RPA NF GO - gravação do passo a passo\n\n")
    n = 0
    apertado_antes = False
    try:
        while not deve_parar():
            apertado = bool(user32.GetAsyncKeyState(0x01) & 0x8000)  # botão esquerdo
            if apertado and not apertado_antes:
                pt = _Ponto()
                user32.GetCursorPos(ctypes.byref(pt))
                try:
                    info = Desktop(backend="uia").from_point(pt.x, pt.y).element_info
                    elemento = (f"tipo={info.control_type} | nome='{(info.name or '')[:150]}' | "
                                f"id='{info.automation_id}' | classe='{info.class_name}'")
                except Exception as exc:
                    elemento = f"(não identificado: {exc})"
                n += 1
                titulo = _titulo_frente()
                try:
                    tela = ImageGrab.grab(all_screens=True)
                    # all_screens: a origem da imagem é o canto do monitor mais à esquerda/acima
                    x0 = min(0, user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
                    y0 = min(0, user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
                    x, y = pt.x - x0, pt.y - y0
                    desenho = ImageDraw.Draw(tela)
                    for r in (18, 19, 20, 21):
                        desenho.ellipse((x - r, y - r, x + r, y + r), outline=(255, 0, 0))
                    tela.save(pasta / f"passo_{n:03d}.png")
                except Exception as exc:
                    elemento += f" | (sem print: {exc})"
                linha = f"passo {n:03d} {time.strftime('%H:%M:%S')} | janela='{titulo}' | clique em ({pt.x},{pt.y}) | {elemento}"
                passos.write(linha + "\n")
                passos.flush()
                log(f"  📸 passo {n}: {elemento[:110]}")
            apertado_antes = apertado
            time.sleep(0.03)
    finally:
        passos.close()

    try:
        win = _janela_portal()
        if win is not None:
            (pasta / "arvore_janela.txt").write_text(arvore_da_janela(win), encoding="utf-8")
    except Exception as exc:
        (pasta / "arvore_janela.txt").write_text(f"não consegui ler a árvore: {exc}", encoding="utf-8")

    arquivo_zip = pasta.with_suffix(".zip")
    with zipfile.ZipFile(arquivo_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for arq in sorted(pasta.iterdir()):
            zf.write(arq, arcname=arq.name)
    log(f"⏹ Gravação parada — {n} clique(s). Arquivos em:\n   {pasta}\n   {arquivo_zip}")
    return pasta


# ---------------------------------------------------------------------------
# Lote a partir de uma planilha local (sem Hub) - igual ao modo "Planilha
# local" do programa do ISS Net
# ---------------------------------------------------------------------------

def _gravar_resumo(pasta_raiz: Path, mm_aaaa: str, linhas: list[dict]) -> Path:
    """RPA NF GO/RESUMO_MMAAAA.xlsx - o que a grade do Hub mostraria."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumo"
    colunas = ["Código", "Empresa", "CNPJ", "IE", "Competência", "Tipo", "Status", "Movimento",
               "Qtd SEFAZ", "XML no ZIP", "Observação / erro", "Arquivo", "Data/Hora"]
    ws.append(colunas)
    for l in linhas:
        ws.append([l.get(c, "") for c in colunas])
    for col, largura in zip("ABCDEFGHIJKLM", (10, 40, 20, 14, 12, 10, 12, 16, 10, 10, 60, 60, 18)):
        ws.column_dimensions[col].width = largura
    destino = pasta_raiz / arquivos.PASTA_RAIZ / f"RESUMO_{arquivos.competencia_pasta(mm_aaaa)}.xlsx"
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(destino)
    except PermissionError:  # resumo aberto no Excel - salva com outro nome
        destino = destino.with_name(f"{destino.stem}_{time.strftime('%H%M%S')}.xlsx")
        wb.save(destino)
    return destino


def processar_planilha(caminho_planilha: Path, pasta_raiz: Path, mm_aaaa: str = "", deve_parar=None,
                       log=print, cpf: str = "", senha: str = "") -> Path:
    """Lê a planilha (mesmas colunas do Hub: Código da Empresa, Razão
    Social, CNPJ, Inscrição Estadual), faz Entrada e Saída de cada empresa
    e grava os arquivos + RESUMO_MMAAAA.xlsx. Sem Hub: o CPF/senha da nova
    autenticação vêm da tela do programa (opcionais)."""
    from rpa.sefazgo_nfe import planilha as planilha_mod

    try:
        empresas = planilha_mod.ler_empresas(Path(caminho_planilha).read_bytes())
    except Exception as exc:
        raise ErroAttended(f"[planilha] {exc}") from exc
    if not empresas:
        raise ErroAttended("[planilha] nenhuma empresa com Inscrição Estadual na planilha")
    empresas = ordenar_consultas(empresas)
    competencia = _competencia(mm_aaaa)
    log(f"Planilha {Path(caminho_planilha).name} — competência {competencia['mm_aaaa']} "
        f"({competencia['data_inicial']} a {competencia['data_final']}), "
        f"{len(empresas) // 2} empresa(s), {len(empresas)} consulta(s).")
    definir_credencial(cpf, senha)
    _definir_parada(deve_parar)
    linhas = []
    pendentes: list = []
    try:
        preparar_portal(log, deve_parar)
    except ErroParado:
        log("⏹ Parado antes de começar.")
        empresas = []

    def _fim_da_empresa(idx: int) -> None:
        proxima = empresas[idx + 1]["codigo"] if idx + 1 < len(empresas) else None
        if not pendentes or proxima == empresas[idx]["codigo"]:
            return
        for pend, r, _erro in baixar_pendentes(pendentes, log):
            if r is None:
                continue
            linha = pend["linha"]
            linha.update({"Status": r["status"], "Movimento": r["movimento"], "Qtd SEFAZ": r["qtd_notas_portal"],
                          "XML no ZIP": r["qtd_xml"], "Observação / erro": r["erro"] or r["observacao"],
                          "Arquivo": str(r["zip_path"] or ""), "Data/Hora": time.strftime("%d/%m/%Y %H:%M")})
        pendentes.clear()

    for idx, empresa in enumerate(empresas):
        if deve_parar and deve_parar():
            log("⏹ Parado — o resumo traz o que já foi feito.")
            break
        tipo = empresa["obrigacao"]
        log(f"\n▶ {empresa['codigo']} - {empresa.get('razao_social') or ''} · {'Saída' if tipo == 'SAIDA' else 'Entrada'}")
        base = {
            "Código": empresa["codigo"], "Empresa": empresa.get("razao_social") or "",
            "CNPJ": empresa.get("cnpj_cpf") or "", "IE": empresa.get("inscricao_estadual") or "",
            "Competência": competencia["mm_aaaa"], "Tipo": "Saída" if tipo == "SAIDA" else "Entrada",
        }
        try:
            r = processar_consulta(empresa, competencia, pasta_raiz, log)
        except ErroParado:
            log("⏹ Parado — o resumo traz o que já foi feito.")
            break
        except Exception as exc:
            log(f"  ❌ {exc}")
            png = print_do_erro()
            _guardar_print_erro(pasta_raiz, empresa, competencia, png, str(exc))
            parcial = getattr(exc, "parcial", None) or {}
            linhas.append({**base, "Status": "ERRO", "Qtd SEFAZ": parcial.get("qtd_notas_portal"),
                           "Observação / erro": str(exc), "Data/Hora": time.strftime("%d/%m/%Y %H:%M")})
            if isinstance(exc, ErroFatal):
                break
            if getattr(exc, "pendente", None):
                pendentes.append({**exc.pendente, "linha": linhas[-1]})
            _fim_da_empresa(idx)
            continue
        linhas.append({**base, "Status": r["status"], "Movimento": r["movimento"],
                       "Qtd SEFAZ": r["qtd_notas_portal"], "XML no ZIP": r["qtd_xml"],
                       "Observação / erro": r["erro"] or r["observacao"],
                       "Arquivo": str(r["zip_path"] or ""), "Data/Hora": time.strftime("%d/%m/%Y %H:%M")})
        log(f"  ✅ {r['movimento']} — SEFAZ: {r['qtd_notas_portal']} · XML no ZIP: {r['qtd_xml']} {r['observacao']}")
        _fim_da_empresa(idx)

    resumo = _gravar_resumo(pasta_raiz, competencia["mm_aaaa"], linhas)
    ok = sum(1 for l in linhas if l["Status"] == "CONCLUIDO")
    log(f"\nResumo: {ok} de {len(linhas)} consulta(s) concluída(s). Planilha de resumo:\n  {resumo}")
    return resumo


# ---------------------------------------------------------------------------
# Lote a partir do Hub
# ---------------------------------------------------------------------------

def processar_execucao_hub(token: str, pasta_raiz: Path, deve_parar=None, log=print) -> None:
    if not hub_api.verificar_licenca(token):
        raise ErroFatal("Uso do programa bloqueado para este escritório (licença) — fale com o administrador do Hub.")

    pendente = hub_api.execucao_pendente(token, MODULO)
    execucao_id = pendente.get("execucao_id")
    if not execucao_id:
        log("Nenhuma execução do RPA NF GO na fila do Hub. Crie uma no Hub (🧾 RPA NF GO) e clique em Iniciar de novo.")
        return
    empresas = ordenar_consultas(pendente.get("empresas") or [])
    competencia = _competencia(pendente.get("competencia") or "")
    log(f"Execução #{execucao_id} — competência {competencia['mm_aaaa']} "
        f"({competencia['data_inicial']} a {competencia['data_final']}), {len(empresas)} consulta(s).")

    try:
        cred = hub_api.credencial_nfgo(token)
        definir_credencial(cred.get("cpf", ""), cred.get("senha", ""), cred.get("certificado", ""))
        if cred.get("certificado"):
            log(f"Certificado a escolher no Edge: {cred['certificado']} (cadastrado no Hub).")
        if not cred.get("senha"):
            log("ℹ️  Sem CPF/senha do Acesso Restrito no Hub — se o portal pedir nova autenticação, preencha no Edge.")
    except hub_api.ErroHubApi as exc:
        log(f"⚠️  Não consegui ler o CPF/senha do Hub ({exc}) — se o portal pedir, preencha no Edge.")
    _definir_parada(deve_parar)
    try:
        preparar_portal(log, deve_parar)  # abre o Edge se preciso e vai até o formulário
    except ErroParado:
        log("⏹ Parado antes de começar — a execução continua na fila do Hub.")
        return
    try:
        hub_api.iniciar_execucao(token, execucao_id)
    except hub_api.ErroHubApi as exc:
        if "erro 409" in str(exc):
            # outro PC do mesmo escritório pegou esta execução antes
            log(f"ℹ️  A execução #{execucao_id} já foi iniciada por outro programa (outro PC do escritório) — "
                "não vou processar aqui.")
            return
        raise

    # sinal de vida pro Hub a cada 30 s (as esperas do download passam de 10
    # min): sem ele a tela acharia que o programa foi fechado
    import threading
    fim_sinal = threading.Event()

    def _sinal_de_vida() -> None:
        # também é por aqui que o "Cancelar processamento" do Hub chega no
        # meio de uma espera longa (o lote confere em _checar_parada)
        while not fim_sinal.wait(20):
            try:
                sit = hub_api.situacao_execucao(token, execucao_id)
                if sit.get("cancelar_solicitado") or sit.get("status") not in (None, "RODANDO"):
                    _PARADA["cancelado_hub"] = True
            except Exception:
                pass

    threading.Thread(target=_sinal_de_vida, daemon=True).start()
    try:
        _processar_lote_hub(token, execucao_id, empresas, competencia, pasta_raiz, deve_parar, log)
    finally:
        fim_sinal.set()


def _processar_lote_hub(token, execucao_id, empresas, competencia, pasta_raiz, deve_parar, log) -> None:

    alguma_ok = False
    pendentes: list = []

    def _fim_da_empresa(idx: int) -> None:
        """Terminou a última consulta da empresa (Entrada): baixa o que ficou
        pendente dela no histórico e atualiza a grade do Hub."""
        nonlocal alguma_ok
        proxima = empresas[idx + 1]["codigo"] if idx + 1 < len(empresas) else None
        if not pendentes or proxima == empresas[idx]["codigo"]:
            return
        for pend, r, _erro in baixar_pendentes(pendentes, log):
            if r is None:
                continue
            hub_api.concluir_consulta_nfgo(
                token, pend["empresa"]["id"], status=r["status"], movimento=r["movimento"], erro=r["erro"],
                zip_path=r["zip_path"], evidencia_png=r["evidencia_png"],
                qtd_notas_portal=r["qtd_notas_portal"], qtd_xml=r["qtd_xml"], observacao=r["observacao"],
            )
            alguma_ok = alguma_ok or r["status"] == "CONCLUIDO"
        pendentes.clear()

    try:
        for idx, empresa in enumerate(empresas):
            situacao = hub_api.situacao_execucao(token, execucao_id)
            if situacao.get("status") not in (None, "RODANDO"):
                log("⛔ A execução foi cancelada/encerrada no Hub — parando.")
                return
            if situacao.get("cancelar_solicitado"):
                hub_api.interromper_execucao(token, execucao_id, "Cancelado pelo usuário")
                log("⛔ Cancelado pelo Hub — o que faltava ficou para reprocessar.")
                return
            if deve_parar and deve_parar():
                hub_api.interromper_execucao(token, execucao_id, "Parado no programa do PC")
                log("⏹ Parado — o que faltava ficou para reprocessar no Hub.")
                return

            rotulo = f"{empresa['codigo']} - {empresa.get('razao_social') or ''} · {empresa['obrigacao'].title()}"
            log(f"\n▶ {rotulo}")
            hub_api.marcar_rodando(token, empresa["id"])
            try:
                r = processar_consulta(empresa, competencia, pasta_raiz, log)
            except ErroParado:
                raise
            except Exception as exc:
                log(f"  ❌ {exc}")
                png = print_do_erro()
                onde = _guardar_print_erro(pasta_raiz, empresa, competencia, png, str(exc))
                if onde:
                    log(f"  (print e detalhes do erro em {onde})")
                parcial = getattr(exc, "parcial", None) or {}
                hub_api.erro_empresa(
                    token, empresa["id"], str(exc) or type(exc).__name__, screenshot_png=png,
                    evidencia_png=parcial.get("evidencia_png"), qtd_notas_portal=parcial.get("qtd_notas_portal"),
                )
                if isinstance(exc, ErroFatal):
                    raise
                if getattr(exc, "pendente", None):
                    pendentes.append({**exc.pendente, "empresa": empresa})
                _fim_da_empresa(idx)
                continue
            hub_api.concluir_consulta_nfgo(
                token, empresa["id"], status=r["status"], movimento=r["movimento"], erro=r["erro"],
                zip_path=r["zip_path"], evidencia_png=r["evidencia_png"],
                qtd_notas_portal=r["qtd_notas_portal"], qtd_xml=r["qtd_xml"], observacao=r["observacao"],
            )
            alguma_ok = alguma_ok or r["status"] == "CONCLUIDO"
            log(f"  ✅ {r['movimento']} — SEFAZ: {r['qtd_notas_portal']} · XML no ZIP: {r['qtd_xml']} {r['observacao']}")
            if r.get("zip_path"):
                log(f"  💾 salvo em {r['zip_path']}")
            _fim_da_empresa(idx)
    except ErroParado as exc:
        motivo = "Cancelado pelo usuário" if "Hub" in str(exc) else "Parado no programa do PC"
        hub_api.interromper_execucao(token, execucao_id, motivo)
        log(f"⏹ {exc} — o que faltava ficou para reprocessar no Hub.")
        return
    except ErroFatal as exc:
        hub_api.interromper_execucao(token, execucao_id, f"Interrompido: {exc}")
        raise
    except Exception as exc:
        # qualquer outra falha (Hub fora do ar no meio, erro inesperado): não
        # deixa a execução presa em RODANDO - libera o Reprocessar
        try:
            hub_api.interromper_execucao(token, execucao_id, f"Interrompido por erro no programa do PC: {exc}"[:400])
        except Exception:
            pass
        raise

    hub_api.concluir_execucao(token, execucao_id, competencia["mm_aaaa"], "CONCLUIDO" if alguma_ok else "ERRO")
    log("\nExecução finalizada — confira a grade no Hub.")
