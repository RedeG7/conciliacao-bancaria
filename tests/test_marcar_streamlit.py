from pathlib import Path

import streamlit

import marcar_streamlit as m


def test_index_do_hub_em_portugues():
    original = (Path(streamlit.__file__).resolve().parent / "static" / "index.html").read_text(encoding="utf-8")
    novo = m.marcar(original)
    assert "<title>Hub RedeG7</title>" in novo
    assert '<html lang="pt-BR">' in novo
    assert 'name="description"' in novo and 'property="og:title"' in novo
    assert "enable JavaScript" not in novo and "Streamlit app can also" not in novo
    assert "escritórios de contabilidade" in novo
