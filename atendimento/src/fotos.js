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
    'SELECT id, telefone, foto, foto_em, foto_grande FROM contatos WHERE id = $1', [contatoId]);
  if (!c || (c.foto_em && Date.now() - new Date(c.foto_em).getTime() < VALE_MS)) return;
  const conexao = await conexaoNoAr(contatoId);
  if (!conexao) return; // tenta de novo quando a tela pedir e houver conexão no ar
  let r;
  try { r = await whatsapp.fotoPerfil(conexao, c.telefone); } catch (e) {
    if (/rate|429|overlimit/i.test(String(e?.message || e?.output?.statusCode || ''))) { pausaAte = Date.now() + 10 * 60 * 1000; fila.push(contatoId); naFila.add(contatoId); }
    return;
  }
  let foto = null;
  if (r) foto = `/midia/${salvarArquivo(r, 'jpg', `perfil${contatoId}`)}`;
  // a foto grande (ao clicar) é buscada de novo na próxima vez
  await q('UPDATE contatos SET foto = $2, foto_em = NOW(), foto_grande = NULL WHERE id = $1', [contatoId, foto]);
  if (c.foto && c.foto !== foto) apagar(c.foto);
  if (c.foto_grande) apagar(c.foto_grande);
}

const apagar = (url) => fs.rm(path.join(PASTA_UPLOADS, path.basename(url)), { force: true }, () => {});

// conexão da conversa mais recente do contato que esteja no ar
async function conexaoNoAr(contatoId) {
  const l = await um(
    `SELECT array_agg(a.conexao_id ORDER BY a.ultima_mensagem_em DESC NULLS LAST) AS ids
       FROM atendimentos a WHERE a.contato_id = $1 AND a.conexao_id IS NOT NULL`, [contatoId]);
  return (l?.ids || []).find((id) => whatsapp.estado(id).status === 'conectado') || null;
}

// Foto em tamanho grande (ao clicar na foto): busca na hora e guarda até a próxima troca.
// Se não der, devolve a miniatura.
export async function fotoGrande(c) {
  if (c.foto_grande && fs.existsSync(path.join(PASTA_UPLOADS, path.basename(c.foto_grande)))) return c.foto_grande;
  const conexao = await conexaoNoAr(c.id);
  if (!conexao) return c.foto;
  try {
    const b = await whatsapp.fotoPerfil(conexao, c.telefone, 'image');
    if (!b) return c.foto;
    const url = `/midia/${salvarArquivo(b, 'jpg', `perfilg${c.id}`)}`;
    await q('UPDATE contatos SET foto_grande = $2 WHERE id = $1', [c.id, url]);
    return url;
  } catch (e) {
    console.error('[fotos] grande', c.id, e?.message || e);
    return c.foto;
  }
}
