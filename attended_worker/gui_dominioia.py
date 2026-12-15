#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Janela do Agente Domínio IA (sessão Windows do usuário de SERVIÇO, no
servidor onde o Domínio está). Núcleo em dominioia_agente.py.

Ao abrir, antes da janela, o programa consulta o Hub: se houver versão nova,
baixa, troca o próprio .exe (mesmo nome) e reabre sozinho. Sem conexão com o
Hub, abre a versão atual.

Fluxo: login com usuário e senha do Hub (como o Agente de Obrigações) >
Iniciar. O Hub dá um bilhete de login único e o Domínio IA devolve o token do
agente deste usuário Windows (o primeiro login de um administrador cria o
agente; operadores e aprovadores entram nele depois). O token fica só na
memória; "Lembrar minha senha" guarda a senha cifrada pelo Windows (DPAPI): só
este usuário Windows, nesta máquina, consegue ler. Depois, a cada 15 s o
programa pergunta se há tarefa e executa na tela o que o servidor manda, uma
tarefa por vez. A tela precisa ficar disponível (sessão RDS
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
HUB_URL_PADRAO = os.environ.get("HUB_URL", api.HUB_URL).rstrip("/")
HUB_API = HUB_URL_PADRAO + "/api"
_PASTA_DADOS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
VERSAO_ATUAL = agente.versao_local()
CONFIG_PATH = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DominioIA" / "agente.json"


# ---------------------------------------------------------------------------
# senha lembrada: cifrada pelo Windows (DPAPI), só abre neste usuário do Windows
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


def guardar_senha(senha: str) -> str:
    try:
        return base64.b64encode(_dpapi(senha.encode("utf-8"), True)).decode() if os.name == "nt" else ""
    except Exception:
        return ""


def ler_senha(guardada: str) -> str:
    if not guardada or os.name != "nt":
        return ""
    try:
        return _dpapi(base64.b64decode(guardada), False).decode("utf-8")
    except Exception:
        return ""


def _icone(janela) -> None:
    """Logo do Hub (peça de quebra-cabeça) no lugar da pena do Tk. Com
    default=, vale também para as janelas filhas e as caixas de aviso."""
    try:
        janela.iconbitmap(default=str(_PASTA_DADOS / "icon_hub.ico"))
    except Exception:
        pass
    try:
        janela._logo_icone = tk.PhotoImage(file=str(_PASTA_DADOS / "icon_hub.png"))
        janela.iconphoto(True, janela._logo_icone)
    except Exception:
        pass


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

class Login:
    """Janela de login (usuário e senha do Hub), igual à do Agente de Obrigações."""

    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        self.resultado: dict | None = None
        raiz.title(f"Login {NOME_APP}")
        raiz.minsize(420, 0)
        raiz.resizable(False, False)
        _icone(raiz)
        cfg = _carregar_config()
        self.v_url = tk.StringVar(value=cfg.get("hub", HUB_URL_PADRAO))
        self.v_user = tk.StringVar(value=cfg.get("usuario", ""))
        self.v_senha = tk.StringVar(value=ler_senha(cfg.get("senha_guardada", "")))
        self.v_lembrar = tk.BooleanVar(value=bool(cfg.get("senha_guardada")))

        f = tk.Frame(raiz, padx=36, pady=20)
        f.pack(fill="both", expand=True)
        try:
            self._logo = tk.PhotoImage(file=str(_PASTA_DADOS / "icon_hub.png"))
            tk.Label(f, image=self._logo).pack(pady=(6, 0))
        except Exception:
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
            self.msg.config(text="Informe o usuário e a senha do Hub.", fg="#c0392b")
            return
        self.b_con.config(state="disabled")
        self.msg.config(text="Conectando...", fg="#555")
        self.raiz.update_idletasks()
        hub = self.v_url.get().strip() or HUB_URL_PADRAO
        try:
            dados = api.entrar(usuario, senha, agente.usuario_windows(), agente.info_sessao(agente.PASTA_PADRAO)["maquina"], hub)
        except api.ErroApi as exc:
            self.msg.config(text=str(exc), fg="#c0392b")
            self.b_con.config(state="normal")
            return
        cfg = _carregar_config()
        cfg.update({"hub": hub, "usuario": usuario})
        cfg.pop("token_dpapi", None)  # versão 1.0 guardava o token colado
        if self.v_lembrar.get():
            cfg["senha_guardada"] = guardar_senha(senha)
        else:
            cfg.pop("senha_guardada", None)
        _salvar_config(cfg)
        self.resultado = dados
        self.raiz.destroy()


class App(tk.Tk):
    def __init__(self, conexao: dict) -> None:
        super().__init__()
        self.conexao = conexao
        self.title(f"{NOME_APP} — v{VERSAO_ATUAL}")
        self.geometry("680x600")
        self.minsize(600, 520)
        _icone(self)
        self._config = _carregar_config()
        self._parar = threading.Event()
        self._rodando = False
        self.trocar = False
        self._montar_ui()
        self.protocol("WM_DELETE_WINDOW", self._fechar)

    def _montar_ui(self) -> None:
        pad = {"padx": 10, "pady": 6}
        c = self.conexao
        box = ttk.LabelFrame(self, text="Conexão com o Domínio IA")
        box.pack(fill="x", **pad)
        linhas = [
            ("Usuário do Hub", f"{c.get('usuario', '')} · {c.get('escritorio', '')}"),
            ("Agente", f"{c.get('agente', '')}{' (criado agora)' if c.get('novo') else ''}"),
            ("Usuário Windows", agente.usuario_windows()),
        ]
        for i, (rot, val) in enumerate(linhas):
            ttk.Label(box, text=rot).grid(row=i, column=0, sticky="w", padx=6, pady=3)
            ttk.Label(box, text=val).grid(row=i, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(box, text="Pasta de trabalho").grid(row=3, column=0, sticky="w", padx=6, pady=3)
        self.ent_pasta = ttk.Entry(box, width=44)
        self.ent_pasta.insert(0, self._config.get("pasta", str(agente.PASTA_PADRAO)))
        self.ent_pasta.grid(row=3, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(box, wraplength=620, justify="left", foreground="#555", text=(
            "Rode este programa só no usuário Windows de serviço do agente, nunca na sessão de um "
            "colaborador. Transmissões, guias e alterações no Domínio só acontecem depois da aprovação "
            "de uma pessoa no Domínio IA.")).grid(row=4, column=0, columnspan=2, sticky="w", padx=6, pady=6)

        botoes = ttk.Frame(self)
        botoes.pack(fill="x", **pad)
        self.btn_iniciar = ttk.Button(botoes, text="▶ Iniciar", command=self._iniciar)
        self.btn_iniciar.pack(side="left")
        self.btn_parar = ttk.Button(botoes, text="■ Parar", command=self._parar_agente, state="disabled")
        self.btn_parar.pack(side="left", padx=8)
        self.lbl_status = ttk.Label(botoes, text="Parado")
        self.lbl_status.pack(side="left", padx=8)
        self.btn_trocar = ttk.Button(botoes, text="Trocar usuário", command=self._trocar_usuario)
        self.btn_trocar.pack(side="right")
        self.btn_inspecionar = ttk.Button(botoes, text="Inspecionar Domínio", command=self._inspecionar)
        self.btn_inspecionar.pack(side="right", padx=8)

        logf = ttk.LabelFrame(self, text="Andamento (sem dados de clientes)")
        logf.pack(fill="both", expand=True, **pad)
        rolagem = ttk.Scrollbar(logf, orient="vertical")
        rolagem.pack(side="right", fill="y", padx=(0, 6), pady=6)
        self.txt_log = tk.Text(logf, height=16, state="disabled", wrap="word", yscrollcommand=rolagem.set)
        self.txt_log.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        rolagem.configure(command=self.txt_log.yview)

    def _log(self, texto: str) -> None:
        def escrever() -> None:
            self.txt_log.configure(state="normal")
            # só acompanha o fim se a pessoa não rolou para cima para ler algo
            no_fim = self.txt_log.yview()[1] >= 0.999
            self.txt_log.insert("end", texto + "\n")
            # guarda as últimas 2.000 linhas
            excesso = int(self.txt_log.index("end-1c").split(".")[0]) - 2000
            if excesso > 0:
                self.txt_log.delete("1.0", f"{excesso + 1}.0")
            if no_fim:
                self.txt_log.see("end")
            self.txt_log.configure(state="disabled")
        self.after(0, escrever)

    def _iniciar(self) -> None:
        pasta = Path(self.ent_pasta.get().strip() or str(agente.PASTA_PADRAO))
        self._config.update({"pasta": str(pasta)})
        _salvar_config(self._config)
        try:
            from tela import Tela
            tela = Tela()
        except Exception as exc:
            messagebox.showerror(NOME_APP, f"Sem acesso à tela: {type(exc).__name__}")
            return
        cliente = api.Cliente(self.conexao["token"], agente.usuario_windows(), self.conexao.get("url"))
        self._parar.clear()
        ctx = agente.Contexto(cliente=cliente, tela=tela, pasta_base=pasta, parar=self._parar, log=self._log,
                              dormir=lambda s: self._parar.wait(s))
        self._rodando = True
        self.btn_iniciar.configure(state="disabled")
        self.btn_trocar.configure(state="disabled")
        self.btn_parar.configure(state="normal")
        self.lbl_status.configure(text="Conectando...")
        threading.Thread(target=self._laco, args=(ctx,), daemon=True).start()

    def _inspecionar(self) -> None:
        """Etapa 0: o que o Windows enxerga do Domínio (sem clicar nem ler valores)."""
        if self._rodando:
            messagebox.showinfo(NOME_APP, "Pare o agente antes de inspecionar.")
            return
        if not messagebox.askokcancel(NOME_APP, (
                "Deixe o Domínio aberto numa tela comum, com menus e campos (ex.: a tela de um relatório). "
                "O programa só lê os nomes dos menus, campos e botões, sem clicar nem ler valores, "
                "e manda o resultado ao Domínio IA (Execução > Agentes).")):
            return
        self.btn_inspecionar.configure(state="disabled")
        cliente = api.Cliente(self.conexao["token"], agente.usuario_windows(), self.conexao.get("url"))

        def trabalho() -> None:
            try:
                import dominioia_inspecao as insp
                dados = insp.inspecionar(log=self._log)
                r = dados["resumo"]
                self._log(f"Controles lidos: {r['controles_uia']} (com nome: {r['com_nome']}); "
                          f"menus: {len(r['menus'])}; campos: {r['campos']}; botões: {len(r['botoes'])}")
                self._log(r["veredito"])
                cliente.diagnostico(dados)
                self._log("Diagnóstico enviado ao Domínio IA (Execução > Agentes).")
            except Exception as exc:
                self._log(f"Diagnóstico não concluído: {type(exc).__name__}: {str(exc)[:200]}")
            finally:
                self.after(0, self.btn_inspecionar.configure, {"state": "normal"})
        threading.Thread(target=trabalho, daemon=True).start()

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
                    self._log("Acesso encerrado (outro login neste agente ou agente revogado). Use \"Trocar usuário\" para entrar de novo.")
                    break
            except Exception as exc:
                self._log(f"Erro inesperado: {type(exc).__name__}: {str(exc)[:200]}")
            self._parar.wait(agente.INTERVALO_S)
        self.after(0, self._parado)

    def _parado(self) -> None:
        self._rodando = False
        self.btn_iniciar.configure(state="normal")
        self.btn_trocar.configure(state="normal")
        self.btn_parar.configure(state="disabled")
        self.lbl_status.configure(text="Parado")
        self._log("Agente parado.")

    def _trocar_usuario(self) -> None:
        self.trocar = True
        self.destroy()

    def _fechar(self) -> None:
        if self._rodando and not messagebox.askyesno(
                NOME_APP, "O agente está rodando. Fechar agora interrompe a tarefa em andamento (ela volta para a fila). Fechar?"):
            return
        self._parar.set()
        self.destroy()


def ambiente_para_reabrir(base: dict | None = None) -> dict:
    """Ambiente para abrir o exe novo sem herdar a pasta temporária deste.

    O exe do PyInstaller extrai tudo numa pasta _MEI... e aponta TCL_LIBRARY,
    TK_LIBRARY e as variáveis _PYI_/_MEI para ela. Se o processo novo herdar
    isso, procura o Tcl numa pasta que some quando este fecha ("couldn't read
    file .../_tcl_data/init.tcl").
    """
    env = dict(os.environ if base is None else base)
    for k in list(env):
        if k.upper() in ("TCL_LIBRARY", "TK_LIBRARY", "TCLLIBPATH") or k.upper().startswith(("_MEI", "_PYI")):
            env.pop(k)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _janela_de_atualizacao() -> bool:
    exe = Path(sys.executable).resolve()
    raiz = tk.Tk()
    _icone(raiz)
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
        subprocess.Popen([str(exe)], env=ambiente_para_reabrir(), close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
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
        aviso = tk.Tk()
        aviso.withdraw()
        _icone(aviso)
        messagebox.showerror(NOME_APP, str(exc), parent=aviso)
        aviso.destroy()
        return
    try:
        while True:
            raiz = tk.Tk()
            login = Login(raiz)
            raiz.mainloop()
            if not login.resultado:
                return
            app = App(login.resultado)
            app.after(0, app._log, f"Versão {VERSAO_ATUAL}. Usuário Windows: {agente.usuario_windows()}.")
            app.mainloop()
            if not app.trocar:
                return
    finally:
        trava.__exit__(None, None, None)


if __name__ == "__main__":
    main()
