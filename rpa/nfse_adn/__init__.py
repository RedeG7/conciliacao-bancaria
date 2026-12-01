"""NFS-e Nacional - download das notas emitidas e recebidas das empresas pelo
Ambiente de Dados Nacional (ADN), com o certificado A1 do escritório como
procurador (parâmetro cnpjConsulta - "Guia para utilização das APIs do ADN",
manual dos contribuintes v1.1 de 03/11/2026).

- cliente.py: chamadas HTTP ao ADN com o A1 (mTLS)
- leitura.py: dados de cada NFS-e e de cada evento a partir do XML
- banco.py: tabelas, sincronização por NSU e consultas da tela
- relatorios.py: ZIP (XML + PDF) e Excel com totais e alertas de NBS
"""
