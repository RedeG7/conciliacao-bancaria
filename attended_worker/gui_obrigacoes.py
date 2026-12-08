#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Janela do Agente de Obrigações (pasta monitorada da Gestão de
Obrigações do Hub). Núcleo em obrigacoes_agente.py.

Ao abrir, consulta o Hub e se atualiza sozinho (mesmo esquema do Agente de
Admissões). Fluxo: endereço do Hub, usuário e senha do Hub, pasta de
entrada e pasta de destino > Iniciar. A cada 5 segundos os PDFs da pasta de
entrada vão para o Hub, que identifica, envia ao cliente e dá baixa; o
arquivo é movido para a pasta de destino no caminho da obrigação."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

import obrigacoes_agente as agente  # noqa: E402

NOME_APP = "Agente de Obrigações"
_PASTA_APP = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
CONFIG_PATH = _PASTA_APP / "obrigacoes_agente_config.json"
ESTADO_PATH = _PASTA_APP / "obrigacoes_agente_estado.json"
_PASTA_DADOS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
URL_PADRAO = "https://hub.redeg7.com"


def _versao_local() -> str:
    arq = _PASTA_DADOS / "VERSION_OBRIGACOES"
    return arq.read_text(encoding="utf-8").strip() if arq.exists() else "0.0"


VERSAO_ATUAL = _versao_local()


def _maior(a: str, b: str) -> bool:
    return [int(p) for p in a.split(".") if p.isdigit()] > [int(p) for p in b.split(".") if p.isdigit()]


def _atualizar(url: str) -> bool:
    """True = baixou a versão nova e reabriu (este processo sai)."""
    if not getattr(sys, "frozen", False):
        return False
    exe = Path(sys.executable).resolve()
    for suf in (".old", ".novo"):
        try:
            exe.with_name(exe.name + suf).unlink(missing_ok=True)
        except OSError:
            pass
    base = url.rstrip("/") + "/api"
    try:
        v = requests.get(f"{base}/attended-obrigacoes/versao", timeout=8).json()["versao"]
        if not _maior(str(v), VERSAO_ATUAL):
            return False
        import io
        import zipfile
        r = requests.get(f"{base}/attended-obrigacoes/download-zip", timeout=120)
        r.raise_for_status()
        novo = zipfile.ZipFile(io.BytesIO(r.content)).read("obrigacoes_agente.exe")
        tmp = exe.with_name(exe.name + ".novo")
        tmp.write_bytes(novo)
        antigo = exe.with_name(exe.name + ".old")
        exe.rename(antigo)
        tmp.rename(exe)
        subprocess.Popen([str(exe)], close_fds=True)
        return True
    except Exception:  # noqa: BLE001 - sem Hub: abre a versão atual
        return False


class Janela:
    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        raiz.title(f"{NOME_APP} v{VERSAO_ATUAL}")
        raiz.geometry("760x560")
        cfg = self._ler_cfg()
        self.v_url = tk.StringVar(value=cfg.get("url", URL_PADRAO))
        self.v_user = tk.StringVar(value=cfg.get("usuario", ""))
        self.v_senha = tk.StringVar()
        self.v_entrada = tk.StringVar(value=cfg.get("entrada", ""))
        self.v_destino = tk.StringVar(value=cfg.get("destino", ""))
        self.rodando = False
        self.thread = None

        f = ttk.Frame(raiz, padding=12)
        f.pack(fill="both", expand=True)
        linhas = [("Endereço do Hub", self.v_url, None), ("Usuário do Hub", self.v_user, None),
                  ("Senha", self.v_senha, "*"), ("Pasta de entrada (monitorada)", self.v_entrada, "dir"),
                  ("Pasta de destino (onde salvar)", self.v_destino, "dir")]
        for i, (rot, var, tipo) in enumerate(linhas):
            ttk.Label(f, text=rot).grid(row=i, column=0, sticky="w", pady=3)
            e = ttk.Entry(f, textvariable=var, width=62, show="*" if tipo == "*" else "")
            e.grid(row=i, column=1, sticky="we", pady=3)
            if tipo == "dir":
                ttk.Button(f, text="...", width=3, command=lambda v=var: self._escolher(v)).grid(row=i, column=2)
        f.columnconfigure(1, weight=1)
        bt = ttk.Frame(f)
        bt.grid(row=len(linhas), column=0, columnspan=3, sticky="w", pady=8)
        self.b_ini = ttk.Button(bt, text="Iniciar", command=self.iniciar)
        self.b_ini.pack(side="left")
        self.b_par = ttk.Button(bt, text="Parar", command=self.parar, state="disabled")
        self.b_par.pack(side="left", padx=6)
        self.status = ttk.Label(bt, text="Parado")
        self.status.pack(side="left", padx=12)
        self.txt = tk.Text(f, height=20, wrap="word")
        self.txt.grid(row=len(linhas) + 1, column=0, columnspan=3, sticky="nsew")
        f.rowconfigure(len(linhas) + 1, weight=1)
        raiz.protocol("WM_DELETE_WINDOW", self.fechar)

    def _ler_cfg(self) -> dict:
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _gravar_cfg(self) -> None:
        CONFIG_PATH.write_text(json.dumps({"url": self.v_url.get(), "usuario": self.v_user.get(),
                                           "entrada": self.v_entrada.get(), "destino": self.v_destino.get()},
                                          ensure_ascii=False, indent=1), encoding="utf-8")

    def _escolher(self, var) -> None:
        d = filedialog.askdirectory()
        if d:
            var.set(d)

    def log(self, msg: str) -> None:
        linha = f"{time.strftime('%d/%m %H:%M:%S')}  {msg}\n"

        def _f():
            self.txt.insert("end", linha)
            if int(self.txt.index("end-1c").split(".")[0]) > 2000:
                self.txt.delete("1.0", "200.0")
            self.txt.see("end")
        self.raiz.after(0, _f)
        try:
            with open(_PASTA_APP / "obrigacoes_agente.log", "a", encoding="utf-8") as fp:
                fp.write(linha)
        except OSError:
            pass

    def iniciar(self) -> None:
        entrada, destino = Path(self.v_entrada.get()), Path(self.v_destino.get())
        if not entrada.is_dir() or not self.v_destino.get():
            messagebox.showerror(NOME_APP, "Escolha a pasta de entrada e a pasta de destino.")
            return
        if entrada.resolve() == destino.resolve():
            messagebox.showerror(NOME_APP, "A pasta de destino precisa ser diferente da pasta de entrada.")
            return
        hub = agente.Hub(self.v_url.get())
        try:
            dados = hub.login(self.v_user.get().strip(), self.v_senha.get())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(NOME_APP, f"Não entrou no Hub: {e}")
            return
        self._gravar_cfg()
        self.ag = agente.Agente(hub, entrada, destino, ESTADO_PATH, log=self.log)
        self.rodando = True
        self.b_ini.config(state="disabled")
        self.b_par.config(state="normal")
        self.status.config(text=f"Monitorando ({dados.get('nome')}) - a cada {agente.INTERVALO_S} s")
        self.log(f"Iniciado. Entrada: {entrada} · Destino: {destino}")
        self.thread = threading.Thread(target=self._laco, daemon=True)
        self.thread.start()

    def _laco(self) -> None:
        while self.rodando:
            try:
                self.ag.uma_volta()
            except agente.ErroHub as e:
                self.log(f"Hub recusou o acesso: {e}. Parado.")
                self.raiz.after(0, self.parar)
                return
            except Exception as e:  # noqa: BLE001 - não derruba o laço
                self.log(f"Erro: {type(e).__name__}: {e}")
            time.sleep(agente.INTERVALO_S)

    def parar(self) -> None:
        self.rodando = False
        self.b_ini.config(state="normal")
        self.b_par.config(state="disabled")
        self.status.config(text="Parado")

    def fechar(self) -> None:
        self.rodando = False
        self.raiz.destroy()


def main() -> None:
    try:
        url = json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("url", URL_PADRAO)
    except (OSError, ValueError):
        url = URL_PADRAO
    if _atualizar(url):
        return
    raiz = tk.Tk()
    Janela(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()
