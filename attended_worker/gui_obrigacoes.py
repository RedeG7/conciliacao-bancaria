#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Janela do Agente de Obrigações (pasta monitorada da Gestão de
Obrigações do Hub). Núcleo em obrigacoes_agente.py.

Ao abrir, consulta o Hub e se atualiza sozinho (mesmo esquema do Agente de
Admissões) e pede o login do Hub (usuário e senha, com "Lembrar minha
senha" guardada cifrada pelo Windows). Depois: pasta de entrada e pasta de
destino > Iniciar. A cada 5 segundos os PDFs da pasta de
entrada vão para o Hub, que identifica, envia ao cliente e dá baixa; o
arquivo é movido para a pasta de destino no caminho da obrigação."""

from __future__ import annotations

import base64
import ctypes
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


def _ler_cfg() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _gravar_cfg(**novos) -> None:
    cfg = _ler_cfg()
    cfg.update(novos)
    cfg = {k: v for k, v in cfg.items() if v not in (None, "")}
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


# ---- senha lembrada: cifrada pelo Windows (DPAPI), só abre neste usuário do Windows

class _Blob(ctypes.Structure):
    _fields_ = [("tam", ctypes.c_uint32), ("dados", ctypes.POINTER(ctypes.c_char))]


def _dpapi(dados: bytes, cifrar: bool) -> bytes:
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(dados, len(dados))
    ent, sai = _Blob(len(dados), buf), _Blob()
    fn = crypt32.CryptProtectData if cifrar else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(ent), None, None, None, None, 0, ctypes.byref(sai)):
        raise OSError("DPAPI falhou")
    try:
        return ctypes.string_at(sai.dados, sai.tam)
    finally:
        kernel32.LocalFree(sai.dados)


def guardar_senha(senha: str) -> str:
    try:
        return base64.b64encode(_dpapi(senha.encode("utf-8"), True)).decode()
    except Exception:  # noqa: BLE001 - fora do Windows: não guarda
        return ""


def ler_senha(guardada: str) -> str:
    try:
        return _dpapi(base64.b64decode(guardada), False).decode("utf-8") if guardada else ""
    except Exception:  # noqa: BLE001
        return ""


class Login:
    """Janela de login antes de abrir o agente."""

    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        self.resultado = None  # (hub, dados) quando entra
        raiz.title(f"Login {NOME_APP}")
        raiz.minsize(420, 0)
        raiz.resizable(False, False)
        try:
            raiz.iconbitmap(str(_PASTA_DADOS / "icon_hub.ico"))
        except Exception:  # noqa: BLE001
            pass
        cfg = _ler_cfg()
        self.v_url = tk.StringVar(value=cfg.get("url", URL_PADRAO))
        self.v_user = tk.StringVar(value=cfg.get("usuario", ""))
        self.v_senha = tk.StringVar(value=ler_senha(cfg.get("senha_guardada", "")))
        self.v_lembrar = tk.BooleanVar(value=bool(cfg.get("senha_guardada")))

        f = tk.Frame(raiz, padx=36, pady=20)
        f.pack(fill="both", expand=True)
        try:
            self._logo = tk.PhotoImage(file=str(_PASTA_DADOS / "icon_hub.png"))
            tk.Label(f, image=self._logo).pack(pady=(6, 0))
        except Exception:  # noqa: BLE001
            pass
        tk.Label(f, text="Hub APP", font=("Segoe UI", 22, "bold"), fg="#1f9d55").pack(pady=(4, 0))
        tk.Label(f, text=NOME_APP, font=("Segoe UI", 15, "bold")).pack(pady=(2, 22))
        tk.Label(f, text="Usuário do Hub:", font=("Segoe UI", 10)).pack()
        e_user = ttk.Entry(f, textvariable=self.v_user, justify="center", font=("Segoe UI", 11))
        e_user.pack(fill="x", pady=(4, 12), ipady=3)
        tk.Label(f, text="Senha de acesso:", font=("Segoe UI", 10)).pack()
        e_senha = ttk.Entry(f, textvariable=self.v_senha, show="*", justify="center", font=("Segoe UI", 11))
        e_senha.pack(fill="x", pady=(4, 4), ipady=3)
        ttk.Checkbutton(f, text="Lembrar minha senha", variable=self.v_lembrar).pack()
        self.msg = tk.Label(f, text="", fg="#c0392b", font=("Segoe UI", 9), wraplength=360)
        self.msg.pack(pady=(6, 4))
        bt = tk.Frame(f)
        bt.pack(fill="x", pady=(4, 8))
        self.b_con = ttk.Button(bt, text="Conectar", command=self.conectar)
        self.b_con.pack(side="left", expand=True, fill="x", padx=(0, 8), ipady=6)
        ttk.Button(bt, text="Cancelar", command=raiz.destroy).pack(side="left", expand=True, fill="x", ipady=6)
        srv = tk.Frame(f)
        srv.pack(fill="x", pady=(10, 0))
        tk.Label(srv, text="Endereço do Hub:", font=("Segoe UI", 8), fg="#777").pack(side="left")
        ttk.Entry(srv, textvariable=self.v_url, font=("Segoe UI", 8)).pack(side="left", fill="x", expand=True, padx=4)
        tk.Label(f, text=f"v{VERSAO_ATUAL}", font=("Segoe UI", 8), fg="#999").pack(side="bottom")
        raiz.bind("<Return>", lambda _e: self.conectar())
        (e_senha if self.v_user.get() else e_user).focus_set()

    def conectar(self) -> None:
        usuario, senha = self.v_user.get().strip(), self.v_senha.get()
        if not usuario or not senha:
            self.msg.config(text="Informe o usuário e a senha do Hub.")
            return
        self.b_con.config(state="disabled")
        self.msg.config(text="Conectando...", fg="#555")
        self.raiz.update_idletasks()
        hub = agente.Hub(self.v_url.get().strip() or URL_PADRAO)
        try:
            dados = hub.login(usuario, senha)
        except agente.ErroHub as e:
            self.msg.config(text=str(e), fg="#c0392b")
            self.b_con.config(state="normal")
            return
        except Exception as e:  # noqa: BLE001
            self.msg.config(text=f"Não consegui falar com o Hub ({type(e).__name__}). Confira a internet e o "
                                 "endereço.", fg="#c0392b")
            self.b_con.config(state="normal")
            return
        _gravar_cfg(url=self.v_url.get().strip(), usuario=usuario,
                    senha_guardada=guardar_senha(senha) if self.v_lembrar.get() else None)
        self.resultado = (hub, dados)
        self.raiz.destroy()


class Janela:
    def __init__(self, raiz: tk.Tk, hub, dados: dict):
        self.raiz = raiz
        self.hub, self.dados = hub, dados
        raiz.title(f"{NOME_APP} v{VERSAO_ATUAL}")
        raiz.geometry("760x520")
        try:
            raiz.iconbitmap(str(_PASTA_DADOS / "icon_hub.ico"))
        except Exception:  # noqa: BLE001
            pass
        cfg = _ler_cfg()
        self.v_entrada = tk.StringVar(value=cfg.get("entrada", ""))
        self.v_destino = tk.StringVar(value=cfg.get("destino", ""))
        self.rodando = False
        self.trocar = False
        self.thread = None

        f = ttk.Frame(raiz, padding=12)
        f.pack(fill="both", expand=True)
        topo = ttk.Frame(f)
        topo.grid(row=0, column=0, columnspan=3, sticky="we", pady=(0, 8))
        ttk.Label(topo, text=f"Conectado como {dados.get('nome') or cfg.get('usuario')} · {hub.base[:-4]}").pack(
            side="left")
        ttk.Button(topo, text="Trocar usuário", command=self.trocar_usuario).pack(side="right")
        linhas = [("Pasta de entrada (monitorada)", self.v_entrada, "dir"),
                  ("Pasta de destino (onde salvar)", self.v_destino, "dir")]
        for i, (rot, var, tipo) in enumerate(linhas, start=1):
            ttk.Label(f, text=rot).grid(row=i, column=0, sticky="w", pady=3)
            e = ttk.Entry(f, textvariable=var, width=62, show="*" if tipo == "*" else "")
            e.grid(row=i, column=1, sticky="we", pady=3)
            if tipo == "dir":
                ttk.Button(f, text="...", width=3, command=lambda v=var: self._escolher(v)).grid(row=i, column=2)
        f.columnconfigure(1, weight=1)
        bt = ttk.Frame(f)
        bt.grid(row=len(linhas) + 1, column=0, columnspan=3, sticky="w", pady=8)
        self.b_ini = ttk.Button(bt, text="Iniciar", command=self.iniciar)
        self.b_ini.pack(side="left")
        self.b_par = ttk.Button(bt, text="Parar", command=self.parar, state="disabled")
        self.b_par.pack(side="left", padx=6)
        self.status = ttk.Label(bt, text="Parado")
        self.status.pack(side="left", padx=12)
        self.txt = tk.Text(f, height=20, wrap="word")
        self.txt.grid(row=len(linhas) + 2, column=0, columnspan=3, sticky="nsew")
        f.rowconfigure(len(linhas) + 2, weight=1)
        raiz.protocol("WM_DELETE_WINDOW", self.fechar)

    def trocar_usuario(self) -> None:
        if self.rodando and not messagebox.askyesno(NOME_APP, "O agente está monitorando. Parar e trocar de usuário?"):
            return
        self.rodando = False
        _gravar_cfg(senha_guardada=None)
        self.trocar = True
        self.raiz.destroy()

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
        hub, dados = self.hub, self.dados
        _gravar_cfg(entrada=self.v_entrada.get(), destino=self.v_destino.get())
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
    while True:
        raiz = tk.Tk()
        login = Login(raiz)
        raiz.mainloop()
        if not login.resultado:
            return  # cancelou
        raiz = tk.Tk()
        jan = Janela(raiz, *login.resultado)
        raiz.mainloop()
        if not jan.trocar:
            return


if __name__ == "__main__":
    main()
