"""Financeiro: bloqueio de escritório pelo super admin e boletos."""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

import auth
import financeiro
from conftest import ESC_A, ESC_B, SENHA

PDF = b"%PDF-1.4 boleto de teste"


@pytest.fixture
def cli(db):
    import api
    with auth.conectar() as conn:
        conn.execute("UPDATE escritorios SET bloqueado = false, bloqueado_motivo = ''")
        conn.execute("TRUNCATE financeiro_boletos")
        conn.commit()
    auth.criar_ou_atualizar_usuario("super", SENHA, ESC_A, auth.PAPEL_SUPER_GLOBAL)
    return TestClient(api.app)


def _login(cli, usuario):
    return cli.post("/api/login", json={"usuario": usuario, "senha": SENHA})


def test_bloquear_e_desbloquear(cli):
    assert not financeiro.esta_bloqueado(ESC_A)
    financeiro.definir_bloqueio(ESC_A, True, "boleto de novembro em aberto", por="super")
    s = financeiro.situacao_bloqueio(ESC_A)
    assert s["bloqueado"] and s["motivo"] == "boleto de novembro em aberto" and s["por"] == "super" and s["em"]
    assert financeiro.usuario_bloqueado({"papel": auth.PAPEL_USUARIO, "escritorio_id": ESC_A})
    assert not financeiro.usuario_bloqueado({"papel": auth.PAPEL_SUPER_GLOBAL, "escritorio_id": ESC_A})
    assert not financeiro.esta_bloqueado(ESC_B)
    financeiro.definir_bloqueio(ESC_A, False)
    assert financeiro.situacao_bloqueio(ESC_A) == {"bloqueado": False, "motivo": "", "em": None, "por": ""}


def test_api_recusa_escritorio_bloqueado(cli):
    r = _login(cli, "dp_user")
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    financeiro.definir_bloqueio(ESC_A, True)
    # login novo e token já emitido: 403 com o aviso do WhatsApp
    r = _login(cli, "dp_user")
    assert r.status_code == 403 and "99277-1254" in r.json()["detail"]
    assert cli.post("/api/admissoes/agente/proxima", headers=h).status_code == 403
    # outro escritório e o super admin seguem normais
    assert _login(cli, "agente_b").status_code == 200
    assert _login(cli, "super").status_code == 200


def test_sso_de_bloqueado_volta_para_o_hub(cli, monkeypatch):
    monkeypatch.setenv("DOMINIO_RH", "rh.exemplo")
    monkeypatch.setenv("RH_SSO_SECRET", "x" * 32)
    token = auth.criar_sessao("dp_admin")
    financeiro.definir_bloqueio(ESC_A, True)
    r = cli.get("/api/sso/rh", cookies={"sessao_token": token}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"


def test_boletos_e_download(cli):
    venc = dt.date.today() - dt.timedelta(days=2)
    bid = financeiro.adicionar_boleto(ESC_A, venc, "Mensalidade 11/2026", 199.9, "34191.79001 01043",
                                      PDF, "boleto nov.pdf", por="super")
    financeiro.adicionar_boleto(ESC_A, dt.date.today() + dt.timedelta(days=10), "Mensalidade 12/2026", 199.9)
    lista = financeiro.listar_boletos(ESC_A)
    assert [b["descricao"] for b in lista] == ["Mensalidade 12/2026", "Mensalidade 11/2026"]
    assert lista[1]["vencido"] and not lista[0]["vencido"] and lista[1]["tem_arquivo"] and not lista[0]["tem_arquivo"]
    assert financeiro.resumo_por_escritorio()[ESC_A]["vencidos"] == 1
    assert financeiro.listar_boletos(ESC_B) == []
    with pytest.raises(ValueError):
        financeiro.adicionar_boleto(ESC_A, venc, arquivo=b"nao e pdf")

    # o próprio escritório baixa mesmo bloqueado; outro escritório não
    financeiro.definir_bloqueio(ESC_A, True)
    r = cli.get(f"/api/financeiro/boleto/{bid}", cookies={"sessao_token": auth.criar_sessao("dp_user")})
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"
    assert cli.get(f"/api/financeiro/boleto/{bid}",
                   cookies={"sessao_token": auth.criar_sessao("agente_b")}).status_code == 404
    assert cli.get(f"/api/financeiro/boleto/{bid}", follow_redirects=False).status_code == 302
    assert cli.get(f"/api/financeiro/boleto/{bid}",
                   cookies={"sessao_token": auth.criar_sessao("super")}).status_code == 200

    financeiro.definir_status_boleto(bid, True)
    pago = [b for b in financeiro.listar_boletos(ESC_A) if b["id"] == bid][0]
    assert pago["status"] == financeiro.PAGO and pago["pago_em"] and not pago["vencido"]
    financeiro.remover_boleto(bid)
    assert len(financeiro.listar_boletos(ESC_A)) == 1


def test_decidir_bloqueio_automatico():
    A, M = financeiro.AUTOMATICO, financeiro.MANUAL
    assert financeiro.decidir_bloqueio(M, 10, 40, False, "") is None
    assert financeiro.decidir_bloqueio(A, 10, 10, False, "") is True
    assert financeiro.decidir_bloqueio(A, 10, 9, False, "") is None
    assert financeiro.decidir_bloqueio(A, 10, 0, True, financeiro.POR_AUTOMATICO) is False
    # bloqueio manual nunca é desfeito sozinho
    assert financeiro.decidir_bloqueio(A, 10, 0, True, "super") is None


def test_maior_atraso():
    hoje = dt.date(2026, 12, 5)
    cob = [
        {"situacao": "vencido", "vencimento": dt.date(2026, 11, 10)},
        {"situacao": "vencido", "vencimento": dt.date(2026, 11, 30)},
        {"situacao": "pago", "vencimento": dt.date(2026, 10, 10)},
        {"situacao": "aberto", "vencimento": dt.date(2026, 12, 10)},
    ]
    assert financeiro.maior_atraso(cob, hoje) == 25
    assert financeiro.maior_atraso([], hoje) == 0


def test_avaliar_bloqueios_com_honorarios(cli, monkeypatch):
    venc = (dt.date.today() - dt.timedelta(days=15)).isoformat()
    respostas = {"cob": [{"clienteId": 7, "situacao": "vencido", "vencimento": venc, "valor": 100}]}
    monkeypatch.setattr(financeiro, "_get", lambda caminho, params, ttl=120: [dict(c) for c in respostas["cob"]])
    financeiro.vincular_cliente(ESC_A, 7, "Cliente A")
    financeiro.definir_regra_bloqueio(ESC_A, financeiro.AUTOMATICO, 10)
    r = financeiro.avaliar_bloqueios()
    assert r["bloqueados"] == [ESC_A] and financeiro.esta_bloqueado(ESC_A)
    assert financeiro.situacao_bloqueio(ESC_A)["por"] == financeiro.POR_AUTOMATICO
    # pagou: libera sozinho
    respostas["cob"] = [{"clienteId": 7, "situacao": "pago", "vencimento": venc, "valor": 100}]
    r = financeiro.avaliar_bloqueios()
    assert r["desbloqueados"] == [ESC_A] and not financeiro.esta_bloqueado(ESC_A)
    # Honorários fora do ar: ninguém é bloqueado nem liberado
    def fora(*a, **k):
        raise financeiro.IntegracaoErro("fora do ar")
    monkeypatch.setattr(financeiro, "_get", fora)
    financeiro.definir_bloqueio(ESC_A, True, "x", por=financeiro.POR_AUTOMATICO)
    r = financeiro.avaliar_bloqueios()
    assert r["erro"] and financeiro.esta_bloqueado(ESC_A)
    financeiro.vincular_cliente(ESC_A, None)
    financeiro.definir_regra_bloqueio(ESC_A, financeiro.MANUAL, 10)


def test_competencias():
    hoje = dt.date(2026, 12, 5)
    assert financeiro.competencia_atual(hoje) == "2026-11"
    assert financeiro.competencias_recentes(3, hoje) == ["2026-11", "2026-10", "2026-09"]
    assert financeiro.competencia_cobranca({"competencia": "2026-10", "vencimento": dt.date(2026, 12, 25)}) == "2026-10"
    assert financeiro.competencia_cobranca({"vencimento": dt.date(2026, 1, 10)}) == "2025-12"
    assert financeiro.competencia_boleto({"vencimento": dt.date(2026, 12, 10)}) == "2026-11"
