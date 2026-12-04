"""App NFS-e Nacional (ADN): leitura do XML, cliente do ADN (respostas
simuladas), sincronização por NSU, eventos, Excel e ZIP.

Os testes com banco usam TEST_DATABASE_URL (ver conftest.py); sem ela são
pulados. O ADN de verdade não é chamado: urlopen é trocado por respostas no
formato do manual (LoteDFe com ArquivoXml em gzip+base64)."""

from __future__ import annotations

import base64
import datetime as dt
import gzip
import io
import json
import zipfile

import pytest

from rpa.nfse_adn import cliente, leitura, relatorios

EMPRESA = "11222333000181"
OUTRA = "44555666000177"


def _nfse(chave: str, numero: str, prest: str, toma: str, valor: str = "1500.00", nbs: str = "101011100",
          ctrib: str = "010101", comp: str = "2026-10-15", simples: str = "3") -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.01">
 <infNFSe Id="NFS{chave}">
  <xLocEmi>Goiânia</xLocEmi><xLocIncid>Goiânia</xLocIncid><nNFSe>{numero}</nNFSe>
  <dhProc>2026-10-15T10:00:00-03:00</dhProc>
  <emit><CNPJ>{prest}</CNPJ><xNome>Prestadora {prest[:4]}</xNome></emit>
  <valores><vISSQN>75.00</vISSQN><vLiq>{valor}</vLiq></valores>
  <DPS versao="1.01"><infDPS Id="DPS1">
   <dhEmi>2026-10-15T09:59:00-03:00</dhEmi><dCompet>{comp}</dCompet>
   <prest><CNPJ>{prest}</CNPJ><regTrib><opSimpNac>{simples}</opSimpNac><regEspTrib>0</regEspTrib></regTrib></prest>
   <toma><CNPJ>{toma}</CNPJ><xNome>Tomadora {toma[:4]}</xNome></toma>
   <serv><cServ><cTribNac>{ctrib}</cTribNac><xDescServ>Desenvolvimento de sistema</xDescServ><cNBS>{nbs}</cNBS></cServ></serv>
   <valores><vServPrest><vServ>{valor}</vServ></vServPrest></valores>
  </infDPS></DPS>
 </infNFSe>
</NFSe>""".encode("utf-8")


def _evento(chave: str, codigo: str) -> bytes:
    return f"""<evento xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.01"><infEvento Id="EVT1">
  <pedRegEvento><infPedReg><chNFSe>{chave}</chNFSe><dhEvento>2026-10-20T08:00:00-03:00</dhEvento>
  <e{codigo}><xDesc>Cancelamento</xDesc></e{codigo}></infPedReg></pedRegEvento></infEvento></evento>""".encode()


def _item(nsu: int, chave: str, tipo: str, xml: bytes) -> dict:
    return {"NSU": nsu, "ChaveAcesso": chave, "TipoDocumento": tipo,
            "ArquivoXml": base64.b64encode(gzip.compress(xml)).decode(), "DataHoraGeracao": "2026-10-15T10:00:00"}


CH1, CH2, CH3 = "1" * 50, "2" * 50, "3" * 50


# ---------------------------------------------------------------------------
# leitura
# ---------------------------------------------------------------------------

def test_ler_nfse_emitida_e_recebida():
    n = leitura.ler_nfse(_nfse(CH1, "15", EMPRESA, OUTRA), EMPRESA)
    assert n["chave"] == CH1 and n["numero"] == "15" and n["papel"] == "EMITIDA"
    assert n["competencia"] == "10/2026" and n["ctribnac"] == "010101" and n["nbs"] == "101011100"
    assert n["valor_servico"] == 1500.0 and n["valor_iss"] == 75.0 and leitura.regime(n) == "SN Normal"
    assert leitura.ler_nfse(_nfse(CH2, "9", OUTRA, EMPRESA), EMPRESA)["papel"] == "RECEBIDA"


def test_evento_e_situacao():
    ev = leitura.ler_evento(_evento(CH1, "101101"))
    assert ev["chave"] == CH1 and ev["codigo"] == "101101" and ev["descricao"] == "Cancelamento"
    assert leitura.situacao_por_eventos(["203202"]) == "NORMAL"
    assert leitura.situacao_por_eventos(["101101"]) == "CANCELADA"
    assert leitura.situacao_por_eventos(["105102"]) == "SUBSTITUIDA"


def test_alertas_nbs_e_tabelas():
    assert leitura.alerta_nbs({"nbs": ""}) == "Nota sem código NBS"
    assert "não existe" in leitura.alerta_nbs({"nbs": "123456789"})
    assert leitura.alerta_nbs({"nbs": "101011100"}) == ""
    assert leitura.descricao_ctribnac("010101").startswith("Análise e desenvolvimento")


def test_xml_com_doctype_recusado():
    with pytest.raises(ValueError):
        leitura.ler_nfse(b'<!DOCTYPE x [<!ENTITY a "b">]><NFSe/>')


# ---------------------------------------------------------------------------
# cliente (ADN simulado)
# ---------------------------------------------------------------------------

class _Resp:
    def __init__(self, status, corpo):
        self.status, self._b = status, json.dumps(corpo).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _cliente_fake(monkeypatch, respostas: dict):
    """respostas: {nsu: (status, corpo)}; registra as URLs pedidas."""
    pedidas = []

    def urlopen(req, context=None, timeout=None):
        url = req.full_url
        pedidas.append(url)
        nsu = int(url.split("/DFe/")[1].split("?")[0])
        status, corpo = respostas.get(nsu, (404, {"Erros": [{"Codigo": "E2220", "Descricao": "nada"}]}))
        if status >= 400:
            raise cliente.urllib.error.HTTPError(url, status, "x", {}, io.BytesIO(json.dumps(corpo).encode()))
        return _Resp(status, corpo)

    monkeypatch.setattr(cliente.urllib.request, "urlopen", urlopen)
    cli = cliente.ClienteADN(b"", "", "producaorestrita")
    cli._ctx = object()
    return cli, pedidas


def test_distribuir_lote_e_procuracao(monkeypatch):
    cli, pedidas = _cliente_fake(monkeypatch, {1: (200, {"StatusProcessamento": "DOCUMENTOS_LOCALIZADOS",
                                                         "TipoConsulta": "Procuracao",
                                                         "LoteDFe": [_item(1, CH1, "NFSE", _nfse(CH1, "1", EMPRESA, OUTRA))]})})
    r = cli.distribuir(1, EMPRESA)
    assert r["tipo_consulta"] == "Procuracao" and r["docs"][0]["chave"] == CH1
    assert r["docs"][0]["xml"].startswith(b"<?xml")
    assert "cnpjConsulta=" + EMPRESA in pedidas[0] and "lote=true" in pedidas[0]
    assert cli.distribuir(2, EMPRESA)["docs"] == []  # E2220 = acabou


def test_sem_procuracao_vira_erro_claro(monkeypatch):
    cli, _ = _cliente_fake(monkeypatch, {1: (400, {"Erros": [{"Codigo": "E2245", "Descricao": "Não há procuração"}]})})
    with pytest.raises(cliente.ErroADN) as e:
        cli.distribuir(1, EMPRESA)
    assert e.value.codigo == "E2245" and "procuração" in str(e.value)


def test_certificado_vira_pem_temporario_e_e_apagado(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ESCRITORIO TESTE:11222333000181")])
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(1).not_valid_before(dt.datetime(2026, 1, 1)).not_valid_after(dt.datetime(2027, 1, 1))
            .sign(chave, hashes.SHA256()))
    pfx = pkcs12.serialize_key_and_certificates(b"t", chave, cert, None,
                                                serialization.BestAvailableEncryption(b"segredo"))
    with cliente.ClienteADN(pfx, "segredo", "producaorestrita") as cli:
        pem = cli._pem
        assert cli.titular.startswith("ESCRITORIO TESTE")
        import os
        assert os.path.exists(pem) and oct(os.stat(pem).st_mode)[-3:] == "600"
    assert not os.path.exists(pem)
    with pytest.raises(cliente.ErroADN):
        cliente.ClienteADN(pfx, "errada").__enter__()


# ---------------------------------------------------------------------------
# relatórios (sem banco)
# ---------------------------------------------------------------------------

def _linha(chave, papel, nbs="101011100", ctrib="010101", situacao="NORMAL", valor=1000):
    return {"cnpj_empresa": EMPRESA, "chave": chave, "papel": papel, "numero": chave[:2], "dh_emissao": "2026-10-15",
            "prestador_nome": "P", "prestador_doc": EMPRESA, "tomador_nome": "T", "tomador_doc": OUTRA,
            "ctribnac": ctrib, "nbs": nbs, "descricao": "x", "valor_servico": valor, "valor_iss": valor * 0.05,
            "op_simples": "3", "reg_especial": "0", "municipio": "Goiânia", "situacao": situacao, "eventos": ""}


def test_excel_totais_e_alertas():
    from openpyxl import load_workbook
    notas = [_linha("a" * 50, "EMITIDA"), _linha("b" * 50, "EMITIDA", nbs="101011200"),
             _linha("c" * 50, "RECEBIDA", nbs=""), _linha("d" * 50, "EMITIDA", situacao="CANCELADA")]
    wb = load_workbook(io.BytesIO(relatorios.montar_excel(notas, {EMPRESA: {"codigo": "21", "razao_social": "ABC"}},
                                                          "10/2026")))
    assert wb.sheetnames == ["Notas", "Totais por empresa", "Por NBS", "Por cTribNac", "Por regime", "Alertas NBS"]
    tot = list(wb["Totais por empresa"].iter_rows(values_only=True))[1]
    assert tot[:4] == ("21", "ABC", EMPRESA, 2) and tot[4] == 2000 and tot[6] == 1 and tot[9] == 1
    alertas = [r[-1] for r in list(wb["Alertas NBS"].iter_rows(values_only=True))[1:]]
    assert "Nota sem código NBS" in alertas and sum("NBS diferente" in a for a in alertas) == 2


def test_zip_em_pastas():
    notas = [_linha(CH1, "EMITIDA"), _linha(CH2, "RECEBIDA")]
    arqs = {(EMPRESA, CH1): (b"<x/>", b"%PDF"), (EMPRESA, CH2): (b"<y/>", None)}
    z = zipfile.ZipFile(io.BytesIO(relatorios.montar_zip(notas, arqs, {EMPRESA: {"codigo": "21", "razao_social": "ABC"}},
                                                         "10/2026")))
    nomes = sorted(z.namelist())
    assert nomes == [f"21-/102026/EMITIDAS/11_{CH1}.pdf", f"21-/102026/EMITIDAS/11_{CH1}.xml",
                     f"21-/102026/RECEBIDAS/22_{CH2}.xml"]


def test_zip_so_emitidas_ou_so_recebidas_direto_na_competencia():
    notas = [_linha(CH1, "EMITIDA"), _linha(CH3, "EMITIDA")]
    arqs = {(EMPRESA, CH1): (b"<x/>", b"%PDF"), (EMPRESA, CH3): (b"<z/>", b"%PDF")}
    z = zipfile.ZipFile(io.BytesIO(relatorios.montar_zip(notas, arqs, {EMPRESA: {"codigo": "21"}}, "10/2026",
                                                         separar_por_tipo=False)))
    assert sorted(z.namelist()) == [f"21-/102026/11_{CH1}.pdf", f"21-/102026/11_{CH1}.xml",
                                    f"21-/102026/33_{CH3}.pdf", f"21-/102026/33_{CH3}.xml"]


# ---------------------------------------------------------------------------
# banco + sincronização (Postgres de teste)
# ---------------------------------------------------------------------------

@pytest.fixture
def banco_nfse(_schema):
    import auth
    from rpa.nfse_adn import banco
    banco.garantir_schema()
    with auth.conectar() as conn:
        conn.execute("TRUNCATE nfse_empresas, nfse_cursor, nfse_docs, nfse_eventos, nfse_sync")
        conn.execute("DELETE FROM rpa_credenciais WHERE sistema = %s", (banco.SISTEMA_CERTIFICADO,))
        conn.execute("TRUNCATE escritorios RESTART IDENTITY CASCADE")
        conn.commit()
    auth.criar_escritorio("Escritório A", "esc-a")
    return banco


def test_sincroniza_por_nsu_eventos_e_resumo(banco_nfse, monkeypatch):
    banco = banco_nfse
    banco.salvar_empresas("esc-a", [{"cnpj": "11.222.333/0001-81", "codigo": "21", "razao_social": "ABC"},
                                    {"cnpj": "123", "codigo": "x"}])
    assert [e["cnpj"] for e in banco.listar_empresas("esc-a")] == [EMPRESA]

    lotes = {
        1: (200, {"TipoConsulta": "Procuracao", "LoteDFe": [
            _item(1, CH1, "NFSE", _nfse(CH1, "1", EMPRESA, OUTRA, valor="1000.00")),
            _item(2, CH2, "NFSE", _nfse(CH2, "2", OUTRA, EMPRESA, valor="300.00")),
        ]}),
        3: (200, {"LoteDFe": [
            _item(3, CH3, "NFSE", _nfse(CH3, "3", EMPRESA, OUTRA, valor="500.00")),
            _item(4, CH3, "EVENTO", _evento(CH3, "101101")),
        ]}),
    }
    cli, pedidas = _cliente_fake(monkeypatch, lotes)
    logs = []
    assert banco.sincronizar_empresa(cli, "esc-a", EMPRESA, logs.append) == 4
    assert banco.listar_empresas("esc-a")[0]["ult_nsu"] == 4
    assert banco.listar_empresas("esc-a")[0]["tipo_consulta"] == "Procuracao"

    notas = {n["chave"]: n for n in banco.notas("esc-a", "10/2026")}
    assert notas[CH1]["papel"] == "EMITIDA" and notas[CH2]["papel"] == "RECEBIDA"
    assert notas[CH3]["situacao"] == "CANCELADA" and "Cancelamento" in notas[CH3]["eventos"]

    r = banco.resumo_por_cnpj("esc-a", ["11.222.333/0001-81"], "10/2026")[EMPRESA]
    assert (r["emitidas"], r["valor_emitidas"], r["recebidas"], r["valor_recebidas"], r["canceladas"]) == (1, 1000.0, 1, 300.0, 1)

    # rodada seguinte começa do NSU 5 (nada novo)
    pedidas.clear()
    assert banco.sincronizar_empresa(cli, "esc-a", EMPRESA, logs.append) == 0
    assert "/DFe/5?" in pedidas[0]


def test_erro_da_empresa_fica_registrado(banco_nfse, monkeypatch):
    banco = banco_nfse
    banco.salvar_empresas("esc-a", [{"cnpj": EMPRESA, "codigo": "21", "razao_social": "ABC"}])
    cli, _ = _cliente_fake(monkeypatch, {1: (400, {"Erros": [{"Codigo": "E2245", "Descricao": "sem procuração"}]})})
    assert banco.sincronizar_empresa(cli, "esc-a", EMPRESA, lambda _: None) == 0
    assert "E2245" in banco.listar_empresas("esc-a")[0]["ultimo_erro"]


def test_sincronizacao_sem_certificado_avisa(banco_nfse):
    banco = banco_nfse
    with pytest.raises(cliente.ErroADN) as e:
        banco.sincronizar("esc-a")
    assert "certificado" in str(e.value).lower()


def test_sincronizar_busca_clientes_do_hub_e_separa_sem_procuracao(banco_nfse, monkeypatch):
    """Clicar em Sincronizar com o certificado cadastrado testa todos os
    clientes do Hub com CNPJ: quem tem procuração baixa, quem não tem fica
    como 'sem procuração'. Empresa removida não volta."""
    import clientes
    from rpa import core as rpa_core
    banco = banco_nfse
    clientes.garantir_schema()
    clientes.criar_cliente("esc-a", "Padaria Alfa", "21", "11.222.333/0001-81")
    clientes.criar_cliente("esc-a", "Mercado Beta", "40", OUTRA)
    clientes.criar_cliente("esc-a", "Sem CNPJ", "50")
    monkeypatch.setattr(rpa_core, "obter_credencial_certificado",
                        lambda *_: {"pfx_bytes": b"x", "senha": "s", "cnpj": "00"})
    monkeypatch.setattr(banco, "gerar_pdfs_pendentes", lambda *a, **k: 0)

    class _Cli:
        titular = "ESCRITORIO"

        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def distribuir(self, nsu, cnpj):
            if cnpj == OUTRA:
                raise cliente.ErroADN("E2245", "sem procuração")
            if nsu == 1:
                return {"docs": [{"nsu": 1, "chave": CH1, "tipo": "NFSE", "xml": _nfse(CH1, "1", EMPRESA, OUTRA)}],
                        "tipo_consulta": "Procuracao"}
            return {"docs": [], "tipo_consulta": ""}

    monkeypatch.setattr(banco, "ClienteADN", _Cli)
    logs = []
    r = banco.sincronizar("esc-a", log_fn=logs.append)
    assert (r["novos"], r["erros"], r["sem_procuracao"]) == (1, 0, 1)
    emp = {e["cnpj"]: e for e in banco.listar_empresas("esc-a")}
    assert set(emp) == {EMPRESA, OUTRA}
    assert (emp[EMPRESA]["codigo"], emp[EMPRESA]["razao_social"]) == ("21", "Padaria Alfa")
    assert emp[OUTRA]["ultimo_erro"].startswith("E2245") and "   ⛔ sem procuração" in logs

    banco.remover_empresa("esc-a", OUTRA)
    banco.sincronizar("esc-a", log_fn=logs.append)
    assert [e["cnpj"] for e in banco.listar_empresas("esc-a")] == [EMPRESA]
    # enviar na planilha devolve
    banco.salvar_empresas("esc-a", [{"cnpj": OUTRA, "codigo": "40", "razao_social": "Mercado Beta"}])
    assert len(banco.listar_empresas("esc-a")) == 2


def test_sincronizacao_automatica_a_cada_15_minutos(banco_nfse, monkeypatch):
    import auth
    from rpa import core as rpa_core
    banco = banco_nfse
    monkeypatch.setattr(rpa_core, "tem_credencial", lambda esc, sis: esc == "esc-a")
    rodou = []
    monkeypatch.setattr(banco, "sincronizar", lambda esc, cnpjs, log_fn: rodou.append(esc) or
                        {"novos": 0, "erros": 0, "sem_procuracao": 0, "pdfs": 0})

    # sem a primeira sincronização (manual), nada roda sozinho
    assert banco.sincronizar_automaticos() == 0 and banco.proxima_automatica("esc-a") is None

    assert banco.iniciar_sincronizacao("esc-a", "dp_user", em_segundo_plano=False)
    assert rodou == ["esc-a"] and banco.situacao_sync("esc-a")["status"] == "CONCLUIDO"
    assert banco.sincronizar_automaticos() == 0  # ainda não deu 15 minutos

    with auth.conectar() as conn:
        conn.execute("UPDATE nfse_sync SET iniciado_em = now() - interval '16 minutes'")
        conn.commit()
    assert banco.sincronizar_automaticos() == 1 and rodou == ["esc-a", "esc-a"]
    s = banco.situacao_sync("esc-a")
    assert s["pedido_por"] == banco.USUARIO_AUTO and s["status"] == "CONCLUIDO"

    # rodando agora: não começa outra
    with auth.conectar() as conn:
        conn.execute("UPDATE nfse_sync SET status = 'RODANDO', iniciado_em = now() - interval '20 minutes', "
                     "atualizado_em = now()")
        conn.commit()
    assert banco.sincronizar_automaticos() == 0


def test_regime_sn_normal_hibrido_r_normal():
    r = leitura.regime
    assert r({"op_simples": "1"}) == "R Normal"
    assert r({"op_simples": "2"}) == "SN MEI"
    assert r({"op_simples": "3", "reg_ap_ibscbs": ""}) == "SN Normal"
    assert r({"op_simples": "3", "reg_ap_ibscbs": "1"}) == "SN Normal"
    assert r({"op_simples": "3", "reg_ap_ibscbs": "3"}) == "SN Híbrido"
    assert r({"op_simples": "3", "reg_ap_ibscbs": "2"}) == "SN Sublimite"
    assert r({"op_simples": ""}) == "Não informado"
    xml = _nfse(CH1, "1", EMPRESA, OUTRA).replace(b"<opSimpNac>3</opSimpNac>",
                                                   b"<opSimpNac>3</opSimpNac><regApIBSCBSSN>3</regApIBSCBSSN>")
    assert r(leitura.ler_nfse(xml, EMPRESA)) == "SN Híbrido"


def test_regime_gravado_e_preenchido_nas_notas_antigas(banco_nfse, monkeypatch):
    import auth
    banco = banco_nfse
    xml = _nfse(CH1, "1", EMPRESA, OUTRA).replace(b"<opSimpNac>3</opSimpNac>",
                                                   b"<opSimpNac>3</opSimpNac><regApIBSCBSSN>3</regApIBSCBSSN>")
    cli, _ = _cliente_fake(monkeypatch, {1: (200, {"LoteDFe": [_item(1, CH1, "NFSE", xml)]})})
    banco.salvar_empresas("esc-a", [{"cnpj": EMPRESA, "codigo": "21"}])
    banco.sincronizar_empresa(cli, "esc-a", EMPRESA, lambda _: None)
    assert leitura.regime(banco.notas("esc-a", "10/2026")[0]) == "SN Híbrido"
    with auth.conectar() as conn:  # nota gravada antes da coluna existir
        conn.execute("UPDATE nfse_docs SET reg_ap_ibscbs = NULL")
        conn.commit()
    banco.garantir_schema()
    assert banco.notas("esc-a", "10/2026")[0]["reg_ap_ibscbs"] == "3"


def test_escritorio_bloqueado_nao_sincroniza_sozinho(banco_nfse, monkeypatch):
    import auth
    import financeiro
    from rpa import core as rpa_core
    banco = banco_nfse
    financeiro.garantir_schema()
    monkeypatch.setattr(rpa_core, "tem_credencial", lambda esc, sis: True)
    with auth.conectar() as conn:
        conn.execute("INSERT INTO nfse_sync (escritorio_id, status, iniciado_em, atualizado_em) "
                     "VALUES ('esc-a', 'CONCLUIDO', now() - interval '1 hour', now() - interval '1 hour')")
        conn.commit()
    assert banco.escritorios_para_sincronizar() == ["esc-a"]
    financeiro.definir_bloqueio("esc-a", True)
    assert banco.escritorios_para_sincronizar() == []


# ---------------------------------------------------------------------------
# IR e INSS retidos (1.1)
# ---------------------------------------------------------------------------

_TRIB_FED = (b"<valores><vServPrest><vServ>1500.00</vServ></vServPrest>"
             b"<trib><tribFed><vRetCP>165.00</vRetCP><vRetIRRF>22.50</vRetIRRF></tribFed></trib></valores>")


def _nfse_com_retencao() -> bytes:
    return _nfse(CH1, "1", EMPRESA, OUTRA).replace(
        b"<valores><vServPrest><vServ>1500.00</vServ></vServPrest></valores>", _TRIB_FED)


def test_ler_ir_e_inss_retidos():
    n = leitura.ler_nfse(_nfse_com_retencao(), EMPRESA)
    assert n["valor_ir"] == 22.5 and n["valor_inss"] == 165.0
    sem = leitura.ler_nfse(_nfse(CH2, "2", EMPRESA, OUTRA), EMPRESA)
    assert sem["valor_ir"] == 0.0 and sem["valor_inss"] == 0.0


def test_versao_e_novidades_batem():
    import tela_nfse_adn as t
    assert t.NOVIDADES[0][0] == t.VERSAO
    versoes = [tuple(int(x) for x in v.split(".")) for v, _, _ in t.NOVIDADES]
    assert versoes == sorted(versoes, reverse=True)


def test_ir_e_inss_gravados_e_preenchidos_nas_notas_antigas(banco_nfse, monkeypatch):
    import auth
    banco = banco_nfse
    cli, _ = _cliente_fake(monkeypatch, {1: (200, {"LoteDFe": [_item(1, CH1, "NFSE", _nfse_com_retencao())]})})
    banco.salvar_empresas("esc-a", [{"cnpj": EMPRESA, "codigo": "21"}])
    banco.sincronizar_empresa(cli, "esc-a", EMPRESA, lambda _: None)
    n = banco.notas("esc-a", "10/2026")[0]
    assert float(n["valor_ir"]) == 22.5 and float(n["valor_inss"]) == 165.0
    with auth.conectar() as conn:  # nota gravada antes das colunas existirem
        conn.execute("UPDATE nfse_docs SET valor_ir = NULL, valor_inss = NULL")
        conn.commit()
    banco.garantir_schema()
    n = banco.notas("esc-a", "10/2026")[0]
    assert float(n["valor_ir"]) == 22.5 and float(n["valor_inss"]) == 165.0
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(relatorios.montar_excel([n], {EMPRESA: {"codigo": "21"}}, "10/2026"))).active
    cab = [c.value for c in ws[1]]
    assert ws.cell(2, cab.index("IR retido") + 1).value == 22.5
    assert ws.cell(2, cab.index("INSS retido") + 1).value == 165.0
