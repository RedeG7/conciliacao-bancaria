#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agente Domínio IA (Windows): executa na tela do Domínio as tarefas da fila do
Domínio IA (dominioia.redeg7.com > Execução). Reaproveita a tela do agente de
Admissões (tela.py: captura e ações da ferramenta de computador do Claude).

Diferença para o agente de Admissões: aqui o agente NÃO conversa com a
Anthropic. O servidor do Domínio IA guarda a conversa com o Claude (e a
chave), decide a próxima ação e manda para cá só o que executar na tela
(print, clique, digitação...) ou o nome de um arquivo da pasta da tarefa para
enviar. O agente devolve o resultado e pede o próximo passo.

Regras desta máquina:
- Roda num usuário Windows de SERVIÇO, nunca na sessão de um colaborador: o
  servidor recusa o token em outro usuário (cadastrado em Execução > Agentes).
- Uma tarefa por sessão: uma trava (mutex "Local\\DominioIA-Agente") impede
  dois agentes na mesma sessão, e o agente só pede a próxima tarefa quando
  termina a atual.
- Os arquivos só saem da pasta da tarefa (C:\\DominioIA\\tarefa-N).
- Passo que transmite, gera guia ou altera dados no Domínio: o servidor só
  manda executar depois da aprovação de uma pessoa no Domínio IA.

A janela (gui_dominioia.py) é o jeito normal de rodar. Linha de comando, para
teste (PowerShell, na pasta attended_worker, logado no usuário de serviço):
    $env:DOMINIOIA_TOKEN = "dia_ag_..."
    python dominioia_agente.py --uma-vez
"""

from __future__ import annotations

import argparse
import base64
import getpass
import os
import platform
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import dominioia_api as api
import dominioia_roteiro as roteiro

INTERVALO_S = 15            # fila vazia: pergunta de novo depois disso
ESPERA_APROVACAO_S = 10     # aguardando aprovação: pergunta de novo depois disso
PASTA_PADRAO = Path(r"C:\DominioIA")
LIMITE_ARQUIVO = 30 * 1024 * 1024
NAO_EXECUTADO = "Not executed: an earlier computer action in this turn failed."
TENTATIVAS_REDE = 8  # ~5 minutos esperando o servidor voltar
STATUS_PASSAGEIRO = {502, 503, 504}

_PASTA_DADOS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def versao_local() -> str:
    arq = _PASTA_DADOS / "VERSION_DOMINIOIA"
    return arq.read_text(encoding="utf-8").strip() if arq.exists() else "0.0"


# ---------------------------------------------------------------------------
# sessão Windows
# ---------------------------------------------------------------------------

def usuario_windows() -> str:
    dominio = os.environ.get("USERDOMAIN", "")
    usuario = os.environ.get("USERNAME") or getpass.getuser()
    return f"{dominio}\\{usuario}" if dominio else usuario


def info_sessao(pasta_base: Path) -> dict:
    """Máquina, usuário e sessão em que o agente roda (o servidor registra)."""
    sessao_id = ""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            sid = wintypes.DWORD()
            k32 = ctypes.windll.kernel32
            if k32.ProcessIdToSessionId(k32.GetCurrentProcessId(), ctypes.byref(sid)):
                sessao_id = str(sid.value)
        except Exception:
            pass
    nome_sessao = os.environ.get("SESSIONNAME", "")
    tipo = "rdp" if nome_sessao.upper().startswith("RDP") else ("console" if nome_sessao.lower() == "console" else nome_sessao.lower()[:20])
    return {
        "maquina": platform.node()[:120],
        "sessao_id": sessao_id,
        "sessao_tipo": tipo,
        "versao": versao_local(),
        "pasta_base": str(pasta_base),
    }


class JaRodando(RuntimeError):
    pass


class TravaSessao:
    """Um agente por sessão Windows. No Windows, mutex nomeado no espaço
    "Local\\" (vale só para esta sessão); fora dele (testes), arquivo travado."""

    NOME = "DominioIA-Agente"

    def __init__(self, nome: str = NOME):
        self.nome = nome
        self._h = None
        self._arq = None

    def __enter__(self):
        if os.name == "nt":
            import ctypes
            k32 = ctypes.windll.kernel32
            self._h = k32.CreateMutexW(None, False, f"Local\\{self.nome}")
            if not self._h or k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                if self._h:
                    k32.CloseHandle(self._h)
                raise JaRodando("Já existe um Agente Domínio IA aberto nesta sessão do Windows.")
        else:
            import fcntl
            self._arq = open(Path(tempfile.gettempdir()) / f"{self.nome}.lock", "w")
            try:
                fcntl.flock(self._arq, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self._arq.close()
                raise JaRodando("Já existe um Agente Domínio IA aberto nesta sessão.")
        return self

    def __exit__(self, *exc):
        if self._h:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(self._h)
        if self._arq:
            self._arq.close()


LIMITE_TEXTO = 200_000  # caracteres lidos da área de transferência


def ler_area_de_transferencia() -> str:
    """Texto da área de transferência do Windows (o que a tarefa copiou com ctrl+c)."""
    if os.name != "nt":
        raise OSError("área de transferência só no Windows")
    import ctypes
    from ctypes import wintypes

    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.GetClipboardData.restype = wintypes.HANDLE
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    for _ in range(5):  # outro programa pode estar com a área aberta
        if u32.OpenClipboard(None):
            break
        time.sleep(0.2)
    else:
        raise OSError("área de transferência ocupada")
    try:
        h = u32.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return ""
        p = k32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)[:LIMITE_TEXTO]
        finally:
            k32.GlobalUnlock(h)
    finally:
        u32.CloseClipboard()


# ---------------------------------------------------------------------------
# execução
# ---------------------------------------------------------------------------

@dataclass
class Contexto:
    cliente: Any
    tela: Any = None
    pasta_base: Path = PASTA_PADRAO
    parar: threading.Event = field(default_factory=threading.Event)
    log: Callable[[str], None] = print
    dormir: Callable[[float], None] = time.sleep
    area_transferencia: Callable[[], str] = ler_area_de_transferencia
    # passo a passo sem o Claude: quem executa os passos na tela (None = o do Windows)
    executor_roteiro: Any = None


def pasta_da_tarefa(ctx: Contexto, tarefa: dict) -> Path:
    """A pasta vem do servidor, mas só vale dentro da pasta de trabalho do agente."""
    pasta = Path(ctx.pasta_base) / f"tarefa-{int(tarefa['id'])}"
    normal = lambda p: str(p).replace("/", "\\").rstrip("\\").lower()  # noqa: E731
    if normal(tarefa.get("pasta", "")) != normal(pasta):
        raise ValueError("Pasta da tarefa fora da pasta de trabalho do agente")
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def ler_arquivo(pasta: Path, nome: str) -> tuple[Optional[bytes], str]:
    """Arquivo da pasta da tarefa (só o nome, sem subpasta)."""
    if not nome or nome != Path(nome).name or ".." in nome or "/" in nome or "\\" in nome or ":" in nome:
        return None, "Nome de arquivo inválido"
    caminho = pasta / nome
    if not caminho.is_file():
        return None, f"{nome} não está na pasta da tarefa"
    if caminho.stat().st_size > LIMITE_ARQUIVO:
        return None, "Arquivo maior que 30 MB"
    return caminho.read_bytes(), ""


def nome_seguro(nome: str) -> str:
    """Nome de arquivo vindo do servidor, sem pasta nem caractere proibido no Windows."""
    nome = Path(str(nome).replace("\\", "/")).name
    nome = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in nome).strip(" .")
    return nome[:120] or "arquivo"


def baixar_arquivos(ctx: Contexto, pasta: Path, tarefa: dict) -> None:
    """Coloca na pasta da tarefa os arquivos de apoio que vieram com ela."""
    for a in tarefa.get("arquivos") or []:
        dados = ctx.cliente.baixar_arquivo(int(tarefa["id"]), int(a["id"]))
        if len(dados) > LIMITE_ARQUIVO:
            raise ValueError("Arquivo de apoio maior que 30 MB")
        destino = pasta / nome_seguro(a.get("nome", ""))
        destino.write_bytes(dados)
        ctx.log(f"  arquivo de apoio: {destino.name}")


def executar_chamadas(ctx: Contexto, pasta: Path, chamadas: list) -> list:
    """Executa em ordem o que o servidor mandou. Depois de uma ação de tela
    que falha, as seguintes do mesmo passo não são executadas."""
    resultados = []
    falhou = False
    for c in chamadas:
        cid = str(c.get("id", ""))
        tipo = c.get("tipo")
        if tipo == "arquivo":
            dados, erro = ler_arquivo(pasta, str(c.get("nome", "")))
            if dados is None:
                resultados.append({"id": cid, "erro": True, "texto": erro})
            else:
                resultados.append({"id": cid, "arquivo": base64.b64encode(dados).decode(), "nome": c["nome"]})
            continue
        if tipo == "clipboard":
            try:
                resultados.append({"id": cid, "texto": str(ctx.area_transferencia() or "")[:LIMITE_TEXTO]})
            except Exception as exc:
                resultados.append({"id": cid, "erro": True, "texto": f"Não consegui ler a área de transferência ({type(exc).__name__})"})
            continue
        if tipo != "computer":
            resultados.append({"id": cid, "erro": True, "texto": "Ação desconhecida"})
            continue
        if falhou or ctx.parar.is_set():
            resultados.append({"id": cid, "erro": True, "texto": NAO_EXECUTADO if falhou else "Interrompido pelo operador."})
            continue
        if ctx.tela is None:
            falhou = True
            resultados.append({"id": cid, "erro": True, "texto": "Agente sem acesso à tela"})
            continue
        try:
            r = ctx.tela.executar(str(c.get("acao", "")), c.get("entrada") or {})
        except Exception as exc:  # FailSafe do pyautogui, ação inválida...
            falhou = True
            resultados.append({"id": cid, "erro": True, "texto": f"Falhou: {type(exc).__name__}"})
            continue
        if isinstance(r, (bytes, bytearray)):
            resultados.append({"id": cid, "imagem": base64.b64encode(bytes(r)).decode()})
        else:
            resultados.append({"id": cid, "texto": str(r)})
    return resultados


def _passo(ctx: Contexto, tarefa_id: int, resultados: list, marco: Optional[dict] = None) -> dict:
    """Pede o próximo passo; repete só falha de rede (o servidor pode demorar no Claude)."""
    for tentativa in range(1, TENTATIVAS_REDE + 1):
        try:
            if marco is not None:
                return ctx.cliente.passo(tarefa_id, resultados, marco)
            return ctx.cliente.passo(tarefa_id, resultados)
        except api.ErroApi as exc:
            # sem rede ou servidor fora do ar por um instante (502/503/504, ex.: atualização):
            # repete o mesmo passo; o servidor devolve as mesmas ações se já tinha recebido
            passageiro = not exc.status or exc.status in STATUS_PASSAGEIRO
            if not passageiro or tentativa == TENTATIVAS_REDE:
                raise
            ctx.log(f"  {'sem conexão' if not exc.status else f'Domínio IA respondeu {exc.status}'}, tentando de novo ({tentativa})...")
            ctx.dormir(min(10 * tentativa, 60))
    raise RuntimeError("inalcançável")


def executar_tarefa(ctx: Contexto, tarefa: dict) -> str:
    """Laço de passos de uma tarefa. Retorna o status final informado pelo servidor
    ("parado" se o operador fechou o agente no meio)."""
    tid = int(tarefa["id"])
    pasta = pasta_da_tarefa(ctx, tarefa)
    baixar_arquivos(ctx, pasta, tarefa)
    resultados: list = []
    avisou_espera = False
    passos = 0
    pendente: Optional[dict] = None
    while True:
        if ctx.parar.is_set():
            # o servidor dá a tentativa como perdida quando o prazo vencer
            ctx.log(f"Tarefa nº {tid}: interrompida pelo operador")
            return "parado"
        r = pendente if pendente is not None else _passo(ctx, tid, resultados)
        pendente = None
        acao = r.get("acao")
        if acao == "roteiro":
            # passo a passo: o próprio agente executa, sem o Claude
            ctx.log(f"Tarefa nº {tid}: executando o passo a passo sem o Claude ({len(r.get('passos') or [])} passos)")
            if ctx.executor_roteiro is None:
                ctx.executor_roteiro = roteiro.DominioWindows(ctx.tela, dormir=ctx.dormir)
                ctx.executor_roteiro.log = ctx.log
            pendente = roteiro.rodar_roteiro(
                ctx, pasta, r, lambda m: _passo(ctx, tid, [], m), ctx.executor_roteiro, ler_arquivo)
            resultados = []
            if pendente.get("acao") == "parado":
                ctx.log(f"Tarefa nº {tid}: interrompida pelo operador")
                return "parado"
            if pendente.get("acao") == "executar":
                ctx.log(f"Tarefa nº {tid}: o Claude assumiu a partir do passo que travou")
            continue
        if acao == "executar":
            avisou_espera = False
            passos += 1
            if passos % 10 == 0:
                ctx.log(f"  ...{passos} passos")
            resultados = executar_chamadas(ctx, pasta, r.get("chamadas") or [])
        elif acao == "aguardar":
            if not avisou_espera:
                ctx.log(f"Tarefa nº {tid}: {str(r.get('motivo') or 'aguardando')[:200]}")
                avisou_espera = True
            resultados = []
            ctx.dormir(ESPERA_APROVACAO_S)
        elif acao == "fim":
            status = str(r.get("status") or "")
            ctx.log(f"Tarefa nº {tid}: {status} - {str(r.get('mensagem') or '')[:200]}")
            return status
        else:
            raise api.ErroApi("Resposta inesperada do Domínio IA")


def rodar_uma(ctx: Contexto) -> Optional[str]:
    """Pede e executa uma tarefa; None se a fila está vazia."""
    tarefa = ctx.cliente.proxima()
    if not tarefa:
        return None
    # sem dados da empresa no log: só o número e a rotina
    ctx.log(f"Tarefa nº {tarefa['id']} ({tarefa.get('titulo', tarefa.get('rotina', ''))}) - começando")
    try:
        return executar_tarefa(ctx, tarefa)
    except Exception as exc:  # qualquer erro: a tarefa não pode ficar presa como "em execução"
        motivo = str(exc) if isinstance(exc, api.ErroApi) else f"{type(exc).__name__}: {exc}"
        ctx.log(f"Tarefa nº {tarefa['id']}: erro: {motivo}")
        try:
            ctx.cliente.falha(tarefa["id"], motivo)
            ctx.log(f"Tarefa nº {tarefa['id']}: o Domínio IA foi avisado (aguardando intervenção).")
        except Exception as aviso:  # sem rede ou a tarefa já não é deste agente
            ctx.log(f"Tarefa nº {tarefa['id']}: não deu para avisar o Domínio IA ({aviso}).")
        return "erro_agente"


def conectar(cliente, pasta_base: Path) -> dict:
    """Apresenta o agente ao servidor (também interrompe o que tinha ficado pela metade)."""
    pasta_base.mkdir(parents=True, exist_ok=True)
    return cliente.ola(info_sessao(pasta_base))


def main() -> int:
    parser = argparse.ArgumentParser(description="Agente Domínio IA (Windows)")
    parser.add_argument("--uma-vez", action="store_true", help="executa no máximo uma tarefa e sai")
    parser.add_argument("--pasta", default=str(PASTA_PADRAO), help="pasta de trabalho (padrão C:\\DominioIA)")
    args = parser.parse_args()
    token = os.environ.get("DOMINIOIA_TOKEN") or getpass.getpass("Token do agente: ")
    cliente = api.Cliente(token, usuario_windows(), os.environ.get("DOMINIOIA_URL"))
    from tela import Tela
    try:
        with TravaSessao():
            ctx = Contexto(cliente=cliente, tela=Tela(), pasta_base=Path(args.pasta))
            print(f"Conectado como {conectar(cliente, ctx.pasta_base).get('agente')}. Aguardando tarefas...")
            while True:
                try:
                    feita = rodar_uma(ctx)
                except api.ErroApi as exc:
                    print(f"Erro: {exc}", file=sys.stderr)
                    feita = None
                if args.uma_vez:
                    return 0
                if feita is None:
                    time.sleep(INTERVALO_S)
    except JaRodando as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
