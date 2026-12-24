import express from 'express';
import multer from 'multer';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { q, um, todos } from './db.js';
import { verificarBilhete } from './sso.js';
import {
  garantirUsuario, criarSessao, encerrarSessao, exigirLogin, exigirGestor, trocarEscritorio,
} from './auth.js';
import { lerConfig, salvarConfig, configParaTela, apagarChave } from './config.js';
import { whatsapp, PASTA_UPLOADS, salvarArquivo } from './whatsapp.js';
import { assinar, emitir, online, atualizarAcesso } from './eventos.js';
import * as atend from './atendimentos.js';
import { relatorio, agora, painel, linhasExportacao, paraCSV } from './relatorios.js';
import { resumirParaAtendente, comportamentos, responderCliente, iaConversa } from './bot.js';
import { configIA, rodarIA, MODELOS_PADRAO } from './ia.js';
import { VERSAO, NOVIDADES } from './versao.js';
import * as lotes from './lotes.js';
import * as chat from './chat.js';
import { pedirFotos, fotoGrande } from './fotos.js';
import { validarHorario } from './horario.js';
import { importarHistorico, salvarAgenda } from './historico.js';
import {
  podeVer, condicaoSQL, SETORES_DO_ATENDENTE, pode, podeUsarConexao, PERMISSOES, permissoesPadrao, permissoesEfetivas, limparPermissoes,
} from './acesso.js';

const exigirPermissao = (chave) => (req, res, next) => (pode(req.usuario, chave)
  ? next()
  : res.status(403).json({ erro: 'Você não tem permissão para isso. Fale com um gestor.' }));

const RAIZ = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 16 * 1024 * 1024 } });
// o navegador manda o nome em UTF-8, mas o multer lê como latin1 ("SimulaÃ§Ã£o" no lugar de "Simulação")
function nomeDoArquivo(n) {
  const s = String(n || 'arquivo');
  try { const u = Buffer.from(s, 'latin1').toString('utf8'); return u.includes('�') ? s : u; } catch { return s; }
}
const uploadLote = multer({ storage: multer.memoryStorage(), limits: { fileSize: 16 * 1024 * 1024, files: 300 } });

export const app = express();
if (process.env.TRUST_PROXY === '1') app.set('trust proxy', 1);
app.disable('x-powered-by');
app.use(express.json({ limit: '1mb' }));
app.use((req, res, next) => {
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'same-origin');
  next();
});

// rotas assíncronas: erro vira JSON
const r = (fn) => (req, res, next) => Promise.resolve(fn(req, res, next)).catch((err) => {
  console.error(`[http] ${req.method} ${req.path}:`, err?.message || err);
  if (!res.headersSent) res.status(400).json({ erro: err?.message || 'Erro inesperado', ...(err?.dados || {}) });
});

app.get('/saude', (req, res) => res.json({ ok: true, versao: VERSAO }));

// ---------------------------------------------------------------- login
app.get('/sso', r(async (req, res) => {
  const p = verificarBilhete(String(req.query.t || ''), process.env.SSO_SECRET);
  if (!p) return res.status(401).send(paginaAviso('Link de acesso inválido ou expirado. Abra o Atendimento de novo pelo card do Hub.'));
  let office = p.office || '';
  let officeName = p.office_name || office;
  if (p.global && !office && p.offices?.length) {
    office = p.offices[0].id;
    officeName = p.offices[0].name;
  }
  if (!office) return res.status(403).send(paginaAviso('Seu usuário do Hub não está ligado a um escritório.'));
  const u = await garantirUsuario({ office, login: p.sub, nome: p.name, gestor: !!p.admin || !!p.global });
  if (!u.ativo) return res.status(403).send(paginaAviso('Seu acesso ao Atendimento foi desativado por um gestor.'));
  await q(
    `INSERT INTO config (office, chave, valor) VALUES ($1, 'nome_escritorio', $2)
       ON CONFLICT (office, chave) DO UPDATE SET valor = EXCLUDED.valor`,
    [office, officeName]
  );
  await criarSessao(res, u, { global: !!p.global, offices: p.offices || [], office_name: officeName, hub: process.env.HUB_URL || '' });
  res.redirect('/');
}));

// Entrada local para testes (só com DEV_LOGIN=1; nunca no servidor)
if (process.env.DEV_LOGIN === '1') {
  app.get('/dev-login', r(async (req, res) => {
    const office = String(req.query.office || 'dev');
    const u = await garantirUsuario({ office, login: String(req.query.u || 'dev'), nome: String(req.query.nome || 'Gestor Teste'), gestor: req.query.gestor !== '0' });
    await criarSessao(res, u, { global: false, office_name: 'Escritório de teste' });
    res.redirect('/');
  }));
}

app.post('/api/sair', r(async (req, res) => {
  await encerrarSessao(req, res);
  res.json({ ok: true });
}));

// ---------------------------------------------------------------- tudo abaixo exige login
const api = express.Router();
api.use(exigirLogin);

api.get('/eu', r(async (req, res) => {
  const d = req.sessao.dados || {};
  res.json({
    usuario: req.usuario,
    escritorio: { id: req.office, nome: d.office_name || req.office },
    escritorios: d.global ? d.offices || [] : null,
    hub: d.hub || '',
    versao: VERSAO,
    novidades: NOVIDADES,
    marca: await marcaDo(req.office),
    catalogoPermissoes: {
      lista: PERMISSOES,
      padrao: { atendente: permissoesPadrao('atendente'), gestor: permissoesPadrao('gestor') },
    },
  });
}));

// identidade visual do escritório: vale para todos que entram
async function marcaDo(office) {
  const cfg = await lerConfig(office);
  return { cor: /^#[0-9a-f]{6}$/i.test(cfg.marca_cor) ? cfg.marca_cor : '', logo: cfg.marca_logo || '', nome: String(cfg.marca_nome || '').trim() };
}

api.post('/escritorio', r(async (req, res) => {
  await trocarEscritorio(req, res, String(req.body.office || ''));
  res.json({ ok: true });
}));

api.get('/eventos', (req, res) => assinar(req.office, res, req.usuario));

// atendimento de setor que a pessoa não atende: nem abre, nem mexe
api.use('/atendimentos/:id', r(async (req, res, next) => {
  const a = await um(`SELECT id, setor_id, atendente_id, status, grupo, conexao_id, ${SETORES_DO_ATENDENTE} FROM atendimentos WHERE office = $1 AND id = $2`, [req.office, Number(req.params.id)]);
  if (!a || !podeVer(req.usuario, a)) return res.status(404).json({ erro: 'Atendimento não encontrado ou de outro setor.' });
  next();
}));

// ------------------------------------------------ atendimentos
api.get('/atendimentos', r(async (req, res) => {
  const { status = 'abertos', busca = '', setor, meus } = req.query;
  const params = [req.office];
  const cond = ['a.office = $1', 'a.unido_a IS NULL'];
  if (status === 'abertos') cond.push("a.status <> 'finalizado'");
  // status 'todos': a busca mostra também os finalizados (e os envios em lote)
  else if (['ia', 'fila', 'atendimento', 'finalizado'].includes(status)) cond.push(`a.status = '${status}'`);
  if (meus === '1') { params.push(req.usuario.id); cond.push(`a.atendente_id = $${params.length}`); }
  if (Number(setor)) { params.push(Number(setor)); cond.push(`a.setor_id = $${params.length}`); }
  // quem tem setores no cadastro só vê os atendimentos desses setores (e os dele)
  const soMeusSetores = condicaoSQL(req.usuario, params);
  if (soMeusSetores) cond.push(soMeusSetores);
  if (busca) {
    params.push(`%${String(busca).toLowerCase()}%`);
    const p = `$${params.length}`;
    const n = lotes.normalizar(busca);
    params.push(n.length >= 3 ? n : '');
    const pn = `$${params.length}`;
    cond.push(`(lower(COALESCE(c.nome,'')) LIKE ${p} OR lower(COALESCE(c.empresa,'')) LIKE ${p} OR a.telefone LIKE ${p} OR lower(a.protocolo) LIKE ${p} OR lower(COALESCE(a.assunto,'')) LIKE ${p}
      OR (${pn} <> '' AND EXISTS (SELECT 1 FROM contato_identificadores i WHERE i.contato_id = a.contato_id AND i.numero LIKE '%' || ${pn} || '%')))`);
  }
  const limite = status === 'finalizado' ? 200 : 500;
  // Em duas etapas: primeiro escolhe só os ids da página (consulta leve), depois
  // monta as colunas pesadas (última mensagem, total do contato) só para eles.
  // Antes as colunas eram calculadas para todos os finalizados do banco.
  const filtro = `FROM atendimentos a LEFT JOIN contatos c ON c.id = a.contato_id WHERE ${cond.join(' AND ')}`;
  // Finalizados: um card por contato (o atendimento mais recente); os outros
  // ficam no histórico da conversa, ao abrir o card
  const ids = status === 'finalizado'
    ? `SELECT id FROM (SELECT DISTINCT ON (a.telefone) a.id, a.ultima_mensagem_em ${filtro} ORDER BY a.telefone, a.ultima_mensagem_em DESC) u
        ORDER BY u.ultima_mensagem_em DESC LIMIT ${limite}`
    : `SELECT a.id ${filtro} ORDER BY a.ultima_mensagem_em DESC LIMIT ${limite}`;
  const lista = await todos(`SELECT ${atend.CAMPOS_LISTA},
         (SELECT COUNT(*)::int FROM atendimentos z WHERE z.office = a.office AND z.telefone = a.telefone AND z.unido_a IS NULL) AS total_atendimentos
       FROM (${ids}) sel
       JOIN atendimentos a ON a.id = sel.id
       LEFT JOIN contatos c ON c.id = a.contato_id
       LEFT JOIN setores s ON s.id = a.setor_id
       LEFT JOIN usuarios u ON u.id = a.atendente_id
       LEFT JOIN conexoes x ON x.id = a.conexao_id
      ORDER BY a.ultima_mensagem_em DESC`, params);
  pedirFotos(lista.slice(0, 80));
  res.json(lista);
}));

api.get('/atendimentos/:id', r(async (req, res) => {
  const a = await atend.buscarAtendimento(req.office, Number(req.params.id));
  if (!a) return res.status(404).json({ erro: 'Atendimento não encontrado.' });
  const [mensagens, contato, anteriores] = await Promise.all([
    atend.mensagensDo(req.office, a.id),
    um(`SELECT c.*, (SELECT COALESCE(json_agg(json_build_object('tipo', i.tipo, 'numero', i.numero) ORDER BY i.id), '[]') FROM contato_identificadores i WHERE i.contato_id = c.id) AS identificadores FROM contatos c WHERE c.id = $1`, [a.contato_id]),
    todos(`SELECT id, protocolo, status, assunto, criado_em, finalizado_em, avaliacao, setor_id, atendente_id, grupo, conexao_id, ${SETORES_DO_ATENDENTE} FROM atendimentos
            WHERE office = $1 AND telefone = $2 AND id <> $3 AND unido_a IS NULL ORDER BY criado_em DESC LIMIT 30`, [req.office, a.telefone, a.id])
      .then((l) => l.filter((x) => podeVer(req.usuario, x)).slice(0, 10)),
  ]);
  // histórico do contato numa conversa só: as mensagens dos outros atendimentos
  // dele (os mesmos que a pessoa pode ver em "Atendimentos anteriores")
  const historico = anteriores.length
    ? await todos(`SELECT * FROM (SELECT * FROM mensagens WHERE office = $1 AND atendimento_id = ANY($2::bigint[])
                     ORDER BY criado_em DESC, id DESC LIMIT 2000) h ORDER BY criado_em, id`,
      [req.office, anteriores.map((x) => x.id)])
    : [];
  // finalizado com outro atendimento aberto do mesmo cliente: a tela leva até ele
  const aberto = a.status === 'finalizado' ? await atend.abertoDoContato(req.office, a, req.usuario) : null;
  pedirFotos([a]);
  res.json({ atendimento: a, mensagens, contato, anteriores, historico, aberto });
}));

api.post('/atendimentos/:id/lido', r(async (req, res) => res.json(await atend.marcarLido(req.office, Number(req.params.id)))));
api.post('/atendimentos/:id/assumir', r(async (req, res) => res.json(await atend.assumir(req.office, Number(req.params.id), req.usuario))));
api.post('/atendimentos/:id/puxar', r(async (req, res) => res.json(await atend.puxar(req.office, Number(req.params.id), req.usuario, { motivo: req.body?.motivo }))));
api.post('/atendimentos/:id/mensagem', r(async (req, res) => {
  const texto = String(req.body.texto || '').trim();
  if (!texto) throw new Error('Escreva a mensagem.');
  res.json(await atend.responder(req.office, Number(req.params.id), req.usuario, texto, { responderA: req.body.responderA || null }));
}));
api.post('/atendimentos/:id/arquivo', upload.single('arquivo'), r(async (req, res) => {
  if (!req.file) throw new Error('Escolha o arquivo.');
  res.json(await atend.responderMidia(req.office, Number(req.params.id), req.usuario,
    { buffer: req.file.buffer, mimetype: req.file.mimetype, nome: nomeDoArquivo(req.file.originalname) }, String(req.body.legenda || '')));
}));
api.post('/mensagens/:id/encaminhar', r(async (req, res) => {
  const b = req.body || {};
  res.json(await atend.encaminhar(req.office, Number(req.params.id), req.usuario, { numero: b.numero, nome: b.nome, conexaoId: b.conexaoId }));
}));
api.put('/mensagens/:id', r(async (req, res) => {
  res.json(await atend.editarMensagem(req.office, Number(req.params.id), req.usuario, req.body?.texto));
}));

api.delete('/mensagens/:id', r(async (req, res) => {
  res.json(await atend.apagarMensagem(req.office, Number(req.params.id), req.usuario));
}));

api.post('/atendimentos/:id/nota', r(async (req, res) => {
  const texto = String(req.body.texto || '').trim();
  if (!texto) throw new Error('Escreva a nota.');
  res.json(await atend.nota(req.office, Number(req.params.id), req.usuario, texto));
}));
api.post('/atendimentos/:id/transferir', exigirPermissao('transferir'), r(async (req, res) => {
  res.json(await atend.transferir(req.office, Number(req.params.id), req.usuario, {
    setorId: Number(req.body.setorId) || null, atendenteId: Number(req.body.atendenteId) || null, motivo: String(req.body.motivo || ''),
  }));
}));
api.post('/atendimentos/:id/finalizar', r(async (req, res) => {
  const at = await um('SELECT status, atendente_id FROM atendimentos WHERE office = $1 AND id = $2', [req.office, Number(req.params.id)]);
  if (at && ['ia', 'fila'].includes(at.status) && at.atendente_id !== req.usuario.id && !pode(req.usuario, 'finalizar_fila')) {
    throw new Error('Você não tem permissão para finalizar atendimentos da fila. Assuma a conversa antes.');
  }
  res.json(await atend.finalizar(req.office, Number(req.params.id), { usuario: req.usuario, enviarMensagem: req.body.silencioso !== true }));
}));
api.post('/atendimentos/:id/reabrir', r(async (req, res) => res.json(await atend.reabrir(req.office, Number(req.params.id), req.usuario))));
api.post('/atendimentos/:id/assunto', r(async (req, res) => {
  await q('UPDATE atendimentos SET assunto = $3, prioridade = COALESCE($4, prioridade) WHERE office = $1 AND id = $2',
    [req.office, Number(req.params.id), String(req.body.assunto || '').slice(0, 200) || null, ['baixa', 'normal', 'alta'].includes(req.body.prioridade) ? req.body.prioridade : null]);
  const a = await atend.buscarAtendimento(req.office, Number(req.params.id));
  emitir(req.office, 'atendimento', a, a);
  res.json(a);
}));
api.post('/atendimentos/:id/resumo', r(async (req, res) => {
  const cfg = await lerConfig(req.office);
  if (!comportamentos(cfg).resumo) throw new Error('O resumo da IA está desligado em Configurações > Assistente de IA.');
  const a = await atend.buscarAtendimento(req.office, Number(req.params.id));
  if (!a) throw new Error('Atendimento não encontrado.');
  if (a.grupo) throw new Error('Conversas de grupo não usam a assistente de IA.');
  const mensagens = await atend.mensagensDo(req.office, a.id);
  res.json(await resumirParaAtendente({ cfg, mensagens, atendimento: a }));
}));
api.post('/conversas', exigirPermissao('iniciar'), r(async (req, res) => {
  if (!podeUsarConexao(req.usuario, req.body?.conexaoId)) throw new Error('Você não tem acesso a esta conexão. Peça ao gestor em Ajustes › Equipe.');
  res.json(await atend.iniciarConversa(req.office, req.usuario, {
    conexaoId: Number(req.body.conexaoId), numero: req.body.numero, nome: String(req.body.nome || '').trim(), setorId: Number(req.body.setorId) || null,
    puxarDeOutro: req.body.puxar === true, motivo: req.body.motivo,
  }));
}));

// ------------------------------------------------ contatos
// sugestões no "Nova conversa": busca por nome, empresa ou número (sem grupos)
// foto do perfil em tamanho grande (ao clicar na foto)
api.get('/contatos/:id/foto-grande', r(async (req, res) => {
  const c = await um('SELECT id, telefone, foto, foto_grande FROM contatos WHERE office = $1 AND id = $2', [req.office, Number(req.params.id)]);
  if (!c?.foto) return res.status(404).json({ erro: 'Este contato não tem foto.' });
  const arquivo = path.join(PASTA_UPLOADS, path.basename(await fotoGrande(c)));
  if (!fs.existsSync(arquivo)) return res.status(404).json({ erro: 'Foto não encontrada.' });
  res.sendFile(arquivo, { headers: { 'Cache-Control': 'private, max-age=3600' } });
}));

api.get('/contatos/sugestoes', exigirPermissao('iniciar'), r(async (req, res) => {
  const texto = String(req.query.q || '').trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const digitos = texto.replace(/\D/g, '');
  if (texto.length < 2) return res.json([]);
  res.json(await todos(
    `SELECT c.id, c.nome, c.empresa, c.telefone, c.foto,
            (SELECT a.id FROM atendimentos a WHERE a.contato_id = c.id AND a.status <> 'finalizado' LIMIT 1) AS aberto,
            (SELECT u.nome FROM atendimentos a JOIN usuarios u ON u.id = a.atendente_id
              WHERE a.contato_id = c.id AND a.status = 'atendimento' AND NOT a.grupo AND a.atendente_id <> $5 LIMIT 1) AS com_outro
       FROM contatos c
      WHERE c.office = $1 AND c.telefone !~ '@'
        AND (translate(lower(COALESCE(c.nome, '')), 'áàâãäéèêëíìîïóòôõöúùûüç', 'aaaaaeeeeiiiiooooouuuuc') LIKE $2 OR translate(lower(COALESCE(c.empresa, '')), 'áàâãäéèêëíìîïóòôõöúùûüç', 'aaaaaeeeeiiiiooooouuuuc') LIKE $2
             OR ($3 <> '' AND c.telefone LIKE '%' || $3 || '%'))
      ORDER BY (translate(lower(COALESCE(c.nome, '')), 'áàâãäéèêëíìîïóòôõöúùûüç', 'aaaaaeeeeiiiiooooouuuuc') LIKE $4) DESC,
               (SELECT MAX(criado_em) FROM atendimentos a WHERE a.contato_id = c.id) DESC NULLS LAST, c.nome
      LIMIT 8`,
    [req.office, `%${texto}%`, digitos.length >= 3 ? digitos : '', `${texto}%`, req.usuario.id]
  ));
}));
api.get('/contatos', exigirPermissao('contatos'), r(async (req, res) => {
  const busca = `%${String(req.query.busca || '').toLowerCase()}%`;
  const lista = await todos(
    `SELECT c.*, (SELECT COALESCE(json_agg(json_build_object('tipo', i.tipo, 'numero', i.numero) ORDER BY i.id), '[]') FROM contato_identificadores i WHERE i.contato_id = c.id) AS identificadores,
            (SELECT COUNT(*)::int FROM atendimentos a WHERE a.contato_id = c.id) AS atendimentos,
            (SELECT MAX(criado_em) FROM atendimentos a WHERE a.contato_id = c.id) AS ultimo
       FROM contatos c WHERE c.office = $1
        AND (lower(COALESCE(c.nome,'')) LIKE $2 OR lower(COALESCE(c.empresa,'')) LIKE $2 OR c.telefone LIKE $2 OR COALESCE(c.documento,'') LIKE $2
             OR ($3 <> '' AND EXISTS (SELECT 1 FROM contato_identificadores i WHERE i.contato_id = c.id AND i.numero LIKE '%' || $3 || '%')))
      ORDER BY ultimo DESC NULLS LAST, c.nome LIMIT 500`,
    [req.office, busca, lotes.normalizar(req.query.busca).length >= 3 ? lotes.normalizar(req.query.busca) : '']
  );
  pedirFotos(lista.slice(0, 80));
  res.json(lista);
}));
api.post('/contatos', exigirPermissao('contatos'), r(async (req, res) => {
  res.json(await atend.salvarContato(req.office, { numero: req.body?.numero, nome: req.body?.nome }));
}));

api.put('/contatos/:id', exigirPermissao('contatos'), r(async (req, res) => {
  const b = req.body || {};
  // valida os identificadores antes de gravar qualquer coisa
  const lista = Array.isArray(b.identificadores) ? lotes.limparIdentificadores(b.identificadores) : null;
  const c = await um(
    `UPDATE contatos SET nome_manual = nome_manual OR nome IS DISTINCT FROM $3, nome = $3, empresa = $4, documento = $5, email = $6, observacoes = $7
      WHERE office = $1 AND id = $2 RETURNING *`,
    [req.office, Number(req.params.id), b.nome || null, b.empresa || null, b.documento || null, b.email || null, b.observacoes || '']
  );
  if (!c) throw new Error('Contato não encontrado.');
  if (lista) {
    await lotes.salvarIdentificadores(req.office, c.id, lista);
    // o campo antigo CNPJ/CPF acompanha o primeiro CPF/CNPJ da lista
    const doc = lista.find((x) => x.tipo === 'cnpj' || x.tipo === 'cpf');
    await q('UPDATE contatos SET documento = $2 WHERE id = $1', [c.id, doc ? doc.numero : null]);
  }
  res.json(c);
}));

// ------------------------------------------------ envio em lote de PDFs
api.get('/lotes', exigirPermissao('envio_lote'), r(async (req, res) => res.json({
  lotes: await lotes.listarLotes(req.office), mensagem: await lotes.mensagemPadrao(req.office), tipos: lotes.TIPOS,
})));
api.post('/lotes', exigirPermissao('envio_lote'), uploadLote.array('arquivos', 300), r(async (req, res) => {
  if (!podeUsarConexao(req.usuario, req.body?.conexaoId)) throw new Error('Você não tem acesso a esta conexão. Peça ao gestor em Ajustes › Equipe.');
  res.json(await lotes.criarLote(req.office, req.usuario, { conexaoId: Number(req.body.conexaoId), mensagem: req.body.mensagem, arquivos: req.files }));
}));
api.get('/lotes/:id', exigirPermissao('envio_lote'), r(async (req, res) => res.json(await lotes.detalheLote(req.office, Number(req.params.id)))));
api.post('/lotes/itens/:id/cliente', exigirPermissao('envio_lote'), r(async (req, res) => res.json(await lotes.escolherCliente(req.office, Number(req.params.id), req.body?.contatoIds))));
api.post('/lotes/itens/:id/reenviar', exigirPermissao('envio_lote'), r(async (req, res) => res.json(await lotes.reenviar(req.office, Number(req.params.id)))));
api.get('/lotes-clientes', exigirPermissao('envio_lote'), r(async (req, res) => {
  const texto = String(req.query.q || '').trim().toLowerCase();
  const n = lotes.normalizar(texto);
  if (texto.length < 2) return res.json([]);
  res.json(await todos(
    `SELECT c.id, c.nome, c.empresa, c.telefone, (SELECT COALESCE(json_agg(json_build_object('tipo', i.tipo, 'numero', i.numero) ORDER BY i.id), '[]') FROM contato_identificadores i WHERE i.contato_id = c.id) AS identificadores FROM contatos c
      WHERE c.office = $1 AND c.telefone !~ '@g\\.us$'
        AND (lower(COALESCE(c.nome, '')) LIKE $2 OR lower(COALESCE(c.empresa, '')) LIKE $2 OR ($3 <> '' AND (c.telefone LIKE '%' || $3 || '%'
             OR EXISTS (SELECT 1 FROM contato_identificadores i WHERE i.contato_id = c.id AND i.numero LIKE '%' || $3 || '%'))))
      ORDER BY c.nome NULLS LAST LIMIT 10`,
    [req.office, `%${texto}%`, n.length >= 3 ? n : '']
  ));
}));

// ------------------------------------------------ chat interno da equipe
api.get('/chat', r(async (req, res) => res.json(await chat.conversas(req.office, req.usuario.id))));
api.get('/chat/arquivos/:id', r(async (req, res) => {
  const a = await chat.arquivoDa(req.office, req.usuario.id, Number(req.params.id) || 0);
  if (!a || !fs.existsSync(a.caminho)) return res.status(404).json({ erro: 'Arquivo não encontrado.' });
  res.setHeader('Cache-Control', 'private, max-age=86400');
  // imagem e PDF abrem na tela; o resto só baixa
  if (a.tipo === 'imagem' || a.caminho.endsWith('.pdf')) return res.sendFile(a.caminho);
  res.download(a.caminho, a.nome);
}));
api.delete('/chat/mensagens/:id', r(async (req, res) => res.json(await chat.apagar(req.office, req.usuario, Number(req.params.id) || 0))));
api.get('/chat/:com', r(async (req, res) => res.json(await chat.mensagens(req.office, req.usuario.id, Number(req.params.com), Number(req.query.antes) || 0))));
api.post('/chat/:com', r(async (req, res) => res.json(await chat.enviar(req.office, req.usuario, Number(req.params.com), { texto: req.body?.texto }))));
api.post('/chat/:com/arquivo', upload.single('arquivo'), r(async (req, res) => {
  if (!req.file) throw new Error('Escolha o arquivo.');
  res.json(await chat.enviar(req.office, req.usuario, Number(req.params.com), {
    texto: req.body?.legenda, arquivo: { buffer: req.file.buffer, mimetype: req.file.mimetype, nome: nomeDoArquivo(req.file.originalname) },
  }));
}));
api.post('/chat/:com/lido', r(async (req, res) => res.json(await chat.marcarLido(req.office, req.usuario.id, Number(req.params.com)))));

// ------------------------------------------------ cadastros (leitura para todos)
api.get('/setores', r(async (req, res) => res.json(await todos('SELECT * FROM setores WHERE office = $1 ORDER BY ordem, nome', [req.office]))));
api.get('/equipe', r(async (req, res) => {
  const lista = await todos(
    `SELECT u.id, u.login, u.nome, u.papel, u.setores, u.conexoes, u.conexao_padrao, u.whatsapp, u.ativo, u.ultimo_acesso, u.permissoes, u.foto,
            (SELECT o.login FROM usuarios o WHERE o.office = u.office AND o.id <> u.id AND lower(o.login) = lower(u.login)
              ORDER BY o.ultimo_acesso DESC NULLS LAST LIMIT 1) AS repetido_de
       FROM usuarios u WHERE u.office = $1 ORDER BY u.nome`, [req.office]);
  res.json(lista.map((u) => ({ ...u, permissoes: permissoesEfetivas(u.papel, u.permissoes, u.setores) })));
}));
// foto da pessoa: o gestor troca a de qualquer um; cada pessoa, a sua
const TIPOS_FOTO = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp' };
function podeMudarFoto(req) {
  const id = Number(req.params.id);
  if (req.usuario.papel !== 'gestor' && req.usuario.id !== id) throw new Error('Você só pode trocar a sua própria foto.');
  return id;
}
api.post('/equipe/:id/foto', upload.single('foto'), r(async (req, res) => {
  const id = podeMudarFoto(req);
  if (!req.file) throw new Error('Escolha a foto.');
  const ext = TIPOS_FOTO[req.file.mimetype];
  if (!ext) throw new Error('Use uma imagem PNG, JPG ou WebP.');
  if (req.file.size > 3 * 1024 * 1024) throw new Error('A foto pode ter no máximo 3 MB.');
  const nome = salvarArquivo(req.file.buffer, ext, `foto${id}`);
  const u = await um('UPDATE usuarios SET foto = $3 WHERE office = $1 AND id = $2 RETURNING id, foto', [req.office, id, `/midia/${nome}`]);
  if (!u) throw new Error('Pessoa não encontrada.');
  res.json(u);
}));
api.delete('/equipe/:id/foto', r(async (req, res) => {
  const id = podeMudarFoto(req);
  res.json(await um('UPDATE usuarios SET foto = NULL WHERE office = $1 AND id = $2 RETURNING id, foto', [req.office, id]));
}));
api.get('/respostas', r(async (req, res) => res.json(await todos('SELECT * FROM respostas_rapidas WHERE office = $1 ORDER BY atalho', [req.office]))));
api.get('/conexoes', r(async (req, res) => {
  const lista = await todos(
    `SELECT x.*, s.nome AS setor_nome FROM conexoes x LEFT JOIN setores s ON s.id = x.setor_id WHERE x.office = $1 ORDER BY x.nome`, [req.office]);
  res.json(lista.map((c) => { const st = whatsapp.estado(c.id); return { ...c, ...st, numero: st.numero || c.numero }; }));
}));
api.get('/agora', r(async (req, res) => res.json(await agora(req.office, req.usuario))));
api.get('/painel', exigirPermissao('painel'), r(async (req, res) => res.json(await painel(req.office, String(req.query.periodo || 'hoje'), req.usuario, new Set([...online(req.office), req.usuario.id])))));

// ------------------------------------------------ só gestor
const gestor = express.Router();
gestor.use(exigirGestor);

gestor.post('/setores', r(async (req, res) => {
  const b = req.body || {};
  if (!String(b.nome || '').trim()) throw new Error('Informe o nome do setor.');
  res.json(await um(
    `INSERT INTO setores (office, nome, descricao, conhecimento, cor, ordem) VALUES ($1, $2, $3, $4, $5, $6) RETURNING *`,
    [req.office, b.nome.trim(), b.descricao || '', b.conhecimento || '', b.cor || '#2563eb', Number(b.ordem) || 0]
  ));
}));
gestor.put('/setores/:id', r(async (req, res) => {
  const b = req.body || {};
  const s = await um(
    `UPDATE setores SET nome = $3, descricao = $4, conhecimento = $5, cor = $6, ordem = $7, ativo = $8
      WHERE office = $1 AND id = $2 RETURNING *`,
    [req.office, Number(req.params.id), String(b.nome || '').trim(), b.descricao || '', b.conhecimento || '', b.cor || '#2563eb', Number(b.ordem) || 0, b.ativo !== false]
  );
  if (!s) throw new Error('Setor não encontrado.');
  res.json(s);
}));
gestor.delete('/setores/:id', r(async (req, res) => {
  await q('DELETE FROM setores WHERE office = $1 AND id = $2', [req.office, Number(req.params.id)]);
  res.json({ ok: true });
}));

// conexões e conexão padrão vindas do cadastro da equipe, conferidas
async function conexoesDoCadastro(office, b) {
  const validas = (await todos('SELECT id FROM conexoes WHERE office = $1', [office])).map((c) => c.id);
  const conexoes = [...new Set((Array.isArray(b.conexoes) ? b.conexoes : []).map(Number))].filter((id) => validas.includes(id));
  const padrao = validas.includes(Number(b.conexao_padrao)) ? Number(b.conexao_padrao) : null;
  if (padrao && conexoes.length && !conexoes.includes(padrao)) throw new Error('A conexão padrão precisa estar entre as conexões que a pessoa pode ver.');
  if (Array.isArray(b.conexoes) && b.conexoes.length && !conexoes.length) throw new Error('Marque ao menos uma conexão, ou escolha Todas as conexões.');
  return { conexoes, padrao };
}

// Cadastro de colaborador antes do primeiro acesso: o login tem que ser o mesmo
// usuário do Hub (no primeiro acesso pelo card a pessoa já entra com este cadastro)
gestor.post('/equipe', r(async (req, res) => {
  const b = req.body || {};
  const login = String(b.login || '').trim();
  const nome = String(b.nome || '').trim();
  if (!login || !nome) throw new Error('Informe o usuário do Hub e o nome.');
  const existe = await um('SELECT nome, login FROM usuarios WHERE office = $1 AND lower(login) = lower($2)', [req.office, login]);
  if (existe) throw new Error(`${existe.nome} já está na equipe com o usuário "${existe.login}". Use Editar no cadastro dela para mudar papel e setores.`);
  const cx = await conexoesDoCadastro(req.office, b);
  res.json(await um(
    `INSERT INTO usuarios (office, login, nome, papel, setores, whatsapp, permissoes, conexoes, conexao_padrao) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
     RETURNING id, login, nome, papel, setores, conexoes, conexao_padrao, whatsapp, ativo, ultimo_acesso`,
    [req.office, login, nome, b.papel === 'gestor' ? 'gestor' : 'atendente',
      (b.setores || []).map(Number).filter(Boolean), String(b.whatsapp || '').replace(/\D/g, '') || null, JSON.stringify(limparPermissoes(b.permissoes)),
      cx.conexoes, cx.padrao]
  ));
}));
gestor.delete('/equipe/:id', r(async (req, res) => {
  const u = await um('SELECT * FROM usuarios WHERE office = $1 AND id = $2', [req.office, Number(req.params.id)]);
  if (!u) throw new Error('Usuário não encontrado.');
  if (u.ultimo_acesso) throw new Error('Esta pessoa já usou o sistema: desative o acesso em vez de excluir (o histórico continua com o nome dela).');
  await q('DELETE FROM usuarios WHERE id = $1', [u.id]);
  res.json({ ok: true });
}));
gestor.put('/equipe/:id', r(async (req, res) => {
  const b = req.body || {};
  if (Number(req.params.id) === req.usuario.id && b.papel && b.papel !== 'gestor') throw new Error('Você não pode tirar o seu próprio acesso de gestor.');
  const cx = await conexoesDoCadastro(req.office, b);
  const u = await um(
    `UPDATE usuarios SET papel = $3, setores = $4, whatsapp = $5, ativo = $6, nome = COALESCE(NULLIF($7, ''), nome),
            permissoes = CASE WHEN $8::jsonb IS NULL THEN permissoes ELSE $8::jsonb END,
            conexoes = CASE WHEN $11 THEN $9::int[] ELSE conexoes END, conexao_padrao = CASE WHEN $11 THEN $10::int ELSE conexao_padrao END
      WHERE office = $1 AND id = $2
     RETURNING id, login, nome, papel, setores, conexoes, conexao_padrao, whatsapp, ativo, permissoes`,
    [req.office, Number(req.params.id), b.papel === 'gestor' ? 'gestor' : 'atendente',
      (b.setores || []).map(Number).filter(Boolean), String(b.whatsapp || '').replace(/\D/g, '') || null, b.ativo !== false, String(b.nome || '').trim(),
      b.permissoes && typeof b.permissoes === 'object' ? JSON.stringify(limparPermissoes(b.permissoes)) : null,
      cx.conexoes, cx.padrao, Array.isArray(b.conexoes)]
  );
  if (!u) throw new Error('Usuário não encontrado.');
  if (!u.ativo) await q('DELETE FROM sessoes WHERE usuario_id = $1', [u.id]);
  u.permissoes = permissoesEfetivas(u.papel, u.permissoes, u.setores);
  atualizarAcesso(req.office, u.id, { papel: u.papel, setores: u.setores, conexoes: u.conexoes, permissoes: u.permissoes });
  res.json(u);
}));

gestor.post('/respostas', r(async (req, res) => {
  const b = req.body || {};
  if (!String(b.atalho || '').trim() || !String(b.texto || '').trim()) throw new Error('Informe o atalho e o texto.');
  res.json(await um('INSERT INTO respostas_rapidas (office, atalho, texto) VALUES ($1, $2, $3) RETURNING *',
    [req.office, b.atalho.trim().replace(/^\//, ''), b.texto.trim()]));
}));
gestor.put('/respostas/:id', r(async (req, res) => {
  const b = req.body || {};
  res.json(await um('UPDATE respostas_rapidas SET atalho = $3, texto = $4 WHERE office = $1 AND id = $2 RETURNING *',
    [req.office, Number(req.params.id), String(b.atalho || '').trim().replace(/^\//, ''), String(b.texto || '').trim()]));
}));
gestor.delete('/respostas/:id', r(async (req, res) => {
  await q('DELETE FROM respostas_rapidas WHERE office = $1 AND id = $2', [req.office, Number(req.params.id)]);
  res.json({ ok: true });
}));

gestor.post('/conexoes', r(async (req, res) => {
  const b = req.body || {};
  if (!String(b.nome || '').trim()) throw new Error('Dê um nome para a conexão (ex.: "Fiscal").');
  const c = await um('INSERT INTO conexoes (office, nome, setor_id, ia_ativa, grupos, boas_vindas, aviso_horario) VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING *',
    [req.office, b.nome.trim(), Number(b.setorId) || null, b.iaAtiva !== false, b.grupos === true, b.boasVindas !== false, b.avisoHorario !== false]);
  whatsapp.definirGrupos(c.id, c.office, c.grupos);
  res.json(c);
}));
gestor.put('/conexoes/:id', r(async (req, res) => {
  const b = req.body || {};
  const c = await um('UPDATE conexoes SET nome = $3, setor_id = $4, ia_ativa = $5, grupos = $6, boas_vindas = $7, aviso_horario = $8 WHERE office = $1 AND id = $2 RETURNING *',
    [req.office, Number(req.params.id), String(b.nome || '').trim(), Number(b.setorId) || null, b.iaAtiva !== false, b.grupos === true, b.boasVindas !== false, b.avisoHorario !== false]);
  if (!c) throw new Error('Conexão não encontrada.');
  whatsapp.definirGrupos(c.id, c.office, c.grupos);
  res.json(c);
}));
async function conexaoDoEscritorio(req) {
  const c = await um('SELECT * FROM conexoes WHERE office = $1 AND id = $2', [req.office, Number(req.params.id)]);
  if (!c) throw new Error('Conexão não encontrada.');
  return c;
}
api.post('/conexoes/:id/conectar', exigirPermissao('conexoes'), r(async (req, res) => {
  const c = await conexaoDoEscritorio(req);
  whatsapp.definirGrupos(c.id, c.office, c.grupos);
  res.json(await whatsapp.conectar(c.id, c.office));
}));
api.post('/conexoes/:id/desconectar', exigirPermissao('conexoes'), r(async (req, res) => {
  const c = await conexaoDoEscritorio(req);
  await whatsapp.desconectar(c.id, true);
  await q('UPDATE conexoes SET numero = NULL WHERE id = $1', [c.id]);
  res.json({ ok: true });
}));
gestor.delete('/conexoes/:id', r(async (req, res) => {
  const c = await conexaoDoEscritorio(req);
  await whatsapp.remover(c.id);
  await q('DELETE FROM conexoes WHERE id = $1', [c.id]);
  res.json({ ok: true });
}));

gestor.get('/config', r(async (req, res) => {
  const cfg = configParaTela(await lerConfig(req.office));
  res.json({ ...cfg, modelos_padrao: MODELOS_PADRAO, chave_ambiente: !!process.env.ANTHROPIC_API_KEY });
}));
gestor.put('/config', r(async (req, res) => {
  const cor = req.body?.marca_cor;
  if (cor != null && cor !== '' && !/^#[0-9a-f]{6}$/i.test(cor)) throw new Error('Cor inválida. Use o formato #RRGGBB.');
  if (req.body) delete req.body.marca_logo; // a logo só muda pelo envio do arquivo
  if (req.body?.marca_nome != null) req.body.marca_nome = String(req.body.marca_nome).replace(/\s+/g, ' ').trim().slice(0, 40);
  if (req.body && ['horario_ativo', 'horario_inicio', 'horario_dias', 'almoco_ativo'].some((k) => k in req.body)) {
    validarHorario({ ...(await lerConfig(req.office)), ...req.body });
  }
  await salvarConfig(req.office, req.body || {});
  res.json(configParaTela(await lerConfig(req.office)));
}));
const TIPOS_LOGO = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp' };
gestor.post('/identidade/logo', upload.single('logo'), r(async (req, res) => {
  if (!req.file) throw new Error('Escolha a imagem da logo.');
  const ext = TIPOS_LOGO[req.file.mimetype];
  if (!ext) throw new Error('Use uma imagem PNG, JPG ou WebP.');
  if (req.file.size > 2 * 1024 * 1024) throw new Error('A logo pode ter no máximo 2 MB.');
  const nome = salvarArquivo(req.file.buffer, ext, 'logo');
  await salvarConfig(req.office, { marca_logo: `/midia/${nome}` });
  res.json(await marcaDo(req.office));
}));
gestor.delete('/identidade/logo', r(async (req, res) => {
  await salvarConfig(req.office, { marca_logo: '' });
  res.json(await marcaDo(req.office));
}));
gestor.delete('/config/chave/:chave', r(async (req, res) => {
  await apagarChave(req.office, req.params.chave);
  res.json({ ok: true });
}));
// testa a IA com uma pergunta (mostra a resposta na tela, nada vai para o WhatsApp)
gestor.post('/config/testar-ia', r(async (req, res) => {
  const cfg = await lerConfig(req.office);
  const conf = configIA(cfg);
  if (!conf.chave) throw new Error('Cadastre a chave de API do provedor escolhido.');
  const resposta = await rodarIA(conf, {
    system: `${String(cfg.ia_persona || '').trim()}\n\nResponda em uma frase curta.`,
    historico: [],
    mensagem: String(req.body.pergunta || 'Diga olá e se apresente.'),
  });
  res.json({ resposta, provedor: conf.provedor, modelo: conf.modelo });
}));

// Ajustes > Setores: faz uma pergunta à assistente como se fosse um cliente
// (nada é enviado no WhatsApp) e mostra o que ela achou na base
gestor.post('/config/testar-pergunta', r(async (req, res) => {
  const cfg = await lerConfig(req.office);
  const conf = configIA(cfg);
  if (!conf.chave) throw new Error('Cadastre a chave de API em Ajustes > Assistente de IA.');
  const pergunta = String(req.body.pergunta || '').trim().slice(0, 1000);
  if (!pergunta) throw new Error('Escreva a pergunta.');
  const setores = await todos('SELECT * FROM setores WHERE office = $1 AND ativo ORDER BY ordem, nome', [req.office]);
  const t = await responderCliente({ cfg, setores, contato: { nome: 'Cliente de teste' }, atendimento: { protocolo: 'TESTE' }, mensagem: pergunta });
  res.json({
    resposta: t.resposta, trechos: t.trechos, modelo: conf.modelo, responder: comportamentos(cfg).responder, conversa: iaConversa(cfg),
    transferiu: !!t.acoes.transferir, setor: setores.find((s) => s.id === t.acoes.setorId)?.nome || null,
  });
}));

api.get('/relatorios', exigirPermissao('relatorios'), r(async (req, res) => res.json(await relatorio(req.office, req.query, req.usuario))));
api.get('/relatorios/exportar', exigirPermissao('relatorios'), r(async (req, res) => {
  const linhas = await linhasExportacao(req.office, req.query, req.usuario);
  res.setHeader('Content-Type', 'text/csv; charset=utf-8');
  res.setHeader('Content-Disposition', `attachment; filename="atendimentos_${req.query.de || ''}_${req.query.ate || ''}.csv"`);
  res.send(paraCSV(linhas));
}));

api.use(gestor);
app.use('/api', api);

// mídia das conversas: só para quem está logado
app.get('/midia/:arquivo', exigirLogin, (req, res) => {
  const nome = path.basename(req.params.arquivo);
  const arquivo = path.join(PASTA_UPLOADS, nome);
  if (!fs.existsSync(arquivo)) return res.status(404).end();
  res.sendFile(arquivo, { headers: { 'Cache-Control': 'private, max-age=86400' } });
});

// tela (SPA)
app.use(express.static(path.join(RAIZ, 'public'), { index: false, maxAge: 0 }));
app.get('*', (req, res) => {
  if (req.path.startsWith('/api/')) return res.status(404).json({ erro: 'Rota não encontrada' });
  res.sendFile(path.join(RAIZ, 'public', 'index.html'));
});

function paginaAviso(texto) {
  const hub = process.env.HUB_URL || '';
  return `<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Atendimento</title><body style="font-family:system-ui;display:grid;place-items:center;min-height:100vh;margin:0;background:#f5f7fb;color:#0f172a">
<div style="max-width:420px;padding:32px;background:#fff;border-radius:16px;box-shadow:0 10px 30px rgba(15,23,42,.08);text-align:center">
<h1 style="font-size:20px;margin:0 0 12px">Atendimento</h1><p style="color:#475569;line-height:1.5">${texto.replace(/</g, '&lt;')}</p>
${hub ? `<a href="${hub}" style="display:inline-block;margin-top:12px;color:#2563eb">Voltar ao Hub</a>` : ''}</div></body></html>`;
}

// Liga o WhatsApp aos atendimentos
whatsapp.handler = (ev) => atend.receberMensagem(ev).catch((e) => console.error('[atend] erro ao receber mensagem:', e));
whatsapp.aoMudar = (office, dados) => emitir(office, 'conexao', dados);
whatsapp.historico = (ev) => importarHistorico(ev).catch((e) => console.error('[historico] erro ao importar:', e));
whatsapp.status = (ev) => atend.statusNoWhatsApp(ev).catch((e) => console.error('[atend] status:', e));
whatsapp.editada = (ev) => atend.mensagemEditadaNoWhatsApp(ev).catch((e) => console.error('[atend] mensagem editada:', e));
whatsapp.apagada = (ev) => atend.mensagemApagadaNoWhatsApp(ev).catch((e) => console.error('[atend] mensagem apagada:', e));
whatsapp.agenda = (ev) => salvarAgenda(ev).catch((e) => console.error('[agenda] erro ao salvar:', e));
whatsapp.aoConhecerGrupos = (c) => atend.organizarGrupos(c);
whatsapp.aoConectar = (c, numero) => q('UPDATE conexoes SET numero = $2 WHERE id = $1', [c.id, numero]).catch(() => {});
