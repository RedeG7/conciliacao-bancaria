#!/usr/bin/env python3
"""Troca o título e o ícone FIXOS da página do Streamlit pelos do Hub.

Ao abrir ou atualizar (F5) qualquer página do Hub, o navegador mostra o
index.html estático do pacote streamlit ("Streamlit" + ícone do Streamlit)
até o app carregar e o st.set_page_config aplicar "HubApp". Rodado no
build da imagem (Dockerfile), depois do pip install: a aba mostra "HubApp"
com o ícone do Hub desde o primeiro instante.
"""

import re
import shutil
import sys
from pathlib import Path

import streamlit

TITULO = "HubApp"
ICONE = Path(__file__).resolve().parent / "attended_worker" / "icon_hub.png"


def main() -> int:
    static = Path(streamlit.__file__).resolve().parent / "static"
    index = static / "index.html"
    html = index.read_text(encoding="utf-8")
    novo, n = re.subn(r"<title>.*?</title>", f"<title>{TITULO}</title>", html, count=1, flags=re.S)
    if n == 0:
        print(f"[marcar_streamlit] <title> não encontrado em {index}", file=sys.stderr)
        return 1
    index.write_text(novo, encoding="utf-8")
    if ICONE.exists():
        shutil.copyfile(ICONE, static / "favicon.png")
    print(f"[marcar_streamlit] {index}: título '{TITULO}'" + (" + ícone do Hub" if ICONE.exists() else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
