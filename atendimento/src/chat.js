// Chat interno da equipe: conversa entre duas pessoas e a sala "Equipe" (todos do
// escritório). Nada daqui vai para o WhatsApp nem aparece para o cliente.
import path from 'node:path';
import { um, todos } from './db.js';
import { emitirPara, online } from './eventos.js';
import { salvarArquivo, PASTA_UPLOADS } from './whatsapp.js';

export const EQUIPE = 0; // "com" = 0: sala de todos
const CAMPOS = `m.id, m.de_id, m.para_id, u.nome AS de_nome, m.apagada_em, m.criado_em,
  CASE WHEN m.apagada_em IS NULL THEN m.corpo ELSE '' END AS corpo,
  CASE WHEN m.apagada_em IS NULL THEN m.arquivo_tipo END AS arquivo_tipo,
  CASE WHEN m.apagada_em IS NULL THEN m.arquivo_nome END AS arquivo_nome`;

// mensagens de uma conversa, do ponto de vista de $2 (eu) com $3 (0 = equipe)
const DA_CONVERSA = `m.office = $1 AND (CASE WHEN $3::int = 0 THEN m.para_id IS NULL
  ELSE (m.de_id = $2 AND m.para_id = $3) OR (m.de_id = $3 AND m.para_id = $2) END)`;

async function colega(office, eu, com) {
  if (com === EQUIPE) return null;
  const u = Number.isInteger(com) && com !== eu ? await um('SELECT id, nome, ativo FROM usuarios WHERE office = $1 AND id = $2', [office, com]) : null;
  if (!u) throw new Error('Pessoa não encontrada.');
  return u;
}

// pessoas da equipe com a última mensagem e as não lidas de cada conversa
export async function conversas(office, eu) {
  const lista = await todos(
    `WITH msgs AS (
       SELECT m.*, CASE WHEN m.para_id IS NULL THEN 0 WHEN m.de_id = $2 THEN m.para_id ELSE m.de_id END AS com
         FROM chat_mensagens m WHERE m.office = $1 AND (m.para_id IS NULL OR m.para_id = $2 OR m.de_id = $2)
     ), resumo AS (
       SELECT s.com, MAX(s.id) AS ultima_id,
              COUNT(*) FILTER (WHERE s.de_id <> $2 AND s.apagada_em IS NULL AND s.id > COALESCE(l.ate_id, 0) AND s.criado_em >= eu.criado_em)::int AS nao_lidas
         FROM msgs s JOIN usuarios eu ON eu.id = $2
         LEFT JOIN chat_lidos l ON l.usuario_id = $2 AND l.com_id = s.com GROUP BY s.com
     )
     SELECT p.id, p.nome, p.foto, COALESCE(r.nao_lidas, 0) AS nao_lidas, m.criado_em AS ultima_em, m.de_id AS ultima_de,
            d.nome AS ultima_de_nome, m.apagada_em IS NOT NULL AS ultima_apagada,
            CASE WHEN m.apagada_em IS NULL THEN COALESCE(NULLIF(m.corpo, ''), m.arquivo_nome) END AS ultima
       FROM (SELECT 0 AS id, 'Equipe' AS nome, NULL AS foto
             UNION ALL
             SELECT u.id, u.nome, u.foto FROM usuarios u
              WHERE u.office = $1 AND u.id <> $2 AND u.ativo
                -- mesmo login cadastrado duas vezes: fica o que a pessoa usa
                AND NOT EXISTS (SELECT 1 FROM usuarios o WHERE o.office = u.office AND o.id <> u.id AND lower(o.login) = lower(u.login) AND o.ativo
                                 AND (COALESCE(o.ultimo_acesso, 'epoch'), o.id) > (COALESCE(u.ultimo_acesso, 'epoch'), u.id))) p
       LEFT JOIN resumo r ON r.com = p.id
       LEFT JOIN chat_mensagens m ON m.id = r.ultima_id
       LEFT JOIN usuarios d ON d.id = m.de_id
      ORDER BY p.id = 0 DESC, m.criado_em DESC NULLS LAST, p.nome`, [office, eu]);
  const ligados = online(office);
  return lista.map((p) => ({ ...p, online: p.id !== EQUIPE && ligados.has(p.id) }));
}

export async function mensagens(office, eu, com, antes = 0) {
  const u = await colega(office, eu, com);
  const lista = await todos(
    `SELECT * FROM (SELECT ${CAMPOS} FROM chat_mensagens m LEFT JOIN usuarios u ON u.id = m.de_id
       WHERE ${DA_CONVERSA} AND ($4::bigint = 0 OR m.id < $4) ORDER BY m.id DESC LIMIT 100) x ORDER BY id`, [office, eu, com, antes]);
  const lido = com === EQUIPE ? null : await um('SELECT ate_id FROM chat_lidos WHERE usuario_id = $1 AND com_id = $2', [com, eu]);
  return { mensagens: lista, lidoAte: Number(lido?.ate_id || 0), ativo: u ? u.ativo : true, mais: lista.length === 100 };
}

const IMAGENS = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'image/gif': 'gif' };

export async function enviar(office, usuario, com, { texto = '', arquivo = null }) {
  const u = await colega(office, usuario.id, com);
  if (u && !u.ativo) throw new Error(`${u.nome} não está mais ativo no Atendimento.`);
  const corpo = String(texto || '').trim().slice(0, 5000);
  if (!corpo && !arquivo) throw new Error('Escreva a mensagem.');
  let salvo = null;
  if (arquivo) {
    const img = IMAGENS[arquivo.mimetype];
    salvo = { tipo: img ? 'imagem' : 'documento', nome: String(arquivo.nome).slice(0, 200), arquivo: salvarArquivo(arquivo.buffer, img || String(arquivo.nome).split('.').pop()) };
  }
  const { id } = await um(
    `INSERT INTO chat_mensagens (office, de_id, para_id, corpo, arquivo, arquivo_tipo, arquivo_nome) VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id`,
    [office, usuario.id, com === EQUIPE ? null : com, corpo, salvo?.arquivo || null, salvo?.tipo || null, salvo?.nome || null]);
  const m = await um(`SELECT ${CAMPOS} FROM chat_mensagens m LEFT JOIN usuarios u ON u.id = m.de_id WHERE m.id = $1`, [id]);
  emitirPara(office, com === EQUIPE ? null : [usuario.id, com], 'chat', m);
  return m;
}

export async function marcarLido(office, eu, com) {
  await colega(office, eu, com);
  const u = await um(`SELECT COALESCE(MAX(m.id), 0) AS id FROM chat_mensagens m WHERE ${DA_CONVERSA}`, [office, eu, com]);
  const mudou = await um(
    `INSERT INTO chat_lidos (usuario_id, com_id, ate_id) VALUES ($1, $2, $3)
       ON CONFLICT (usuario_id, com_id) DO UPDATE SET ate_id = EXCLUDED.ate_id WHERE chat_lidos.ate_id < EXCLUDED.ate_id RETURNING ate_id`,
    [eu, com, u.id]);
  // quem enviou vê os tiques azuis; as outras telas da própria pessoa zeram o contador
  if (mudou) emitirPara(office, com === EQUIPE ? [eu] : [eu, com], 'chat-lido', { quem: eu, com, ate: Number(mudou.ate_id) });
  return { ok: true };
}

export async function apagar(office, usuario, id) {
  const m = await um('UPDATE chat_mensagens SET apagada_em = NOW() WHERE office = $1 AND id = $2 AND de_id = $3 AND apagada_em IS NULL RETURNING id, de_id, para_id', [office, id, usuario.id]);
  if (!m) throw new Error('Você só pode apagar as suas mensagens.');
  emitirPara(office, m.para_id == null ? null : [m.de_id, m.para_id], 'chat-apagada', m);
  return { ok: true };
}

// arquivo só para quem está na conversa
export async function arquivoDa(office, eu, id) {
  const m = await um(
    `SELECT arquivo, arquivo_tipo, arquivo_nome FROM chat_mensagens
      WHERE office = $1 AND id = $2 AND apagada_em IS NULL AND arquivo IS NOT NULL AND (para_id IS NULL OR para_id = $3 OR de_id = $3)`, [office, id, eu]);
  return m ? { caminho: path.join(PASTA_UPLOADS, path.basename(m.arquivo)), tipo: m.arquivo_tipo, nome: m.arquivo_nome } : null;
}

