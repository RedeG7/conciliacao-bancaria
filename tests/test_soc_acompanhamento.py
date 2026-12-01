"""Acompanhamento automático da JUCEG: classificação, leitura de e-mail,
fila do portal (certificado) e o robô do worker (rpa/juceg/tarefa.py)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from email.message import EmailMessage

import pytest

import soc_acompanhamento as ac
import societario as so
from rpa.juceg import tarefa


# ---------------------------------------------------------------- texto


@pytest.mark.parametrize("texto,esperado", [
    ("Seu processo GOP2610849746 está em exigência. Acesse o portal.", ac.EXIGENCIA),
    ("O processo foi INDEFERIDO pela junta.", ac.INDEFERIDO),
    ("Processo deferido e registrado na Junta.", ac.DEFERIDO),
    ("Situação: Em análise", ac.EM_ANALISE),
    ("Aguardando análise do vogal", ac.EM_ANALISE),
    ("O protocolo foi cancelado a pedido do usuário.", ac.CANCELADO),
    ("Bem-vindo ao portal", ac.SEM_MUDANCA),
    ("CNPJ gerado com sucesso: 12.345.678/0001-90", ac.DEFERIDO),
])
def test_classificar(texto, esperado):
    assert ac.classificar(texto) == esperado


def test_ordem_das_regras():
    assert ac.classificar("Em análise. Aguardando cumprimento de exigência.") == ac.EXIGENCIA
    assert ac.classificar("Processo indeferido") == ac.INDEFERIDO  # não cai em "deferido"


def test_resumo_e_protocolos_no_texto():
    texto = "Olá.\nSeu processo GOP 2610-849746 está em exigência. Veja o motivo."
    assert ac.resumo(texto, ac.EXIGENCIA).startswith("Seu processo GOP 2610-849746 está em exigência")
    assert ac.protocolos_no_texto(texto, {"GOP2610849746": 7, "GOP999": 8, "ABC": 9}) == [7]


def test_html_da_mensagem():
    msg = EmailMessage()
    msg.set_content("<p>Processo <b>deferido</b></p><style>x{}</style>", subtype="html")
    assert ac.texto_da_mensagem(msg) == "Processo deferido"


def test_deve_ler_hoje():
    agora = datetime(2026, 12, 1, 8, 0, tzinfo=so.FUSO)
    assert ac.deve_ler_hoje({"email_ativo": True, "hora": 7}, agora)
    assert not ac.deve_ler_hoje({"email_ativo": True, "hora": 9}, agora)
    assert not ac.deve_ler_hoje({"email_ativo": False, "hora": 7}, agora)
    assert not ac.deve_ler_hoje({"email_ativo": True, "hora": 7, "ultima_leitura": agora - timedelta(hours=1)}, agora)


def test_deve_consultar_portal():
    agora = datetime(2026, 12, 1, 8, 0, tzinfo=so.FUSO)
    ontem = agora - timedelta(days=1)
    assert tarefa.deve_consultar({"portal_ativo": True, "portal_hora": 7, "portal_ultima": ontem}, agora)
    assert not tarefa.deve_consultar({"portal_ativo": True, "portal_hora": 7, "portal_ultima": agora}, agora)
    assert not tarefa.deve_consultar({"portal_ativo": False, "portal_ultima": ontem}, agora)
    # Testar agora vale mesmo desligado e fora da hora
    assert tarefa.deve_consultar({"portal_ativo": False, "portal_pedido_em": agora, "portal_ultima": ontem}, agora)
    assert not tarefa.deve_consultar({"portal_pedido_em": ontem, "portal_ultima": agora}, agora)


# ---------------------------------------------------------------- robô (página falsa)


class _Pagina:
    """Simula o caminho portal -> gov.br -> certificado -> tela do protocolo."""

    def __init__(self, aceita=True, mostra_botao=True, texto_final=None):
        self.url, self.aceita, self.mostra_botao = "", aceita, mostra_botao
        self.cliques = []
        self.texto_final = texto_final or ("Acompanhamento da solicitação GOP2610849746 Situação: em exigência. "
                                           "Documento pendente de assinatura do sócio administrador. " * 2)

    def goto(self, url, **_):
        self.url = "https://sso.acesso.gov.br/login?client_id=portal"

    def evaluate(self, js):
        if "login-certificate" in js:
            if not self.mostra_botao:
                return ""
            self.cliques.append("certificado")
            if self.aceita:
                self.url = "https://www.portaldoempreendedorgoiano.go.gov.br/acompanhar"
            return "Seu certificado digital"
        self.cliques.append("autorizar")
        return ""

    def inner_text(self, *_a, **_k):
        return self.texto_final if "portaldoempreendedor" in self.url else "gov.br"

    def wait_for_timeout(self, _ms):
        pass


def _relogio():
    t = [0.0]

    def agora():
        t[0] += 10
        return t[0]
    return agora


def test_robo_entra_com_certificado_e_le_a_tela():
    pag = _Pagina()
    texto = tarefa.ler_protocolo(pag, "GOP2610849746", relogio=_relogio(), esperar=lambda ms: None)
    assert "em exigência" in texto and pag.cliques == ["certificado"]


def test_robo_preso_no_govbr():
    with pytest.raises(tarefa.ErroLogin, match="não aceitou"):
        tarefa.ler_protocolo(_Pagina(aceita=False), "GOP2610849746", relogio=_relogio(), esperar=lambda ms: None)
    with pytest.raises(tarefa.ErroLogin, match="não mostrou"):
        tarefa.ler_protocolo(_Pagina(mostra_botao=False), "GOP1", relogio=_relogio(), esperar=lambda ms: None)


def test_robo_protocolo_inexistente():
    pag = _Pagina(texto_final="Não foi possível encontrar a solicitação.")
    with pytest.raises(RuntimeError, match="não encontrou"):
        tarefa.ler_protocolo(pag, "GOP1", relogio=_relogio(), esperar=lambda ms: None)


# ---------------------------------------------------------------- banco


@pytest.fixture
def banco(db):
    import auth
    so.garantir_schema()
    ac.garantir_schema()
    with auth.conectar() as conn:
        conn.execute("TRUNCATE soc_acomp_fila, soc_acomp_eventos, soc_acomp_config, soc_empresas, soc_revisoes, "
                     "soc_lembretes, soc_anexos, soc_checklist, soc_andamentos, soc_licencas, soc_processos, "
                     "soc_sequencia, soc_config RESTART IDENTITY CASCADE")
        conn.execute("DELETE FROM rpa_credenciais WHERE sistema = %s", (ac.SISTEMA_CERTIFICADO,))
        conn.commit()
    return True


def _protocolado(esc, protocolo="GOP2610849746", empresa="Metal Fênix LTDA"):
    p = so.criar_processo(esc, "dp_admin", "alteracao", empresa)
    so.registrar_andamento(esc, p["id"], "dp_admin", "Protocolado", etapa=so.PROTOCOLADO, protocolo=protocolo)
    return p["id"]


def test_leitura_muda_etapa_so_quando_a_situacao_muda(banco):
    from conftest import ESC_A, ESC_B
    pid = _protocolado(ESC_A)
    r = ac.registrar_leitura(ESC_A, pid, ac.FONTE_PORTAL, "Situação: em análise", chave="1")
    assert r == {"situacao": ac.EM_ANALISE, "novo": True, "andamento": True, "etapa": so.EM_ANALISE}
    r = ac.registrar_leitura(ESC_A, pid, ac.FONTE_PORTAL, "Situação: em análise", chave="2")
    assert r["novo"] and not r["andamento"]  # mesma situação: não enche a linha do tempo
    r = ac.registrar_leitura(ESC_A, pid, ac.FONTE_PORTAL, "Situação: em análise", chave="2")
    assert not r["novo"]
    r = ac.registrar_leitura(ESC_A, pid, ac.FONTE_EMAIL, "Processo em exigência.", chave="m1")
    assert r["andamento"] and r["etapa"] == so.EM_EXIGENCIA
    d = so.obter_processo(ESC_A, pid)
    assert d["etapa"] == so.EM_EXIGENCIA and d["andamentos"][-1]["titulo"] == "JUCEG: em exigência"
    ac.registrar_leitura(ESC_A, pid, ac.FONTE_PORTAL, "Processo deferido.", chave="3")
    assert so.obter_processo(ESC_A, pid)["etapa"] == so.CONCLUIDO
    r = ac.registrar_leitura(ESC_A, pid, ac.FONTE_PORTAL, "Em exigência", chave="4")
    assert not r["andamento"]  # encerrado não é mexido
    with pytest.raises(ValueError):
        ac.registrar_leitura(ESC_B, pid, ac.FONTE_PORTAL, "Em análise")
    assert {e["processo_id"] for e in ac.listar_eventos(ESC_A)} == {pid}
    assert ac.ultimas_leituras(ESC_A)[pid]["situacao"] == ac.EXIGENCIA


def test_fila_do_portal(banco):
    import auth
    from conftest import ESC_A
    pid = _protocolado(ESC_A)
    assert [p["id"] for p in tarefa._protocolos(ESC_A)] == [pid]
    tarefa._enfileirar(ESC_A, pid, "GOP2610849746 Situação: em exigência")
    assert ac.processar_fila() == 1
    assert ac.processar_fila() == 0
    assert so.obter_processo(ESC_A, pid)["etapa"] == so.EM_EXIGENCIA
    with auth.conectar() as conn:
        assert conn.execute("SELECT count(*) AS n FROM soc_acomp_fila WHERE processado_em IS NULL").fetchone()["n"] == 0


def _pfx(senha=b"1234", dias=365):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ESCRITORIO TESTE LTDA:11222333000181")])
    agora = datetime.utcnow()
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - timedelta(days=400))
            .not_valid_after(agora + timedelta(days=dias)).sign(chave, hashes.SHA256()))
    return pkcs12.serialize_key_and_certificates(b"cert", chave, cert, None,
                                                 serialization.BestAvailableEncryption(senha))


def test_certificado_e_pedido_de_consulta(banco):
    from conftest import ESC_A
    from rpa import core as rpa_core
    with pytest.raises(ValueError, match="Cadastre o certificado"):
        ac.salvar_config_portal(ESC_A, "dp_admin", ativo=True)
    with pytest.raises(ValueError, match="Senha do certificado"):
        ac.salvar_certificado(ESC_A, "dp_admin", _pfx(), "errada")
    with pytest.raises(ValueError, match="vencido"):
        ac.salvar_certificado(ESC_A, "dp_admin", _pfx(dias=-1), "1234")
    info = ac.salvar_certificado(ESC_A, "dp_admin", _pfx(), "1234")
    assert info["titular"].startswith("ESCRITORIO TESTE")
    assert ac.certificado_salvo(ESC_A)["titular"].startswith("ESCRITORIO TESTE")
    assert rpa_core.obter_credencial_certificado(ESC_A, tarefa.SISTEMA_CERTIFICADO)["senha"] == "1234"

    agora = datetime.now(so.FUSO)
    assert tarefa.escritorios_a_consultar(agora) == []
    ac.pedir_consulta_portal(ESC_A)
    assert tarefa.escritorios_a_consultar(agora + timedelta(seconds=5)) == [ESC_A]
    tarefa._marcar_inicio(ESC_A)
    assert tarefa.escritorios_a_consultar(agora + timedelta(seconds=5)) == []
    tarefa._gravar_fim(ESC_A, "1 de 1 protocolo(s) lido(s) no portal.", "", "texto", b"PNG")
    cfg = ac.obter_config(ESC_A)
    assert cfg["portal_resultado"].startswith("1 de 1") and cfg["tem_print"] and ac.print_do_portal(ESC_A) == b"PNG"

    ac.salvar_config_portal(ESC_A, "dp_admin", ativo=True, hora=7)
    ac.remover_certificado(ESC_A)
    assert ac.certificado_salvo(ESC_A) is None and not ac.obter_config(ESC_A)["portal_ativo"]


class _Caixa:
    def __init__(self, msgs):
        self.msgs, self.desde = msgs, []

    def mensagens(self, desde):
        self.desde.append(desde)
        return self.msgs


def _msg(assunto, corpo, remetente="naoresponda@juceg.go.gov.br", dia=20, mid=None):
    m = EmailMessage()
    m["Subject"], m["From"] = assunto, remetente
    m["Date"] = f"{dia} Nov 2026 10:00:00 -0300"
    if mid:
        m["Message-ID"] = mid
    m.set_content(corpo)
    return m


def test_ler_emails(banco):
    from conftest import ESC_A
    pid = _protocolado(ESC_A)
    pid2 = _protocolado(ESC_A, "GOB2600000001", "Padaria Gama")
    caixa = _Caixa([
        _msg("Processo GOP2610849746", "Seu processo está em exigência.", dia=21, mid="<a@x>"),
        _msg("Processo GOP2610849746", "Seu processo está em análise.", dia=20, mid="<b@x>"),
        _msg("Promoção", "Compre já", remetente="loja@x.com"),
        _msg("Portal Sigfácil", "Processo GOB2600000001 deferido.", mid="<c@x>"),
        _msg("JUCEG", "Protocolo GOX0000000000 em análise."),
    ])
    agora = datetime(2026, 11, 30, 8, 0, tzinfo=so.FUSO)
    r = ac.ler_emails(ESC_A, caixa, agora)
    assert r == {"lidas": 5, "do_registro": 4, "leituras": 3, "andamentos": 3, "sem_processo": 1}
    assert caixa.desde == [date(2026, 10, 31)]
    assert so.obter_processo(ESC_A, pid)["etapa"] == so.EM_EXIGENCIA  # a mais nova vence
    assert so.obter_processo(ESC_A, pid2)["etapa"] == so.CONCLUIDO
    r = ac.ler_emails(ESC_A, caixa, agora + timedelta(days=1))
    assert r["leituras"] == 0 and caixa.desde[-1] == date(2026, 11, 28)


def test_ler_emails_erro_fica_registrado(banco):
    from conftest import ESC_A

    class _Quebrada:
        def mensagens(self, desde):
            raise RuntimeError("Pasta \"X\" não encontrada na caixa de e-mail.")
    with pytest.raises(RuntimeError):
        ac.ler_emails(ESC_A, _Quebrada(), datetime(2026, 11, 30, 8, tzinfo=so.FUSO))
    cfg = ac.obter_config(ESC_A)
    assert "não encontrada" in cfg["ultimo_erro"] and cfg.get("ultima_leitura") is None


def test_config_email(banco):
    from conftest import ESC_A
    with pytest.raises(ValueError):
        ac.salvar_config(ESC_A, "dp_admin", email_ativo=True, imap_host="imap.x", imap_usuario="a@x")
    cfg = ac.salvar_config(ESC_A, "dp_admin", email_ativo=True, imap_host="imap.x", imap_usuario="a@x",
                           senha="s3nha", hora=30)
    assert cfg["senha_salva"] and cfg["hora"] == 23 and "senha_cifrada" not in cfg
    cfg = ac.salvar_config(ESC_A, "dp_admin", email_ativo=True, imap_host="imap.x", imap_usuario="a@x")
    assert cfg["senha_salva"]  # em branco mantém


def test_ler_todos_respeita_a_hora(banco):
    from conftest import ESC_A
    ac.salvar_config(ESC_A, "dp_admin", email_ativo=True, imap_host="imap.x", imap_usuario="a@x", senha="s",
                     hora=9)
    caixa = _Caixa([])
    ac.ler_todos(datetime(2026, 11, 30, 8, tzinfo=so.FUSO), lambda esc: caixa)
    assert caixa.desde == []
    ac.ler_todos(datetime(2026, 11, 30, 9, 5, tzinfo=so.FUSO), lambda esc: caixa)
    assert len(caixa.desde) == 1
    ac.ler_todos(datetime(2026, 11, 30, 15, tzinfo=so.FUSO), lambda esc: caixa)
    assert len(caixa.desde) == 1  # uma vez por dia
