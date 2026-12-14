"""Agente Domínio IA (attended_worker/dominioia_agente.py): laço de passos,
pasta da tarefa, arquivos e trava de sessão, sem tela nem servidor de verdade."""

from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

import dominioia_agente as ag
import dominioia_api as api


class TelaFalsa:
    def __init__(self, falhar_em: str | None = None):
        self.feitas: list = []
        self.falhar_em = falhar_em

    def executar(self, acao, entrada):
        self.feitas.append((acao, entrada))
        if acao == self.falhar_em:
            raise RuntimeError("FailSafe")
        return b"PNG" if acao == "screenshot" else "ok"


class ClienteFalso:
    def __init__(self, respostas, tarefa=None):
        self.respostas = list(respostas)
        self.enviados: list = []
        self.falhas: list = []
        self.tarefa = tarefa

    def proxima(self):
        t, self.tarefa = self.tarefa, None
        return t

    def falha(self, tid, motivo):
        self.falhas.append((tid, motivo))

    def passo(self, tid, resultados):
        self.enviados.append((tid, resultados))
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ctx_de(tmp_path, cliente, tela=None):
    return ag.Contexto(cliente=cliente, tela=tela or TelaFalsa(), pasta_base=tmp_path,
                       log=lambda _t: None, dormir=lambda _s: None)


def tarefa(tmp_path, n=7):
    return {"id": n, "rotina": "conferencia-simples-nacional-das", "pasta": str(tmp_path / f"tarefa-{n}")}


def test_executa_em_ordem_e_pula_depois_de_falha(tmp_path):
    tela = TelaFalsa(falhar_em="left_click")
    ctx = ctx_de(tmp_path, None, tela)
    r = ag.executar_chamadas(ctx, tmp_path, [
        {"id": "a", "tipo": "computer", "acao": "screenshot"},
        {"id": "b", "tipo": "computer", "acao": "left_click", "entrada": {"coordinate": [1, 2]}},
        {"id": "c", "tipo": "computer", "acao": "type", "entrada": {"text": "x"}},
        {"id": "d", "tipo": "outra"},
    ])
    assert [f[0] for f in tela.feitas] == ["screenshot", "left_click"]
    assert r[0] == {"id": "a", "imagem": base64.b64encode(b"PNG").decode()}
    assert r[1]["erro"] and "FailSafe" not in r[1]["texto"]
    assert r[2] == {"id": "c", "erro": True, "texto": ag.NAO_EXECUTADO}
    assert r[3]["erro"]


def test_sem_tela_e_parada(tmp_path):
    ctx = ctx_de(tmp_path, None)
    ctx.tela = None
    r = ag.executar_chamadas(ctx, tmp_path, [{"id": "a", "tipo": "computer", "acao": "screenshot"}])
    assert r[0]["erro"]
    ctx = ctx_de(tmp_path, None)
    ctx.parar.set()
    r = ag.executar_chamadas(ctx, tmp_path, [{"id": "a", "tipo": "computer", "acao": "screenshot"}])
    assert r[0]["texto"] == "Interrompido pelo operador." and not ctx.tela.feitas


def test_arquivo_so_da_pasta_da_tarefa(tmp_path):
    pasta = tmp_path / "tarefa-1"
    pasta.mkdir()
    (pasta / "relatorio-simples.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "segredo.txt").write_text("x")
    assert ag.ler_arquivo(pasta, "relatorio-simples.pdf") == (b"%PDF-1.4", "")
    for nome in ("../segredo.txt", "..\\segredo.txt", "C:segredo.txt", "sub/a.pdf", "", "nao-existe.pdf"):
        dados, erro = ag.ler_arquivo(pasta, nome)
        assert dados is None and erro
    ctx = ctx_de(tmp_path, None)
    r = ag.executar_chamadas(ctx, pasta, [{"id": "f", "tipo": "arquivo", "nome": "relatorio-simples.pdf"}])
    assert r[0]["nome"] == "relatorio-simples.pdf" and base64.b64decode(r[0]["arquivo"]) == b"%PDF-1.4"


def test_pasta_da_tarefa_confere_o_servidor(tmp_path):
    ctx = ctx_de(tmp_path, None)
    assert ag.pasta_da_tarefa(ctx, tarefa(tmp_path)).is_dir()
    with pytest.raises(ValueError):
        ag.pasta_da_tarefa(ctx, {"id": 7, "pasta": str(tmp_path / "outra")})
    with pytest.raises(ValueError):
        ag.pasta_da_tarefa(ctx, {"id": 7, "pasta": "C:\\Windows\\tarefa-7"})


def test_laco_executa_aguarda_e_termina(tmp_path):
    cliente = ClienteFalso([
        {"acao": "executar", "chamadas": [{"id": "a", "tipo": "computer", "acao": "screenshot"}]},
        {"acao": "aguardar", "motivo": "aguardando aprovação"},
        {"acao": "fim", "status": "concluida", "mensagem": "ok"},
    ])
    ctx = ctx_de(tmp_path, cliente)
    assert ag.executar_tarefa(ctx, tarefa(tmp_path)) == "concluida"
    assert [e[1] for e in cliente.enviados][0] == []
    assert cliente.enviados[1][1][0]["id"] == "a"
    assert cliente.enviados[2][1] == []  # depois de aguardar não reenvia resultados


def test_arquivos_de_apoio_vao_para_a_pasta_da_tarefa(tmp_path):
    cliente = ClienteFalso([{"acao": "fim", "status": "concluida", "mensagem": "ok"}])
    baixados = []

    def baixar(tid, aid):
        baixados.append((tid, aid))
        return b"codigo;nome\n101;Alfa\n"

    cliente.baixar_arquivo = baixar
    t = {**tarefa(tmp_path), "arquivos": [{"id": 5, "nome": "..\\..\\lista:1.csv"}]}
    assert ag.executar_tarefa(ctx_de(tmp_path, cliente), t) == "concluida"
    assert baixados == [(7, 5)]
    arquivos = list((tmp_path / "tarefa-7").iterdir())
    assert [a.name for a in arquivos] == ["lista_1.csv"]  # sem subir de pasta nem ":" do Windows
    assert arquivos[0].read_bytes() == b"codigo;nome\n101;Alfa\n"
    assert ag.nome_seguro("") == "arquivo"
    assert ag.nome_seguro("a/b/c.pdf") == "c.pdf"


def test_le_area_de_transferencia(tmp_path):
    ctx = ctx_de(tmp_path, ClienteFalso([]))
    ctx.area_transferencia = lambda: "Artigo da Central\nPasso 1"
    r = ag.executar_chamadas(ctx, tmp_path, [{"id": "c", "tipo": "clipboard"}])
    assert r == [{"id": "c", "texto": "Artigo da Central\nPasso 1"}]
    ctx.area_transferencia = lambda: (_ for _ in ()).throw(OSError("ocupada"))
    r = ag.executar_chamadas(ctx, tmp_path, [{"id": "d", "tipo": "clipboard"}])
    assert r[0]["erro"] is True and "OSError" in r[0]["texto"]


def test_cliente_baixa_arquivo_cru():
    class S:
        def request(self, metodo, url, headers=None, timeout=None, **kw):
            assert metodo == "GET" and url.endswith("/api/agente/tarefas/7/arquivos/5")
            assert headers["Authorization"] == "Bearer tk"
            return _Resp(200, None, content=b"%PDF")
    assert api.Cliente("tk", "svc", "https://x", sessao=S()).baixar_arquivo(7, 5) == b"%PDF"


def test_laco_repete_so_falha_de_rede(tmp_path):
    cliente = ClienteFalso([api.ErroApi("sem rede"), {"acao": "fim", "status": "erro"}])
    assert ag.executar_tarefa(ctx_de(tmp_path, cliente), tarefa(tmp_path)) == "erro"
    cliente = ClienteFalso([api.ErroApi("proibido", 403)], tarefa=tarefa(tmp_path))
    assert ag.rodar_uma(ctx_de(tmp_path, cliente)) == "erro_agente"


def test_parar_e_fila_vazia(tmp_path):
    ctx = ctx_de(tmp_path, ClienteFalso([]))
    assert ag.rodar_uma(ctx) is None
    ctx.parar.set()
    assert ag.executar_tarefa(ctx, tarefa(tmp_path)) == "parado"


@pytest.mark.skipif(os.name == "nt", reason="no Windows a trava é um mutex")
def test_trava_uma_por_sessao():
    with ag.TravaSessao("DominioIA-Teste"):
        with pytest.raises(ag.JaRodando):
            with ag.TravaSessao("DominioIA-Teste"):
                pass
    with ag.TravaSessao("DominioIA-Teste"):
        pass


def test_atualizacao_ao_abrir(tmp_path):
    gui = pytest.importorskip("gui_dominioia")
    exe = tmp_path / "dominioia_agente.exe"
    exe.write_bytes(b"velho")
    assert gui.atualizar_antes_de_abrir(exe, "1.0", consultar=lambda: "1.0") == "em_dia"
    assert gui.atualizar_antes_de_abrir(exe, "1.0", consultar=lambda: (_ for _ in ()).throw(OSError())) == "sem_hub"
    assert gui.atualizar_antes_de_abrir(exe, "1.0", consultar=lambda: "1.1", baixar=lambda: b"novo") == "atualizado"
    assert exe.read_bytes() == b"novo"


class _Resp:
    def __init__(self, status, dados, content=b""):
        self.status_code, self._d, self.content = status, dados, content

    def json(self):
        return self._d


class _SessaoFalsa:
    def __init__(self, respostas):
        self.respostas, self.pedidos = list(respostas), []

    def post(self, url, json=None, headers=None, timeout=None):
        self.pedidos.append((url, json, headers or {}))
        return self.respostas.pop(0)


def test_login_pelo_hub_troca_bilhete_pelo_token():
    s = _SessaoFalsa([
        _Resp(200, {"token": "sessao-hub"}),
        _Resp(200, {"bilhete": "b.1", "url": "https://dominioia.exemplo"}),
        _Resp(200, {"token": "dia_ag_x", "agente": "SRV-APP-01", "novo": True}),
    ])
    r = api.entrar("daniel", "senha", "SRV\\svc", "SRV", "https://hub.exemplo/api", sessao=s)
    assert r["token"] == "dia_ag_x" and r["url"] == "https://dominioia.exemplo"
    assert s.pedidos[0][0] == "https://hub.exemplo/api/login"
    assert s.pedidos[1][2]["Authorization"] == "Bearer sessao-hub"
    url, corpo, cab = s.pedidos[2]
    assert url == "https://dominioia.exemplo/api/agente/entrar"
    assert corpo == {"bilhete": "b.1", "maquina": "SRV"} and cab["X-Usuario-Windows"] == "SRV\\svc"
    assert "senha" not in str(s.pedidos[1:]), "a senha do Hub vai só para o Hub"


def test_login_pelo_hub_erros():
    with pytest.raises(api.ErroApi, match="inválidos"):
        api.entrar("x", "y", "u", "m", sessao=_SessaoFalsa([_Resp(401, {})]))
    with pytest.raises(api.ErroApi, match="administrador"):
        api.entrar("x", "y", "u", "m", sessao=_SessaoFalsa([
            _Resp(200, {"token": "t"}), _Resp(200, {"bilhete": "b", "url": "https://d"}),
            _Resp(403, {"erro": "Peça a um administrador"})]))


def test_versao_automatica_dos_agentes(tmp_path):
    import carimbar_versoes as c
    (tmp_path / "VERSION_DOMINIOIA").write_text("1.1\n")
    (tmp_path / "VERSION").write_text("1.10\n")
    assert c.carimbar(tmp_path, 57) == {"VERSION": "1.10.57", "VERSION_DOMINIOIA": "1.1.57"}
    # rodar de novo não acumula números
    assert c.carimbar(tmp_path, 58)["VERSION_DOMINIOIA"] == "1.1.58"
    # o agente instalado (1.1.57) vê a 1.1.58 como maior; a 1.1 antiga também
    partes = lambda v: [int(p) for p in v.split(".")]  # noqa: E731
    assert partes("1.1.58") > partes("1.1.57") > partes("1.1")


def test_erro_do_programa_avisa_o_servidor(tmp_path):
    cliente = ClienteFalso([ValueError("caminho estranho")], tarefa=tarefa(tmp_path, 3))
    assert ag.rodar_uma(ctx_de(tmp_path, cliente)) == "erro_agente"
    assert cliente.falhas == [(3, "ValueError: caminho estranho")]

    class SemAviso(ClienteFalso):
        def falha(self, tid, motivo):
            raise api.ErroApi("sem rede")
    cliente = SemAviso([KeyError("x")], tarefa=tarefa(tmp_path, 4))
    assert ag.rodar_uma(ctx_de(tmp_path, cliente)) == "erro_agente"


def test_cliente_avisa_falha():
    pedidos = []

    class S:
        def request(self, metodo, url, json=None, headers=None, timeout=None):
            pedidos.append((metodo, url, json))
            return _Resp(200, {"ok": True})
    c = api.Cliente("tk", "u", "https://x", sessao=S())
    assert c.falha(9, "erro " * 200) == {"ok": True}
    metodo, url, corpo = pedidos[0]
    assert metodo == "POST" and url.endswith("/api/agente/tarefas/9/falha") and len(corpo["motivo"]) == 300


def test_502_repete_o_passo(tmp_path):
    cliente = ClienteFalso([api.ErroApi("502", 502), api.ErroApi("503", 503), {"acao": "fim", "status": "concluida"}])
    assert ag.executar_tarefa(ctx_de(tmp_path, cliente), tarefa(tmp_path)) == "concluida"
    assert len(cliente.enviados) == 3 and cliente.enviados[0] == cliente.enviados[1]
