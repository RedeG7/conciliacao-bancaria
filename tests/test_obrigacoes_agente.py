"""Agente da pasta monitorada (attended_worker/obrigacoes_agente.py) com Hub falso."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "attended_worker"))

import obrigacoes_agente as ag  # noqa: E402


class HubFalso:
    def __init__(self, respostas):
        self.respostas = respostas
        self.enviados = []
        self.resolvidos = {}

    def enviar(self, arq, rel):
        self.enviados.append(rel)
        return self.respostas[arq.name]

    def destinos(self, ids):
        return {str(i): self.resolvidos.get(i) for i in ids}


def test_volta_completa(tmp_path):
    ent, dst = tmp_path / "in", tmp_path / "out"
    (ent / "Fiscal").mkdir(parents=True)
    (ent / "Fiscal" / "das.pdf").write_bytes(b"%PDF-1")
    (ent / "x.pdf").write_bytes(b"%PDF-2")
    (ent / "ruim.pdf").write_bytes(b"%PDF-3")
    (ent / "dup.pdf").write_bytes(b"%PDF-4")
    hub = HubFalso({
        "das.pdf": {"id": 1, "status": "enviado", "status_texto": "Enviado", "destino": r"040 - Alfa\Fiscal\2026\10\DAS.pdf"},
        "x.pdf": {"id": 2, "status": "conferir", "motivo": "sem CNPJ", "destino": None},
        "ruim.pdf": {"recusado": True, "motivo": "não é PDF"},
        "dup.pdf": {"id": 3, "status": "duplicado", "destino": None},
    })
    t = [0.0]
    a = ag.Agente(hub, ent, dst, tmp_path / "estado.json", log=lambda m: None, relogio=lambda: t[0])
    assert a.uma_volta() == 0  # primeira volta só observa (arquivo pode estar sendo gravado)
    assert a.uma_volta() == 4
    assert (dst / "040 - Alfa" / "Fiscal" / "2026" / "10" / "DAS.pdf").exists()
    assert (dst / "dup.pdf").exists()
    assert (ent / "_Erro" / "ruim.pdf").exists()
    assert (ent / "_Conferir" / "[2] x.pdf").exists()
    assert str(Path("Fiscal") / "das.pdf") in hub.enviados
    # conferido no Hub depois: move para o destino
    hub.resolvidos[2] = r"Beta\Pessoal\FGTS.pdf"
    t[0] = 100.0
    a.uma_volta()
    assert (dst / "Beta" / "Pessoal" / "FGTS.pdf").exists()
    assert not (ent / "_Conferir" / "[2] x.pdf").exists()
    assert a.uma_volta() == 0  # _Conferir/_Erro não são reprocessadas


def test_caminho_seguro(tmp_path):
    assert ag.caminho_seguro(tmp_path, r"..\..\a\b.pdf") == tmp_path / "a" / "b.pdf"
    (tmp_path / "f.pdf").write_bytes(b"1")
    assert ag._livre(tmp_path / "f.pdf").name == "f (2).pdf"


def test_avisa_arquivo_que_nao_e_pdf_uma_vez(tmp_path):
    import obrigacoes_agente as ag
    (tmp_path / "ent").mkdir()
    (tmp_path / "ent" / "ferias.jpeg").write_bytes(b"x")
    (tmp_path / "ent" / "~$temp.docx").write_bytes(b"x")
    msgs = []
    a = ag.Agente(None, tmp_path / "ent", tmp_path / "dest", tmp_path / "estado.json", log=msgs.append)
    a.candidatos()
    a.candidatos()
    assert msgs == ["Arquivo ferias.jpeg ignorado: extensão não permitida (só PDF)."]


def test_cor_do_historico():
    import pytest
    pytest.importorskip("tkinter")
    import gui_obrigacoes as g
    assert g.nivel_da_mensagem("Erro no e-mail (SMTP): a.pdf") == "erro"
    assert g.nivel_da_mensagem("Arquivo x.jpeg ignorado: extensão não permitida") == "aviso"
    assert g.nivel_da_mensagem("Enviado e baixado: a.pdf") == "ok"
    assert g.nivel_da_mensagem("Recusado pelo Hub (x): a.pdf -> _Erro") == "erro"
