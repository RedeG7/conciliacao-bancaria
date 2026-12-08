"""Núcleo do Agente de Obrigações (pasta monitorada). Sem tela: a janela
fica em gui_obrigacoes.py.

A cada 5 segundos:
1. Procura PDFs na pasta de entrada (e subpastas, menos as do próprio
   agente: _Conferir e _Erro). Só pega arquivo "parado" (mesmo tamanho e
   data em duas voltas seguidas), para não mandar PDF ainda sendo gravado.
2. Manda o PDF para o Hub. O Hub identifica empresa/obrigação/competência,
   envia o e-mail ao cliente e dá baixa, e devolve o destino (caminho
   relativo, já com as pastas da obrigação).
3. Move o arquivo: identificado -> pasta de destino + destino; sem destino
   -> mesma estrutura de subpastas da entrada dentro da pasta de destino;
   em dúvida -> _Conferir\\[id] nome.pdf (quando alguém confere no Hub, o
   agente busca o destino e move); recusado pelo Hub -> _Erro.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

import requests

PASTA_CONFERIR = "_Conferir"
PASTA_ERRO = "_Erro"
INTERVALO_S = 5
INTERVALO_CONFERIR_S = 30


class ErroHub(Exception):
    pass


class Hub:
    def __init__(self, base_url: str, sessao: Optional[requests.Session] = None):
        self.base = base_url.rstrip("/")
        if not self.base.endswith("/api"):
            self.base += "/api"
        self.s = sessao or requests.Session()
        self.token = ""

    def login(self, usuario: str, senha: str) -> dict:
        r = self.s.post(f"{self.base}/login", json={"usuario": usuario, "senha": senha}, timeout=20)
        if r.status_code == 401:
            raise ErroHub("Usuário ou senha inválidos")
        r.raise_for_status()
        dados = r.json()
        self.token = dados["token"]
        return dados

    def _cab(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    def enviar(self, arquivo: Path, relativo: str) -> dict:
        cab = {**self._cab(), "Content-Type": "application/pdf", "X-Arquivo": quote(arquivo.name),
               "X-Caminho": quote(relativo)}
        r = self.s.post(f"{self.base}/obrigacoes/documentos", data=arquivo.read_bytes(), headers=cab, timeout=180)
        if r.status_code == 422:
            return {"recusado": True, "motivo": r.json().get("detail", "recusado")}
        if r.status_code in (401, 403):
            raise ErroHub(r.json().get("detail", "Sem acesso"))
        r.raise_for_status()
        return r.json()

    def destinos(self, ids: list[int]) -> dict:
        r = self.s.post(f"{self.base}/obrigacoes/documentos/destinos", json={"ids": ids}, headers=self._cab(),
                        timeout=30)
        r.raise_for_status()
        return r.json().get("destinos", {})


def _livre(destino: Path) -> Path:
    """Não sobrescreve: nome (2).pdf, nome (3).pdf..."""
    if not destino.exists():
        return destino
    i = 2
    while True:
        cand = destino.with_name(f"{destino.stem} ({i}){destino.suffix}")
        if not cand.exists():
            return cand
        i += 1


def mover(origem: Path, destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    final = _livre(destino)
    shutil.move(str(origem), str(final))
    return final


def caminho_seguro(base: Path, relativo: str) -> Path:
    """Junta o destino do Hub na pasta base sem deixar sair dela (..)."""
    partes = [p for p in relativo.replace("/", "\\").split("\\") if p and p not in (".", "..")]
    return base.joinpath(*partes)


class Agente:
    def __init__(self, hub: Hub, entrada: Path, destino: Path, estado_path: Path,
                 log: Callable[[str], None] = print, relogio=time.time):
        self.hub, self.entrada, self.destino = hub, Path(entrada), Path(destino)
        self.estado_path, self.log, self.relogio = estado_path, log, relogio
        self._vistos: dict[str, tuple] = {}
        self._ignorados: set[str] = set()
        self._ultimo_conferir = 0.0
        self.estado = self._ler_estado()

    def _ler_estado(self) -> dict:
        try:
            return json.loads(self.estado_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"conferir": {}}

    def _gravar_estado(self) -> None:
        try:
            self.estado_path.write_text(json.dumps(self.estado, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def candidatos(self) -> list[Path]:
        """PDFs parados há pelo menos uma volta."""
        prontos, agora = [], {}
        for p in sorted(self.entrada.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(self.entrada)
            if rel.parts[0] in (PASTA_CONFERIR, PASTA_ERRO):
                continue
            if p.suffix.lower() != ".pdf":
                # avisa uma vez por arquivo (arquivos temporários do Office/Windows não)
                temporario = p.name.startswith(("~$", ".")) or p.name.lower() in ("desktop.ini", "thumbs.db")
                if str(p) not in self._ignorados and not temporario:
                    self._ignorados.add(str(p))
                    self.log(f"Arquivo {rel} ignorado: extensão não permitida (só PDF).")
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            assinatura = (st.st_size, st.st_mtime)
            agora[str(p)] = assinatura
            if self._vistos.get(str(p)) == assinatura and st.st_size > 0:
                prontos.append(p)
        self._vistos = agora
        return prontos

    def processar(self, arq: Path) -> str:
        rel = arq.relative_to(self.entrada)
        try:
            r = self.hub.enviar(arq, str(rel))
        except ErroHub:
            raise
        except requests.RequestException as e:
            self.log(f"Sem conexão com o Hub ({type(e).__name__}); tento de novo em seguida: {rel}")
            return "tentar"
        if r.get("recusado"):
            mover(arq, self.entrada / PASTA_ERRO / rel)
            self.log(f"Recusado pelo Hub ({r['motivo']}): {rel} -> {PASTA_ERRO}")
            return "erro"
        if r.get("destino"):
            final = mover(arq, caminho_seguro(self.destino, r["destino"]))
            motivo = f" ({r['motivo']})" if r.get("motivo") else ""
            self.log(f"{r.get('status_texto')}{motivo}: {rel} -> {final}  [{r.get('obrigacao')} · {r.get('empresa')} · "
                     f"{r.get('competencia')}]")
            return "ok"
        if r.get("status") == "duplicado":
            final = mover(arq, self.destino / rel)
            self.log(f"Já enviado antes: {rel} -> {final}")
            return "ok"
        nome = f"[{r['id']}] {arq.name}"
        final = mover(arq, self.entrada / PASTA_CONFERIR / nome)
        self.estado.setdefault("conferir", {})[str(r["id"])] = {"arquivo": str(final), "relativo": str(rel)}
        self._gravar_estado()
        self.log(f"Para conferir no Hub ({r.get('motivo') or r.get('status_texto')}): {rel}")
        return "conferir"

    def resolver_conferidos(self) -> None:
        pend = self.estado.get("conferir") or {}
        if not pend:
            return
        try:
            destinos = self.hub.destinos([int(i) for i in pend])
        except requests.RequestException:
            return
        for i, dest in destinos.items():
            info = pend.get(i)
            if not dest or not info:
                continue
            arq = Path(info["arquivo"])
            if arq.exists():
                final = mover(arq, caminho_seguro(self.destino, dest))
                self.log(f"Conferido no Hub: {info['relativo']} -> {final}")
            pend.pop(i, None)
        self._gravar_estado()

    def uma_volta(self) -> int:
        n = 0
        for arq in self.candidatos():
            if self.processar(arq) != "tentar":
                n += 1
        if self.relogio() - self._ultimo_conferir >= INTERVALO_CONFERIR_S:
            self._ultimo_conferir = self.relogio()
            self.resolver_conferidos()
        return n
