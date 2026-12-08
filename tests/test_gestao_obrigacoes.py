"""Gestão de Obrigações (gestao_obrigacoes.py): regras puras, sem banco."""

from __future__ import annotations

from datetime import date

import gestao_obrigacoes as go

ALFA = "11222333000181"
BETA = "45723174000110"


def test_prazos():
    # novembro/2026: 1º dia útil = 3 (dia 2 é feriado, 1 é domingo)
    assert go.calcular_prazo("du:1", 2026, 11) == date(2026, 11, 3)
    assert go.calcular_prazo("dia:20", 2026, 11) == date(2026, 11, 19)  # 20/11 feriado -> antecipa
    assert go.calcular_prazo("dia:20", 2026, 11, "postergar") == date(2026, 11, 23)
    assert go.calcular_prazo("dia:20", 2026, 11, "manter") == date(2026, 11, 20)
    assert go.calcular_prazo("ult", 2026, 2) == date(2026, 2, 27)
    assert go.calcular_prazo("dia:31", 2026, 4) == date(2026, 4, 30)
    assert go.calcular_prazo("", 2026, 4) is None
    assert go.calcular_prazo("du:5", 2026, 12, extras={date(2026, 12, 2)}) == date(2026, 12, 8)


def test_competencia():
    assert go.competencia_de("mes_anterior", 2026, 1) == date(2025, 12, 1)
    assert go.competencia_de("mesmo_mes", 2026, 3) == date(2026, 3, 1)
    assert go.competencia_de("trimestre_anterior", 2026, 4) == date(2026, 3, 1)
    assert go.competencia_de("ano_anterior", 2026, 5) == date(2025, 12, 1)


def test_documentos_e_competencias():
    txt = "DARF  Contribuinte 11.222.333/0001-81  Período de Apuração 10/2026  Vencimento 20/11/2026"
    assert go.documentos_no_texto(txt) == [ALFA]
    assert go.competencias_no_texto(txt)[0] == date(2026, 10, 1)
    assert go.competencias_no_texto("Competência: Outubro de 2026") == [date(2026, 10, 1)]
    assert go.documentos_no_texto("11.222.333/0001-80") == []  # DV errado


def _ctx():
    empresas = [{"id": 1, "cnpj": ALFA}, {"id": 2, "cnpj": BETA}]
    das = {"id": 10, "nome": "DAS - Mensal", "palavras": "documento de arrecadacao do simples nacional"}
    darf = {"id": 11, "nome": "DARF IRPJ", "palavras": "darf", "alternativas": "2089, 0220", "excluir": "simples"}
    fgts = {"id": 12, "nome": "FGTS", "palavras": "fgts digital"}
    obs = {1: [das, fgts], 2: [darf, fgts]}
    pend = [{"id": 100, "empresa_id": 1, "obrigacao_id": 10, "competencia": date(2026, 10, 1)},
            {"id": 101, "empresa_id": 1, "obrigacao_id": 10, "competencia": date(2026, 11, 1)},
            {"id": 102, "empresa_id": 2, "obrigacao_id": 11, "competencia": date(2026, 9, 1)}]
    return empresas, obs, pend


def test_identificar_pelo_regime_e_layout():
    empresas, obs, pend = _ctx()
    txt = "Documento de Arrecadação do Simples Nacional  CNPJ 11.222.333/0001-81  Período de Apuração: 10/2026"
    r = go.identificar(txt, "das.pdf", empresas, obs, pend)
    assert r["ok"] and r["entrega_id"] == 100
    # DARF é do regime da Beta, não da Alfa: na Alfa não identifica
    r = go.identificar("DARF código 2089 CNPJ 11.222.333/0001-81 PA 10/2026", "x.pdf", empresas, obs, pend)
    assert not r["ok"] and r["empresa_id"] == 1
    # Beta: uma pendente só e sem competência no texto -> usa a pendente
    r = go.identificar("DARF receita 2089 45.723.174/0001-10", "x.pdf", empresas, obs, pend)
    assert r["ok"] and r["entrega_id"] == 102
    # sem CNPJ cadastrado
    assert not go.identificar("DARF 2089", "x.pdf", empresas, obs, pend)["ok"]


def test_identificar_competencia_sem_entrega():
    empresas, obs, pend = _ctx()
    r = go.identificar("documento de arrecadacao do simples nacional 11222333000181 competência 05/2026",
                       "a.pdf", empresas, obs, pend)
    assert not r["ok"] and r["competencia"] == date(2026, 5, 1) and r["obrigacao_id"] == 10


def test_destino_e_email():
    emp = {"razao": "Alfa Ltda", "codigo": "040", "cnpj": ALFA}
    ob = {"nome": "DAS - Mensal", "mininome": "DAS", "departamento": "Fiscal",
          "caminho": r"{empresa_codigo} - {empresa}\{departamento}\{ano}\{mes}", "mininome_arquivo": "{mininome} {mes}-{ano}"}
    v = go.variaveis(emp, ob, date(2026, 10, 1), date(2026, 11, 20))
    assert go.destino_relativo(ob, v, "orig.pdf") == r"040 - Alfa Ltda\Fiscal\2026\10\DAS 10-2026.pdf"
    ob2 = {**ob, "caminho": "{empresa}/{obrigacao}", "mininome_arquivo": ""}
    assert go.destino_relativo(ob2, v, "a:b.pdf") == r"Alfa Ltda\DAS - Mensal\a b.pdf"
    assert "vencimento 20/11/2026" in go.preencher(go.CORPO_PADRAO, v)
    contatos = [{"email": "a@x.com", "departamentos": []}, {"email": "b@x.com; c@x.com", "departamentos": ["Fiscal"]},
                {"email": "d@x.com", "departamentos": ["Pessoal"]}, {"email": "e@x.com", "recebe": False}]
    assert go.destinatarios(contatos, "fiscal") == ["a@x.com", "b@x.com", "c@x.com"]


def test_deduzir_obrigacoes():
    ents = [{"nome": "DAS - Mensal", "tipo": "O", "departamento_nome": "Fiscal", "resp_prazo": "Ana",
             "multa": True, "prazo": date(2026, m, d), "competencia": f"2026-{m - 1:02d}-01", "cnpj": ALFA}
            for m, d in [(9, 18), (10, 20), (11, 19)]]  # 20/09 domingo -> 18; 20/11 feriado -> 19
    d = go.deduzir_obrigacoes(ents)[0]
    assert d["prazos"] == {"9": "dia:20", "10": "dia:20", "11": "dia:20"}
    assert d["competencia_ref"] == "mes_anterior" and d["departamento"] == "Fiscal" and d["multa"]


def test_ia_resultado_validado():
    empresas, obs, pend = _ctx()
    empresas = [{**e, "razao": "X"} for e in empresas]
    base = {"ok": False, "motivo": "regra"}
    ia = lambda *a: {"cnpj": ALFA, "obrigacao_id": 10, "competencia": "11/2026", "confianca": "alta", "motivo": "ok"}
    r = go._tentar_ia("k", "11.222.333/0001-81", "a.pdf", base, empresas, obs, pend, ia)
    assert r["ok"] and r["entrega_id"] == 101
    # IA escolheu obrigação fora do regime -> não aceita
    ia2 = lambda *a: {"cnpj": ALFA, "obrigacao_id": 11, "competencia": "11/2026", "confianca": "alta", "motivo": "x"}
    assert not go._tentar_ia("k", "", "a.pdf", base, empresas, obs, pend, ia2)["ok"]


def test_competencias_novas():
    assert go.competencia_de("tres_meses_antes", 2026, 2) == date(2025, 11, 1)
    assert go.competencia_de("mes_seguinte", 2026, 12) == date(2027, 1, 1)
    assert set(go.COMPETENCIAS) >= {"mes_anterior", "dois_meses_antes", "tres_meses_antes", "ano_anterior",
                                    "ano_atual", "mesmo_mes", "mes_seguinte"}


class _Resp:
    def __init__(self, status, dados=None):
        self.status_code, self._d = status, dados or {}

    def json(self):
        return self._d


def test_consultar_cnpj_brasilapi_e_reserva():
    import pytest
    d = {"razao_social": "ALFA SERVICOS LTDA", "nome_fantasia": "ALFA", "municipio": "GOIANIA", "uf": "GO",
         "email": "Contato@Alfa.com", "opcao_pelo_simples": True, "opcao_pelo_mei": False,
         "qsa": [{"nome_socio": "ANA SILVA", "qualificacao_socio": "Sócio-Administrador"}]}
    r = go.consultar_cnpj("11.222.333/0001-81", _get=lambda url, timeout: _Resp(200, d))
    assert r["razao"] == "ALFA SERVICOS LTDA" and r["cidade"] == "Goiania" and r["email"] == "contato@alfa.com"
    assert r["simples"] and r["socios"][0]["nome"] == "ANA SILVA"
    # BrasilAPI fora -> publica.cnpj.ws
    ws = {"razao_social": "ALFA", "estabelecimento": {"nome_fantasia": "A", "cidade": {"nome": "ANAPOLIS"},
                                                       "estado": {"sigla": "GO"}}, "simples": {"mei": "Sim"}}
    r = go.consultar_cnpj(ALFA, _get=lambda url, timeout: _Resp(503) if "brasilapi" in url else _Resp(200, ws))
    assert r["cidade"] == "Anapolis" and r["mei"]
    with pytest.raises(go.ErroGestao):
        go.consultar_cnpj(ALFA, _get=lambda url, timeout: _Resp(404))
    with pytest.raises(go.ErroGestao):
        go.consultar_cnpj("11.222.333/0001-80", _get=lambda url, timeout: _Resp(200, d))


def test_regime_sugerido():
    regs = [{"id": 1, "nome": "Simples Nacional Serviço"}, {"id": 2, "nome": "MEI - Micro Empreendedor Individual"},
            {"id": 3, "nome": "Lucro Presumido"}]
    assert go.regime_sugerido({"mei": True}, regs) == 2
    assert go.regime_sugerido({"simples": True}, regs) == 1
    assert go.regime_sugerido({"simples": True}, regs + [{"id": 4, "nome": "Simples Nacional Comércio"}]) is None
    assert go.regime_sugerido({}, regs) is None


def test_ler_base_acessorias_texto_e_planilha():
    texto = "\n".join([
        "Descrição da entrega automatizada", "Obrigação correspondente", "Envia e-mail?", "Cópia local?",
        "Ao reenviar", "Sem demanda",
        "[FEDERAL] DARF (IRPJ - Domínio)", "", "IRPJ Trimestral", "Agendado", "Sim", "Rep.M.A.A.", "Cria",
        "[HONORARIO] Honorário (Asaas)", "", "Boleto Honorário 10", "Boleto Honorário 20", "Não", "Não",
        "Ignora", "Ignora"])
    its = go.ler_base_acessorias(texto)
    assert [(i["descricao"], i["obrigacao_nome"]) for i in its] == [
        ("[FEDERAL] DARF (IRPJ - Domínio)", "IRPJ Trimestral"),
        ("[HONORARIO] Honorário (Asaas)", "Boleto Honorário 10"),
        ("[HONORARIO] Honorário (Asaas)", "Boleto Honorário 20")]
    assert its[0]["palavras"] == "DARF" and its[0]["copia_local"] and not its[1]["copia_local"]
    tsv = ("Descrição\tObrigação\tEnvia\tCópia\tReenviar\tSem demanda\n"
           "[X] Guia FGTS (Caixa)\tFGTS\tAgendado\tSim\tRep\tCria\n")
    assert go.ler_base_acessorias(tsv)[0]["obrigacao_nome"] == "FGTS"


def test_identificar_pela_base():
    empresas, obs, pend = _ctx()
    texto = "CNPJ 11.222.333/0001-81 Documento de Arrecadacao competencia 11/2026"
    base = {10: [{"descricao": "[FEDERAL] Documento de Arrecadação (Domínio)", "palavras": "Documento de Arrecadacao"}]}
    obs_sem_layout = {k: [{**o, "palavras": "", "alternativas": ""} for o in v] for k, v in obs.items()}
    assert not go.identificar(texto, "a.pdf", empresas, obs_sem_layout, pend)["ok"]
    r = go.identificar_pela_base(texto, "a.pdf", empresas, obs_sem_layout, pend, base)
    assert r["ok"] and r["entrega_id"] == 101 and r["base"].startswith("[FEDERAL]")


def test_proximo_envio_por_departamento():
    from datetime import datetime
    f = go.FUSO
    agora = datetime(2026, 12, 8, 10, 25, tzinfo=f)  # terça
    assert go.proximo_envio("hora", agora) == datetime(2026, 12, 8, 11, 0, tzinfo=f)
    assert go.proximo_envio("proximo_dia", agora) == datetime(2026, 12, 9, 8, 0, tzinfo=f)
    assert go.proximo_envio("sem_0", agora) == datetime(2026, 12, 14, 8, 0, tzinfo=f)  # segunda
    assert go.proximo_envio("sem_1", agora) == datetime(2026, 12, 15, 8, 0, tzinfo=f)  # terça já passou das 8h
    assert go.proximo_envio("du_1", agora) == datetime(2027, 1, 4, 8, 0, tzinfo=f)  # 1/1 feriado, 2-3 fim de semana
    assert go.proximo_envio("du_10", agora) == datetime(2026, 12, 14, 8, 0, tzinfo=f)
    assert go.proximo_envio("manual", agora) is None


def test_modelos_com_variaveis_do_acessorias():
    v = {"empresa": "Alfa Ltda", "obrigacao": "DAS", "mininome": "DAS", "vencimento": "20/12/2026",
         "competencia": "11/2026", "arquivo": "das.pdf", "comentario": "", "departamento": "Fiscal",
         "nome_cli": "Ana", "responsavel": "Cleiton", "escritorio": "CWD"}
    assert go.preencher("Guia pgto [ObrMininome] - Vencimento: [VctoDoc] {empresa} [Outro]", v) == \
        "Guia pgto DAS - Vencimento: 20/12/2026 Alfa Ltda [Outro]"
    v2 = {**v, "obrigacao": "FGTS", "vencimento": "07/12/2026", "arquivo": "fgts.pdf"}
    corpo = go.preencher_agrupado("Olá [NomeCli]\nDocumentos da [EmpresaCli]:\n- [ObrNome] venc. [VctoDoc] [LinkDoc]\n[Office]",
                                  [v, v2])
    assert corpo == ("Olá Ana\nDocumentos da Alfa Ltda:\n- DAS venc. 20/12/2026 das.pdf\n"
                     "- FGTS venc. 07/12/2026 fgts.pdf\nCWD")
