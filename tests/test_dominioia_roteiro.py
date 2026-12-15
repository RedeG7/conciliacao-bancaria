"""Passo a passo sem o Claude (attended_worker/dominioia_roteiro.py): a ordem dos
passos e os marcos que vão ao servidor, com um executor falso (sem Windows)."""

from __future__ import annotations

import base64

import dominioia_agente as ag
import dominioia_roteiro as rt


class ExecutorFalso:
    def __init__(self, travar_em: str | None = None):
        self.feitos: list = []
        self.travar_em = travar_em

    def print(self):
        return b"PNG"

    def executar(self, p):
        if p["tipo"] == self.travar_em:
            raise rt.Travou(f"Não achei o campo \"{p.get('campo')}\".")
        self.feitos.append(p["tipo"])


class ClienteRoteiro:
    """Servidor falso: responde aos marcos como o Domínio IA."""

    def __init__(self, passos, aguardar=1, depois_de_travar=None, tarefa=None):
        self.passos = passos
        self.marcos: list = []
        self.aguardar = aguardar
        self.depois_de_travar = depois_de_travar or {"acao": "fim", "status": "aguardando_intervencao", "mensagem": "travou"}
        self.tarefa = tarefa
        self.resultados: list = []

    def proxima(self):
        t, self.tarefa = self.tarefa, None
        return t

    def falha(self, tid, motivo):
        raise AssertionError(motivo)

    def passo(self, tid, resultados, roteiro=None):
        if roteiro is None:
            self.resultados.append(resultados)
            if len(self.resultados) == 1:
                return {"acao": "roteiro", "passos": self.passos, "de": 0}
            return {"acao": "fim", "status": "concluida", "mensagem": "Claude terminou"}
        self.marcos.append(roteiro)
        ev, i = roteiro["evento"], roteiro["passo"]
        if ev == "aprovar" and self.aguardar:
            self.aguardar -= 1
            return {"acao": "aguardar", "motivo": "Aguardando aprovação"}
        if ev == "travou":
            return self.depois_de_travar
        if ev == "fim":
            return {"acao": "fim", "status": "concluida", "mensagem": "ok"}
        return {"acao": "continuar", "de": i + 1}


PASSOS = [
    {"tipo": "modulo", "valor": "folha", "numero": 1, "texto": "Módulo: Folha"},
    {"tipo": "empresa", "valor": "55", "numero": 2, "texto": "Trocar empresa: 55"},
    {"tipo": "preencher", "campo": "Competência", "valor": "09/2026", "numero": 3, "texto": "Preencher: Competência = 09/2026"},
    {"tipo": "salvar", "valor": "C:\\DominioIA\\tarefa-7\\r.pdf", "numero": 4, "texto": "Salvar como"},
    {"tipo": "enviar", "valor": "r.pdf", "numero": 5, "texto": "Enviar arquivo: r.pdf"},
    {"tipo": "aprovar", "valor": "Transmitir", "numero": 6, "texto": "Aprovar: Transmitir"},
    {"tipo": "fechar", "numero": 7, "texto": "Fechar telas"},
]


def ctx_de(tmp_path, cliente, executor):
    return ag.Contexto(cliente=cliente, tela=None, pasta_base=tmp_path, log=lambda _t: None,
                       dormir=lambda _s: None, executor_roteiro=executor)


def test_normal_tira_acento_e_dois_pontos():
    assert rt.normal("  Competência: ") == "competencia"
    assert rt.normal("&Salvar") == "salvar"


def test_executa_todos_os_passos_sem_claude(tmp_path):
    ex = ExecutorFalso()
    cli = ClienteRoteiro(PASSOS, tarefa={"id": 7, "rotina": "passos:1", "titulo": "Passo a passo", "pasta": str(tmp_path / "tarefa-7")})
    ctx = ctx_de(tmp_path, cli, ex)
    (tmp_path / "tarefa-7").mkdir()
    (tmp_path / "tarefa-7" / "r.pdf").write_bytes(b"%PDF-1.4")
    assert ag.rodar_uma(ctx) == "concluida"
    assert ex.feitos == ["modulo", "empresa", "preencher", "salvar", "fechar"]
    eventos = [(m["evento"], m["passo"]) for m in cli.marcos]
    assert eventos == [
        ("andamento", 0), ("andamento", 1), ("andamento", 2), ("andamento", 3),
        ("arquivo", 4), ("aprovar", 5), ("aprovar", 5), ("andamento", 6), ("fim", 6),
    ]
    assert cli.marcos[4]["arquivo"] == base64.b64encode(b"%PDF-1.4").decode()
    assert cli.marcos[5]["imagem"] == base64.b64encode(b"PNG").decode()
    assert cli.resultados == [[]], "só um pedido fora do roteiro (o primeiro)"


def test_travou_manda_print_e_motivo(tmp_path):
    ex = ExecutorFalso(travar_em="preencher")
    cli = ClienteRoteiro(PASSOS)
    ctx = ctx_de(tmp_path, cli, ex)
    r = rt.rodar_roteiro(ctx, tmp_path, {"acao": "roteiro", "passos": PASSOS, "de": 0},
                         lambda m: cli.passo(7, [], m), ex, ag.ler_arquivo)
    assert r["status"] == "aguardando_intervencao"
    assert cli.marcos[-1]["evento"] == "travou"
    assert cli.marcos[-1]["passo"] == 2
    assert "Competência" in cli.marcos[-1]["motivo"]
    assert cli.marcos[-1]["imagem"]


def test_travou_e_o_claude_assume(tmp_path):
    ex = ExecutorFalso(travar_em="salvar")
    cli = ClienteRoteiro(PASSOS, depois_de_travar={"acao": "executar", "chamadas": [{"id": "a", "tipo": "computer", "acao": "screenshot"}]},
                         tarefa={"id": 8, "rotina": "passos:1", "pasta": str(tmp_path / "tarefa-8")})

    class Tela:
        def executar(self, acao, entrada):
            return b"PNG"

    ctx = ctx_de(tmp_path, cli, ex)
    ctx.tela = Tela()
    assert ag.rodar_uma(ctx) == "concluida"
    # depois do travou, o laço normal executa o que o Claude mandou e devolve o print
    assert cli.resultados[1] == [{"id": "a", "imagem": base64.b64encode(b"PNG").decode()}]


def test_arquivo_que_nao_apareceu_vira_travou(tmp_path):
    passos = [{"tipo": "enviar", "valor": "nada.pdf", "numero": 1, "texto": "Enviar arquivo: nada.pdf"}]
    cli = ClienteRoteiro(passos)
    ex = ExecutorFalso()
    ctx = ctx_de(tmp_path, cli, ex)
    rt.rodar_roteiro(ctx, tmp_path, {"passos": passos, "de": 0}, lambda m: cli.passo(1, [], m), ex, ag.ler_arquivo, espera_arquivo_s=2)
    assert cli.marcos[-1]["evento"] == "travou"
    assert "nada.pdf" in cli.marcos[-1]["motivo"]


def test_retoma_de_onde_o_servidor_mandou_e_para_quando_pedem(tmp_path):
    ex = ExecutorFalso()
    cli = ClienteRoteiro(PASSOS)
    ctx = ctx_de(tmp_path, cli, ex)
    rt.rodar_roteiro(ctx, tmp_path, {"passos": PASSOS[:3], "de": 2}, lambda m: cli.passo(1, [], m), ex, ag.ler_arquivo)
    assert ex.feitos == ["preencher"]
    ctx.parar.set()
    assert rt.rodar_roteiro(ctx, tmp_path, {"passos": PASSOS, "de": 0}, lambda m: cli.passo(1, [], m), ex, ag.ler_arquivo) == {"acao": "parado"}
