#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Janela do Agente Domínio IA (sessão Windows do usuário de SERVIÇO, no
servidor onde o Domínio está). Núcleo em dominioia_agente.py.

Ao abrir, antes da janela, o programa consulta o Hub: se houver versão nova,
baixa, troca o próprio .exe (mesmo nome) e reabre sozinho. Sem conexão com o
Hub, abre a versão atual.

Fluxo: colar o token do agente (Domínio IA > Execução > Agentes) > Iniciar.
O programa pergunta ao Domínio IA a cada 15 s se há tarefa; quando há,
executa na tela o que o servidor manda, uma tarefa por vez.

O token fica guardado cifrado pelo Windows (DPAPI): só este usuário Windows,
nesta máquina, consegue ler. A tela precisa ficar disponível (sessão RDS
aberta, sem minimizar nem desconectar). Mouse no canto superior esquerdo da
tela interrompe a ação em andamento (FailSafe)."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import messagebox, ttk

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dominioia_agente as agente  # noqa: E402
import dominioia_api as api  # noqa: E402

NOME_APP = "Agente Domínio IA"
HUB_API = os.environ.get("HUB_API_URL", "https://hub.redeg7.com/api").rstrip("/")
VERSAO_ATUAL = agente.versao_local()
CONFIG_PATH = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DominioIA" / "agente.json"


# ---------------------------------------------------------------------------
# token cifrado pelo Windows (DPAPI, escopo do usuário)
# ---------------------------------------------------------------------------

def _dpapi(dados: bytes, cifrar: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(dados, len(dados))  # referência viva durante a chamada
    entrada = Blob(len(dados), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    saida = Blob()
    if cifrar:
        ok = ctypes.windll.crypt32.CryptProtectData(ctypes.byref(entrada), "DominioIA", None, None, None, 0, ctypes.byref(saida))
    else:
        ok = ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(saida))
    if not ok:
        raise OSError("DPAPI falhou")
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)


def guardar_token(token: str) -> str:
    return base64.b64encode(_dpapi(token.encode(), True)).decode() if os.name == "nt" else ""


def ler_token(guardado: str) -> str:
    if not guardado or os.name != "nt":
        return ""
    try:
        return _dpapi(base64.b64decode(guardado), False).decode()
    except Exception:
        return ""


def _carregar_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _salvar_config(dados: dict) -> None:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# atualização ao abrir (mesmo esquema do agente de Admissões)
# ---------------------------------------------------------------------------

def _versao_maior(a: str, b: str) -> bool:
    def partes(v: str) -> list:
        return [int(p) for p in v.split(".") if p.strip().isdigit()]
    return partes(a) > partes(b)


def versao_no_hub(timeout: int = 8) -> str:
    r = requests.get(f"{HUB_API}/attended-dominioia/versao", timeout=timeout)
    r.raise_for_status()
    return str(r.json()["versao"])


def baixar_exe_do_hub() -> bytes:
    with requests.get(f"{HUB_API}/attended-dominioia/download-zip", timeout=120) as r:
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            return zf.read("dominioia_agente.exe")


def trocar_exe(exe_atual: Path, conteudo: bytes) -> None:
    """O Windows não sobrescreve um .exe rodando, mas deixa renomear."""
    novo = exe_atual.with_name(exe_atual.name + ".novo")
    novo.write_bytes(conteudo)
    antigo = exe_atual.with_name(exe_atual.name + ".old")
    antigo.unlink(missing_ok=True)
    exe_atual.rename(antigo)
    try:
        novo.rename(exe_atual)
    except OSError:
        antigo.rename(exe_atual)
        raise


def atualizar_antes_de_abrir(exe: Path, versao_local: str, consultar=versao_no_hub, baixar=baixar_exe_do_hub) -> str:
    for sufixo in (".old", ".novo"):
        try:
            exe.with_name(exe.name + sufixo).unlink(missing_ok=True)
        except OSError:
            pass
    try:
        versao = consultar()
    except Exception:
        return "sem_hub"
    if not _versao_maior(versao, versao_local):
        return "em_dia"
    try:
        trocar_exe(exe, baixar())
    except Exception:
        return "sem_hub"
    return "atualizado"


# ---------------------------------------------------------------------------
# janela
# ---------------------------------------------------------------------------

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{NOME_APP} — v{VERSAO_ATUAL}")
        self.geometry("680x600")
        self.minsize(600, 520)
        self._config = _carregar_config()
        self._parar = threading.Event()
        self._rodando = False
        self._montar_ui()
        self.protocol("WM_DELETE_WINDOW", self._fechar)

    def _montar_ui(self) -> None:
        pad = {"padx": 10, "pady": 6}
        box = ttk.LabelFrame(self, text="Conexão com o Domínio IA")
        box.pack(fill="x", **pad)
        ttk.Label(box, text="Endereço").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        self.ent_url = ttk.Entry(box, width=44)
        self.ent_url.insert(0, self._config.get("url", api.BASE_URL))
        self.ent_url.grid(row=0, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(box, text="Token do agente").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        self.ent_token = ttk.Entry(box, width=44, show="•")
        self.ent_token.grid(row=1, column=1, sticky="w", padx=6, pady=3)
        guardado = ler_token(self._config.get("token_dpapi", ""))
        if guardado:
            self.ent_token.insert(0, guardado)
        ttk.Label(box, text="Usuário Windows").grid(row=2, column=0, sticky="w", padx=6, pady=3)
        ttk.Label(box, text=agente.usuario_windows()).grid(row=2, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(box, text="Pasta de trabalho").grid(row=3, column=0, sticky="w", padx=6, pady=3)
        self.ent_pasta = ttk.Entry(box, width=44)
        self.ent_pasta.insert(0, self._config.get("pasta", str(agente.PASTA_PADRAO)))
        self.ent_pasta.grid(row=3, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(box, wraplength=620, justify="left", foreground="#555", text=(
            "Rode este programa só no usuário Windows de serviço cadastrado para o agente, nunca na sessão "
            "de um colaborador. Transmissões, guias e alterações no Domínio só acontecem depois da "
            "aprovação de uma pessoa no Domínio IA.")).grid(row=4, column=0, columnspan=2, sticky="w", padx=6, pady=6)

        botoes = ttk.Frame(self)
        botoes.pack(fill="x", **pad)
        self.btn_iniciar = ttk.Button(botoes, text="▶ Iniciar", command=self._iniciar)
        self.btn_iniciar.pack(side="left")
        self.btn_parar = ttk.Button(botoes, text="■ Parar", command=self._parar_agente, state="disabled")
        self.btn_parar.pack(side="left", padx=8)
        self.lbl_status = ttk.Label(botoes, text="Parado")
        self.lbl_status.pack(side="left", padx=8)

        logf = ttk.LabelFrame(self, text="Andamento (sem dados de clientes)")
        logf.pack(fill="both", expand=True, **pad)
        self.txt_log = tk.Text(logf, height=16, state="disabled", wrap="word")
        self.txt_log.pack(fill="both", expand=True, padx=6, pady=6)

    def _log(self, texto: str) -> None:
        def escrever() -> None:
            self.txt_log.configure(state="normal")
            self.txt_log.insert("end", texto + "\n")
            self.txt_log.see("end")
            self.txt_log.configure(state="disabled")
        self.after(0, escrever)

    def _iniciar(self) -> None:
        token = self.ent_token.get().strip()
        if not token.startswith("dia_ag_"):
            messagebox.showwarning(NOME_APP, "Cole o token do agente (começa com dia_ag_).")
            return
        url = self.ent_url.get().strip() or api.BASE_URL
        pasta = Path(self.ent_pasta.get().strip() or str(agente.PASTA_PADRAO))
        self._config.update({"url": url, "pasta": str(pasta), "token_dpapi": guardar_token(token)})
        _salvar_config(self._config)
        try:
            from tela import Tela
            tela = Tela()
        except Exception as exc:
            messagebox.showerror(NOME_APP, f"Sem acesso à tela: {type(exc).__name__}")
            return
        cliente = api.Cliente(token, agente.usuario_windows(), url)
        self._parar.clear()
        ctx = agente.Contexto(cliente=cliente, tela=tela, pasta_base=pasta, parar=self._parar, log=self._log,
                              dormir=lambda s: self._parar.wait(s))
        self._rodando = True
        self.btn_iniciar.configure(state="disabled")
        self.btn_parar.configure(state="normal")
        self.lbl_status.configure(text="Conectando...")
        threading.Thread(target=self._laco, args=(ctx,), daemon=True).start()

    def _parar_agente(self) -> None:
        self._parar.set()
        self.lbl_status.configure(text="Parando (termina a ação em andamento)...")

    def _laco(self, ctx: agente.Contexto) -> None:
        try:
            nome = agente.conectar(ctx.cliente, ctx.pasta_base).get("agente", "")
            self._log(f"Conectado como {nome}. Aguardando tarefas...")
            self.after(0, self.lbl_status.configure, {"text": f"Rodando ({nome})"})
        except api.ErroApi as exc:
            self._log(f"Não conectou: {exc}")
            self.after(0, self._parado)
            return
        while not self._parar.is_set():
            try:
                if agente.rodar_uma(ctx) is not None:
                    continue  # pode ter mais na fila
            except api.ErroApi as exc:
                self._log(f"Erro: {exc}")
                if exc.status in (401, 403):
                    break
            except Exception as exc:
                self._log(f"Erro inesperado: {type(exc).__name__}: {str(exc)[:200]}")
            self._parar.wait(agente.INTERVALO_S)
        self.after(0, self._parado)

    def _parado(self) -> None:
        self._rodando = False
        self.btn_iniciar.configure(state="normal")
        self.btn_parar.configure(state="disabled")
        self.lbl_status.configure(text="Parado")
        self._log("Agente parado.")

    def _fechar(self) -> None:
        if self._rodando and not messagebox.askyesno(
                NOME_APP, "O agente está rodando. Fechar agora interrompe a tarefa em andamento (ela volta para a fila). Fechar?"):
            return
        self._parar.set()
        self.destroy()


def _janela_de_atualizacao() -> bool:
    exe = Path(sys.executable).resolve()
    raiz = tk.Tk()
    raiz.title(NOME_APP)
    raiz.geometry("380x90")
    ttk.Label(raiz, text="Verificando atualização no Hub...", padding=16).pack(fill="both", expand=True)
    resultado: dict = {}

    def trabalho() -> None:
        resultado["r"] = atualizar_antes_de_abrir(exe, VERSAO_ATUAL)
        raiz.after(0, raiz.destroy)

    threading.Thread(target=trabalho, daemon=True).start()
    raiz.mainloop()
    if resultado.get("r") == "atualizado":
        subprocess.Popen([str(exe)], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return True
    return False


def main() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if getattr(sys, "frozen", False) and _janela_de_atualizacao():
        return
    try:
        trava = agente.TravaSessao().__enter__()
    except agente.JaRodando as exc:
        messagebox.showerror(NOME_APP, str(exc))
        return
    try:
        app = App()
        app.after(0, app._log, f"Versão {VERSAO_ATUAL}. Usuário Windows: {agente.usuario_windows()}.")
        app.mainloop()
    finally:
        trava.__exit__(None, None, None)


if __name__ == "__main__":
    main()
