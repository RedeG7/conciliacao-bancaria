// Foto do perfil do WhatsApp dos contatos: busca em segundo plano, uma de cada
// vez, e guarda uma cópia (o link do WhatsApp expira). Quem esconde a foto na
// privacidade fica sem foto e a tela mostra as iniciais.
import fs from 'node:fs';
import path from 'node:path';
import { um, q } from './db.js';
import { whatsapp, salvarArquivo, PASTA_UPLOADS } from './whatsapp.js';

const VALE_MS = 3 * 24 * 3600 * 1000; // confere de novo a cada 3 dias
const INTERVALO_MS = 1500;
const fila = [];
const naFila = new Set();
let rodando = false;
let pausaAte = 0;

// a = linhas com contato_id e contato_foto_em (ou id e foto_em, da tela de contatos)
export function pedirFotos(linhas) {
  for (const l of linhas || []) {
    const id = l.contato_id ?? l.id;
    const em = l.contato_foto_em !== undefined ? l.contato_foto_em : l.foto_em;
    if (!id || (em && Date.now() - new Date(em).getTime() < VALE_MS) || naFila.has(id) || fila.length > 500) continue;
    naFila.add(id);
    fila.push(id);
  }
  if (!rodando) rodar();
}

async function rodar() {
  rodando = true;
  try {
    while (fila.length) {
      if (Date.now() < pausaAte) { await esperar(pausaAte - Date.now()); continue; }
      const id = fila.shift();
      try { await buscar(id); } catch (e) { console.error('[fotos]', id, e?.message || e); }
      naFila.delete(id);
      await esperar(INTERVALO_MS);
    }
  } finally { rodando = false; }
}
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

async function buscar(contatoId) {
  // pela conexão da conversa mais recente do contato que esteja no ar
  const c = await um(
    `SELECT c.id, c.telefone, c.foto, c.foto_em,
            (SELECT array_agg(a.conexao_id ORDER BY a.ultima_mensagem_em DESC NULLS LAST) FROM atendimentos a WHERE a.contato_id = c.id AND a.conexao_id IS NOT NULL) AS conexoes
       FROM contatos c WHERE c.id = $1`, [contatoId]);
  if (!c || (c.foto_em && Date.now() - new Date(c.foto_em).getTime() < VALE_MS)) return;
  const conexao = (c.conexoes || []).find((id) => whatsapp.estado(id).status === 'conectado');
  if (!conexao) return; // tenta de novo quando a tela pedir e houver conexão no ar
  let r;
  try { r = await whatsapp.fotoPerfil(conexao, c.telefone); } catch (e) {
    if (/rate|429|overlimit/i.test(String(e?.message || e?.output?.statusCode || ''))) { pausaAte = Date.now() + 10 * 60 * 1000; fila.push(contatoId); naFila.add(contatoId); }
    return;
  }
  let foto = null;
  if (r) foto = `/midia/${salvarArquivo(r, 'jpg', `perfil${contatoId}`)}`;
  await q('UPDATE contatos SET foto = $2, foto_em = NOW() WHERE id = $1', [contatoId, foto]);
  if (c.foto && c.foto !== foto) fs.rm(path.join(PASTA_UPLOADS, path.basename(c.foto)), { force: true }, () => {});
}
