import { pool } from "./db";

// Junta a conversa "from" (phone_number) na "to": mensagens, avaliações,
// atendente, chamado e empresa passam para a "to" e a "from" é apagada. Sem
// conversa "to", só renomeia a "from".
export async function mergeWhatsAppConversations(fromPhone: string, toPhone: string): Promise<boolean> {
  if (!fromPhone || !toPhone || fromPhone === toPhone) return false;
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    const from = await client.query(
      'SELECT * FROM whatsapp_conversations WHERE phone_number = $1 ORDER BY created_at', [fromPhone]);
    if (from.rows.length === 0) { await client.query('ROLLBACK'); return false; }
    const to = await client.query(
      'SELECT * FROM whatsapp_conversations WHERE phone_number = $1 ORDER BY created_at DESC LIMIT 1', [toPhone]);
    if (to.rows.length === 0) {
      await client.query('UPDATE whatsapp_conversations SET phone_number = $2, updated_at = NOW() WHERE phone_number = $1', [fromPhone, toPhone]);
      await client.query('UPDATE whatsapp_messages SET phone_number = $2 WHERE phone_number = $1', [fromPhone, toPhone]);
      await client.query('COMMIT');
      return true;
    }
    const target = to.rows[0];
    const ids = from.rows.map((r: any) => r.id);
    // dados que só a conversa antiga tinha (atendimento em curso, chamado...)
    const busy = from.rows.find((r: any) => r.status === 'atendendo');
    const withTicket = from.rows.find((r: any) => r.ticket_id);
    const withClient = from.rows.find((r: any) => r.client_id);
    const lastAt = from.rows.reduce((a: any, r: any) => (r.last_message_at > a ? r.last_message_at : a), target.last_message_at);
    // a mesma mensagem pode estar nas duas conversas: fica uma só
    await client.query(
      `DELETE FROM whatsapp_messages m WHERE m.conversation_id = ANY($2)
         AND EXISTS (SELECT 1 FROM whatsapp_messages t WHERE t.conversation_id = $1 AND t.message_id = m.message_id)`,
      [target.id, ids]);
    await client.query(
      `DELETE FROM whatsapp_messages a USING whatsapp_messages b
        WHERE a.conversation_id = ANY($1) AND b.conversation_id = ANY($1)
          AND a.message_id = b.message_id AND a.id > b.id`,
      [ids]);
    await client.query('UPDATE whatsapp_messages SET conversation_id = $1, phone_number = $2 WHERE conversation_id = ANY($3)', [target.id, toPhone, ids]);
    await client.query('UPDATE service_ratings SET conversation_id = $1 WHERE conversation_id = ANY($2)', [target.id, ids]);
    await client.query(
      `UPDATE whatsapp_conversations SET
         status = CASE WHEN status = 'atendendo' THEN status ELSE COALESCE($2, status) END,
         attendant_id = COALESCE(attendant_id, $3), ticket_id = COALESCE(ticket_id, $4), client_id = COALESCE(client_id, $5),
         contact_name = COALESCE(contact_name, $6), last_message_at = GREATEST(last_message_at, $7), updated_at = NOW()
       WHERE id = $1`,
      [target.id, busy ? 'atendendo' : null, busy?.attendant_id ?? null, withTicket?.ticket_id ?? null,
       withClient?.client_id ?? null, from.rows.find((r: any) => r.contact_name)?.contact_name ?? null, lastAt]
    );
    await client.query('DELETE FROM whatsapp_conversations WHERE id = ANY($1)', [ids]);
    await client.query('COMMIT');
    console.log(`[WA] Conversa ${fromPhone} juntada em ${toPhone}`);
    return true;
  } catch (err) {
    await client.query('ROLLBACK').catch(() => {});
    throw err;
  } finally {
    client.release();
  }
}

// Limpeza de início: o envio antigo apagava o "@lid" e criava uma conversa só
// com os dígitos (ex.: "227594611994867" ao lado de "227594611994867@lid").
// Junta essas conversas fantasmas na conversa "@lid" verdadeira.
export async function mergeLidGhostConversations(): Promise<number> {
  const ghosts = await pool.query(
    `SELECT DISTINCT d.phone_number AS ghost, l.phone_number AS lid
       FROM whatsapp_conversations l
       JOIN whatsapp_conversations d ON d.phone_number = split_part(l.phone_number, '@', 1)
      WHERE l.phone_number LIKE '%@lid'`
  );
  let merged = 0;
  for (const row of ghosts.rows) {
    if (await mergeWhatsAppConversations(row.ghost, row.lid)) merged++;
  }
  return merged;
}

// Limpeza de início (2): avisos internos (novo chamado para o técnico, aviso
// ao administrador) que o envio antigo gravava como conversa do Chat, e
// conversas duplicadas pelo 9 do celular ("55 62 9 9277-1254" ao lado de
// "55 62 9277-1254", que é a conta real que manda mensagem): junta na sem o 9.
export async function cleanupInternalNoticesAndNineDuplicates(): Promise<{ notices: number; merged: number }> {
  const del = await pool.query(
    `DELETE FROM whatsapp_messages
      WHERE from_me AND (body LIKE '%Chegou um novo chamado pra você%'
         OR body LIKE '👤 *Cliente pedindo atendente no WhatsApp*%'
         OR body LIKE '🎫 *NOVO CHAMADO #%')`
  );
  await pool.query(
    `DELETE FROM whatsapp_conversations c
      WHERE NOT EXISTS (SELECT 1 FROM whatsapp_messages m WHERE m.conversation_id = c.id)
        AND NOT EXISTS (SELECT 1 FROM service_ratings r WHERE r.conversation_id = c.id)
        AND c.ticket_id IS NULL AND c.status <> 'atendendo'`
  );
  const twins = await pool.query(
    `SELECT DISTINCT n.phone_number AS with_nine, o.phone_number AS without_nine
       FROM whatsapp_conversations n
       JOIN whatsapp_conversations o ON o.phone_number = substr(n.phone_number, 1, 4) || substr(n.phone_number, 6)
      WHERE n.phone_number ~ '^55[0-9]{2}9[0-9]{8}$'`
  );
  let merged = 0;
  for (const row of twins.rows) {
    if (await mergeWhatsAppConversations(row.with_nine, row.without_nine)) merged++;
  }
  return { notices: del.rowCount || 0, merged };
}

