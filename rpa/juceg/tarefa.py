"""Consulta dos protocolos da JUCEG no Portal do Empreendedor Goiano com o
certificado digital A1 do escritório (roda no rpa_worker, quando ele está
sem execução na fila).

O acompanhamento de um protocolo (GOP/GOB...) só abre com login gov.br. O
contexto do Chromium nasce com o certificado (client_certificates, o desafio
acontece no handshake TLS de certificado.sso.acesso.gov.br); na tela do
gov.br o robô clica em "Seu certificado digital" e, se o gov.br pedir,
em "Autorizar". Depois lê o texto da tela de cada protocolo.

O worker não importa societario/soc_acompanhamento (a imagem só leva auth.py
e rpa/): o texto lido vai para soc_acomp_fila e a API classifica e registra
o andamento (soc_acompanhamento.processar_fila). Aqui ficam só o banco e o
navegador.

Quando roda (por escritório com certificado salvo):
- "Testar agora" na tela (portal_pedido_em mais novo que portal_ultima);
- uma vez por dia, a partir de portal_hora, se portal_ativo.
O resultado, o erro, o texto e um print da última tela ficam em
soc_acomp_config para a tela de Configurações mostrar.
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import auth
from rpa import core

log = logging.getLogger("rpa_worker.juceg")

MODULO = "juceg_acompanhamento"  # nome em WORKER_MODULOS
SISTEMA_CERTIFICADO = "juceg_govbr"  # mesmo de soc_acompanhamento.SISTEMA_CERTIFICADO
# mesmas etapas de soc_acompanhamento.ETAPAS_ACOMPANHADAS
ETAPAS = ["pronto_protocolar", "protocolado", "em_analise", "em_exigencia"]
try:
    FUSO = ZoneInfo("America/Sao_Paulo")
except Exception:  # noqa: BLE001 - imagem slim sem tzdata: Brasília sem horário de verão
    FUSO = timezone(timedelta(hours=-3))

URL_ACOMPANHAR = "https://www.portaldoempreendedorgoiano.go.gov.br/redirect-discover-service/acompanhar/{protocolo}"
ORIGENS_CERTIFICADO = ["https://certificado.sso.acesso.gov.br", "https://sso.acesso.gov.br"]
HOSTS_LOGIN = ("acesso.gov.br", "sso.go.gov.br")
ESPERA_TELA_S = 90
MIN_TEXTO = 120
MAX_TEXTO = 6000


class ErroLogin(Exception):
    """Não passou do gov.br - não adianta tentar os outros protocolos."""


def _norm(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in t if not unicodedata.combining(c)).upper()


def chave_protocolo(protocolo: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (protocolo or "").upper())


# ---------------------------------------------------------------- quando rodar


def deve_consultar(cfg: dict, agora: datetime) -> bool:
    """cfg: linha de soc_acomp_config. Pedido na tela ou a vez do dia."""
    ultima, pedido = cfg.get("portal_ultima"), cfg.get("portal_pedido_em")
    if pedido and (not ultima or pedido > ultima):
        return True
    if not cfg.get("portal_ativo"):
        return False
    local = agora.astimezone(FUSO)
    if local.hour < int(cfg.get("portal_hora") if cfg.get("portal_hora") is not None else 7):
        return False
    return not (ultima and ultima.astimezone(FUSO).date() >= local.date())


def escritorios_a_consultar(agora: datetime) -> list[str]:
    try:
        with auth.conectar() as conn:
            linhas = conn.execute("""
                SELECT c.escritorio_id, c.portal_ativo, c.portal_hora, c.portal_pedido_em, c.portal_ultima
                FROM soc_acomp_config c
                JOIN rpa_credenciais r ON r.escritorio_id = c.escritorio_id AND r.sistema = %s
                    AND r.certificado_pfx IS NOT NULL
                WHERE c.portal_ativo OR c.portal_pedido_em IS NOT NULL
            """, (SISTEMA_CERTIFICADO,)).fetchall()
    except Exception as exc:  # noqa: BLE001 - tabela ainda não criada pela API (primeiro deploy)
        if type(exc).__name__ in ("UndefinedTable", "UndefinedColumn"):
            return []
        raise
    return [dict(l)["escritorio_id"] for l in linhas if deve_consultar(dict(l), agora)]


def _protocolos(escritorio_id: str) -> list[dict]:
    with auth.conectar() as conn:
        return [dict(l) for l in conn.execute("""
            SELECT id, numero, empresa_nome, protocolo FROM soc_processos
            WHERE escritorio_id = %s AND etapa = ANY(%s) AND COALESCE(protocolo, '') <> ''
            ORDER BY id
        """, (escritorio_id, ETAPAS)).fetchall()]


def _marcar_inicio(escritorio_id: str) -> None:
    with auth.conectar() as conn:
        conn.execute("UPDATE soc_acomp_config SET portal_ultima = now(), portal_resultado = %s, portal_erro = NULL "
                      "WHERE escritorio_id = %s", ("Consultando o portal...", escritorio_id))
        conn.commit()


def _gravar_fim(escritorio_id: str, resultado: str, erro: str, texto: str, png: Optional[bytes]) -> None:
    with auth.conectar() as conn:
        conn.execute("""
            UPDATE soc_acomp_config SET portal_resultado = %s, portal_erro = %s,
                portal_texto = %s, portal_print = COALESCE(%s, portal_print)
            WHERE escritorio_id = %s
        """, (resultado, erro or None, (texto or "")[:MAX_TEXTO] or None, png, escritorio_id))
        conn.commit()


def _enfileirar(escritorio_id: str, processo_id: int, texto: str) -> None:
    with auth.conectar() as conn:
        conn.execute("INSERT INTO soc_acomp_fila (escritorio_id, processo_id, texto) VALUES (%s, %s, %s)",
                     (escritorio_id, processo_id, texto[:MAX_TEXTO]))
        conn.commit()


# ---------------------------------------------------------------- navegador

# o botão do gov.br ("Seu certificado digital"); evita "certificado em nuvem"
_JS_CERTIFICADO = r"""() => {
  const porId = document.querySelector('#login-certificate');
  if (porId) { porId.click(); return 'login-certificate'; }
  const nos = [...document.querySelectorAll('button, a, [role=button], li, div, span')];
  const alvo = nos.filter(n => {
      const t = (n.innerText || '').toLowerCase();
      return t.includes('certificado digital') && !t.includes('nuvem') && t.length < 80;
  }).sort((a, b) => a.innerText.length - b.innerText.length)[0];
  if (alvo) { alvo.click(); return alvo.innerText.trim(); }
  return '';
}"""

_JS_AUTORIZAR = r"""() => {
  const b = [...document.querySelectorAll('button, input[type=submit], a')]
    .find(n => /^\s*(autorizar|permitir|continuar)\s*$/i.test(n.innerText || n.value || ''));
  if (b) { b.click(); return (b.innerText || b.value).trim(); }
  return '';
}"""


def _host(url: str) -> str:
    return (urlparse(url or "").hostname or "").lower()


def _texto(page) -> str:
    try:
        return page.inner_text("body", timeout=5000) or ""
    except Exception:  # noqa: BLE001 - página trocando no meio da leitura
        return ""


def tela_pronta(texto: str, protocolo: str) -> bool:
    t = _norm(texto)
    if "NAO FOI POSSIVEL ENCONTRAR" in t:
        return True
    corrido = re.sub(r"[^A-Z0-9]", "", t)
    return len(texto.strip()) >= MIN_TEXTO and (chave_protocolo(protocolo) in corrido or "SITUA" in t)


def ler_protocolo(page, protocolo: str, relogio: Callable[[], float] = time.monotonic,
                  esperar: Optional[Callable[[int], None]] = None) -> str:
    """Abre o acompanhamento, passa pelo gov.br com o certificado e devolve o
    texto da tela. ErroLogin se ficar preso no gov.br; RuntimeError se a tela
    do protocolo não carregar."""
    esperar = esperar or page.wait_for_timeout
    page.goto(URL_ACOMPANHAR.format(protocolo=protocolo), wait_until="domcontentloaded", timeout=60_000)
    clicou_certificado = False
    limite = relogio() + ESPERA_TELA_S
    while relogio() < limite:
        host = _host(page.url)
        if any(host.endswith(h) for h in HOSTS_LOGIN):
            if not clicou_certificado:
                if page.evaluate(_JS_CERTIFICADO):
                    clicou_certificado = True
                    log.info("JUCEG: clicou em 'Seu certificado digital'")
            else:
                page.evaluate(_JS_AUTORIZAR)
        else:
            texto = _texto(page)
            if tela_pronta(texto, protocolo):
                if "NAO FOI POSSIVEL ENCONTRAR" in _norm(texto):
                    raise RuntimeError("O portal não encontrou este protocolo.")
                return texto
        esperar(1500)
    if any(_host(page.url).endswith(h) for h in HOSTS_LOGIN):
        if not clicou_certificado:
            raise ErroLogin("A tela do gov.br não mostrou a opção 'Seu certificado digital'.")
        raise ErroLogin("O gov.br não aceitou o certificado (ficou na tela de login). Veja o print.")
    raise RuntimeError("A tela do protocolo não carregou a tempo.")


def _print(page) -> Optional[bytes]:
    try:
        return page.screenshot(full_page=True, timeout=15_000)
    except Exception:  # noqa: BLE001
        return None


def consultar_escritorio(escritorio_id: str, abrir_navegador: Callable, playwright) -> dict:
    """Uma rodada para o escritório. Retorna {'total', 'lidos', 'erros'}."""
    _marcar_inicio(escritorio_id)
    res = {"total": 0, "lidos": 0, "erros": []}
    texto_final, png, erro_geral = "", None, ""
    try:
        cred = core.obter_credencial_certificado(escritorio_id, SISTEMA_CERTIFICADO)
        if not cred:
            raise ErroLogin("Certificado digital não cadastrado.")
        processos = _protocolos(escritorio_id)
        res["total"] = len(processos)
        if not processos:
            _gravar_fim(escritorio_id, "Nenhum processo protocolado com número de protocolo para consultar.",
                        "", "", None)
            return res
        browser = abrir_navegador(playwright)
        try:
            contexto = browser.new_context(client_certificates=[
                {"origin": o, "pfx": cred["pfx_bytes"], "passphrase": cred["senha"]} for o in ORIGENS_CERTIFICADO])
            page = contexto.new_page()
            for p in processos:
                try:
                    texto = ler_protocolo(page, p["protocolo"])
                    _enfileirar(escritorio_id, p["id"], texto)
                    res["lidos"] += 1
                    texto_final = texto
                except ErroLogin:
                    raise
                except Exception as exc:  # noqa: BLE001 - um protocolo não para os outros
                    res["erros"].append(f"{p['protocolo']}: {str(exc).splitlines()[0][:200]}")
                    texto_final = _texto(page)
            png = _print(page)
        except ErroLogin as exc:
            erro_geral = str(exc)
            texto_final, png = _texto(page), _print(page)
        finally:
            browser.close()
    except ErroLogin as exc:
        erro_geral = str(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("JUCEG: falha no escritório %s", escritorio_id)
        erro_geral = f"Falha na consulta ({type(exc).__name__}: {str(exc).splitlines()[0][:200] if str(exc) else ''})"
    resultado = f"{res['lidos']} de {res['total']} protocolo(s) lido(s) no portal."
    erro = erro_geral or "; ".join(res["erros"])
    _gravar_fim(escritorio_id, resultado, erro, texto_final, png)
    log.info("JUCEG (%s): %s %s", escritorio_id, resultado, erro)
    return res


def rodar_pendentes(abrir_navegador: Callable, agora: Optional[datetime] = None) -> int:
    """Chamado pelo rpa_worker quando a fila de execuções está vazia."""
    escritorios = escritorios_a_consultar(agora or datetime.now(FUSO))
    if not escritorios:
        return 0
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for esc in escritorios:
            consultar_escritorio(esc, abrir_navegador, pw)
    return len(escritorios)
