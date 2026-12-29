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


# --- troca de empresa com o diálogo DENTRO da janela principal (como no Domínio Folha)
class _Info:
    def __init__(self, tipo, nome):
        self.control_type, self.name = tipo, nome


class _El:
    def __init__(self, tipo, nome, filhos=(), ao_clicar=None):
        self.element_info = _Info(tipo, nome)
        self.filhos = list(filhos)
        self.ao_clicar = ao_clicar
        self.cliques = 0
        self.handle = id(self)

    def window_text(self):
        return self.element_info.name

    def descendants(self, control_type=None):
        saida = []
        for f in self.filhos:
            saida += [f] + f.descendants()
        return [x for x in saida if control_type is None or x.element_info.control_type == control_type]

    def click_input(self):
        self.cliques += 1
        if self.ao_clicar:
            self.ao_clicar()

    def set_focus(self):
        pass

    def is_selected(self):
        return True


def test_troca_de_empresa_com_dialogo_dentro_da_principal():
    digitado, teclas = [], []
    campo = _El("Edit", "")
    principal = _El("Window", "Domínio Folha - Versão: 10.6A-11")

    def fechar_dialogo():
        principal.filhos.remove(dlg)

    acessar = _El("Button", "Acessar", ao_clicar=fechar_dialogo)
    dlg = _El("Window", "Troca de empresas", [_El("RadioButton", "Código"), campo, acessar, _El("Button", "Fechar")])

    def tecla(*combo):
        teclas.append(combo)
        if combo == ("f8",):
            principal.filhos.append(dlg)

    w = rt.DominioWindows.__new__(rt.DominioWindows)
    w._dormir = lambda _s: None
    w._principal = lambda: principal
    w._janelas = lambda: [principal]  # o Windows diz que a principal está em primeiro plano
    w._uia = type("D", (), {"windows": lambda self: [principal]})()
    w._teclas = tecla
    w._digitar = digitado.append
    w._p_empresa({"tipo": "empresa", "valor": "33"})
    assert ("f8",) in teclas
    assert digitado == ["33"]
    assert campo.cliques == 1 and acessar.cliques == 1
    assert dlg not in principal.filhos


def test_troca_de_empresa_que_nao_aceita_o_codigo_trava(monkeypatch):
    principal = _El("Window", "Domínio Folha")
    dlg = _El("Window", "Troca de empresas", [_El("Edit", ""), _El("Button", "Acessar")])
    principal.filhos.append(dlg)
    relogio = iter(range(0, 1000, 5))
    monkeypatch.setattr(rt.time, "monotonic", lambda: next(relogio))
    w = rt.DominioWindows.__new__(rt.DominioWindows)
    w._dormir = lambda _s: None
    w._principal = lambda: principal
    w._janelas = lambda: [principal]
    w._uia = type("D", (), {"windows": lambda self: [principal]})()
    w._teclas = lambda *c: None
    w._digitar = lambda t: None
    try:
        w._p_empresa({"tipo": "empresa", "valor": "999"})
    except rt.Travou as exc:
        assert "999" in str(exc)
    else:
        raise AssertionError("devia travar")


# --- "Se aparecer": aviso conhecido resolvido sem parar a tarefa
def _windows_com(principal, teclas):
    w = rt.DominioWindows.__new__(rt.DominioWindows)
    w._dormir = lambda _s: None
    w._principal = lambda: principal
    w._janelas = lambda: [principal]
    w._uia = type("D", (), {"windows": lambda self: [principal]})()
    w._teclas = lambda *c: teclas.append(c)
    w._digitar = lambda t: None
    w.log = lambda t: None
    w._ritmo = 0
    return w


def test_se_aparecer_clica_no_botao_do_aviso_e_segue():
    principal = _El("Window", "Domínio Folha")
    aviso = None

    def fechar():
        principal.filhos.remove(aviso)

    nao = _El("Button", "Não", ao_clicar=fechar)
    aviso = _El("Window", "Atenção", [_El("Text", "Deseja salvar as alterações?"), _El("Button", "Sim"), nao])
    principal.filhos.append(aviso)
    teclas = []
    w = _windows_com(principal, teclas)
    w.executar({"tipo": "se_aparecer", "campo": "deseja salvar", "valor": "Não"})
    assert nao.cliques == 1 and aviso not in principal.filhos
    w.executar({"tipo": "tecla", "valor": "Esc"})  # sem aviso na tela: nada a tratar
    assert nao.cliques == 1


def test_se_aparecer_com_tecla_e_regras_refeitas_ao_retomar():
    principal = _El("Window", "Domínio Folha")
    aviso = _El("Window", "Aviso", [_El("Text", "Competência sem movimento")])
    principal.filhos.append(aviso)
    teclas = []
    w = _windows_com(principal, teclas)
    w.reiniciar([{"tipo": "se_aparecer", "campo": "sem movimento", "valor": "Enter"}])
    assert w.tratar_avisos() >= 1
    assert ("Enter",) in teclas
    w.reiniciar([])
    assert w.tratar_avisos() == 0


# --- "Clicar: Solicitações (canto inferior direito)": ícone sem nome achado pela posição
def test_separar_onde_e_regiao():
    assert rt.separar_onde("Solicitações (canto inferior direito)") == ("Solicitações", "canto inferior direito")
    assert rt.separar_onde("OK") == ("OK", "")
    assert rt.separar_onde("Emitir (F5)") == ("Emitir (F5)", "")
    assert rt.regiao("canto inferior direito") == ("baixo", "direita")
    assert rt.regiao("no topo") == ("cima", "")


class _Ret:
    def __init__(self, l, t, r, b):
        self.left, self.top, self.right, self.bottom = l, t, r, b


def test_clicar_icone_sem_nome_no_canto():
    principal = _El("Window", "Domínio Folha")
    principal.rectangle = lambda: _Ret(0, 0, 1000, 800)
    sair = _El("Button", "")
    sair.rectangle = lambda: _Ret(10, 10, 40, 40)          # canto superior esquerdo
    sino = _El("Button", "")
    sino.rectangle = lambda: _Ret(950, 760, 990, 795)       # canto inferior direito
    outro = _El("Button", "")
    outro.rectangle = lambda: _Ret(700, 760, 740, 795)
    principal.filhos += [sair, outro, sino]
    w = _windows_com(principal, [])
    w.executar({"tipo": "clicar", "valor": "Solicitações (canto inferior direito)"})
    assert sino.cliques == 1 and sair.cliques == 0 and outro.cliques == 0


# --- a janela do próprio agente ("Agente Domínio IA — v2.0") não é o Domínio
def test_principal_ignora_a_janela_do_agente():
    agente = _El("Window", "Agente Domínio IA — v1.9.81")
    agente.is_visible = lambda: True
    dominio = _El("Window", "Domínio Folha - Versão: 10.6A-11")
    dominio.is_visible = lambda: True
    w = rt.DominioWindows.__new__(rt.DominioWindows)
    w._uia = type("D", (), {"windows": lambda self: [agente, dominio]})()
    assert w._principal() is dominio
    w._uia = type("D", (), {"windows": lambda self: [agente]})()
    w._cache_principal = None  # a janela achada fica guardada por 3 s
    try:
        w._principal()
    except rt.Travou as exc:
        assert "Não achei a janela do Domínio" in str(exc)
    else:
        raise AssertionError("devia travar")


# --- "Esperar": texto numa janela separada do Domínio (portal do Onvio) e traço diferente
def test_esperar_acha_texto_em_outra_janela_do_dominio():
    principal = _El("Window", "Domínio Folha - Versão: 10.6A-11")
    principal.process_id = lambda: 77
    principal.is_visible = lambda: True
    portal = _El("Window", "Navegador", [_El("Text", "Portal do Cliente – Solicitações de Serviço")])
    portal.process_id = lambda: 77
    portal.is_visible = lambda: True
    w = _windows_com(principal, [])
    w._uia = type("D", (), {"windows": lambda self: [principal, portal]})()
    w._p_esperar({"tipo": "esperar", "valor": "Portal do Cliente - Solicitações de Serviço"})
    assert rt.tem_texto("Dados gravados com sucesso!", "dados gravados com sucesso")


def test_achar_usa_a_busca_filtrada_por_tipo():
    """O Windows filtra por tipo (descendants(control_type=...)): não lista a tela inteira."""
    pedidos = []

    class Janela(_El):
        def descendants(self, control_type=None):
            pedidos.append(control_type)
            return super().descendants(control_type)

    ok = _El("Button", "OK")
    j = Janela("Window", "Domínio Folha", [_El("Edit", "x"), ok])
    w = _windows_com(j, [])
    assert w._achar("OK", ("Button",), tempo=0) is ok
    assert pedidos == ["Button"]
