#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cliente HTTP da API do Domínio IA para o agente Windows
(dominioia_agente.py). O agente se identifica com o token próprio criado em
Domínio IA (recebido no login com usuário e senha do Hub, ver entrar()) e informa, em toda chamada, o usuário Windows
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
HUB_URL = "https://hub.redeg7.com"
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

    def passo(self, tarefa_id: int, resultados: list, roteiro: Optional[dict] = None) -> dict:
        corpo: dict = {"resultados": resultados}
        if roteiro is not None:  # passo a passo executado pelo próprio agente (1.8+)
            corpo["roteiro"] = {k: v for k, v in roteiro.items() if v is not None}
        return self._pedir("POST", f"/api/agente/tarefas/{int(tarefa_id)}/passo", corpo, timeout=TIMEOUT_PASSO_S)


    def falha(self, tarefa_id: int, motivo: str) -> dict:
        """Avisa que o programa do agente teve um erro nesta tarefa (ela para e espera uma pessoa)."""
        return self._pedir("POST", f"/api/agente/tarefas/{int(tarefa_id)}/falha", {"motivo": str(motivo)[:300]})

    def diagnostico(self, dados: dict) -> dict:
        """Manda ao Domínio IA o que o Windows enxerga da janela do Domínio."""
        return self._pedir("POST", "/api/agente/diagnostico", dados, timeout=TIMEOUT_PASSO_S)

    def baixar_arquivo(self, tarefa_id: int, arquivo_id: int) -> bytes:
        """Arquivo de apoio da tarefa (só sai para o agente que está com ela)."""
        cab = {"Authorization": f"Bearer {self.token}", "X-Usuario-Windows": self.usuario_windows}
        url = f"{self.base_url}/api/agente/tarefas/{int(tarefa_id)}/arquivos/{int(arquivo_id)}"
        try:
            r = self._sessao.request("GET", url, headers=cab, timeout=TIMEOUT_S * 4)
        except requests.RequestException as exc:
            raise ErroApi(f"Sem conexão com o Domínio IA ({type(exc).__name__}).") from exc
        if r.status_code >= 400:
            raise ErroApi(_json(r).get("erro") or f"O Domínio IA respondeu {r.status_code}.", r.status_code)
        return r.content


def _json(r) -> dict:
    try:
        return r.json()
    except ValueError:
        return {}


def entrar(usuario: str, senha: str, usuario_windows: str, maquina: str, hub_url: Optional[str] = None,
           sessao=None) -> dict:
    """Login do programa com usuário e senha do Hub:
    1. /api/login no Hub (a mesma senha do Hub; não fica guardada no servidor do Domínio IA);
    2. o Hub devolve um bilhete de login único (vale 60 s, uma vez);
    3. o Domínio IA troca o bilhete pelo token do agente deste usuário Windows.
    Devolve {token, agente, novo, escritorio, usuario, url}."""
    s = sessao or _sessao
    hub = (hub_url or HUB_URL).rstrip("/")
    if hub.endswith("/api"):
        hub = hub[:-4]
    try:
        r = s.post(f"{hub}/api/login", json={"usuario": usuario, "senha": senha}, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise ErroApi(f"Sem conexão com o Hub ({type(exc).__name__}). Confira a internet e o endereço.") from exc
    if r.status_code == 401:
        raise ErroApi("Usuário ou senha inválidos.", 401)
    if r.status_code >= 400:
        raise ErroApi(str(_json(r).get("detail") or f"O Hub respondeu {r.status_code}."), r.status_code)
    sessao_hub = _json(r).get("token", "")
    try:
        r = s.post(f"{hub}/api/sso/dominioia/bilhete", headers={"Authorization": f"Bearer {sessao_hub}"},
                   timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise ErroApi(f"Sem conexão com o Hub ({type(exc).__name__}).") from exc
    if r.status_code >= 400:
        raise ErroApi(str(_json(r).get("detail") or f"O Hub respondeu {r.status_code}."), r.status_code)
    dados = _json(r)
    url = str(dados.get("url") or BASE_URL).rstrip("/")
    try:
        r = s.post(f"{url}/api/agente/entrar", json={"bilhete": dados.get("bilhete", ""), "maquina": maquina},
                   headers={"X-Usuario-Windows": usuario_windows}, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise ErroApi(f"Sem conexão com o Domínio IA ({type(exc).__name__}).") from exc
    resp = _json(r)
    if r.status_code >= 400:
        raise ErroApi(str(resp.get("erro") or f"O Domínio IA respondeu {r.status_code}."), r.status_code)
    return {**resp, "url": url}
