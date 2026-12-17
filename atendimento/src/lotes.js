// Envio em lote (1.9.0): a equipe sobe vários PDFs, o sistema lê o texto de cada
// um, procura os identificadores dos clientes (CPF, CNPJ, IE, IM, CEI, CAEPF...)
// e manda o arquivo pelo WhatsApp para cada cliente encontrado. O que não achou
// dono fica no lote para a equipe escolher o cliente.
import fs from 'node:fs';
import path from 'node:path';
import { extractText, getDocumentProxy } from 'unpdf';
import { q, um, todos, novoProtocolo } from './db.js';
import { lerConfig, preencher } from './config.js';
import { whatsapp, salvarArquivo, PASTA_UPLOADS } from './whatsapp.js';
import { gravarMensagem, nomeEscritorio } from './atendimentos.js';
import { primeiroNome } from './util.js';

export const TIPOS = [
  ['cpf', 'CPF', 11],
  ['cnpj', 'CNPJ', 14],
  ['ie', 'Inscrição estadual', null],
  ['im', 'Inscrição municipal', null],
  ['cei', 'CEI', 12],
  ['caepf', 'CAEPF', 14],
  ['cno', 'CNO', 12],
  ['nit', 'NIT/PIS', 11],
  ['outro', 'Outro', null],
];
const TAMANHO = Object.fromEntries(TIPOS.map(([k, , n]) => [k, n]));
const ROTULO = Object.fromEntries(TIPOS.map(([k, r]) => [k, r]));
export const rotuloTipo = (t) => ROTULO[t] || 'Outro';
const MINIMO = 5; // números curtos demais casariam com qualquer coisa no PDF

// Só letras e números, em maiúsculas (o CNPJ novo pode ter letras)
export const normalizar = (v) => String(v || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
const semZeros = (v) => v.replace(/^0+/, '');

// Valida e limpa a lista que vem do cadastro do cliente
export function limparIdentificadores(lista) {
  const vistos = new Set();
  const out = [];
  for (const it of Array.isArray(lista) ? lista : []) {
    const tipo = TAMANHO[it?.tipo] !== undefined ? it.tipo : 'outro';
    const numero = normalizar(it?.numero);
    if (!numero) continue;
    const n = TAMANHO[tipo];
    if (n && numero.length !== n) throw new Error(`${rotuloTipo(tipo)} ${it.numero}: precisa ter ${n} dígitos.`);
    if (numero.length < MINIMO) throw new Error(`${rotuloTipo(tipo)} ${it.numero}: muito curto (mínimo ${MINIMO} caracteres).`);
    const chave = `${tipo}:${numero}`;
    if (vistos.has(chave)) continue;
    vistos.add(chave);
    out.push({ tipo, numero });
  }
  return out;
}

// Tipo provável de um documento antigo (campo CNPJ/CPF)
export const tipoDoDocumento = (numero) => (numero.length === 11 ? 'cpf' : numero.length === 14 ? 'cnpj' : 'outro');

export async function salvarIdentificadores(office, contatoId, lista) {
  await q('DELETE FROM contato_identificadores WHERE contato_id = $1', [contatoId]);
  for (const { tipo, numero } of lista) {
    await q(
      `INSERT INTO contato_identificadores (office, contato_id, tipo, numero) VALUES ($1, $2, $3, $4)
         ON CONFLICT (contato_id, tipo, numero) DO NOTHING`,
      [office, contatoId, tipo, numero]
    );
  }
}

export async function acrescentarIdentificador(office, contatoId, numero) {
  const n = normalizar(numero);
  if (n.length < MINIMO) return;
  await q(
    `INSERT INTO contato_identificadores (office, contato_id, tipo, numero) VALUES ($1, $2, $3, $4)
       ON CONFLICT (contato_id, tipo, numero) DO NOTHING`,
    [office, contatoId, tipoDoDocumento(n), n]
  );
}

// Todos os "números" que aparecem no texto, já normalizados. Pega também os
// que o PDF quebra com espaço (ex.: "12 345 678") e as versões sem zeros à esquerda.
export function numerosDoTexto(texto) {
  const t = String(texto || '').toUpperCase();
  const achados = new Set();
  const por = (re) => { for (const m of t.matchAll(re)) { const n = normalizar(m[0]); if (n.length >= MINIMO) { achados.add(n); achados.add(semZeros(n)); } } };
  por(/[A-Z0-9](?:[A-Z0-9.\-\/]*[A-Z0-9])?/g);
  por(/\d(?:[\d.\-\/]| (?=\d))*\d/g);
  return achados;
}

export async function lerTextoPdf(buffer) {
  const pdf = await getDocumentProxy(new Uint8Array(buffer));
  const { text } = await extractText(pdf, { mergePages: true });
  return String(text || '');
}

// Clientes cujos identificadores aparecem no texto
export async function clientesNoTexto(office, texto) {
  const numeros = numerosDoTexto(texto);
  if (!numeros.size) return [];
  const linhas = await todos(
    `SELECT i.contato_id, i.tipo, i.numero, c.nome, c.telefone
       FROM contato_identificadores i JOIN contatos c ON c.id = i.contato_id
      WHERE i.office = $1 AND c.telefone !~ '@g\\.us$'`,
    [office]
  );
  const porContato = new Map();
  for (const l of linhas) {
    if (!numeros.has(l.numero) && !(l.tipo !== 'cpf' && l.tipo !== 'cnpj' && numeros.has(semZeros(l.numero)))) continue;
    if (!porContato.has(l.contato_id)) porContato.set(l.contato_id, { ...l, identificadores: [] });
    porContato.get(l.contato_id).identificadores.push(`${rotuloTipo(l.tipo)} ${l.numero}`);
  }
  return [...porContato.values()];
}

// ------------------------------------------------------------------ lote
export async function criarLote(office, usuario, { conexaoId, mensagem, arquivos }) {
  const conexao = await um('SELECT id FROM conexoes WHERE office = $1 AND id = $2', [office, conexaoId]);
  if (!conexao) throw new Error('Escolha a conexão de WhatsApp que vai enviar.');
  if (whatsapp.conexoes?.get(Number(conexao.id))?.status !== 'conectado' && !process.env.LOTE_SEM_CONEXAO) throw new Error('Esta conexão de WhatsApp está desconectada. Conecte em Ajustes › Conexões ou escolha outra.');
  const pdfs = (arquivos || []).filter((f) => /pdf$/i.test(f.mimetype) || /\.pdf$/i.test(f.originalname));
  if (!pdfs.length) throw new Error('Escolha os arquivos PDF.');
  const lote = await um(
    `INSERT INTO lotes (office, usuario_id, usuario_nome, conexao_id, mensagem, total) VALUES ($1, $2, $3, $4, $5, $6) RETURNING *`,
    [office, usuario.id, usuario.nome, conexao.id, String(mensagem || ''), pdfs.length]
  );
  for (const f of pdfs) {
    const nome = nomeOriginal(f.originalname);
    const arquivo = salvarArquivo(f.buffer, 'pdf');
    let texto = '';
    let falha = '';
    try { texto = await lerTextoPdf(f.buffer); } catch (e) { falha = `Não consegui abrir o PDF (${e.message}).`; }
    const base = { lote: lote.id, office, nome, arquivo };
    if (falha) { await inserirItem({ ...base, status: 'erro', detalhe: falha }); continue; }
    if (normalizar(texto).length < 20) {
      await inserirItem({ ...base, status: 'sem_cliente', detalhe: 'O PDF não tem texto (parece digitalizado). Escolha o cliente.' });
      continue;
    }
    const clientes = await clientesNoTexto(office, texto);
    if (!clientes.length) {
      await inserirItem({ ...base, status: 'sem_cliente', detalhe: 'Nenhum identificador cadastrado aparece neste PDF. Escolha o cliente.' });
      continue;
    }
    for (const c of clientes) {
      await inserirItem({ ...base, status: 'aguardando', contato: c.contato_id, identificador: c.identificadores.join(', ') });
    }
  }
  processarLote(lote.id); // envia em segundo plano
  return detalheLote(office, lote.id);
}

// o navegador manda o nome em latin1
function nomeOriginal(n) {
  const s = String(n || 'documento.pdf');
  try { const u = Buffer.from(s, 'latin1').toString('utf8'); return u.includes('�') ? s : u; } catch { return s; }
}

async function inserirItem({ lote, office, nome, arquivo, status, detalhe = '', contato = null, identificador = '' }) {
  await q(
    `INSERT INTO lote_itens (lote_id, office, arquivo_nome, arquivo, contato_id, identificador, status, detalhe)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`,
    [lote, office, nome, arquivo, contato, identificador, status, detalhe]
  );
}

const rodando = new Set();
const PAUSA_MS = Number(process.env.LOTE_PAUSA_MS ?? 2500); // intervalo entre envios (evita bloqueio do WhatsApp)
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

export async function processarLote(loteId) {
  if (rodando.has(loteId)) return;
  rodando.add(loteId);
  try {
    for (;;) {
      const it = await um(`SELECT id FROM lote_itens WHERE lote_id = $1 AND status = 'aguardando' ORDER BY id LIMIT 1`, [loteId]);
      if (!it) break;
      await enviarItem(it.id);
      await esperar(PAUSA_MS);
    }
  } catch (e) {
    console.error('[lote]', loteId, e.message);
  } finally {
    rodando.delete(loteId);
  }
}

async function enviarItem(itemId) {
  const it = await um(
    `SELECT i.*, l.conexao_id, l.mensagem, c.nome AS contato_nome, c.telefone
       FROM lote_itens i JOIN lotes l ON l.id = i.lote_id LEFT JOIN contatos c ON c.id = i.contato_id WHERE i.id = $1`,
    [itemId]
  );
  if (!it || it.status !== 'aguardando') return;
  try {
    if (!it.telefone) throw new Error('Cliente sem WhatsApp.');
    const buffer = fs.readFileSync(path.join(PASTA_UPLOADS, it.arquivo));
    const legenda = preencher(it.mensagem, {
      cliente: primeiroNome(it.contato_nome) || '', nome: it.contato_nome || '',
      arquivo: it.arquivo_nome.replace(/\.pdf$/i, ''), escritorio: await nomeEscritorio(it.office),
    });
    const r = await whatsapp.enviarMidia(it.conexao_id, it.telefone, { buffer, mimetype: 'application/pdf', nome: it.arquivo_nome }, legenda);
    await q(`UPDATE lote_itens SET status = 'enviado', detalhe = '', enviado_em = NOW() WHERE id = $1`, [it.id]);
    await registrarNoHistorico(it, legenda, r);
  } catch (e) {
    await q(`UPDATE lote_itens SET status = 'erro', detalhe = $2 WHERE id = $1`, [it.id, e.message]);
  }
}

// O envio aparece no histórico do cliente. Conversa aberta nesta conexão: entra nela.
// Senão: um atendimento já finalizado (origem 'lote'), um por cliente em cada lote,
// que não vai para a fila nem conta nos relatórios, mas aparece na busca.
async function registrarNoHistorico(it, legenda, r = {}, data = new Date()) {
  let a = await um(
    `SELECT id, office, conexao_id FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND status <> 'finalizado' LIMIT 1`,
    [it.conexao_id, it.telefone]
  );
  if (!a) {
    const ja = await um(`SELECT atendimento_id AS id FROM lote_itens WHERE lote_id = $1 AND contato_id = $2 AND atendimento_id IS NOT NULL LIMIT 1`, [it.lote_id, it.contato_id]);
    a = ja && await um('SELECT id, office, conexao_id FROM atendimentos WHERE id = $1', [ja.id]);
  }
  if (!a) {
    const lote = await um('SELECT usuario_id FROM lotes WHERE id = $1', [it.lote_id]);
    a = await um(
      `INSERT INTO atendimentos (office, protocolo, conexao_id, contato_id, telefone, atendente_id, status, origem, assunto,
                                 criado_em, finalizado_em, ultima_mensagem_em)
         VALUES ($1, $2, $3, $4, $5, $6, 'finalizado', 'lote', 'Envio em lote de documentos', $7, $7, $7)
       RETURNING id, office, conexao_id`,
      [it.office, await novoProtocolo(it.office), it.conexao_id, it.contato_id, it.telefone, lote?.usuario_id || null, data]
    );
  }
  await q('UPDATE lote_itens SET atendimento_id = $2 WHERE id = $1', [it.id, a.id]);
  await gravarMensagem({
    atendimento: a, autor: 'sistema', autorNome: 'Envio em lote', corpo: legenda ? `[Documento] ${it.arquivo_nome} - ${legenda}` : it.arquivo_nome, waId: r.waId || null,
    midia: { tipo: r.tipo || 'documento', arquivo: r.arquivo || it.arquivo }, data,
  });
}

// Envios da 1.9.0 (antes do histórico): grava agora no histórico de cada cliente
async function registrarAntigos() {
  const itens = await todos(
    `SELECT i.*, l.conexao_id, l.mensagem, c.nome AS contato_nome, c.telefone FROM lote_itens i
       JOIN lotes l ON l.id = i.lote_id JOIN contatos c ON c.id = i.contato_id
      WHERE i.status = 'enviado' AND i.atendimento_id IS NULL ORDER BY i.id`
  );
  for (const it of itens) {
    // já ficou numa conversa aberta na época? (mensagem do envio em lote no mesmo minuto)
    const ja = await um(
      `SELECT m.atendimento_id FROM mensagens m JOIN atendimentos a ON a.id = m.atendimento_id
        WHERE m.autor_nome = 'Envio em lote' AND a.telefone = $1 AND a.conexao_id = $2 AND m.criado_em BETWEEN $3::timestamptz - interval '2 minutes' AND $3::timestamptz + interval '2 minutes' LIMIT 1`,
      [it.telefone, it.conexao_id, it.enviado_em || new Date()]
    );
    if (ja) { await q('UPDATE lote_itens SET atendimento_id = $2 WHERE id = $1', [it.id, ja.atendimento_id]); continue; }
    const legenda = preencher(it.mensagem, {
      cliente: primeiroNome(it.contato_nome) || '', nome: it.contato_nome || '',
      arquivo: it.arquivo_nome.replace(/\.pdf$/i, ''), escritorio: await nomeEscritorio(it.office),
    });
    await registrarNoHistorico({ ...it, telefone: it.telefone }, legenda, {}, it.enviado_em || new Date()).catch((e) => console.error('[lote] histórico', it.id, e.message));
  }
}

// Na subida do servidor: continua o que ficou na fila
export async function retomarLotes() {
  await registrarAntigos();
  const lotes = await todos(`SELECT DISTINCT lote_id FROM lote_itens WHERE status = 'aguardando'`);
  for (const l of lotes) processarLote(l.lote_id);
}

export async function listarLotes(office) {
  return todos(
    `SELECT l.id, l.criado_em, l.usuario_nome, l.total, x.nome AS conexao_nome,
            COUNT(i.*) FILTER (WHERE i.status = 'enviado')::int AS enviados,
            COUNT(i.*) FILTER (WHERE i.status = 'aguardando')::int AS aguardando,
            COUNT(i.*) FILTER (WHERE i.status = 'sem_cliente')::int AS sem_cliente,
            COUNT(i.*) FILTER (WHERE i.status = 'erro')::int AS erros
       FROM lotes l LEFT JOIN lote_itens i ON i.lote_id = l.id LEFT JOIN conexoes x ON x.id = l.conexao_id
      WHERE l.office = $1 GROUP BY l.id, x.nome ORDER BY l.id DESC LIMIT 50`,
    [office]
  );
}

export async function detalheLote(office, id) {
  const lote = await um(
    `SELECT l.*, x.nome AS conexao_nome FROM lotes l LEFT JOIN conexoes x ON x.id = l.conexao_id WHERE l.office = $1 AND l.id = $2`,
    [office, id]
  );
  if (!lote) throw new Error('Envio não encontrado.');
  const itens = await todos(
    `SELECT i.id, i.arquivo_nome, i.arquivo, i.status, i.detalhe, i.identificador, i.enviado_em, i.contato_id,
            c.nome AS contato_nome, c.empresa AS contato_empresa, c.telefone
       FROM lote_itens i LEFT JOIN contatos c ON c.id = i.contato_id WHERE i.lote_id = $1 ORDER BY i.id`,
    [id]
  );
  return { lote, itens };
}

// PDF sem dono: a equipe escolhe o cliente (pode ser mais de um)
export async function escolherCliente(office, itemId, contatoIds) {
  const it = await um(`SELECT * FROM lote_itens WHERE office = $1 AND id = $2`, [office, itemId]);
  if (!it) throw new Error('Arquivo não encontrado.');
  if (!['sem_cliente', 'erro'].includes(it.status)) throw new Error('Este arquivo já foi enviado.');
  const ids = [...new Set((contatoIds || []).map(Number).filter(Boolean))];
  if (!ids.length) throw new Error('Escolha o cliente.');
  const validos = await todos(`SELECT id FROM contatos WHERE office = $1 AND id = ANY($2::int[]) AND telefone !~ '@g\\.us$'`, [office, ids]);
  if (validos.length !== ids.length) throw new Error('Cliente não encontrado.');
  await q(`UPDATE lote_itens SET contato_id = $2, status = 'aguardando', detalhe = '', identificador = 'escolhido pela equipe' WHERE id = $1`, [it.id, ids[0]]);
  for (const cid of ids.slice(1)) {
    await inserirItem({ lote: it.lote_id, office, nome: it.arquivo_nome, arquivo: it.arquivo, status: 'aguardando', contato: cid, identificador: 'escolhido pela equipe' });
  }
  processarLote(it.lote_id);
  return detalheLote(office, it.lote_id);
}

export async function reenviar(office, itemId) {
  const it = await um(`SELECT * FROM lote_itens WHERE office = $1 AND id = $2`, [office, itemId]);
  if (!it) throw new Error('Arquivo não encontrado.');
  if (it.status !== 'erro' || !it.contato_id) throw new Error('Só dá para reenviar o que deu erro e já tem cliente.');
  await q(`UPDATE lote_itens SET status = 'aguardando', detalhe = '' WHERE id = $1`, [it.id]);
  processarLote(it.lote_id);
  return detalheLote(office, it.lote_id);
}

export async function mensagemPadrao(office) {
  return (await lerConfig(office)).msg_lote;
}
