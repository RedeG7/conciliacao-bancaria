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
export async function salvarAgenda({ office, itens, trocas = [] }) {
  for (const t of trocas) await trocarLid(office, t.lid, t.pn).catch((e) => console.error('[agenda] troca do lid', t.lid, e.message));
  // nome de perfil só para contato que ainda está sem nome
  const perfis = (itens || []).filter((i) => i.chave && String(i.perfil || '').trim());
  if (perfis.length) {
    await q(
      `UPDATE contatos c SET nome = x.n FROM unnest($2::text[], $3::text[]) AS x(t, n)
        WHERE c.office = $1 AND c.telefone = x.t AND (c.nome IS NULL OR c.nome = '')`,
      [office, perfis.map((i) => i.chave), perfis.map((i) => String(i.perfil).trim().slice(0, 120))]
    );
  }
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

// O WhatsApp passou a mandar alguns contatos só com um código "@lid" no lugar do número.
// Quando ele informa o número real, o contato e os atendimentos passam para o número;
// se o número já tinha contato, junta os dois (atendimentos, identificadores e envios).
export async function trocarLid(office, lid, pn) {
  if (!lid || !pn || lid === pn) return;
  const velho = await um('SELECT * FROM contatos WHERE office = $1 AND telefone = $2', [office, lid]);
  if (!velho) return;
  const novo = await um('SELECT * FROM contatos WHERE office = $1 AND telefone = $2', [office, pn]);
  // atendimento aberto continua no código antigo se o número já tem outro aberto na mesma conexão
  await q(
    `UPDATE atendimentos a SET telefone = $3 WHERE a.office = $1 AND a.telefone = $2
        AND (a.status = 'finalizado' OR NOT EXISTS (SELECT 1 FROM atendimentos b WHERE b.conexao_id = a.conexao_id AND b.telefone = $3 AND b.status <> 'finalizado'))`,
    [office, lid, pn]
  );
  if (!novo) {
    await q('UPDATE contatos SET telefone = $2 WHERE id = $1', [velho.id, pn]);
    return;
  }
  const aindaNoLid = await um('SELECT 1 FROM atendimentos WHERE office = $1 AND telefone = $2 LIMIT 1', [office, lid]);
  if (aindaNoLid) return; // sobrou atendimento aberto no código antigo: junta depois
  await q('UPDATE atendimentos SET contato_id = $2 WHERE contato_id = $1', [velho.id, novo.id]);
  await q('UPDATE lote_itens SET contato_id = $2 WHERE contato_id = $1', [velho.id, novo.id]);
  await q(`INSERT INTO contato_identificadores (office, contato_id, tipo, numero)
             SELECT office, $2, tipo, numero FROM contato_identificadores WHERE contato_id = $1 ON CONFLICT DO NOTHING`, [velho.id, novo.id]);
  await q(
    `UPDATE contatos n SET nome = CASE WHEN n.nome_manual THEN n.nome ELSE COALESCE(n.nome, v.nome) END,
            empresa = COALESCE(n.empresa, v.empresa), documento = COALESCE(n.documento, v.documento), email = COALESCE(n.email, v.email),
            observacoes = CASE WHEN n.observacoes = '' THEN v.observacoes ELSE n.observacoes END
       FROM contatos v WHERE n.id = $2 AND v.id = $1`, [velho.id, novo.id]);
  await q('DELETE FROM contatos WHERE id = $1', [velho.id]);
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
    // grupo: um histórico só no escritório, sem repetir o que outra conexão já trouxe
    let a = grupo
      ? await um(`UPDATE atendimentos SET conexoes_grupo = ARRAY(SELECT DISTINCT n FROM unnest(conexoes_grupo || conexao_id || $3::int) n WHERE n IS NOT NULL)
                   WHERE id = (SELECT id FROM atendimentos WHERE office = $1 AND telefone = $2 AND origem = 'celular' AND unido_a IS NULL ORDER BY id LIMIT 1) RETURNING id`, [office, chave, conexaoId])
      : await um(`SELECT id FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND origem = 'celular' LIMIT 1`, [conexaoId, chave]);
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
          WHERE NOT $9::boolean OR NOT EXISTS (SELECT 1 FROM mensagens y JOIN atendimentos o ON o.id = y.atendimento_id
                                                WHERE y.wa_id = x.wa_id AND o.office = $2 AND o.telefone = $10)
       ON CONFLICT DO NOTHING`,
      [a.id, office, conexaoId,
        lista.map((m) => m.waId),
        lista.map((m) => (m.deMim ? 'atendente' : 'cliente')),
        lista.map((m) => (m.deMim ? 'Pelo celular' : grupo ? m.remetente || null : m.nome || null)),
        lista.map((m) => m.texto),
        lista.map((m) => m.data), !!grupo, chave]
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
