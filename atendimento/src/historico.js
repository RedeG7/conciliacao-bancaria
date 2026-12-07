// Histórico do celular (1.11.0): quando o QR Code é lido, o WhatsApp manda as
// conversas antigas. Guardamos só os últimos 30 dias, cada conversa num
// atendimento já finalizado (origem 'celular'): aparece no histórico do cliente
// e em Finalizados, mas não vai para a fila, a IA não responde, ninguém recebe
// mensagem e não conta nos relatórios.
import { q, um } from './db.js';
import { emitir } from './eventos.js';

export const DIAS_HISTORICO = 30;
const limite = () => Date.now() - DIAS_HISTORICO * 24 * 3600 * 1000;

// Agenda do celular: guarda os nomes e acerta os contatos que já existem
// (menos os que alguém editou no sistema). itens: [{ chave, nome }]
export async function salvarAgenda({ office, itens }) {
  const lista = [...new Map((itens || []).filter((i) => i.chave && String(i.nome || '').trim()).map((i) => [i.chave, String(i.nome).trim().slice(0, 120)])).entries()];
  if (!lista.length) return 0;
  await q(
    `INSERT INTO agenda (office, telefone, nome) SELECT $1, x.t, x.n FROM unnest($2::text[], $3::text[]) AS x(t, n)
       ON CONFLICT (office, telefone) DO UPDATE SET nome = EXCLUDED.nome, atualizado_em = NOW()`,
    [office, lista.map((x) => x[0]), lista.map((x) => x[1])]
  );
  const r = await q(
    `UPDATE contatos c SET nome = x.n FROM unnest($2::text[], $3::text[]) AS x(t, n)
      WHERE c.office = $1 AND c.telefone = x.t AND NOT c.nome_manual AND c.nome IS DISTINCT FROM x.n`,
    [office, lista.map((x) => x[0]), lista.map((x) => x[1])]
  );
  console.log(`[agenda] ${office}: ${lista.length} nomes da agenda, ${r.rowCount} contatos atualizados`);
  return r.rowCount;
}

// itens: [{ chave, grupo, nome, remetente, texto, deMim, waId, data }]
export async function importarHistorico({ conexaoId, office, itens }) {
  const recentes = (itens || []).filter((m) => m.chave && m.waId && m.data && m.data.getTime() >= limite() && String(m.texto || '').trim());
  if (!recentes.length) return { conversas: 0, mensagens: 0 };
  const porChat = new Map();
  for (const m of recentes) {
    if (!porChat.has(m.chave)) porChat.set(m.chave, []);
    porChat.get(m.chave).push(m);
  }
  let conversas = 0;
  let mensagens = 0;
  for (const [chave, lista] of porChat) {
    lista.sort((a, b) => a.data - b.data);
    const grupo = lista[0].grupo;
    const nome = grupo ? lista.find((m) => m.nomeGrupo)?.nomeGrupo : lista.find((m) => !m.deMim && m.nome)?.nome;
    const contato = await um(
      `INSERT INTO contatos (office, telefone, nome) VALUES ($1, $2, COALESCE((SELECT nome FROM agenda WHERE office = $1 AND telefone = $2), $3))
         ON CONFLICT (office, telefone) DO UPDATE SET nome = CASE
           WHEN NOT contatos.nome_manual AND (SELECT nome FROM agenda WHERE office = $1 AND telefone = $2) IS NOT NULL THEN (SELECT nome FROM agenda WHERE office = $1 AND telefone = $2)
           ELSE COALESCE(contatos.nome, EXCLUDED.nome) END
       RETURNING id`,
      [office, chave, nome || null]
    );
    const primeira = lista[0].data;
    const ultima = lista[lista.length - 1].data;
    let a = await um(`SELECT id FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND origem = 'celular' LIMIT 1`, [conexaoId, chave]);
    if (!a) {
      a = await um(
        `INSERT INTO atendimentos (office, protocolo, conexao_id, contato_id, telefone, status, origem, grupo, assunto, criado_em, finalizado_em, ultima_mensagem_em)
           VALUES ($1, 'HIST', $2, $3, $4, 'finalizado', 'celular', $5, 'Conversa importada do celular', $6, $7, $7) RETURNING id`,
        [office, conexaoId, contato.id, chave, grupo, primeira, ultima]
      );
      await q(`UPDATE atendimentos SET protocolo = 'HIST-' || id WHERE id = $1`, [a.id]);
    }
    const r = await q(
      `INSERT INTO mensagens (atendimento_id, office, conexao_id, wa_id, autor, autor_nome, corpo, criado_em)
         SELECT $1, $2, $3, x.wa_id, x.autor, x.autor_nome, x.corpo, x.criado_em
           FROM unnest($4::text[], $5::text[], $6::text[], $7::text[], $8::timestamptz[]) AS x(wa_id, autor, autor_nome, corpo, criado_em)
       ON CONFLICT DO NOTHING`,
      [a.id, office, conexaoId,
        lista.map((m) => m.waId),
        lista.map((m) => (m.deMim ? 'atendente' : 'cliente')),
        lista.map((m) => (m.deMim ? 'Pelo celular' : grupo ? m.remetente || null : m.nome || null)),
        lista.map((m) => m.texto),
        lista.map((m) => m.data)]
    );
    await q(
      `UPDATE atendimentos SET criado_em = LEAST(criado_em, $2), finalizado_em = GREATEST(finalizado_em, $3), ultima_mensagem_em = GREATEST(ultima_mensagem_em, $3) WHERE id = $1`,
      [a.id, primeira, ultima]
    );
    if (r.rowCount) { conversas += 1; mensagens += r.rowCount; }
  }
  const tot = await um(
    `UPDATE conexoes SET historico_em = NOW(), historico_conversas = COALESCE(historico_conversas, 0) + $2,
            historico_mensagens = COALESCE(historico_mensagens, 0) + $3 WHERE id = $1
     RETURNING id, historico_em, historico_conversas, historico_mensagens`,
    [conexaoId, conversas, mensagens]
  );
  if (mensagens) {
    console.log(`[historico] conexão #${conexaoId}: ${conversas} conversas, ${mensagens} mensagens`);
    emitir(office, 'conexao', tot);
  }
  return { conversas, mensagens };
}
