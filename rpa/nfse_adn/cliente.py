"""Cliente da API de Distribuição do ADN (NFS-e Nacional) com mTLS.

Autenticação: certificado ICP-Brasil A1 na conexão TLS. Com o A1 do
escritório, a consulta de outra empresa vai com `cnpjConsulta` e exige
procuração da empresa para o titular do certificado, cadastrada no Portal de
Serviços da Receita Federal - sem ela o ADN responde E2245.

Só biblioteca padrão (urllib + ssl): o .pfx é convertido em PEM num arquivo
temporário (permissão só do dono) enquanto o cliente está aberto e apagado ao
fechar.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import ssl
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

AMBIENTES = {
    "producao": "https://adn.nfse.gov.br/contribuintes",
    "producaorestrita": "https://adn.producaorestrita.nfse.gov.br/contribuintes",
}
TIMEOUT_S = 60

# códigos do manual (item 1.1.2) que significam "não há (mais) documentos"
SEM_DOCUMENTOS = {"E2220", "E2230", "E2240"}

MENSAGENS = {
    "E2210": "Certificado do escritório inválido.",
    "E2211": "Certificado do escritório revogado.",
    "E2212": "Certificado do escritório com erro na cadeia de certificação.",
    "E2213": "Certificado do escritório vencido.",
    "E2214": "Erro ao consultar a lista de revogação do certificado.",
    "E2243": "O CNPJ informado deve ter o mesmo CNPJ base do certificado.",
    "E2245": "Sem procuração desta empresa para o certificado do escritório. A empresa precisa outorgar "
             "procuração ao escritório no Portal de Serviços da Receita Federal (servicos.receitafederal.gov.br).",
    "E2246": "CNPJ da empresa inválido (dígito verificador).",
    "E2247": "CPF inválido (dígito verificador).",
}


class ErroADN(Exception):
    def __init__(self, codigo: str, descricao: str, status: Optional[int] = None):
        self.codigo = codigo
        self.descricao = descricao
        self.status = status
        amigavel = MENSAGENS.get(codigo)
        super().__init__(f"{codigo}: {amigavel or descricao}" if codigo else descricao)


def ambiente_padrao() -> str:
    amb = (os.environ.get("NFSE_ADN_AMBIENTE") or "producao").strip().lower()
    return amb if amb in AMBIENTES else "producao"


def _campo(d: Any, *nomes: str) -> Any:
    """Campo do JSON sem depender de maiúscula/minúscula (LoteDFe/loteDFe)."""
    if not isinstance(d, dict):
        return None
    minus = {k.lower(): v for k, v in d.items()}
    for nome in nomes:
        if nome.lower() in minus:
            return minus[nome.lower()]
    return None


def descompactar(conteudo_b64: str) -> bytes:
    """ArquivoXml do ADN: base64 de um XML compactado em gzip."""
    bruto = base64.b64decode(conteudo_b64)
    return gzip.decompress(bruto) if bruto[:2] == b"\x1f\x8b" else bruto


def _erros(corpo: Any) -> list[tuple[str, str]]:
    saida = []
    for e in (_campo(corpo, "Erros", "erros") or []):
        saida.append((str(_campo(e, "Codigo", "codigo") or ""), str(_campo(e, "Descricao", "descricao") or "")))
    return saida


class ClienteADN:
    """Use com `with ClienteADN(pfx, senha) as cli:` - o PEM temporário é
    apagado ao sair."""

    def __init__(self, pfx: bytes, senha: str, ambiente: Optional[str] = None):
        self.base = AMBIENTES[ambiente or ambiente_padrao()]
        self._pfx, self._senha = pfx, senha
        self._pem: Optional[str] = None
        self._ctx: Optional[ssl.SSLContext] = None
        self.titular = ""

    def __enter__(self) -> "ClienteADN":
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.serialization import pkcs12
        from cryptography.x509.oid import NameOID

        try:
            chave, cert, cadeia = pkcs12.load_key_and_certificates(self._pfx, self._senha.encode("utf-8"))
        except ValueError as exc:
            raise ErroADN("", f"Não consegui abrir o certificado A1 (senha errada ou arquivo inválido): {exc}") from exc
        if chave is None or cert is None:
            raise ErroADN("", "O arquivo .pfx não tem a chave privada do certificado.")
        try:
            self.titular = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
        except Exception:
            self.titular = ""
        fd, self._pem = tempfile.mkstemp(suffix=".pem")
        with os.fdopen(fd, "wb") as f:
            f.write(chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
            f.write(cert.public_bytes(serialization.Encoding.PEM))
            for c in cadeia or []:
                f.write(c.public_bytes(serialization.Encoding.PEM))
        os.chmod(self._pem, 0o600)
        self._ctx = ssl.create_default_context()
        self._ctx.load_cert_chain(self._pem)
        return self

    def __exit__(self, *exc) -> None:
        if self._pem and os.path.exists(self._pem):
            os.remove(self._pem)
        self._pem = None

    def _get(self, caminho: str, params: Optional[dict] = None) -> tuple[int, Any]:
        url = self.base + caminho + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, context=self._ctx, timeout=TIMEOUT_S) as r:
                status, bruto = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, bruto = e.code, e.read()
        except urllib.error.URLError as e:
            raise ErroADN("", f"Sem conexão com o ADN ({self.base}): {e.reason}") from e
        try:
            corpo = json.loads(bruto.decode("utf-8")) if bruto else {}
        except ValueError:
            corpo = {"_texto": bruto[:500].decode("utf-8", "replace")}
        return status, corpo

    def distribuir(self, nsu: int, cnpj_consulta: str = "") -> dict:
        """GET /DFe/{NSU}?lote=true: documentos (NFS-e e eventos) da empresa a
        partir do NSU. Devolve {'docs': [{nsu, chave, tipo, xml}], 'tipo_consulta'}.
        Lista vazia quando não há documentos novos (E2220/E2230)."""
        params = {"lote": "true"}
        if cnpj_consulta:
            params["cnpjConsulta"] = cnpj_consulta
        status, corpo = self._get(f"/DFe/{int(nsu)}", params)
        erros = _erros(corpo)
        if erros and all(c in SEM_DOCUMENTOS for c, _ in erros):
            return {"docs": [], "tipo_consulta": _campo(corpo, "TipoConsulta") or ""}
        if erros:
            raise ErroADN(erros[0][0], erros[0][1], status)
        if status >= 400:
            raise ErroADN("", f"ADN respondeu HTTP {status}: {str(corpo)[:300]}", status)
        docs = []
        for item in (_campo(corpo, "LoteDFe", "loteDFe") or []):
            conteudo = _campo(item, "ArquivoXml", "arquivoXml")
            docs.append({
                "nsu": int(_campo(item, "NSU", "nsu") or 0),
                "chave": str(_campo(item, "ChaveAcesso", "chaveAcesso") or ""),
                "tipo": str(_campo(item, "TipoDocumento", "tipoDocumento") or "").upper(),
                "xml": descompactar(conteudo) if conteudo else b"",
            })
        return {"docs": docs, "tipo_consulta": _campo(corpo, "TipoConsulta") or ""}

    def eventos(self, chave: str) -> list[bytes]:
        """GET /NFSe/{chave}/Eventos: XMLs dos eventos da nota."""
        status, corpo = self._get(f"/NFSe/{chave}/Eventos")
        erros = _erros(corpo)
        if erros and all(c in SEM_DOCUMENTOS for c, _ in erros):
            return []
        if erros:
            raise ErroADN(erros[0][0], erros[0][1], status)
        return [descompactar(c) for item in (_campo(corpo, "LoteDFe", "loteDFe") or [])
                if (c := _campo(item, "ArquivoXml", "arquivoXml"))]
