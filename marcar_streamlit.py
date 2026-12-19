#!/usr/bin/env python3
"""Troca o título, o ícone e os textos FIXOS da página do Streamlit pelos do Hub.

O index.html estático do pacote streamlit é o que o navegador mostra até o
app carregar, e é também o que o Google e as visões de IA leem (eles não
rodam o app): por padrão o título é "Streamlit" e o texto é o aviso em
inglês "You need to enable JavaScript...". Rodado no build da imagem
(Dockerfile), depois do pip install, deixa:
- título "Hub RedeG7" e o ícone do Hub desde o primeiro instante;
- idioma pt-BR, descrição e cartão de compartilhamento (Open Graph);
- no lugar do aviso em inglês, um texto em português dizendo o que é o Hub.
"""

import html
import re
import shutil
import sys
from pathlib import Path

import streamlit

TITULO = "Hub RedeG7"
URL = "https://hub.redeg7.com/"
DESCRICAO = ("Hub RedeG7: sistema da RedeG7 para escritórios de contabilidade. Gestão de obrigações, "
             "conciliação bancária, admissões, societário, RH e atendimento em um só lugar. "
             "Acesso restrito a clientes, com usuário e senha.")
TEXTO = [
    "Hub RedeG7 é o sistema da RedeG7 Soluções em TI para escritórios de contabilidade.",
    "Reúne a gestão de obrigações e entregas, a conciliação bancária, admissões, societário, RH, "
    "financeiro e o atendimento por WhatsApp em um só lugar.",
    "O acesso é restrito a clientes da RedeG7, com usuário e senha. Para usar, ative o JavaScript "
    "do navegador.",
]
ICONE = Path(__file__).resolve().parent / "attended_worker" / "icon_hub.png"


def marcar(pagina: str) -> str:
    """Aplica as trocas no index.html; ValueError se o layout do Streamlit mudou."""
    d = html.escape(DESCRICAO, quote=True)
    cab = (f"<title>{html.escape(TITULO)}</title>\n"
           f'    <meta name="description" content="{d}" />\n'
           f'    <link rel="canonical" href="{URL}" />\n'
           f'    <meta property="og:type" content="website" />\n'
           f'    <meta property="og:site_name" content="{html.escape(TITULO)}" />\n'
           f'    <meta property="og:title" content="{html.escape(TITULO)}" />\n'
           f'    <meta property="og:description" content="{d}" />\n'
           f'    <meta property="og:url" content="{URL}" />\n'
           f'    <meta property="og:image" content="{URL}favicon.png" />\n'
           f'    <meta property="og:locale" content="pt_BR" />')
    trocas = [
        (r"<html lang=\"[^\"]*\">", '<html lang="pt-BR">'),
        (r"<title>.*?</title>", cab),
        (r"<noscript>.*?</noscript>",
         "<noscript>\n      <h1>" + html.escape(TITULO) + "</h1>\n"
         + "".join(f"      <p>{html.escape(p)}</p>\n" for p in TEXTO) + "    </noscript>"),
    ]
    for padrao, novo in trocas:
        pagina, n = re.subn(padrao, lambda _m, t=novo: t, pagina, count=1, flags=re.S)
        if n == 0:
            raise ValueError(f"não achei {padrao!r} no index.html do Streamlit")
    return pagina


def main() -> int:
    static = Path(streamlit.__file__).resolve().parent / "static"
    index = static / "index.html"
    try:
        novo = marcar(index.read_text(encoding="utf-8"))
    except ValueError as e:
        print(f"[marcar_streamlit] {index}: {e}", file=sys.stderr)
        return 1
    index.write_text(novo, encoding="utf-8")
    if ICONE.exists():
        shutil.copyfile(ICONE, static / "favicon.png")
    print(f"[marcar_streamlit] {index}: título '{TITULO}', descrição e texto em português"
          + (" + ícone do Hub" if ICONE.exists() else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
