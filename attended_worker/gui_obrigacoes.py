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


_VERDE, _VERMELHO, _LARANJA, _CINZA = "#1f9d55", "#c0392b", "#d35400", "#555"
# palavras que dão a cor da linha no histórico
_ERRO = ("erro", "recusad", "falhou", "parado", "sem conexão")
_AVISO = ("ignorado", "para conferir", "já enviado", "sem e-mail")
_OK = ("enviado", "baixa", "baixado", "conferido", "iniciado")


def nivel_da_mensagem(msg: str) -> str:
    m = msg.lower()
    if any(p in m for p in _ERRO):
        return "erro"
    if any(p in m for p in _AVISO):
        return "aviso"
    if any(p in m for p in _OK):
        return "ok"
    return "info"


class Janela:
    def __init__(self, raiz: tk.Tk, hub, dados: dict):
        self.raiz = raiz
        self.hub, self.dados = hub, dados
        raiz.title(f"{NOME_APP} v{VERSAO_ATUAL}")
        raiz.geometry("900x580")
        try:
            raiz.iconbitmap(str(_PASTA_DADOS / "icon_hub.ico"))
        except Exception:  # noqa: BLE001
            pass
        cfg = _ler_cfg()
        self.v_entrada = tk.StringVar(value=cfg.get("entrada", ""))
        self.v_destino = tk.StringVar(value=cfg.get("destino", ""))
        self.v_so_erros = tk.BooleanVar(value=False)
        self.rodando = False
        self.trocar = False
        self.thread = None
        self._linhas: list[tuple[str, str]] = []

        menu = tk.Menu(raiz)
        arq = tk.Menu(menu, tearoff=0)
        arq.add_command(label="Pasta de entrada (upload)...", command=lambda: self._escolher(self.v_entrada))
        arq.add_command(label="Pasta de destino (download)...", command=lambda: self._escolher(self.v_destino))
        arq.add_command(label="Pastas monitoradas", command=self.pastas_monitoradas)
        arq.add_separator()
        arq.add_command(label=f"Abrir pasta {agente.PASTA_ERRO} (arquivos com erro)",
                        command=lambda: self._abrir(Path(self.v_entrada.get()) / agente.PASTA_ERRO))
        arq.add_command(label=f"Abrir pasta {agente.PASTA_CONFERIR} (para conferir no Hub)",
                        command=lambda: self._abrir(Path(self.v_entrada.get()) / agente.PASTA_CONFERIR))
        arq.add_command(label="Abrir o arquivo de log", command=lambda: self._abrir(_PASTA_APP / "obrigacoes_agente.log"))
        arq.add_separator()
        arq.add_command(label="Sair", command=self.fechar)
        menu.add_cascade(label="Arquivo", menu=arq)
        menu.add_command(label="Deslogar", command=self.trocar_usuario)
        raiz.config(menu=menu)

        f = tk.Frame(raiz, padx=14, pady=10)
        f.pack(fill="both", expand=True)
        cab = tk.Frame(f)
        cab.pack(fill="x")
        fonte, negrito = ("Segoe UI", 10), ("Segoe UI", 10, "bold")
        info = [("Usuário:", dados.get("nome") or cfg.get("usuario") or "", None),
                ("Escritório:", dados.get("escritorio_id") or "", None),
                ("Pasta de entrada (upload):", None, self.v_entrada),
                ("Pasta de destino (download):", None, self.v_destino)]
        self._rot_pastas = []
        for i, (rot, txt, var) in enumerate(info):
            tk.Label(cab, text=rot, font=negrito).grid(row=i, column=0, sticky="w", pady=1)
            lb = tk.Label(cab, text=txt, font=fonte, anchor="w")
            lb.grid(row=i, column=1, sticky="w", padx=6)
            if var is not None:
                self._rot_pastas.append((lb, var))
                var.trace_add("write", lambda *_a: self._mostrar_pastas())
        self._mostrar_pastas()

        bt = tk.Frame(f)
        bt.pack(fill="x", pady=(10, 6))
        self.b_ini = ttk.Button(bt, text="Iniciar", command=self.iniciar)
        self.b_ini.pack(side="left")
        self.b_par = ttk.Button(bt, text="Parar", command=self.parar, state="disabled")
        self.b_par.pack(side="left", padx=6)
        self.status = tk.Label(bt, text="● Parado", fg=_CINZA, font=negrito)
        self.status.pack(side="left", padx=12)
        ttk.Checkbutton(bt, text="Mostrar só erros e avisos", variable=self.v_so_erros,
                        command=self._redesenhar).pack(side="right")
        ttk.Button(bt, text="Limpar", command=self._limpar).pack(side="right", padx=6)

        tk.Label(f, text="Histórico das ações realizadas", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(6, 2))
        caixa = tk.Frame(f)
        caixa.pack(fill="both", expand=True)
        self.txt = tk.Text(caixa, wrap="word", font=("Consolas", 10), relief="solid", bd=1, padx=6, pady=4)
        rol = ttk.Scrollbar(caixa, command=self.txt.yview)
        self.txt.config(yscrollcommand=rol.set)
        rol.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        self.txt.tag_config("erro", foreground=_VERMELHO, background="#fdecea")
        self.txt.tag_config("aviso", foreground=_LARANJA)
        self.txt.tag_config("ok", foreground=_VERDE)
        self.txt.tag_config("info", foreground="#333")
        self.txt.config(state="disabled")
        self.n_erros = tk.Label(f, text="", fg=_VERMELHO, font=("Segoe UI", 9))
        self.n_erros.pack(anchor="w", pady=(4, 0))
        self._erros = 0
        raiz.protocol("WM_DELETE_WINDOW", self.fechar)

    def _mostrar_pastas(self) -> None:
        for lb, var in self._rot_pastas:
            v = var.get().strip()
            lb.config(text=v or "não definida (menu Arquivo)", fg=_VERDE if v and Path(v).is_dir() else _VERMELHO)

    def pastas_monitoradas(self) -> None:
        messagebox.showinfo(NOME_APP, f"Pasta de entrada (monitorada):\n{self.v_entrada.get() or '—'}\n\n"
                                      f"Pasta de destino:\n{self.v_destino.get() or '—'}\n\n"
                                      f"Arquivos com erro vão para {agente.PASTA_ERRO} e os que o Hub não "
                                      f"identificou para {agente.PASTA_CONFERIR}, dentro da pasta de entrada.\n\n"
                                      + ("Monitorando agora." if self.rodando else "Parado."))

    def _abrir(self, caminho: Path) -> None:
        if not caminho.exists():
            messagebox.showinfo(NOME_APP, f"Ainda não existe:\n{caminho}")
            return
        try:
            import os
            os.startfile(str(caminho))  # noqa: S606 - abre no Explorer
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(NOME_APP, str(e))

    def trocar_usuario(self) -> None:
        if self.rodando and not messagebox.askyesno(NOME_APP, "O agente está monitorando. Parar e deslogar?"):
            return
        self.rodando = False
        _gravar_cfg(senha_guardada=None)
        self.trocar = True
        self.raiz.destroy()

    def _escolher(self, var) -> None:
        if self.rodando:
            messagebox.showinfo(NOME_APP, "Pare o monitoramento antes de trocar a pasta.")
            return
        d = filedialog.askdirectory(initialdir=var.get() or None)
        if d:
            var.set(d)
            _gravar_cfg(entrada=self.v_entrada.get(), destino=self.v_destino.get())

    def _escrever(self, linha: str, nivel: str) -> None:
        if self.v_so_erros.get() and nivel not in ("erro", "aviso"):
            return
        self.txt.config(state="normal")
        self.txt.insert("end", linha, nivel)
        self.txt.config(state="disabled")
        self.txt.see("end")

    def _redesenhar(self) -> None:
        self.txt.config(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.config(state="disabled")
        for linha, nivel in self._linhas:
            self._escrever(linha, nivel)

    def _limpar(self) -> None:
        self._linhas.clear()
        self._erros = 0
        self.n_erros.config(text="")
        self._redesenhar()

    def log(self, msg: str) -> None:
        linha = f"{time.strftime('%d/%m/%Y %H:%M:%S')}  {msg}\n"
        nivel = nivel_da_mensagem(msg)

        def _f():
            self._linhas.append((linha, nivel))
            if len(self._linhas) > 2000:
                del self._linhas[:200]
                self._redesenhar()
            self._escrever(linha, nivel)
            if nivel == "erro":
                self._erros += 1
                self.n_erros.config(text=f"{self._erros} erro(s) nesta sessão - veja as linhas em vermelho "
                                         f"(e a pasta {agente.PASTA_ERRO}).")
        self.raiz.after(0, _f)
        try:
            with open(_PASTA_APP / "obrigacoes_agente.log", "a", encoding="utf-8") as fp:
                fp.write(linha)
        except OSError:
            pass

    def iniciar(self) -> None:
        entrada, destino = Path(self.v_entrada.get()), Path(self.v_destino.get())
        if not self.v_entrada.get() or not entrada.is_dir() or not self.v_destino.get():
            messagebox.showerror(NOME_APP, "Escolha a pasta de entrada e a pasta de destino no menu Arquivo.")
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
        self.status.config(text=f"● Monitorando a cada {agente.INTERVALO_S} s", fg=_VERDE)
        self.log(f"Iniciado. Entrada: {entrada} · Destino: {destino}")
        self.thread = threading.Thread(target=self._laco, daemon=True)
        self.thread.start()

    def _laco(self) -> None:
        while self.rodando:
            try:
                self.ag.uma_volta()
            except agente.ErroHub as e:
                self.log(f"Erro: o Hub recusou o acesso ({e}). Parado - faça login de novo.")
                self.raiz.after(0, self.parar)
                return
            except Exception as e:  # noqa: BLE001 - não derruba o laço
                self.log(f"Erro: {type(e).__name__}: {e}")
            time.sleep(agente.INTERVALO_S)

    def parar(self) -> None:
        self.rodando = False
        self.b_ini.config(state="normal")
        self.b_par.config(state="disabled")
        self.status.config(text="● Parado", fg=_CINZA)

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
