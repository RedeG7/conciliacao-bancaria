#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cliente HTTP da API do Domínio IA para o agente Windows
(dominioia_agente.py). O agente se identifica com o token próprio criado em
Domínio IA > Execução > Agentes e informa, em toda chamada, o usuário Windows
em que está rodando: o servidor recusa fora do usuário de serviço cadastrado.

O agente não fala com a Anthropic: a conversa com o Claude fica no servidor
do Domínio IA (a chave da API não vem para esta máquina). Aqui só chegam as
ações de tela a executar e voltam os prints e arquivos."""

from __future__ import annotations

from typing import Optional

import requests

try:
    # certificados do Windows (antivírus/proxy que inspeciona HTTPS) - ver hub_api.py
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

from requests.adapters import HTTPAdapter  # noqa: E402
from urllib3.util.retry import Retry  # noqa: E402

BASE_URL = "https://dominioia.redeg7.com"
TIMEOUT_S = 30
# um passo inclui a chamada ao Claude no servidor (pode levar minutos)
TIMEOUT_PASSO_S = 300

_sessao = requests.Session()
_sessao.mount("https://", HTTPAdapter(max_retries=Retry(
    total=3, connect=3, read=0, status=0, backoff_factor=1, allowed_methods=None, raise_on_status=False,
)))


class ErroApi(Exception):
    """Falha ao falar com o Domínio IA. status: código HTTP (0 = rede)."""

    def __init__(self, mensagem: str, status: int = 0):
        super().__init__(mensagem)
        self.status = status


class Cliente:
    def __init__(self, token: str, usuario_windows: str, base_url: Optional[str] = None, sessao=None):
        self.token = token
        self.usuario_windows = usuario_windows
        self.base_url = (base_url or BASE_URL).rstrip("/")
        self._sessao = sessao or _sessao

    def _pedir(self, metodo: str, caminho: str, corpo: Optional[dict] = None, timeout: int = TIMEOUT_S) -> dict:
        cab = {"Authorization": f"Bearer {self.token}", "X-Usuario-Windows": self.usuario_windows}
        try:
            r = self._sessao.request(metodo, f"{self.base_url}{caminho}", json=corpo, headers=cab, timeout=timeout)
        except requests.RequestException as exc:
            raise ErroApi(f"Sem conexão com o Domínio IA ({type(exc).__name__}).") from exc
        try:
            dados = r.json()
        except ValueError:
            dados = {}
        if r.status_code >= 400:
            raise ErroApi(dados.get("erro") or f"O Domínio IA respondeu {r.status_code}.", r.status_code)
        return dados

    def ola(self, info: dict) -> dict:
        return self._pedir("POST", "/api/agente/ola", info)

    def proxima(self) -> Optional[dict]:
        return self._pedir("POST", "/api/agente/proxima", {}).get("tarefa")

    def situacao(self, tarefa_id: int) -> dict:
        return self._pedir("GET", f"/api/agente/tarefas/{int(tarefa_id)}/situacao")

    def passo(self, tarefa_id: int, resultados: list) -> dict:
        return self._pedir("POST", f"/api/agente/tarefas/{int(tarefa_id)}/passo", {"resultados": resultados},
                           timeout=TIMEOUT_PASSO_S)
