"""ZIP (XML + PDF em pastas) e Excel de totais do app NFS-e Nacional."""

from __future__ import annotations

import io
import re
import zipfile
from collections import defaultdict

from rpa.nfse_adn import leitura

PAPEL_PASTA = {"EMITIDA": "EMITIDAS", "RECEBIDA": "RECEBIDAS", "INTERMEDIARIO": "INTERMEDIARIO"}
SITUACAO_ROTULO = {"NORMAL": "Normal", "CANCELADA": "Cancelada", "SUBSTITUIDA": "Substituída"}


def _limpo(txt: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', " ", str(txt or "")).strip()[:80]


def pasta_empresa(empresa: dict) -> str:
    """Pasta da empresa no ZIP: código e hífen (ex.: '21-'); sem código, o CNPJ."""
    codigo = _limpo(empresa.get("codigo") or "")
    return f"{codigo}-" if codigo else _limpo(empresa.get("cnpj") or "sem-codigo")


def montar_zip(notas: list[dict], arquivos: dict, empresas: dict, competencia: str,
               separar_por_tipo: bool = True) -> bytes:
    """Emitidas e recebidas juntas (separar_por_tipo=True):
    <código->/<MMAAAA>/EMITIDAS|RECEBIDAS/<número>_<chave>.xml e .pdf.
    Só um tipo (False): direto em <código->/<MMAAAA>/<número>_<chave>.xml
    e .pdf."""
    comp = competencia.replace("/", "")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in notas:
            xml, pdf = arquivos.get((n["cnpj_empresa"], n["chave"]), (None, None))
            if xml is None:
                continue
            emp = empresas.get(n["cnpj_empresa"], {"cnpj": n["cnpj_empresa"]})
            pasta = f"{pasta_empresa(emp)}/{comp}"
            nome = f"{n['numero'] or 'sem-numero'}_{n['chave']}"
            if separar_por_tipo:
                base = f"{pasta}/{PAPEL_PASTA.get(n['papel'], n['papel'])}/{nome}"
                zf.writestr(base + ".xml", xml)
                if pdf:
                    zf.writestr(base + ".pdf", pdf)
            else:
                zf.writestr(f"{pasta}/{nome}.xml", xml)
                if pdf:
                    zf.writestr(f"{pasta}/{nome}.pdf", pdf)
    return buf.getvalue()


def montar_excel(notas: list[dict], empresas: dict, competencia: str) -> bytes:
    """Abas: Notas, Totais por empresa, Por NBS, Por cTribNac, Por regime e
    Alertas NBS (NBS ausente, fora da lista oficial ou diferente para o mesmo
    serviço na mesma empresa)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    def aba(ws, titulo: str, colunas: list, linhas: list) -> None:
        ws.title = titulo
        ws.append(colunas)
        for l in linhas:
            ws.append(l)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F6F43")
            c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, col in enumerate(colunas, start=1):
            maior = max([len(str(col))] + [len(str(l[i - 1])) for l in linhas if l[i - 1] is not None])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, maior + 2), 60)

    def nome_emp(cnpj: str) -> tuple:
        e = empresas.get(cnpj, {})
        return e.get("codigo") or "", e.get("razao_social") or cnpj

    validas = [n for n in notas if n["situacao"] == "NORMAL"]

    # Notas
    aba(wb.active, "Notas",
        ["Código", "Empresa", "CNPJ", "Tipo", "Número", "Emissão", "Competência", "Prestador", "CNPJ/CPF prestador",
         "Tomador", "CNPJ/CPF tomador", "cTribNac", "Serviço (lista nacional)", "NBS", "Descrição do serviço",
         "Valor do serviço", "ISS", "IR retido", "INSS retido", "Regime do prestador", "Município", "Situação", "Eventos", "Alerta NBS", "Chave de acesso"],
        [[*nome_emp(n["cnpj_empresa"]), n["cnpj_empresa"], PAPEL_PASTA.get(n["papel"], n["papel"]).title(),
          n["numero"], (n["dh_emissao"] or "")[:10], competencia, n["prestador_nome"], n["prestador_doc"],
          n["tomador_nome"], n["tomador_doc"], n["ctribnac"], leitura.descricao_ctribnac(n["ctribnac"]), n["nbs"],
          n["descricao"], float(n["valor_servico"] or 0), float(n["valor_iss"] or 0),
          float(n.get("valor_ir") or 0), float(n.get("valor_inss") or 0), leitura.regime(n),
          n["municipio"], SITUACAO_ROTULO.get(n["situacao"], n["situacao"]), n["eventos"] or None,
          leitura.alerta_nbs(n) or None, n["chave"]] for n in notas])

    # Regime da própria empresa: o da nota mais recente que ela emitiu
    regime_emp = {}
    for n in sorted(notas, key=lambda n: n["dh_emissao"] or ""):
        if n["papel"] == "EMITIDA" and n["prestador_doc"] == n["cnpj_empresa"]:
            regime_emp[n["cnpj_empresa"]] = leitura.regime(n)

    # Totais por empresa
    tot = defaultdict(lambda: [0, 0.0, 0.0, 0, 0.0, 0.0, 0])
    for n in notas:
        t = tot[n["cnpj_empresa"]]
        if n["situacao"] != "NORMAL":
            t[6] += 1
            continue
        i = 0 if n["papel"] == "EMITIDA" else 3
        t[i] += 1
        t[i + 1] += float(n["valor_servico"] or 0)
        t[i + 2] += float(n["valor_iss"] or 0)
    aba(wb.create_sheet(), "Totais por empresa",
        ["Código", "Empresa", "CNPJ", "Emitidas", "Valor emitidas", "ISS emitidas", "Recebidas",
         "Valor recebidas", "ISS recebidas", "Canceladas/substituídas", "Regime da empresa"],
        [[*nome_emp(c), c, *t, regime_emp.get(c, "")] for c, t in sorted(tot.items(), key=lambda x: nome_emp(x[0]))])

    def agrupar(chave_fn, rotulo_fn) -> list:
        g = defaultdict(lambda: [0, 0.0, 0.0])
        for n in validas:
            k = (PAPEL_PASTA.get(n["papel"], n["papel"]).title(), chave_fn(n))
            g[k][0] += 1
            g[k][1] += float(n["valor_servico"] or 0)
            g[k][2] += float(n["valor_iss"] or 0)
        return [[tipo, cod or "(vazio)", rotulo_fn(cod), *v] for (tipo, cod), v in sorted(g.items())]

    aba(wb.create_sheet(), "Por NBS", ["Tipo", "NBS", "Descrição NBS", "Notas", "Valor", "ISS"],
        agrupar(lambda n: n["nbs"], leitura.descricao_nbs))
    aba(wb.create_sheet(), "Por cTribNac", ["Tipo", "cTribNac", "Serviço (lista nacional)", "Notas", "Valor", "ISS"],
        agrupar(lambda n: n["ctribnac"], leitura.descricao_ctribnac))
    aba(wb.create_sheet(), "Por regime", ["Tipo", "Regime do prestador", "-", "Notas", "Valor", "ISS"],
        agrupar(leitura.regime, lambda _: ""))

    # Alertas NBS
    alertas = []
    nbs_por_servico = defaultdict(set)
    for n in validas:
        if n["papel"] == "EMITIDA" and n["nbs"]:
            nbs_por_servico[(n["cnpj_empresa"], n["ctribnac"])].add(n["nbs"])
    for n in validas:
        motivo = leitura.alerta_nbs(n)
        if not motivo and n["papel"] == "EMITIDA" and len(nbs_por_servico[(n["cnpj_empresa"], n["ctribnac"])]) > 1:
            motivo = (f"NBS diferente em notas do mesmo serviço (cTribNac {n['ctribnac']}): "
                      + ", ".join(sorted(nbs_por_servico[(n["cnpj_empresa"], n["ctribnac"])])))
        if motivo:
            alertas.append([*nome_emp(n["cnpj_empresa"]), PAPEL_PASTA.get(n["papel"], n["papel"]).title(),
                            n["numero"], n["ctribnac"], leitura.descricao_ctribnac(n["ctribnac"]), n["nbs"],
                            leitura.descricao_nbs(n["nbs"]), n["descricao"], motivo])
    aba(wb.create_sheet(), "Alertas NBS",
        ["Código", "Empresa", "Tipo", "Número", "cTribNac", "Serviço (lista nacional)", "NBS", "Descrição NBS",
         "Descrição na nota", "Alerta"], alertas)

    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


def contar_alertas(notas: list[dict]) -> int:
    validas = [n for n in notas if n["situacao"] == "NORMAL"]
    return sum(1 for n in validas if leitura.alerta_nbs(n))
