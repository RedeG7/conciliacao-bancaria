// Grupo do WhatsApp com mais de uma conexão do escritório dentro: o WhatsApp entrega
// cada mensagem uma vez para cada conexão, mas no sistema o grupo é uma conversa só.
import { pool, todos } from './db.js';

// Um evento por vez em cada grupo (as conexões recebem a mesma mensagem juntas)
const filas = new Map();
export function umPorVez(chave, fn) {
  const anterior = filas.get(chave) || Promise.resolve();
  const atual = anterior.catch(() => {}).then(fn);
  filas.set(chave, atual);
  const limpar = () => { if (filas.get(chave) === atual) filas.delete(chave); };
  atual.then(limpar, limpar);
  return atual;
}

// Junta as conversas repetidas que já existiam. Nada é apagado: as mensagens que só
// estavam na repetida passam para a principal; a repetida fica guardada e marcada.
// Principal: a que a equipe usou por último para responder; senão, a mais antiga.
export async function unirGruposRepetidos() {
  let unidas = 0;
  for (const filtro of ["a.status <> 'finalizado'", "a.origem = 'celular'"]) {
    const linhas = await todos(
      `SELECT a.id, a.office, a.telefone, a.status, a.conexao_id,
              (SELECT MAX(m.criado_em) FROM mensagens m WHERE m.atendimento_id = a.id AND m.autor = 'atendente' AND m.autor_id IS NOT NULL) AS respondida_em
         FROM atendimentos a WHERE a.grupo AND a.unido_a IS NULL AND ${filtro}
        ORDER BY a.office, a.telefone, (a.status <> 'finalizado') DESC, respondida_em DESC NULLS LAST, a.id`);
    const porGrupo = new Map();
    for (const l of linhas) {
      const k = `${l.office}|${l.telefone}`;
      if (!porGrupo.has(k)) porGrupo.set(k, []);
      porGrupo.get(k).push(l);
    }
    for (const [principal, ...repetidas] of porGrupo.values()) {
      for (const r of repetidas) { await unir(principal, r); unidas++; }
    }
  }
  if (unidas) console.log(`[grupos] ${unidas} conversas repetidas de grupo foram juntadas`);
  return unidas;
}

async function unir(principal, repetida) {
  const c = await pool.connect();
  try {
    await c.query('BEGIN');
    await c.query(
      `UPDATE mensagens m SET atendimento_id = $1
        WHERE m.atendimento_id = $2
          AND (m.wa_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM mensagens x JOIN atendimentos o ON o.id = x.atendimento_id
             WHERE x.wa_id = m.wa_id AND o.office = $3 AND o.telefone = $4 AND o.unido_a IS NULL AND o.id <> $2))`,
      [principal.id, repetida.id, principal.office, principal.telefone]);
    await c.query(
      `UPDATE atendimentos p SET ultima_mensagem_em = GREATEST(p.ultima_mensagem_em, r.ultima_mensagem_em),
              nao_lidas = GREATEST(p.nao_lidas, r.nao_lidas),
              conexoes_grupo = ARRAY(SELECT DISTINCT n FROM unnest(p.conexoes_grupo || r.conexoes_grupo || p.conexao_id || r.conexao_id) n WHERE n IS NOT NULL)
         FROM atendimentos r WHERE p.id = $1 AND r.id = $2`, [principal.id, repetida.id]);
    await c.query("UPDATE atendimentos SET unido_a = $1, status = 'finalizado', finalizado_em = COALESCE(finalizado_em, NOW()), nao_lidas = 0 WHERE id = $2", [principal.id, repetida.id]);
    await c.query('COMMIT');
  } catch (e) {
    await c.query('ROLLBACK').catch(() => {});
    throw e;
  } finally {
    c.release();
  }
}
