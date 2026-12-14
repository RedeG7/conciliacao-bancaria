#!/usr/bin/env python3
"""Versão automática dos programas do PC (agentes .exe).

Roda no deploy (.github/workflows/deploy.yml), antes de montar os .exe e
antes de montar a imagem do Hub: acrescenta a cada VERSION* o número de
commits que mexeram em attended_worker/ (ex.: VERSION_DOMINIOIA "1.1" vira
"1.1.57"). O .exe leva esse número dentro e o Hub informa o mesmo em
/api/attended-*/versao; ao abrir, o programa vê que o Hub tem número maior e
se atualiza sozinho. Assim qualquer mudança nos agentes chega aos PCs sem
ninguém precisar lembrar de subir a versão à mão (subir o "1.1" para "1.2"
continua valendo, para marcar mudança grande).

Precisa do histórico completo (actions/checkout com fetch-depth: 0): com
clone raso a contagem sai errada e o script para o deploy."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=PASTA.parent, text=True).strip()


def contar() -> int:
    if _git("rev-parse", "--is-shallow-repository") == "true":
        raise SystemExit("carimbar_versoes: clone raso - use actions/checkout com fetch-depth: 0")
    return int(_git("rev-list", "--count", "HEAD", "--", "attended_worker"))


def carimbar(pasta: Path, numero: int) -> dict:
    feitos = {}
    for arq in sorted(pasta.glob("VERSION*")):
        base = ".".join(arq.read_text(encoding="utf-8").strip().split(".")[:2])  # idempotente
        versao = f"{base}.{numero}"
        arq.write_text(versao + "\n", encoding="utf-8")
        feitos[arq.name] = versao
    return feitos


if __name__ == "__main__":
    for nome, versao in carimbar(PASTA, contar()).items():
        print(f"{nome}: {versao}")
    sys.exit(0)
