#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
API HTTP pro script attended (attended_worker/) sincronizar com o Hub sem
precisar de chave SSH nem acesso direto ao Postgres do VPS - só usuário e
senha (os mesmos do login no site), do jeito mais simples possível pra
quem baixa o .exe.

Reaproveita auth.py (login, sessão) e rpa/core.py (execuções/empresas)
tal como já existem pro app Streamlit - essa API só expõe as mesmas
operações por HTTP, sem duplicar lógica de banco.

Roda como um serviço Docker separado (mesma imagem do app, entrypoint
diferente - ver docker-compose.yml), atrás do Caddy em /api/* (ver
Caddyfile) - por isso os response models não incluem nada sensível além
do necessário, e todo endpoint (exceto /login) exige o token da sessão.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Optional

from fastapi import Cookie, FastAPI, Header, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

import admissoes
import admissoes_canais
import auth
import financeiro
import gestao_obrigacoes
import obrigacoes
import soc_acompanhamento
import societario
from rpa import core as rpa_core

app = FastAPI(title="Hub RedeG7 - API attended", docs_url=None, redoc_url=None)

_RAIZ = Path(__file__).resolve().parent
_VERSAO_PATH = _RAIZ / "attended_worker" / "VERSION"
_EXE_PATH = _RAIZ / "attended_worker" / "dist" / "issnet_attended.exe"
# programa do PC do RPA NF GO (attended_worker/gui_nfgo.py) - versão e .exe
# próprios (é um programa separado do ISS Net); o .exe é montado num runner
# Windows no deploy (.github/workflows/deploy.yml) e entra na imagem
_VERSAO_NFGO_PATH = _RAIZ / "attended_worker" / "VERSION_NFGO"
_EXE_NFGO_PATH = _RAIZ / "attended_worker" / "dist" / "RPA Fiscal Sefaz GO.exe"  # até a v3.4: nfgo_attended.exe
# agente de admissões da sessão RDS (attended_worker/gui_admissoes.py)
_VERSAO_ADMISSOES_PATH = _RAIZ / "attended_worker" / "VERSION_ADMISSOES"
# agente da pasta monitorada da Gestão de Obrigações (attended_worker/gui_obrigacoes.py)
_EXE_OBRIGACOES_PATH = _RAIZ / "attended_worker" / "dist" / "obrigacoes_agente.exe"
_VERSAO_OBRIGACOES_PATH = _RAIZ / "attended_worker" / "VERSION_OBRIGACOES"
_EXE_ADMISSOES_PATH = _RAIZ / "attended_worker" / "dist" / "admissoes_agente.exe"
# agente do Domínio IA (attended_worker/gui_dominioia.py): executa as tarefas da
# fila do app Domínio IA (dominioia.redeg7.com) na sessão Windows de serviço
_VERSAO_DOMINIOIA_PATH = _RAIZ / "attended_worker" / "VERSION_DOMINIOIA"
_EXE_DOMINIOIA_PATH = _RAIZ / "attended_worker" / "dist" / "dominioia_agente.exe"


@app.on_event("startup")
def _startup() -> None:
    # idempotente (CREATE TABLE IF NOT EXISTS / ALTER ... ADD COLUMN IF NOT
    # EXISTS) - seguro rodar de novo mesmo com o app Streamlit já tendo
    # feito isso; garante que a API funciona sozinha mesmo se um dia rodar
    # antes do app novo (num banco recem-criado, por exemplo).
    auth.garantir_schema()
    rpa_core.garantir_schema()
    admissoes.garantir_schema()
    admissoes_canais.garantir_schema()
    obrigacoes.garantir_schema()
    gestao_obrigacoes.garantir_schema()
    financeiro.garantir_schema()
    societario.garantir_schema()
    soc_acompanhamento.garantir_schema()
    _iniciar_sinc_canais()
    _iniciar_sinc_obrigacoes()
    _iniciar_sinc_nfse()
    _iniciar_acomp_juceg()
    _iniciar_bloqueio_auto()


# Financeiro: bloqueio/desbloqueio automático dos escritórios vinculados ao
# Honorários Control (regra "automático após X dias"). FINANCEIRO_AVALIA_S=0
# desliga (os testes desligam).
_FIN_AVALIA_S = int(os.environ.get("FINANCEIRO_AVALIA_S", "1800") or 0)


def _laco_bloqueio_auto() -> None:
    while True:
        time.sleep(_FIN_AVALIA_S)
        try:
            r = financeiro.avaliar_bloqueios()
            if r["bloqueados"] or r["desbloqueados"] or r["erro"]:
                print(f"[financeiro] bloqueio automático: {r}", flush=True)
        except Exception as e:  # noqa: BLE001 - o laço nunca pode morrer
            print(f"[financeiro] avaliação de bloqueios falhou: {type(e).__name__}", flush=True)


def _iniciar_bloqueio_auto() -> None:
    if _FIN_AVALIA_S > 0:
        threading.Thread(target=_laco_bloqueio_auto, name="financeiro-bloqueio", daemon=True).start()


# Admissões: o Acessórias não avisa quando chega solicitação (sem webhook),
# então a API consulta os escritórios com a integração ativa de tempos em
# tempos. ADMISSOES_SINC_INTERVALO_S=0 desliga (os testes desligam).
_SINC_INTERVALO_S = int(os.environ.get("ADMISSOES_SINC_INTERVALO_S", "300") or 0)


def _laco_sinc_canais() -> None:
    while True:
        time.sleep(_SINC_INTERVALO_S)
        try:
            admissoes_canais.sincronizar_todos()
        except Exception as e:  # noqa: BLE001 - o laço nunca pode morrer
            print(f"[admissoes] sincronização dos canais falhou: {type(e).__name__}", flush=True)


def _iniciar_sinc_canais() -> None:
    if _SINC_INTERVALO_S > 0:
        threading.Thread(target=_laco_sinc_canais, name="admissoes-sinc", daemon=True).start()


# Controle de Obrigações: sincroniza com o Acessórias os escritórios com a
# integração ativa (incremental; completa quando a última boa tem mais de 1
# dia). OBRIGACOES_SINC_INTERVALO_S=0 desliga (os testes desligam).
_OBR_INTERVALO_S = int(os.environ.get("OBRIGACOES_SINC_INTERVALO_S", "300") or 0)


def _laco_sinc_obrigacoes() -> None:
    while True:
        time.sleep(_OBR_INTERVALO_S)
        try:
            obrigacoes.sincronizar_todos()
        except Exception as e:  # noqa: BLE001 - o laço nunca pode morrer
            print(f"[obrigacoes] sincronização falhou: {type(e).__name__}", flush=True)


def _iniciar_sinc_obrigacoes() -> None:
    if _OBR_INTERVALO_S > 0:
        threading.Thread(target=_laco_sinc_obrigacoes, name="obrigacoes-sinc", daemon=True).start()
        threading.Thread(target=_laco_envio_obrigacoes, name="obrigacoes-envio", daemon=True).start()


# Gestão de Obrigações: e-mails agrupados por departamento (de hora em hora,
# no próximo dia, dia da semana, N° dia útil) saem quando chega a hora.
def _laco_envio_obrigacoes() -> None:
    import gestao_obrigacoes
    ultimo_dia = None
    while True:
        time.sleep(120)
        try:
            gestao_obrigacoes.enviar_agendados_todos()
        except Exception as e:  # noqa: BLE001 - o laço nunca pode morrer
            print(f"[obrigacoes] envio agendado falhou: {type(e).__name__}", flush=True)
        # Entregas do mês (e do próximo) geradas sozinhas, uma vez por dia.
        hoje = gestao_obrigacoes.datetime.now(gestao_obrigacoes.FUSO).date()
        if hoje != ultimo_dia:
            try:
                gestao_obrigacoes.garantir_entregas_todos(hoje)
                ultimo_dia = hoje
            except Exception as e:  # noqa: BLE001
                print(f"[obrigacoes] geração de entregas falhou: {type(e).__name__}", flush=True)


# NFS-e Nacional (ADN): depois da primeira sincronização feita na tela, o
# escritório passa a sincronizar sozinho a cada 15 minutos (ver
# rpa/nfse_adn/banco.py). O laço olha a cada minuto quem está vencido.
# NFSE_ADN_AUTO_VERIFICA_S=0 desliga (os testes desligam).
_NFSE_VERIFICA_S = int(os.environ.get("NFSE_ADN_AUTO_VERIFICA_S", "60") or 0)


def _laco_sinc_nfse() -> None:
    from rpa.nfse_adn import banco as nfse_banco
    while True:
        time.sleep(_NFSE_VERIFICA_S)
        try:
            nfse_banco.sincronizar_automaticos()
        except Exception as e:  # noqa: BLE001 - o laço nunca pode morrer
            print(f"[nfse-adn] sincronização automática falhou: {type(e).__name__}", flush=True)


def _iniciar_sinc_nfse() -> None:
    if _NFSE_VERIFICA_S > 0:
        threading.Thread(target=_laco_sinc_nfse, name="nfse-adn-sinc", daemon=True).start()


# Acompanhamento automático da JUCEG (soc_acompanhamento.py): a cada volta
# classifica as telas que o worker leu no portal com o certificado (fila) e,
# uma vez por dia na hora configurada, lê a caixa de e-mail de cada escritório.
# SOC_ACOMP_INTERVALO_S=0 desliga (os testes desligam).
_ACOMP_INTERVALO_S = int(os.environ.get("SOC_ACOMP_INTERVALO_S", "60") or 0)


def _laco_acomp_juceg() -> None:
    while True:
        time.sleep(_ACOMP_INTERVALO_S)
        try:
            soc_acompanhamento.ler_todos()
        except Exception as e:  # noqa: BLE001 - o laço nunca pode morrer
            print(f"[societario] acompanhamento JUCEG falhou: {type(e).__name__}", flush=True)


def _iniciar_acomp_juceg() -> None:
    if _ACOMP_INTERVALO_S > 0:
        threading.Thread(target=_laco_acomp_juceg, name="soc-acomp-juceg", daemon=True).start()


# ---------------------------------------------------------------------------
# Autenticação
# ---------------------------------------------------------------------------

class LoginBody(BaseModel):
    usuario: str
    senha: str


class LoginResposta(BaseModel):
    token: str
    escritorio_id: str
    nome: str


@app.post("/api/login", response_model=LoginResposta)
def login(body: LoginBody):
    dados = auth.autenticar(body.usuario.strip(), body.senha)
    if not dados or not auth.usuario_esta_ativo(dados):
        raise HTTPException(status_code=401, detail="Usuário ou senha inválidos")
    _barrar_bloqueado(dados)
    token = auth.criar_sessao(dados["usuario"])
    return LoginResposta(token=token, escritorio_id=dados["escritorio_id"], nome=dados["nome"])


def _usuario_autenticado(authorization: Optional[str]) -> dict:
    """Extrai e valida o token do header 'Authorization: Bearer <token>' -
    reaproveita a MESMA tabela de sessões que o login web usa (30 dias de
    validade, revogável), então uma sessão criada aqui aparece igual a
    uma sessão de navegador pro resto do sistema."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Faltou o token (header Authorization: Bearer <token>)")
    token = authorization.split(" ", 1)[1].strip()
    dados = auth.validar_sessao(token)
    if not dados:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada - faça login de novo")
    _barrar_bloqueado(dados)
    return dados


def _barrar_bloqueado(dados: dict) -> None:
    """Escritório bloqueado no Financeiro: nada de API (programas do PC,
    agentes) - o aviso volta como mensagem de erro."""
    if financeiro.usuario_bloqueado(dados):
        raise HTTPException(status_code=403, detail=financeiro.mensagem_bloqueio())


def _empresa_pertence_ao_escritorio(empresa_id: int, escritorio_id: str) -> dict:
    """Confere que a empresa pedida pertence a uma execução do MESMO
    escritório do token - sem isso, um escritório poderia mexer nos dados
    de outro só adivinhando o id numérico."""
    with auth.conectar() as conn:
        linha = conn.execute("""
            SELECT e.* FROM rpa_empresas e
            JOIN rpa_execucoes x ON x.id = e.execucao_id
            WHERE e.id = %s AND x.escritorio_id = %s
        """, (empresa_id, escritorio_id)).fetchone()
    if not linha:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")
    return linha


# ---------------------------------------------------------------------------
# Licença de uso do script attended
# ---------------------------------------------------------------------------

@app.get("/api/licenca")
def licenca(authorization: Optional[str] = Header(None)):
    usuario = _usuario_autenticado(authorization)
    escritorios = auth.carregar_escritorios()
    dados = escritorios.get(usuario["escritorio_id"])
    if dados is None:
        raise HTTPException(status_code=404, detail="Escritório não encontrado")
    return {"liberado": bool(dados.get("issnet_attended_liberado", True))}


# ---------------------------------------------------------------------------
# Execução pendente + empresas
# ---------------------------------------------------------------------------

@app.get("/api/execucao-pendente")
def execucao_pendente(modulo: str, authorization: Optional[str] = Header(None)):
    usuario = _usuario_autenticado(authorization)
    try:
        rpa_core.registrar_contato_pc(usuario["escritorio_id"], modulo, usuario.get("usuario") or usuario.get("nome") or "")
    except Exception:
        pass  # só informativo pra tela - nunca derruba a consulta da fila
    execucoes = rpa_core.listar_execucoes(usuario["escritorio_id"], modulo)
    execucao = next((e for e in execucoes if e["status"] == rpa_core.STATUS_PENDENTE), None)
    if execucao is None:
        return {"execucao_id": None, "empresas": []}
    empresas = rpa_core.listar_empresas_pendentes(execucao["id"])
    # campos a mais (obrigacao, razao_social, inscricao_estadual,
    # competencia, pasta_destino): usados pelo programa do RPA NF GO; o do
    # ISS Net só lê id/codigo/cnpj_cpf e ignora o resto
    return {
        "execucao_id": execucao["id"],
        "competencia": execucao.get("competencia") or "",
        "pasta_destino": execucao.get("pasta_destino") or "",
        "empresas": [
            {
                "id": e["id"], "codigo": e["codigo"], "cnpj_cpf": e["cnpj_cpf"],
                "obrigacao": e.get("obrigacao") or "", "razao_social": e.get("razao_social") or "",
                "inscricao_estadual": e.get("inscricao_estadual") or "",
            }
            for e in empresas
        ],
    }


# ---------------------------------------------------------------------------
# Atualização por empresa
# ---------------------------------------------------------------------------

@app.post("/api/empresas/{empresa_id}/rodando")
def empresa_rodando(empresa_id: int, authorization: Optional[str] = Header(None)):
    usuario = _usuario_autenticado(authorization)
    _empresa_pertence_ao_escritorio(empresa_id, usuario["escritorio_id"])
    rpa_core.marcar_empresa_status(empresa_id, rpa_core.STATUS_RODANDO)
    return {"ok": True}


class EmpresaConcluirBody(BaseModel):
    movimento: str = ""
    pdf_base64: Optional[str] = None
    pdf_nome: str = ""
    xml_zip_base64: Optional[str] = None
    xml_zip_nome: str = ""
    # RPA NF GO (opcionais - o programa do ISS Net não manda):
    # status ERRO = download incompleto (arquivos ficam gravados)
    status: str = rpa_core.STATUS_CONCLUIDO
    erro: str = ""
    qtd_notas_portal: Optional[int] = None
    qtd_xml: Optional[int] = None
    evidencia_base64: Optional[str] = None
    observacao: str = ""


@app.post("/api/empresas/{empresa_id}/concluir")
def empresa_concluir(empresa_id: int, body: EmpresaConcluirBody, authorization: Optional[str] = Header(None)):
    usuario = _usuario_autenticado(authorization)
    _empresa_pertence_ao_escritorio(empresa_id, usuario["escritorio_id"])
    status = body.status if body.status in (rpa_core.STATUS_CONCLUIDO, rpa_core.STATUS_ERRO) else rpa_core.STATUS_CONCLUIDO
    rpa_core.atualizar_empresa(
        empresa_id,
        status=status,
        movimento=body.movimento,
        erro=body.erro,
        pdf=base64.b64decode(body.pdf_base64) if body.pdf_base64 else None,
        pdf_nome=body.pdf_nome,
        xml_zip=base64.b64decode(body.xml_zip_base64) if body.xml_zip_base64 else None,
        xml_zip_nome=body.xml_zip_nome,
        qtd_notas_portal=body.qtd_notas_portal,
        qtd_xml=body.qtd_xml,
        evidencia_png=base64.b64decode(body.evidencia_base64) if body.evidencia_base64 else None,
        observacao=body.observacao,
    )
    return {"ok": True}


class EmpresaErroBody(BaseModel):
    erro: str
    # programa do RPA NF GO (opcionais): print da tela na hora do erro e o
    # que já tinha sido lido antes dele, pra grade não ficar vazia
    screenshot_base64: Optional[str] = None
    evidencia_base64: Optional[str] = None
    qtd_notas_portal: Optional[int] = None


@app.post("/api/empresas/{empresa_id}/erro")
def empresa_erro(empresa_id: int, body: EmpresaErroBody, authorization: Optional[str] = Header(None)):
    usuario = _usuario_autenticado(authorization)
    _empresa_pertence_ao_escritorio(empresa_id, usuario["escritorio_id"])
    rpa_core.atualizar_empresa(
        empresa_id, status=rpa_core.STATUS_ERRO, erro=body.erro,
        screenshot_erro=base64.b64decode(body.screenshot_base64) if body.screenshot_base64 else None,
        evidencia_png=base64.b64decode(body.evidencia_base64) if body.evidencia_base64 else None,
        qtd_notas_portal=body.qtd_notas_portal,
    )
    return {"ok": True}


def _execucao_do_escritorio(execucao_id: int, escritorio_id: str) -> dict:
    execucao = rpa_core.obter_execucao(execucao_id, escritorio_id)
    if execucao is None:
        raise HTTPException(status_code=404, detail="Execução não encontrada")
    return execucao


@app.post("/api/execucoes/{execucao_id}/iniciar")
def execucao_iniciar(execucao_id: int, authorization: Optional[str] = Header(None)):
    """Programa do PC começou a processar: execução vira RODANDO (assim o
    botão "Cancelar processamento" da tela grava o pedido em vez de
    cancelar na hora, e o programa confere com /situacao)."""
    usuario = _usuario_autenticado(authorization)
    _execucao_do_escritorio(execucao_id, usuario["escritorio_id"])
    # só quem pegar PRIMEIRO fica com a execução: com dois PCs do mesmo
    # escritório aguardando o Hub, os dois viam a mesma execução PENDENTE e
    # os dois rodavam (downloads em dobro). Agora o UPDATE só vale se ela
    # ainda estiver PENDENTE; o segundo recebe 409 e não processa.
    with auth.conectar() as conn:
        pegou = conn.execute(
            "UPDATE rpa_execucoes SET status = %s, iniciado_em = now() WHERE id = %s AND escritorio_id = %s "
            "AND status = %s RETURNING id",
            (rpa_core.STATUS_RODANDO, execucao_id, usuario["escritorio_id"], rpa_core.STATUS_PENDENTE),
        ).fetchone()
        conn.commit()
    if not pegou:
        raise HTTPException(status_code=409, detail="Esta execução já foi iniciada por outro programa (outro PC do escritório).")
    return {"ok": True}


@app.get("/api/execucoes/{execucao_id}/situacao")
def execucao_situacao(execucao_id: int, authorization: Optional[str] = Header(None)):
    usuario = _usuario_autenticado(authorization)
    execucao = _execucao_do_escritorio(execucao_id, usuario["escritorio_id"])
    try:
        rpa_core.registrar_contato_pc(usuario["escritorio_id"], execucao["modulo"], usuario.get("usuario") or "")
    except Exception:
        pass
    return {"status": execucao["status"], "cancelar_solicitado": bool(execucao.get("cancelar_solicitado"))}


@app.get("/api/credencial-nfgo")
def credencial_nfgo(authorization: Optional[str] = Header(None)):
    """CPF + senha do Acesso Restrito da SEFAZ-GO cadastrados na tela do RPA
    NF GO - o programa do PC usa na tela "Este módulo requer nova
    autenticação". Só do escritório do próprio usuário logado; o programa
    guarda só em memória enquanto roda (nunca em disco)."""
    usuario = _usuario_autenticado(authorization)
    cred = rpa_core.obter_credencial(usuario["escritorio_id"], "sefazgo_portal")
    # certificado: só o NOME do titular, pra escolher na janela do Edge - o
    # .pfx e a senha do certificado nunca saem do Hub por aqui
    cert = rpa_core.tem_credencial(usuario["escritorio_id"], "sefazgo_certificado")
    titular = (cert or {}).get("cnpj") or ""
    if not cred:
        return {"cpf": "", "senha": "", "certificado": titular}
    return {"cpf": cred["cnpj"], "senha": cred["senha"], "certificado": titular}


class ExecucaoInterromperBody(BaseModel):
    motivo: str = ""


@app.post("/api/execucoes/{execucao_id}/interromper")
def execucao_interromper(execucao_id: int, body: ExecucaoInterromperBody, authorization: Optional[str] = Header(None)):
    """Cancelamento pedido na tela ou parada do programa (sessão do portal
    perdida etc.): o que não terminou vira ERRO com o motivo e a execução
    fica ERRO - aparece o Reprocessar na tela."""
    usuario = _usuario_autenticado(authorization)
    _execucao_do_escritorio(execucao_id, usuario["escritorio_id"])
    motivo = (body.motivo or rpa_core.MOTIVO_CANCELADO)[:500]
    with auth.conectar() as conn:
        conn.execute(
            "UPDATE rpa_empresas SET status = %s, erro = %s, atualizado_em = now() "
            "WHERE execucao_id = %s AND status IN (%s, %s)",
            (rpa_core.STATUS_ERRO, motivo, execucao_id, rpa_core.STATUS_PENDENTE, rpa_core.STATUS_RODANDO),
        )
        conn.execute(
            "UPDATE rpa_execucoes SET status = %s, concluido_em = now(), cancelar_solicitado = false WHERE id = %s",
            (rpa_core.STATUS_ERRO, execucao_id),
        )
        conn.commit()
    return {"ok": True}


class ExecucaoConcluirBody(BaseModel):
    competencia: str
    status: str


@app.post("/api/execucoes/{execucao_id}/concluir")
def execucao_concluir(execucao_id: int, body: ExecucaoConcluirBody, authorization: Optional[str] = Header(None)):
    usuario = _usuario_autenticado(authorization)
    execucao = rpa_core.obter_execucao(execucao_id, usuario["escritorio_id"])
    if execucao is None:
        raise HTTPException(status_code=404, detail="Execução não encontrada")
    rpa_core.marcar_execucao_concluida(execucao_id, body.competencia, body.status)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Auto-atualização do script attended - SEM autenticação de propósito: o
# .exe precisa checar/baixar a versão nova antes mesmo de qualquer login
# (e o executável em si não tem nada sensível - quem quiser pode pegar o
# mesmo arquivo pelo botão de download na tela do Hub).
# ---------------------------------------------------------------------------

@app.get("/api/attended/versao")
def attended_versao():
    versao = _VERSAO_PATH.read_text(encoding="utf-8").strip() if _VERSAO_PATH.exists() else "0.0"
    return {"versao": versao}


@app.get("/api/attended-nfgo/versao")
def attended_nfgo_versao():
    versao = _VERSAO_NFGO_PATH.read_text(encoding="utf-8").strip() if _VERSAO_NFGO_PATH.exists() else "0.0"
    return {"versao": versao}


@app.get("/api/attended-nfgo/download")
def attended_nfgo_download():
    if not _EXE_NFGO_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    return FileResponse(_EXE_NFGO_PATH, media_type="application/octet-stream", filename="RPA Fiscal Sefaz GO.exe")


_ZIP_NFGO_CACHE: dict = {}
NOME_EXE_NFGO = "RPA Fiscal Sefaz GO.exe"


def _zip_nfgo(nome_no_zip: str) -> str:
    """Mesmo .exe dentro de um .zip - antivírus/firewall de escritório
    costuma cortar no meio (erro 10054) download de .exe feito por programa
    (não pelo navegador); .zip passa. Montado uma vez por versão do .exe e
    nome, servido do disco (FileResponse aceita Range, o programa retoma)."""
    if not _EXE_NFGO_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    import tempfile
    import zipfile
    chave = (_EXE_NFGO_PATH.stat().st_mtime_ns, nome_no_zip)
    destino = _ZIP_NFGO_CACHE.get(chave)
    if destino is None or not Path(destino).exists():
        sufixo = "legado" if nome_no_zip == "nfgo_attended.exe" else "rpa_fiscal"
        destino = str(Path(tempfile.gettempdir()) / f"nfgo_{sufixo}_{chave[0]}.zip")
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(_EXE_NFGO_PATH, arcname=nome_no_zip)
            leia = _RAIZ / "attended_worker" / "LEIA-ME_NFGO.txt"
            if leia.exists():
                zf.write(leia, arcname="LEIA-ME.txt")
        for k in [k for k in _ZIP_NFGO_CACHE if k[0] != chave[0]]:
            _ZIP_NFGO_CACHE.pop(k, None)
        _ZIP_NFGO_CACHE[chave] = destino
    return destino


@app.get("/api/attended-nfgo/download-zip")
def attended_nfgo_download_zip():
    """Rota das versões até a 3.4 (a atualização delas lê "nfgo_attended.exe"
    de dentro do .zip) - não mudar o nome interno, senão elas não atualizam.
    A 3.5 grava o arquivo com o nome novo e passa a usar /baixar-zip."""
    return FileResponse(_zip_nfgo("nfgo_attended.exe"), media_type="application/zip", filename="rpa_nf_go.zip")


@app.get("/api/attended-nfgo/baixar-zip")
def attended_nfgo_baixar_zip():
    """.zip com "RPA Fiscal Sefaz GO.exe" - botão do Hub e atualização da v3.5+."""
    return FileResponse(_zip_nfgo(NOME_EXE_NFGO), media_type="application/zip",
                        filename="RPA Fiscal Sefaz GO.zip")


@app.get("/api/modelo-planilha/{modulo}")
def modelo_planilha(modulo: str):
    """Planilha modelo do módulo, por endereço fixo (sem login: só cabeçalho
    e uma linha de exemplo). O Hub usa um link pra cá em vez do botão de
    download do Streamlit, cujo arquivo temporário podia expirar ("O arquivo
    não estava disponível no site")."""
    from fastapi.responses import Response
    from rpa import registry as rpa_registry
    if modulo not in rpa_registry.MODULOS and modulo != "nfse_adn":
        raise HTTPException(status_code=404, detail="Módulo não encontrado")
    return Response(
        rpa_registry.planilha_modelo(modulo),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="modelo_empresas_{modulo}.xlsx"'},
    )


_ZIP_ISSNET_CACHE: dict = {}


@app.get("/api/attended/download-zip")
def attended_download_zip():
    """Programa "Prefeituras DMS_REST" (ISS Net) + LEIA-ME num .zip, por
    endereço fixo - usado pelo botão da tela do Hub."""
    if not _EXE_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    import tempfile
    import zipfile
    chave = _EXE_PATH.stat().st_mtime_ns
    destino = _ZIP_ISSNET_CACHE.get(chave)
    if destino is None or not Path(destino).exists():
        destino = str(Path(tempfile.gettempdir()) / f"issnet_attended_{chave}.zip")
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(_EXE_PATH, arcname="issnet_attended.exe")
            leia = _RAIZ / "attended_worker" / "LEIA-ME.txt"
            if leia.exists():
                zf.write(leia, arcname="LEIA-ME.txt")
        _ZIP_ISSNET_CACHE.clear()
        _ZIP_ISSNET_CACHE[chave] = destino
    return FileResponse(destino, media_type="application/zip", filename="issnet_attended.zip")


@app.get("/api/attended/download")
def attended_download():
    if not _EXE_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    return FileResponse(_EXE_PATH, media_type="application/octet-stream", filename="issnet_attended.exe")


# ---------------------------------------------------------------------------
# Login único no CRM de Marketing (mkt.redeg7.com, pasta marketing/)
# ---------------------------------------------------------------------------
# O card "Marketing & Comercial" da home do Hub aponta pra cá. Com a sessão
# do Hub (cookie "sessao_token", o mesmo do F5 no app Streamlit), gera um
# bilhete assinado (HMAC-SHA256 com MARKETING_SSO_SECRET, que o CRM também
# recebe - ver docker-compose.yml) que vale 60s e redireciona pro CRM, que
# confere o bilhete, cria a sessão dele e entra direto (marketing/src/sso.js).

# ---------------------------------------------------------------------------
# Admissões (canais -> fila -> agente RDS -> aprovação do DP no Hub)
# ---------------------------------------------------------------------------
# Regras e estados em admissoes.py. Os canais (Acessórias, ONVIO, WhatsApp)
# entram com a chave do escritório (X-API-Key, gerada na tela Admissões); o
# agente entra com usuário/senha do Hub (Bearer), igual ao attended_worker.
# Aprovar/rejeitar NÃO existe aqui: só na tela do Hub, por uma pessoa.

_APP_ADMISSOES = "admissoes"


def _erro_admissao(exc: Exception) -> HTTPException:
    if isinstance(exc, admissoes.AdmissaoNaoEncontrada):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, admissoes.SemPermissao):
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=409, detail=str(exc))


def _agente_admissoes(authorization: Optional[str]) -> dict:
    usuario = _usuario_autenticado(authorization)
    if not _app_permitido(usuario, _APP_ADMISSOES):
        raise HTTPException(status_code=403, detail="Usuário sem acesso ao app Admissões")
    return usuario


def _admissao_para_agente(linha: dict) -> dict:
    """Só o que o agente precisa - sem dados de auditoria de quem decidiu."""
    fase = linha.get("fase")
    return {
        "id": linha["id"], "canal": linha["canal"], "id_externo": linha["id_externo"],
        "empresa_ref": linha["empresa_ref"], "status": linha["status"], "fase": fase,
        "resumo": linha.get("resumo") or "",
        # empresa a ativar no Domínio (código do cadastro de clientes)
        "empresa": admissoes.empresa_da_admissao(linha),
        "documentos": linha.get("documentos") or [],
        # só a fase gravacao (aprovada no Hub) libera salvar/transmitir; nela
        # vai junto a prévia exatamente como foi aprovada
        "liberado_para_gravar": fase == admissoes.FASE_GRAVACAO,
        "previa_aprovada": linha.get("previa") if fase == admissoes.FASE_GRAVACAO else None,
    }


class AdmissaoEventoBody(BaseModel):
    channel: str = Field(pattern="^(acessorias|onvio|whatsapp)$")
    external_id: str = Field(min_length=1, max_length=200)
    company_ref: str = Field(min_length=1, max_length=200)
    event_type: str = "admission_requested"
    document_refs: list[str] = Field(default_factory=list, max_length=admissoes.MAX_DOCUMENTOS)


@app.post("/api/admissoes/eventos", status_code=202)
def admissao_evento(body: AdmissaoEventoBody, x_api_key: Optional[str] = Header(None)):
    escritorio_id = admissoes.escritorio_da_chave(x_api_key)
    if not escritorio_id:
        raise HTTPException(status_code=401, detail="Chave inválida")
    if financeiro.esta_bloqueado(escritorio_id):
        raise HTTPException(status_code=403, detail=financeiro.mensagem_bloqueio())
    if body.event_type != "admission_requested":
        raise HTTPException(status_code=422, detail="Evento não suportado")
    try:
        linha, duplicada = admissoes.receber_solicitacao(
            escritorio_id, body.channel, body.external_id, body.company_ref, body.document_refs,
        )
    except (admissoes.TransicaoInvalida, admissoes.SemPermissao) as exc:
        raise _erro_admissao(exc)
    return {"id": linha["id"], "status": linha["status"], "duplicate": duplicada}


@app.post("/api/admissoes/agente/proxima")
def admissao_proxima(authorization: Optional[str] = Header(None)):
    usuario = _agente_admissoes(authorization)
    linha = admissoes.reservar_proxima(usuario["escritorio_id"], usuario["usuario"])
    return {"admissao": _admissao_para_agente(linha) if linha else None}


@app.post("/api/admissoes/agente/{admissao_id}/material")
def admissao_material(admissao_id: int, authorization: Optional[str] = Header(None)):
    """Mensagens e anexos da solicitação para o agente ler (só de tarefa
    reservada por ele). O Hub busca no canal: a credencial não sai daqui."""
    usuario = _agente_admissoes(authorization)
    try:
        linha = admissoes.obter_reservada(admissao_id, usuario["escritorio_id"], usuario["usuario"])
    except (admissoes.AdmissaoNaoEncontrada, admissoes.TransicaoInvalida, admissoes.SemPermissao) as exc:
        raise _erro_admissao(exc)
    try:
        material = admissoes_canais.material_para_agente(usuario["escritorio_id"], linha)
    except admissoes_canais.ErroCanal as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"empresa": admissoes.empresa_da_admissao(linha), **material}


@app.post("/api/admissoes/agente/ia")
def admissao_leitura(authorization: Optional[str] = Header(None)):
    """Como o agente lê os documentos (Administração › Integrações › IA). A chave
    da IA escolhida vai só para a conta do agente, a cada tarefa - trocar
    no Hub vale na próxima admissão."""
    usuario = _agente_admissoes(authorization)
    return admissoes_canais.leitura_do_agente(usuario["escritorio_id"])


class AdmissaoPreviaBody(BaseModel):
    previa: dict


@app.post("/api/admissoes/agente/{admissao_id}/previa")
def admissao_previa(admissao_id: int, body: AdmissaoPreviaBody, authorization: Optional[str] = Header(None)):
    usuario = _agente_admissoes(authorization)
    try:
        linha = admissoes.registrar_previa(admissao_id, usuario["escritorio_id"], usuario["usuario"], body.previa)
    except (admissoes.AdmissaoNaoEncontrada, admissoes.TransicaoInvalida, admissoes.SemPermissao) as exc:
        raise _erro_admissao(exc)
    return {"id": linha["id"], "status": linha["status"]}


class AdmissaoStatusBody(BaseModel):
    status: str
    motivo: str = ""
    protocolo: str = ""


@app.post("/api/admissoes/agente/{admissao_id}/status")
def admissao_status(admissao_id: int, body: AdmissaoStatusBody, authorization: Optional[str] = Header(None)):
    usuario = _agente_admissoes(authorization)
    try:
        linha = admissoes.atualizar_pelo_agente(
            admissao_id, usuario["escritorio_id"], usuario["usuario"], body.status, body.motivo, body.protocolo,
        )
    except (admissoes.AdmissaoNaoEncontrada, admissoes.TransicaoInvalida, admissoes.SemPermissao) as exc:
        raise _erro_admissao(exc)
    return {"id": linha["id"], "status": linha["status"]}


@app.get("/api/attended-admissoes/versao")
def attended_admissoes_versao():
    caminho = _VERSAO_ADMISSOES_PATH
    return {"versao": caminho.read_text(encoding="utf-8").strip() if caminho.exists() else "0.0"}


@app.get("/api/attended-admissoes/download")
def attended_admissoes_download():
    if not _EXE_ADMISSOES_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    return FileResponse(_EXE_ADMISSOES_PATH, media_type="application/octet-stream",
                        filename="admissoes_agente.exe")


_ZIP_ADMISSOES_CACHE: dict = {}


@app.get("/api/attended-admissoes/download-zip")
def attended_admissoes_download_zip():
    """Mesmo .exe dentro de .zip (antivírus costuma cortar .exe baixado
    por programa) - igual ao /attended-nfgo/download-zip."""
    if not _EXE_ADMISSOES_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    import tempfile
    import zipfile
    chave = _EXE_ADMISSOES_PATH.stat().st_mtime_ns
    destino = _ZIP_ADMISSOES_CACHE.get(chave)
    if destino is None or not Path(destino).exists():
        destino = str(Path(tempfile.gettempdir()) / f"admissoes_agente_{chave}.zip")
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(_EXE_ADMISSOES_PATH, arcname="admissoes_agente.exe")
        _ZIP_ADMISSOES_CACHE.clear()
        _ZIP_ADMISSOES_CACHE[chave] = destino
    return FileResponse(destino, media_type="application/zip", filename="admissoes_agente.zip")


@app.get("/api/attended-dominioia/versao")
def attended_dominioia_versao():
    caminho = _VERSAO_DOMINIOIA_PATH
    return {"versao": caminho.read_text(encoding="utf-8").strip() if caminho.exists() else "0.0"}


_ZIP_DOMINIOIA_CACHE: dict = {}


@app.get("/api/attended-dominioia/download-zip")
def attended_dominioia_download_zip():
    """Agente Domínio IA em .zip (antivírus costuma cortar .exe baixado por
    programa) - mesmo esquema do agente de Admissões. Público como os outros
    downloads de agente: o programa não traz segredo nenhum (o token de cada
    agente é criado no Domínio IA e colado na janela)."""
    if not _EXE_DOMINIOIA_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    import tempfile
    import zipfile
    chave = _EXE_DOMINIOIA_PATH.stat().st_mtime_ns
    destino = _ZIP_DOMINIOIA_CACHE.get(chave)
    if destino is None or not Path(destino).exists():
        destino = str(Path(tempfile.gettempdir()) / f"dominioia_agente_{chave}.zip")
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(_EXE_DOMINIOIA_PATH, arcname="dominioia_agente.exe")
        _ZIP_DOMINIOIA_CACHE.clear()
        _ZIP_DOMINIOIA_CACHE[chave] = destino
    return FileResponse(destino, media_type="application/zip", filename="dominioia_agente.zip")


# ---------------------------------------------------------------------------
# Gestão de Obrigações: agente da pasta monitorada (attended_worker/gui_obrigacoes.py)
# O agente manda cada PDF (corpo cru da requisição, nome no header) e recebe
# para onde mover o arquivo; os que ficaram para conferir ele consulta depois.
# ---------------------------------------------------------------------------

_APP_OBRIGACOES = "obrigacoes"


def _agente_obrigacoes(authorization: Optional[str]) -> dict:
    usuario = _usuario_autenticado(authorization)
    if not _app_permitido(usuario, _APP_OBRIGACOES):
        raise HTTPException(status_code=403, detail="Usuário sem acesso ao app Controle de Obrigações")
    return usuario


@app.post("/api/obrigacoes/documentos")
async def obrigacoes_receber_documento(request: Request, authorization: Optional[str] = Header(None),
                                       x_arquivo: Optional[str] = Header(None),
                                       x_caminho: Optional[str] = Header(None)):
    from urllib.parse import unquote
    usuario = _agente_obrigacoes(authorization)
    corpo = await request.body()
    nome = unquote(x_arquivo or "documento.pdf")[:300]
    try:
        r = await run_in_threadpool(gestao_obrigacoes.receber_documento, usuario["escritorio_id"], nome, corpo,
                                    usuario["usuario"], "agente", unquote(x_caminho or ""))
    except gestao_obrigacoes.ErroGestao as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {**r, "status_texto": gestao_obrigacoes.STATUS_DOC.get(r["status"], r["status"])}


@app.post("/api/obrigacoes/documentos/destinos")
def obrigacoes_destinos(body: dict, authorization: Optional[str] = Header(None)):
    """Para os documentos que estavam em Conferir: destino de quem já foi
    resolvido na tela (null = ainda não; "descartado" = descartado)."""
    usuario = _agente_obrigacoes(authorization)
    ids = [int(i) for i in (body.get("ids") or [])][:500]
    saida = {}
    for i in ids:
        saida[str(i)] = gestao_obrigacoes.destino_do_documento(usuario["escritorio_id"], i)
    return {"destinos": saida}


@app.get("/api/attended-obrigacoes/versao")
def attended_obrigacoes_versao():
    caminho = _VERSAO_OBRIGACOES_PATH
    return {"versao": caminho.read_text(encoding="utf-8").strip() if caminho.exists() else "0.0"}


@app.get("/api/attended-obrigacoes/download")
def attended_obrigacoes_download():
    if not _EXE_OBRIGACOES_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    return FileResponse(_EXE_OBRIGACOES_PATH, media_type="application/octet-stream",
                        filename="obrigacoes_agente.exe")


@app.get("/api/attended-obrigacoes/download-zip")
def attended_obrigacoes_download_zip():
    if not _EXE_OBRIGACOES_PATH.exists():
        raise HTTPException(status_code=404, detail="Executável não encontrado")
    import tempfile
    import zipfile
    chave = _EXE_OBRIGACOES_PATH.stat().st_mtime_ns
    destino = Path(tempfile.gettempdir()) / f"obrigacoes_agente_{chave}.zip"
    if not destino.exists():
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(_EXE_OBRIGACOES_PATH, arcname="obrigacoes_agente.exe")
    return FileResponse(str(destino), media_type="application/zip", filename="obrigacoes_agente.zip")


_SSO_VALIDADE_S = 60


def _app_permitido(dados: dict, app_id: str) -> bool:
    """Mesma regra de _apps_permitidos_efetivos (app_conciliacao.py): lista
    vazia = sem restrição; teto do escritório ∩ refino do usuário."""
    if dados.get("papel") == auth.PAPEL_SUPER_GLOBAL:
        return True
    escritorio = auth.carregar_escritorios().get(dados.get("escritorio_id", ""), {})
    apps_escritorio = escritorio.get("apps_permitidos") or []
    if apps_escritorio and app_id not in apps_escritorio:
        return False
    apps_usuario = dados.get("apps_permitidos") or []
    return not apps_usuario or app_id in apps_usuario


def _bilhete_sso(dados: dict, segredo: str) -> str:
    payload = {
        "sub": dados["usuario"],
        "name": dados.get("nome") or dados["usuario"],
        "admin": dados.get("papel") in (auth.PAPEL_SUPER_GLOBAL, auth.PAPEL_ADMIN_ESCRITORIO),
        # escritorio do usuario: o CRM guarda os dados de cada escritorio
        # separados e so mostra os do escritorio de quem entrou
        "office": dados.get("escritorio_id") or "",
    }
    escritorios = auth.carregar_escritorios()
    payload["office_name"] = escritorios.get(payload["office"], {}).get("nome", payload["office"])
    if dados.get("papel") == auth.PAPEL_SUPER_GLOBAL:
        # super administrador ve todos os escritorios no CRM e escolhe qual
        # abrir (igual aos outros modulos do Hub)
        payload["global"] = True
        payload["offices"] = sorted(
            ({"id": eid, "name": e.get("nome", eid)} for eid, e in escritorios.items()),
            key=lambda o: o["name"].lower(),
        )
    payload.update({
        "exp": int(time.time()) + _SSO_VALIDADE_S,
        "jti": secrets.token_urlsafe(16),
    })
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    assinatura = hmac.new(segredo.encode(), corpo.encode(), hashlib.sha256).digest()
    return corpo + "." + base64.urlsafe_b64encode(assinatura).decode().rstrip("=")


@app.get("/api/sso/marketing")
def sso_marketing(sessao_token: Optional[str] = Cookie(None)):
    dominio = os.environ.get("DOMINIO_MARKETING", "")
    segredo = os.environ.get("MARKETING_SSO_SECRET", "")
    if not dominio or not segredo:
        return HTMLResponse("Acesso ao Marketing ainda não configurado no servidor.", status_code=503)
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        # sem sessão no Hub: manda pro login do Hub
        return RedirectResponse("/", status_code=302)
    if financeiro.usuario_bloqueado(dados):
        return RedirectResponse("/", status_code=302)  # o Hub mostra o aviso de bloqueio
    if not _app_permitido(dados, "marketing"):
        return HTMLResponse("Seu usuário não tem acesso ao Marketing & Comercial.", status_code=403)
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "Marketing & Comercial")
    return RedirectResponse(f"https://{dominio}/sso?t={_bilhete_sso(dados, segredo)}", status_code=302)


# ---------------------------------------------------------------------------
# Login unico no Honorarios Control (honorarioscontrol.com.br)
# ---------------------------------------------------------------------------
# Mesmo bilhete do Marketing, com segredo proprio (HONORARIOS_SSO_SECRET). O
# Honorarios entra na conta cujo usuario ou e-mail e igual ao usuario do Hub
# (server/auth.ts, rota /sso, no repo RedeG7/honorariocontrol).

@app.get("/api/sso/honorarios")
def sso_honorarios(sessao_token: Optional[str] = Cookie(None)):
    dominio = os.environ.get("DOMINIO_HONORARIOS", "")
    segredo = os.environ.get("HONORARIOS_SSO_SECRET", "")
    if not dominio or not segredo:
        return HTMLResponse("Acesso ao Honorários Control ainda não configurado no servidor.", status_code=503)
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        return RedirectResponse("/", status_code=302)
    if financeiro.usuario_bloqueado(dados):
        return RedirectResponse("/", status_code=302)  # o Hub mostra o aviso de bloqueio
    if not _app_permitido(dados, "honorarios"):
        return HTMLResponse("Seu usuário não tem acesso ao Honorários Control.", status_code=403)
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "Honorários Control")
    return RedirectResponse(f"https://{dominio}/sso?t={_bilhete_sso(dados, segredo)}", status_code=302)


# ---------------------------------------------------------------------------
# Login unico no Simulador INSS Obras (inssobras.redeg7.com, pasta inss-obras/)
# ---------------------------------------------------------------------------
# Mesmo bilhete do Marketing, com segredo proprio (INSSOBRAS_SSO_SECRET). O
# simulador separa os dados por escritorio (campo "office" do bilhete) e
# confere o bilhete em inss-obras/src/sso.js.

@app.get("/api/sso/inssobras")
def sso_inssobras(sessao_token: Optional[str] = Cookie(None)):
    dominio = os.environ.get("DOMINIO_INSSOBRAS", "")
    segredo = os.environ.get("INSSOBRAS_SSO_SECRET", "")
    if not dominio or not segredo:
        return HTMLResponse("Acesso ao Simulador INSS Obras ainda não configurado no servidor.", status_code=503)
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        return RedirectResponse("/", status_code=302)
    if financeiro.usuario_bloqueado(dados):
        return RedirectResponse("/", status_code=302)  # o Hub mostra o aviso de bloqueio
    if not _app_permitido(dados, "inssobras"):
        return HTMLResponse("Seu usuário não tem acesso ao Simulador INSS Obras.", status_code=403)
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "Simulador INSS Obras")
    return RedirectResponse(f"https://{dominio}/sso?t={_bilhete_sso(dados, segredo)}", status_code=302)


# ---------------------------------------------------------------------------
# Login unico no RH (rh.redeg7.com, pasta rh/)
# ---------------------------------------------------------------------------
# Mesmo bilhete do Marketing, com segredo proprio (RH_SSO_SECRET). O RH separa
# os dados por escritorio (campo "office" do bilhete) e confere o bilhete em
# rh/src/sso.js.

@app.get("/api/sso/rh")
def sso_rh(sessao_token: Optional[str] = Cookie(None)):
    dominio = os.environ.get("DOMINIO_RH", "")
    segredo = os.environ.get("RH_SSO_SECRET", "")
    if not dominio or not segredo:
        return HTMLResponse("Acesso ao RH ainda não configurado no servidor.", status_code=503)
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        return RedirectResponse("/", status_code=302)
    if financeiro.usuario_bloqueado(dados):
        return RedirectResponse("/", status_code=302)  # o Hub mostra o aviso de bloqueio
    if not _app_permitido(dados, "rh"):
        return HTMLResponse("Seu usuário não tem acesso ao RH.", status_code=403)
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "RH")
    return RedirectResponse(f"https://{dominio}/sso?t={_bilhete_sso(dados, segredo)}", status_code=302)


# ---------------------------------------------------------------------------
# Login unico no Dominio IA (dominioia.redeg7.com, repo RedeG7/dominio-ia, em
# /opt/dominio-ia, na rede deste compose com o alias dominio-ia)
# ---------------------------------------------------------------------------
# Mesmo bilhete do RH, com segredo proprio (DOMINIOIA_SSO_SECRET), conferido
# em src/sso.js daquele repo. Admin do escritorio no Hub entra como admin do
# Dominio IA; os demais papeis sao definidos la dentro.

@app.get("/api/sso/dominioia")
def sso_dominioia(sessao_token: Optional[str] = Cookie(None)):
    dominio = os.environ.get("DOMINIO_DOMINIOIA", "")
    segredo = os.environ.get("DOMINIOIA_SSO_SECRET", "")
    if not dominio or not segredo:
        return HTMLResponse("Acesso ao Domínio IA ainda não configurado no servidor.", status_code=503)
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        return RedirectResponse("/", status_code=302)
    if financeiro.usuario_bloqueado(dados):
        return RedirectResponse("/", status_code=302)  # o Hub mostra o aviso de bloqueio
    if not _app_permitido(dados, "dominioia"):
        return HTMLResponse("Seu usuário não tem acesso ao Domínio IA.", status_code=403)
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "Domínio IA")
    return RedirectResponse(f"https://{dominio}/sso?t={_bilhete_sso(dados, segredo)}", status_code=302)


@app.post("/api/sso/dominioia/bilhete")
def sso_dominioia_bilhete(authorization: Optional[str] = Header(None)):
    """Bilhete de login único para o Agente Domínio IA (programa Windows): o
    programa entra com usuário e senha do Hub (/api/login), pede o bilhete
    aqui e troca no Domínio IA (/api/agente/entrar) pelo token do agente. O
    Domínio IA confere o papel da pessoa (operador/aprovador entram, só admin
    cria agente novo)."""
    dominio = os.environ.get("DOMINIO_DOMINIOIA", "")
    segredo = os.environ.get("DOMINIOIA_SSO_SECRET", "")
    if not dominio or not segredo:
        raise HTTPException(status_code=503, detail="Acesso ao Domínio IA ainda não configurado no servidor.")
    dados = _usuario_autenticado(authorization)
    if not _app_permitido(dados, "dominioia"):
        raise HTTPException(status_code=403, detail="Seu usuário não tem acesso ao Domínio IA.")
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "Domínio IA (agente)")
    return {"bilhete": _bilhete_sso(dados, segredo), "url": f"https://{dominio}"}


# ---------------------------------------------------------------------------
# Login unico no Sistema de Atendimento (atendimento.redeg7.com, pasta atendimento/)
# ---------------------------------------------------------------------------
# Mesmo bilhete do RH, com segredo proprio (ATENDIMENTO_SSO_SECRET), conferido
# em atendimento/src/sso.js. Administrador do escritorio no Hub entra como
# gestor; os demais como atendente.

@app.get("/api/sso/atendimento")
def sso_atendimento(sessao_token: Optional[str] = Cookie(None)):
    dominio = os.environ.get("DOMINIO_ATENDIMENTO", "")
    segredo = os.environ.get("ATENDIMENTO_SSO_SECRET", "")
    if not dominio or not segredo:
        return HTMLResponse("Acesso ao Atendimento ainda não configurado no servidor.", status_code=503)
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        return RedirectResponse("/", status_code=302)
    if not _app_permitido(dados, "atendimento"):
        return HTMLResponse("Seu usuário não tem acesso ao Atendimento.", status_code=403)
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "Atendimento")
    return RedirectResponse(f"https://{dominio}/sso?t={_bilhete_sso(dados, segredo)}", status_code=302)


# ---------------------------------------------------------------------------
# Login unico no WhatsApp Disparos (autoenviopro.com.br, pasta whatsapp/)
# ---------------------------------------------------------------------------
# Mesmo bilhete do Marketing, com segredo proprio (WHATSAPP_SSO_SECRET),
# conferido em whatsapp/artifacts/api-server/src/routes/sso.ts. Super
# administrador do Hub entra como super_admin; os demais como usuario comum.

@app.get("/api/sso/whatsapp")
def sso_whatsapp(sessao_token: Optional[str] = Cookie(None)):
    dominio = os.environ.get("DOMINIO_WHATSAPP", "")
    segredo = os.environ.get("WHATSAPP_SSO_SECRET", "")
    if not dominio or not segredo:
        return HTMLResponse("Acesso ao WhatsApp Disparos ainda não configurado no servidor.", status_code=503)
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        return RedirectResponse("/", status_code=302)
    if financeiro.usuario_bloqueado(dados):
        return RedirectResponse("/", status_code=302)  # o Hub mostra o aviso de bloqueio
    if not _app_permitido(dados, "whatsapp"):
        return HTMLResponse("Seu usuário não tem acesso ao WhatsApp Disparos.", status_code=403)
    auth.registrar_acesso(dados["usuario"], dados.get("escritorio_id"), "WhatsApp Disparos")
    return RedirectResponse(f"https://{dominio}/sso?t={_bilhete_sso(dados, segredo)}", status_code=302)


# ---------------------------------------------------------------------------
# Financeiro: PDF do boleto (link fixo - funciona mesmo com o escritório
# bloqueado, só para o próprio escritório ou o super admin)
# ---------------------------------------------------------------------------

@app.get("/api/financeiro/boleto/{boleto_id}")
def financeiro_boleto(boleto_id: int, sessao_token: Optional[str] = Cookie(None)):
    from fastapi.responses import Response
    dados = auth.validar_sessao(sessao_token or "")
    if not dados:
        return RedirectResponse("/", status_code=302)
    b = financeiro.arquivo_boleto(boleto_id)
    if not b or not b["arquivo"] or (dados.get("papel") != auth.PAPEL_SUPER_GLOBAL
                                     and b["escritorio_id"] != dados.get("escritorio_id")):
        raise HTTPException(status_code=404, detail="Boleto não encontrado")
    nome = b["nome_arquivo"] or f"boleto {b['vencimento']:%d-%m-%Y}.pdf"
    if not nome.lower().endswith(".pdf"):
        nome += ".pdf"
    from urllib.parse import quote
    return Response(bytes(b["arquivo"]), media_type="application/pdf", headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(nome)}",
        "Cache-Control": "private, no-store",
    })
