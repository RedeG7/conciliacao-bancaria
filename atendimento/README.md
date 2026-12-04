# Sistema de Atendimento

Atendimento aos clientes pelo WhatsApp, para qualquer setor do escritório
(Fiscal, Pessoal, Contábil, Societário, Financeiro...), com assistente de IA,
filas por setor, protocolos e relatórios. Roda em `atendimento.redeg7.com` e
se entra pelo card **🎧 Atendimento** do Hub (login único, por escritório).

A conexão do WhatsApp (Baileys, QR Code) e a lógica da IA vieram do
TechSupportCRM (`techsupport/`), generalizadas para vários números e setores.

## O que tem

- **Conexões**: vários números de WhatsApp por escritório, cada um com o seu QR
  Code, setor padrão e a IA ligada ou desligada.
- **Assistente de IA** (Ajustes › Assistente de IA): nome, **persona** e os
  comportamentos, todos ligados por padrão e cada um desligável:
  - *Triagem e setor*: entende o assunto, identifica o cliente e põe na fila certa;
  - *Responder dúvidas*: responde com a base de conhecimento dos setores;
  - *Abrir protocolo*: registra a solicitação e informa o número;
  - *Resumo para o atendente*: resumo ao transferir e, na tela, resumo + sugestão de resposta.
  Provedor Claude (Anthropic) ou ChatGPT (OpenAI); a chave da OpenAI também
  transcreve os áudios.
- **Atendimentos**: fila em tempo real, assumir, transferir (setor/pessoa),
  finalizar, reabrir, notas internas, respostas rápidas com `/`, envio de
  arquivos e áudio gravado, histórico do contato, pedido de avaliação (1 a 5).
- **Protocolo** `AAAAMMDD-NNNN` por escritório e dia.
- **Painel** do momento e **Relatórios** (gestor): volume por dia (pessoa × IA),
  tempos de espera/1ª resposta/duração, taxa de resolução pela IA, satisfação,
  por setor, atendente e conexão, horários de pico e exportação CSV.

## Pastas

| Arquivo | O que faz |
|---|---|
| `index.js` | sobe o banco, o servidor e reconecta os números |
| `src/server.js` | rotas HTTP (`/sso`, `/api/...`) |
| `src/whatsapp.js` | conexões Baileys (uma pasta de sessão por conexão em `DATA_DIR/wa`) |
| `src/atendimentos.js` | fluxo do atendimento (mensagem chega → IA/fila → atendente → fim) |
| `src/bot.js`, `src/ia.js` | assistente: persona, ferramentas e chamada ao Claude/ChatGPT |
| `src/relatorios.js` | indicadores e exportação |
| `src/db.js` | Postgres (cria o banco e as tabelas sozinho) |
| `public/` | a tela (HTML/CSS/JS sem build) |

## Variáveis

| Variável | Para quê |
|---|---|
| `DATABASE_URL` | Postgres (o banco é criado se não existir) |
| `SSO_SECRET` | mesmo valor de `ATENDIMENTO_SSO_SECRET` do Hub |
| `HUB_URL` | link "voltar ao Hub" |
| `DATA_DIR` | sessões do WhatsApp e arquivos (volume `/data`) |
| `ANTHROPIC_API_KEY` | opcional: chave padrão quando o escritório não cadastrou a sua |
| `COOKIE_SECURE`, `TRUST_PROXY` | `1` atrás do Caddy |
| `DEV_LOGIN=1` | só para testar local: `/dev-login` entra sem o Hub |

## Rodar local

```powershell
npm install
$env:DATABASE_URL="postgresql://usuario:senha@localhost:5432/atendimento"; $env:DEV_LOGIN="1"; node index.js
```

Testes: `npm test`.

Versão e novidades: `src/versao.js` (aparece no rodapé do menu). Toda
atualização sobe a versão e ganha uma linha nas novidades.
