// Atendimentos: cada conversa com um contato numa conexão vira um atendimento
// com protocolo, que passa por
//   ia          - a assistente está conversando
//   fila        - aguardando um atendente (no setor)
//   atendimento - uma pessoa assumiu
//   finalizado  - encerrado (cliente pode avaliar de 1 a 5)
// Mensagem nova de um contato sem atendimento aberto abre outro.
import { q, um, todos, novoProtocolo } from './db.js';
import { umPorVez } from './grupos.js';
import { lerConfig, preencher, ligado } from './config.js';
import { whatsapp, PASTA_UPLOADS } from './whatsapp.js';
import fs from 'node:fs';
import path from 'node:path';
import { emitir, emitirPara } from './eventos.js';
import { nomeDoDocumento } from './util.js';
import { pode, podeUsarConexao, podeVer, SETORES_DO_ATENDENTE } from './acesso.js';
import { iaConversa, responderCliente, comportamentos } from './bot.js';
import { transcreverAudio } from './ia.js';
import { lerNota, primeiroNome, formatarTelefone, chaveComparacao } from './util.js';
import { situacaoHorario, textoHorario, textoAlmoco } from './horario.js';

const AVALIACAO_VALE_MS = 2 * 24 * 60 * 60 * 1000;
const urlMidia = (arquivo) => (arquivo ? `/midia/${arquivo}` : null);

export const CAMPOS_LISTA = `
  a.*, c.nome AS contato_nome, c.empresa AS contato_empresa, c.documento AS contato_documento, c.foto AS contato_foto, c.foto_em AS contato_foto_em,
  s.nome AS setor_nome, s.cor AS setor_cor, u.nome AS atendente_nome, u.setores AS atendente_setores, x.nome AS conexao_nome,
  (SELECT corpo FROM mensagens m WHERE m.atendimento_id = a.id AND m.autor <> 'nota' ORDER BY m.criado_em DESC, m.id DESC LIMIT 1) AS ultima_mensagem,
  (SELECT midia_tipo FROM mensagens m WHERE m.atendimento_id = a.id AND m.autor <> 'nota' ORDER BY m.criado_em DESC, m.id DESC LIMIT 1) AS ultima_midia`;

const FROM_LISTA = `
  FROM atendimentos a
  LEFT JOIN contatos c ON c.id = a.contato_id
  LEFT JOIN setores s ON s.id = a.setor_id
  LEFT JOIN usuarios u ON u.id = a.atendente_id
  LEFT JOIN conexoes x ON x.id = a.conexao_id`;

export async function buscarAtendimento(office, id) {
  return um(`SELECT ${CAMPOS_LISTA} ${FROM_LISTA} WHERE a.office = $1 AND a.id = $2`, [office, id]);
}

async function avisarMudanca(office, id) {
  const a = await buscarAtendimento(office, id);
  if (a) emitir(office, 'atendimento', a, a);
  return a;
}

// Tiques: 1 enviada, 2 entregue, 3 lida (só sobe, nunca volta)
const statusPendente = new Map();
export async function statusNoWhatsApp({ conexaoId, office, waId, status }) {
  const m = await um('UPDATE mensagens SET status_wa = $3 WHERE conexao_id = $1 AND wa_id = $2 AND (status_wa IS NULL OR status_wa < $3) RETURNING *', [conexaoId, waId, status]);
  if (!m) {
    const atual = statusPendente.get(waId);
    if (!atual || atual.status < status) statusPendente.set(waId, { status, em: Date.now() });
    for (const [k, v] of statusPendente) if (Date.now() - v.em > 120000) statusPendente.delete(k);
    return;
  }
  const dono = await um(`SELECT id, setor_id, atendente_id, status, grupo, conexao_id, ${SETORES_DO_ATENDENTE} FROM atendimentos WHERE id = $1`, [m.atendimento_id]);
  emitir(office, 'mensagem-alterada', m, dono);
}

export async function gravarMensagem({ atendimento, autor, autorId = null, autorNome = null, corpo = '', waId = null, midia = null, data = new Date(), dados = null }) {
  const m = await um(
    `INSERT INTO mensagens (atendimento_id, office, conexao_id, wa_id, autor, autor_id, autor_nome, corpo, midia_url, midia_tipo, criado_em, dados)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
     ON CONFLICT DO NOTHING
     RETURNING *`,
    [atendimento.id, atendimento.office, atendimento.conexao_id, waId, autor, autorId, autorNome, corpo,
      midia ? urlMidia(midia.arquivo) : null, midia?.tipo || null, data, dados ? JSON.stringify(dados) : null]
  );
  if (!m) return null; // eco repetido
  // o WhatsApp às vezes confirma a entrega antes de a mensagem ser gravada
  if (waId && statusPendente.has(waId)) {
    const st = statusPendente.get(waId).status; statusPendente.delete(waId);
    await q('UPDATE mensagens SET status_wa = $2 WHERE id = $1', [m.id, st]);
    m.status_wa = st;
  }
  await q('UPDATE atendimentos SET ultima_mensagem_em = GREATEST(ultima_mensagem_em, $2) WHERE id = $1', [atendimento.id, data]);
  const dono = await um(`SELECT id, setor_id, atendente_id, status, grupo, conexao_id, ${SETORES_DO_ATENDENTE} FROM atendimentos WHERE id = $1`, [atendimento.id]);
  emitir(atendimento.office, 'mensagem', m, dono || atendimento);
  return m;
}

async function garantirContato(office, chave, nome, grupo = false) {
  // grupo: o nome acompanha o assunto atual do grupo no WhatsApp
  return um(
    `INSERT INTO contatos (office, telefone, nome) VALUES ($1, $2, CASE WHEN $4 THEN $3 ELSE COALESCE((SELECT nome FROM agenda WHERE office = $1 AND telefone = $2), $3) END)
       ON CONFLICT (office, telefone) DO UPDATE
         SET nome = CASE WHEN $4 THEN COALESCE(EXCLUDED.nome, contatos.nome)
                         WHEN NOT contatos.nome_manual AND (SELECT nome FROM agenda WHERE office = $1 AND telefone = $2) IS NOT NULL THEN (SELECT nome FROM agenda WHERE office = $1 AND telefone = $2)
                         ELSE COALESCE(contatos.nome, EXCLUDED.nome) END
     RETURNING *`,
    [office, chave, nome || null, grupo]
  );
}

async function setoresAtivos(office) {
  return todos('SELECT * FROM setores WHERE office = $1 AND ativo ORDER BY ordem, nome', [office]);
}

export async function nomeEscritorio(office) {
  // nome escolhido em Ajustes > Identidade visual; senão, o nome do escritório no Hub
  const r = await um(
    `SELECT COALESCE(NULLIF(TRIM(MAX(valor) FILTER (WHERE chave = 'marca_nome')), ''), MAX(valor) FILTER (WHERE chave = 'nome_escritorio')) AS valor
       FROM config WHERE office = $1 AND chave IN ('marca_nome', 'nome_escritorio')`,
    [office]
  );
  return r?.valor || '';
}

function valoresMensagem(a, extra = {}) {
  return {
    cliente: primeiroNome(a.contato_nome) || 'cliente',
    protocolo: a.protocolo,
    setor: a.setor_nome || '',
    ...extra,
  };
}

// Envia um texto ao cliente pela conexão do atendimento e grava no histórico
export async function enviarAoCliente(a, texto, { autor = 'sistema', autorId = null, autorNome = null, noWhatsApp = null, citar = null } = {}) {
  if (!String(texto || '').trim()) return null;
  let waId = null;
  try {
    waId = await whatsapp.enviarTexto(a.conexao_id, a.telefone, noWhatsApp || texto, citar ? { citar: { waId: citar.wa_id, deMim: citar.autor !== 'cliente', texto: citar.corpo } } : {});
  } catch (err) {
    console.error(`[atend] não enviou para ${a.telefone}:`, err.message);
    throw err;
  }
  return gravarMensagem({ atendimento: a, autor, autorId, autorNome, corpo: texto, waId, dados: citar ? { resposta: resumoCitada(citar) } : null });
}

// o que aparece no quadrinho "respondendo a"
function resumoCitada(m) {
  return { id: m.id, autor: m.autor, autor_nome: m.autor_nome || null, corpo: String(m.corpo || '').slice(0, 300), midia_tipo: m.midia_tipo || null };
}

// mensagem recebida citando outra: acha a citada pelo id do WhatsApp
async function dadosDaCitacao(conexaoId, citacao) {
  if (!citacao?.waId) return null;
  const m = await um('SELECT * FROM mensagens WHERE conexao_id = $1 AND wa_id = $2 ORDER BY id DESC LIMIT 1', [conexaoId, citacao.waId]);
  return m ? resumoCitada(m) : { id: null, autor: null, autor_nome: null, corpo: String(citacao.texto || '').slice(0, 300), midia_tipo: null };
}
const juntarDados = (...partes) => { const d = Object.assign({}, ...partes.filter(Boolean)); return Object.keys(d).length ? d : null; };

// ---------------------------------------------------------------------------
// Mensagem recebida do WhatsApp (handler do whatsapp.js)
// ---------------------------------------------------------------------------
export async function receberMensagem(ev) {
  return ev.grupo ? umPorVez(`${ev.office}|${ev.chave}`, () => receber(ev)) : receber(ev);
}

// Conversa do grupo no escritório: uma só, qualquer que seja a conexão que recebeu.
// Fica na conexão que criou o grupo. Se nenhuma do escritório criou, continua na que começou.
// Só vai para outra se a dela foi desconectada, saiu do grupo ou deixou de receber grupos.
async function conversaDoGrupo(conexao, ev) {
  const a = await um(
    `SELECT * FROM atendimentos WHERE office = $1 AND telefone = $2 AND grupo AND status <> 'finalizado' ORDER BY id LIMIT 1`,
    [conexao.office, ev.chave]
  );
  if (!a) return null;
  const certa = conexaoDoGrupo(a, conexao.id);
  if (certa === a.conexao_id && (a.conexao_id === conexao.id || a.conexoes_grupo.includes(conexao.id))) return a;
  return um(
    `UPDATE atendimentos SET conexao_id = $3,
            conexoes_grupo = ARRAY(SELECT DISTINCT n FROM unnest(conexoes_grupo || conexao_id || $2::int) n WHERE n IS NOT NULL)
      WHERE id = $1 RETURNING *`, [a.id, conexao.id, certa]);
}
const conexaoDoGrupo = (a, recebeu) => whatsapp.criadoraDoGrupo(a.office, a.telefone)
  ?? (whatsapp.atendeGrupo(a.conexao_id, a.telefone) ? a.conexao_id : recebeu);

// A conexão entrou no ar e o sistema soube em quais grupos ela está: cada conversa
// de grupo aberta vai para a conexão que criou o grupo
export async function organizarGrupos(c) {
  if (!c.meusGrupos?.size) return 0;
  const abertas = await todos(
    `SELECT id, office, telefone, conexao_id FROM atendimentos
      WHERE office = $1 AND grupo AND status <> 'finalizado' AND telefone = ANY($2::text[])`, [c.office, [...c.meusGrupos]]);
  let mudou = 0;
  for (const a of abertas) {
    const certa = conexaoDoGrupo(a, c.id);
    if (certa === a.conexao_id) continue;
    await q(`UPDATE atendimentos SET conexao_id = $2,
                   conexoes_grupo = ARRAY(SELECT DISTINCT n FROM unnest(conexoes_grupo || conexao_id || $2::int) n WHERE n IS NOT NULL)
              WHERE id = $1`, [a.id, certa]);
    await avisarMudanca(c.office, a.id);
    mudou++;
  }
  if (mudou) console.log(`[grupos] ${mudou} conversas foram para a conexão que criou o grupo`);
  return mudou;
}
// a mesma mensagem já chegou por outra conexão do grupo?
const jaNoGrupo = (office, chave, waId) => um(
  `SELECT m.id FROM mensagens m JOIN atendimentos a ON a.id = m.atendimento_id
    WHERE a.office = $1 AND a.telefone = $2 AND m.wa_id = $3 LIMIT 1`, [office, chave, waId]);

async function receber(ev) {
  const conexao = await um('SELECT * FROM conexoes WHERE id = $1', [ev.conexaoId]);
  if (!conexao) return;
  const office = conexao.office;
  const cfg = await lerConfig(office);
  const doGrupo = ev.grupo ? await conversaDoGrupo(conexao, ev) : null;
  if (ev.grupo && ev.waId && await jaNoGrupo(office, ev.chave, ev.waId)) return;
  // atrasada (chegou com o sistema fora do ar) que já estava gravada: não abre outro atendimento
  if (ev.atrasada && ev.waId && await um('SELECT id FROM mensagens WHERE conexao_id = $1 AND wa_id = $2', [conexao.id, ev.waId])) return;

  // mensagem enviada pelo celular / WhatsApp Web da conexão (uma pessoa respondeu fora do sistema)
  if (ev.deMim) {
    const aberto = ev.grupo ? doGrupo : await um(
      `SELECT * FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND status <> 'finalizado' ORDER BY criado_em DESC LIMIT 1`,
      [conexao.id, ev.chave]
    );
    if (!aberto) return; // sem atendimento aberto: não cria um (pode ser conversa pessoal)
    await gravarMensagem({ atendimento: aberto, autor: 'atendente', autorNome: 'Pelo celular', corpo: ev.texto || '', waId: ev.waId, midia: ev.midia, data: ev.data,
      dados: juntarDados(ev.contatos && { contatos: ev.contatos }, ev.citacao && { resposta: await dadosDaCitacao(conexao.id, ev.citacao) }) });
    if (aberto.grupo) await avisarMudanca(office, aberto.id); // grupo continua aberto e sem dono
    else if (aberto.status === 'ia' || aberto.status === 'fila') {
      // a assistente sai da conversa: alguém respondeu pelo celular
      await q(`UPDATE atendimentos SET status = 'atendimento', assumido_em = COALESCE(assumido_em, NOW()),
                 primeira_resposta_em = COALESCE(primeira_resposta_em, NOW()) WHERE id = $1`, [aberto.id]);
      await avisarMudanca(office, aberto.id);
    }
    return;
  }

  const grupo = !!ev.grupo;
  const contato = await garantirContato(office, ev.chave, ev.nome, grupo);

  // nota (1 a 5) respondendo ao pedido de avaliação de um atendimento finalizado
  // (grupos não recebem pedido de avaliação)
  const nota = grupo ? 0 : lerNota(ev.texto);
  if (nota) {
    const pedido = await um(
      `SELECT * FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND status = 'finalizado'
          AND avaliacao_pedida_em > $3 AND avaliacao IS NULL
        ORDER BY finalizado_em DESC LIMIT 1`,
      [conexao.id, ev.chave, new Date(Date.now() - AVALIACAO_VALE_MS)]
    );
    const aberto = await um(`SELECT id FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND status <> 'finalizado' LIMIT 1`, [conexao.id, ev.chave]);
    if (pedido && !aberto) {
      await q('UPDATE atendimentos SET avaliacao = $2, avaliacao_pedida_em = NULL WHERE id = $1', [pedido.id, nota]);
      await gravarMensagem({ atendimento: pedido, autor: 'cliente', corpo: ev.texto, waId: ev.waId, data: ev.data });
      const a = await avisarMudanca(office, pedido.id);
      if (ev.atrasada) return;
      const agradece = preencher(cfg.msg_agradece_avaliacao, valoresMensagem(a, { estrelas: '⭐'.repeat(nota) }));
      await enviarAoCliente(a, agradece).catch(() => {});
      return;
    }
  }

  // atendimento aberto deste contato nesta conexão (ou um novo)
  // um por vez: vários arquivos enviados juntos chegam ao mesmo tempo, e cada um abria um atendimento
  let a;
  let novo = false;
  await umPorVez(`abrir|${conexao.id}|${ev.chave}`, async () => {
    a = grupo ? doGrupo : await um(
      `SELECT * FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND status <> 'finalizado' ORDER BY criado_em DESC LIMIT 1`,
      [conexao.id, ev.chave]
    );
    if (a) return;
    // grupo nunca passa pela assistente de IA: vai direto para a fila
    const comIA = !grupo && !ev.atrasada && conexao.ia_ativa && iaConversa(cfg);
    a = await um(
      `INSERT INTO atendimentos (office, protocolo, conexao_id, contato_id, telefone, setor_id, status, fila_em, grupo)
         VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING *`,
      [office, await novoProtocolo(office), conexao.id, contato.id, ev.chave, conexao.setor_id, comIA ? 'ia' : 'fila', comIA ? null : ev.atrasada ? ev.data : new Date(), grupo]
    );
    novo = true;
  });

  // mídia: áudio vira texto (para a IA e para o atendente ler)
  let corpo = ev.texto || '';
  let textoIA = corpo;
  const imagens = [];
  if (grupo) {
    // sem IA no grupo (nem transcrição): o áudio fica para ouvir na tela
  } else if (ev.midia?.tipo === 'audio' && ev.midia.buffer) {
    const transcrito = await transcreverAudio(cfg, ev.midia.buffer, ev.midia.mime).catch((e) => {
      console.error('[atend] erro ao transcrever áudio:', e?.message || e);
      return null;
    });
    corpo = transcrito ? `🎤 "${transcrito}"` : '';
    textoIA = transcrito || '(o cliente mandou um áudio que não foi transcrito)';
  } else if (ev.midia?.tipo === 'imagem') {
    if (ev.midia.buffer) imagens.push({ mediaType: ev.midia.mime, base64: ev.midia.buffer.toString('base64') });
    textoIA = corpo || '(o cliente mandou uma foto, sem texto)';
  } else if (ev.midia) {
    textoIA = corpo || `(o cliente mandou um arquivo: ${ev.midia.nomeOriginal || ev.midia.tipo})`;
  }

  const gravada = await gravarMensagem({ atendimento: a, autor: 'cliente', autorNome: grupo ? ev.remetente : ev.nome, corpo, waId: ev.waId, midia: ev.midia, data: ev.data,
    dados: juntarDados(ev.contatos && { contatos: ev.contatos }, ev.citacao && { resposta: await dadosDaCitacao(ev.conexaoId, ev.citacao) }) });
  if (!gravada) return; // repetida
  await q('UPDATE atendimentos SET nao_lidas = nao_lidas + 1 WHERE id = $1', [a.id]);
  // atrasada: nada automático vai para o cliente (alguém pode já ter respondido pelo celular).
  // A conversa vai para a fila, para uma pessoa olhar.
  if (ev.atrasada) {
    await q("UPDATE atendimentos SET status = 'fila', fila_em = $2 WHERE id = $1 AND status = 'ia'", [a.id, ev.data]);
    a = await avisarMudanca(office, a.id);
    if (novo) await avisarEquipe(a, cfg, 'Mensagem recebida com o sistema fora do ar').catch(() => {});
    return;
  }
  a = await avisarMudanca(office, a.id);

  // fora do horário (ou no almoço): avisa o cliente; a IA continua atendendo
  const horario = a.grupo ? null : situacaoHorario(cfg);
  const fora = !!horario && !horario.aberto && ['ia', 'fila'].includes(a.status) && conexao.aviso_horario !== false;
  if (a.grupo) {
    if (novo) await avisarEquipe(a, cfg, 'Nova conversa de grupo na fila').catch(() => {});
  } else if (a.status === 'ia') {
    if (fora) await avisarHorario(a, cfg, horario).catch(() => {});
    await rodarAssistente(a, cfg, { textoIA, imagens });
  } else if (novo) {
    // sem IA: confirma o recebimento com o protocolo (fora do horário, o aviso já traz o protocolo)
    if (fora) await avisarHorario(a, cfg, horario).catch(() => {});
    else if (conexao.boas_vindas !== false) await enviarAoCliente(a, preencher(cfg.msg_sem_ia, valoresMensagem(a))).catch(() => {});
    await avisarEquipe(a, cfg, 'Novo atendimento na fila').catch(() => {});
  } else if (fora) {
    await avisarHorario(a, cfg, horario).catch(() => {});
  }
}

// Aviso de fora do horário / almoço: no máximo um a cada 3 horas por atendimento
async function avisarHorario(a, cfg, horario) {
  if (a.aviso_horario_em && Date.now() - new Date(a.aviso_horario_em).getTime() < 3 * 3600 * 1000) return;
  const modelo = horario.motivo === 'almoco' ? cfg.msg_almoco : cfg.msg_fora_horario;
  const texto = preencher(modelo, valoresMensagem(a, { horario: textoHorario(cfg), almoco: textoAlmoco(cfg), escritorio: await nomeEscritorio(a.office) }));
  if (!texto) return;
  await q('UPDATE atendimentos SET aviso_horario_em = NOW() WHERE id = $1', [a.id]);
  a.aviso_horario_em = new Date();
  await enviarAoCliente(a, texto);
}

async function rodarAssistente(a, cfg, { textoIA, imagens }) {
  const office = a.office;
  const setores = await setoresAtivos(office);
  // equipe para a IA (sem cadastro repetido que nunca foi usado)
  const equipe = (await todos(
    `SELECT u.id, u.nome, u.setores FROM usuarios u WHERE u.office = $1 AND u.ativo
        AND NOT (u.ultimo_acesso IS NULL AND EXISTS (SELECT 1 FROM usuarios o WHERE o.office = u.office AND o.id <> u.id AND lower(o.login) = lower(u.login)))
      ORDER BY u.nome`, [office]))
    .map((u) => ({ id: u.id, nome: u.nome, setoresIds: u.setores || [], setores: (u.setores || []).map((id) => setores.find((s) => s.id === id)?.nome).filter(Boolean) }));
  const contato = await um('SELECT * FROM contatos WHERE id = $1', [a.contato_id]);
  let r;
  try {
    r = await responderCliente({
      cfg, setores, equipe, contato, atendimento: a, escritorio: await nomeEscritorio(office),
      mensagem: textoIA, imagens,
      // documentos do envio em lote dos últimos 3 dias: "obrigado" depois deles encerra
      documentosEnviados: await todos(
        `SELECT arquivo_nome AS arquivo, to_char(enviado_em AT TIME ZONE INTERVAL '-03:00', 'DD/MM HH24:MI') AS data
           FROM lote_itens WHERE office = $1 AND contato_id = $2 AND status = 'enviado' AND enviado_em > NOW() - INTERVAL '3 days'
          ORDER BY enviado_em DESC LIMIT 10`, [office, a.contato_id]).catch(() => []),
      consultarProtocolos: async () => (await todos(
        `SELECT a.protocolo, a.status, a.assunto, s.nome AS setor, to_char(a.criado_em AT TIME ZONE INTERVAL '-03:00', 'DD/MM/YYYY') AS data
           FROM atendimentos a LEFT JOIN setores s ON s.id = a.setor_id
          WHERE a.office = $1 AND a.telefone = $2 ORDER BY a.criado_em DESC LIMIT 5`,
        [office, a.telefone]
      )),
    });
  } catch (err) {
    // IA fora do ar ou sem chave: o atendimento vai para a fila
    console.error(`[atend] IA falhou no atendimento ${a.protocolo}:`, err?.message || err);
    await q(`UPDATE atendimentos SET status = 'fila', fila_em = NOW() WHERE id = $1`, [a.id]);
    const b = await avisarMudanca(office, a.id);
    await gravarMensagem({ atendimento: b, autor: 'nota', autorNome: 'Sistema', corpo: `A assistente de IA não respondeu (${err?.message || 'erro'}). O atendimento foi para a fila.` });
    await enviarAoCliente(b, preencher(cfg.msg_sem_ia, valoresMensagem(b))).catch(() => {});
    return;
  }

  const { acoes } = r;
  const sets = ['ia_contexto = $2'];
  const vals = [a.id, JSON.stringify(r.contexto)];
  const add = (sql, v) => { vals.push(v); sets.push(sql.replace('?', `$${vals.length}`)); };
  if (acoes.setorId) add('setor_id = ?', acoes.setorId);
  const assunto = acoes.protocolo?.assunto || acoes.assunto;
  if (assunto) add('assunto = ?', assunto);
  if (acoes.protocolo) {
    add('prioridade = ?', acoes.protocolo.prioridade);
    sets.push('protocolo_registrado = TRUE');
    add('resumo = ?', acoes.protocolo.descricao);
  }
  await q(`UPDATE atendimentos SET ${sets.join(', ')} WHERE id = $1`, vals);
  if (acoes.contato && Object.keys(acoes.contato).length) {
    const c = acoes.contato;
    await q(
      `UPDATE contatos SET nome = CASE WHEN nome_manual OR (SELECT nome FROM agenda WHERE office = contatos.office AND telefone = contatos.telefone) IS NOT NULL THEN nome ELSE COALESCE($2, nome) END, empresa = COALESCE($3, empresa), documento = COALESCE($4, documento), email = COALESCE($5, email) WHERE id = $1`,
      [a.contato_id, c.nome || null, c.empresa || null, c.documento || null, c.email || null]
    );
    const doc = String(c.documento || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (doc.length >= 5) {
      await q(`INSERT INTO contato_identificadores (office, contato_id, tipo, numero) VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING`,
        [a.office, a.contato_id, doc.length === 11 ? 'cpf' : doc.length === 14 ? 'cnpj' : 'outro', doc]);
    }
  }

  let b = await buscarAtendimento(a.office, a.id);
  await enviarAoCliente(b, r.resposta, { autor: 'ia', autorNome: cfg.ia_nome || 'Assistente' }).catch(() => {});

  if (acoes.encerrar && !acoes.transferir && !acoes.protocolo) {
    await q(`UPDATE atendimentos SET resolvido_por_ia = TRUE, resumo = COALESCE(NULLIF($2, ''), resumo) WHERE id = $1`, [a.id, acoes.encerrar.resumo]);
    await finalizar(office, a.id, { porIA: true, motivo: acoes.encerrar.automatico ? 'cliente agradeceu' : null });
    return;
  }
  if (acoes.transferir || acoes.protocolo) {
    const resumo = acoes.transferir?.resumo || '';
    // cliente pediu uma pessoa: vai para a fila dela (no setor dela, se o atual não for)
    const pessoa = equipe.find((u) => u.id === acoes.transferir?.atendenteId) || null;
    const setorPessoa = pessoa && pessoa.setoresIds.length && !pessoa.setoresIds.includes(b.setor_id) ? pessoa.setoresIds[0] : null;
    await q(
      `UPDATE atendimentos SET status = 'fila', fila_em = NOW(),
              resumo = CASE WHEN $2 <> '' AND $3 THEN $2 ELSE resumo END,
              assunto = COALESCE(assunto, NULLIF($4, '')),
              atendente_id = $5, setor_id = COALESCE($6, setor_id)
        WHERE id = $1`,
      [a.id, resumo, comportamentos(cfg).resumo || !b.resumo, acoes.transferir?.motivo || '', pessoa?.id || null, setorPessoa]
    );
    b = await avisarMudanca(office, a.id);
    const quem = acoes.transferir?.automatico ? 'Transferido pelo sistema (a assistente avisou o cliente mas não concluiu a transferência)' : 'Transferido pela assistente';
    const destino = pessoa ? `para a fila de ${pessoa.nome}, a pedido do cliente` : b.setor_nome ? `para a fila do setor ${b.setor_nome}` : 'para a fila';
    await gravarMensagem({
      atendimento: b, autor: 'nota', autorNome: cfg.ia_nome || 'Assistente',
      corpo: `${quem} ${destino}.${acoes.transferir?.motivo ? `\nMotivo: ${acoes.transferir.motivo}` : ''}${resumo && comportamentos(cfg).resumo ? `\nResumo: ${resumo}` : ''}`,
    });
    if (pessoa) await avisarEquipe(b, cfg, 'Cliente pediu para falar com você', pessoa.id).catch(() => {});
    else await avisarEquipe(b, cfg, 'Cliente aguardando atendente').catch(() => {});
    return;
  }
  await avisarMudanca(office, a.id);
}

// Aviso no WhatsApp dos atendentes do setor (com WhatsApp no cadastro)
async function avisarEquipe(a, cfg, titulo, soPessoaId = null) {
  if (!ligado(cfg.avisar_equipe)) return;
  const equipe = await todos(
    `SELECT whatsapp FROM usuarios WHERE office = $1 AND ativo AND COALESCE(whatsapp, '') <> ''
        AND ($3::int IS NULL OR id = $3)
        AND ($3::int IS NOT NULL OR cardinality(setores) = 0 OR $2::int = ANY(setores))`,
    [a.office, a.setor_id, soPessoaId]
  );
  const vistos = new Set();
  const texto = `🔔 *${titulo}*\nProtocolo ${a.protocolo}${a.setor_nome ? ` · ${a.setor_nome}` : ''}\n`
    + `${a.contato_nome || formatarTelefone(a.telefone)}${a.contato_empresa ? ` (${a.contato_empresa})` : ''}`
    + `${a.assunto ? `\n📝 ${a.assunto}` : ''}`;
  for (const { whatsapp: numero } of equipe) {
    const k = chaveComparacao(numero);
    if (!k || vistos.has(k) || whatsapp.ehNumeroDeConexao(numero)) continue;
    vistos.add(k);
    await whatsapp.enviarTexto(a.conexao_id, numero.replace(/\D/g, ''), texto).catch((e) => console.error('[atend] aviso à equipe falhou:', e.message));
  }
}

// ---------------------------------------------------------------------------
// Ações do atendente
// ---------------------------------------------------------------------------
// conversa em andamento com outra pessoa: ninguém mais entra, só por transferência
export const comOutro = (a, usuario) => !!a && !a.grupo && a.status === 'atendimento' && a.atendente_id != null && a.atendente_id !== usuario?.id;
const avisoComOutro = (a) => `${a.atendente_nome || 'Outra pessoa'} está atendendo este cliente. Para entrar na conversa, puxe o atendimento (se tiver permissão) ou peça a transferência pelo Chat da equipe.`;
function travar(a, usuario) { if (comOutro(a, usuario)) throw new Error(avisoComOutro(a)); }

export async function assumir(office, id, usuario, { cumprimentar = true } = {}) {
  const a = await buscarAtendimento(office, id);
  if (!a) throw new Error('Atendimento não encontrado.');
  travar(a, usuario);
  if (a.grupo) throw new Error('Conversas de grupo ficam sempre abertas para toda a equipe: não são assumidas, transferidas nem finalizadas.');
  if (a.status === 'finalizado') throw new Error('Este atendimento já foi finalizado. Use Reabrir.');
  await q(
    `UPDATE atendimentos SET status = 'atendimento', atendente_id = $2, assumido_em = COALESCE(assumido_em, NOW()),
            fila_em = COALESCE(fila_em, NOW()) WHERE id = $1`,
    [id, usuario.id]
  );
  let b = await avisarMudanca(office, id);
  if (cumprimentar && a.atendente_id !== usuario.id) {
    const cfg = await lerConfig(office);
    await gravarMensagem({ atendimento: b, autor: 'nota', autorNome: 'Sistema', corpo: `${usuario.nome} assumiu o atendimento.` });
    if (b.grupo) return avisarMudanca(office, id); // no grupo não manda apresentação automática
    const txt = preencher(cfg.msg_assumir, valoresMensagem(b, { atendente: primeiroNome(usuario.nome) }));
    await enviarAoCliente(b, txt, { autor: 'atendente', autorId: usuario.id, autorNome: usuario.nome }).catch(() => {});
    await q('UPDATE atendimentos SET primeira_resposta_em = COALESCE(primeira_resposta_em, NOW()) WHERE id = $1', [id]);
    b = await avisarMudanca(office, id);
  }
  return b;
}

// "*Priscila:*" antes do texto que vai para o WhatsApp (o sistema já mostra o nome)
async function assinatura(office, usuario) {
  if (!ligado((await lerConfig(office)).assinar_mensagens)) return '';
  const nome = String(usuario?.nome || '').replace(/[*_~]/g, '').trim();
  return nome ? `*${nome}:*` : '';
}

export async function responder(office, id, usuario, texto, { responderA = null } = {}) {
  let a = await buscarAtendimento(office, id);
  if (!a) throw new Error('Atendimento não encontrado.');
  travar(a, usuario);
  let citar = null;
  if (responderA) {
    citar = await um('SELECT * FROM mensagens WHERE office = $1 AND id = $2 AND (conexao_id = $3 OR atendimento_id = $4)', [office, Number(responderA), a.conexao_id, a.id]);
    if (!citar || !citar.wa_id || citar.autor === 'nota') citar = null; // sem como citar no WhatsApp: vai sem a citação
  }
  // responder já assume (sem a mensagem de apresentação); grupo continua sem dono
  if (!a.grupo && (a.status !== 'atendimento' || !a.atendente_id)) a = await assumir(office, id, usuario, { cumprimentar: false });
  const assinado = await assinatura(office, usuario);
  const m = await enviarAoCliente(a, texto, { autor: 'atendente', autorId: usuario.id, autorNome: usuario.nome, noWhatsApp: assinado ? `${assinado}\n${texto}` : null, citar });
  await q('UPDATE atendimentos SET primeira_resposta_em = COALESCE(primeira_resposta_em, NOW()), nao_lidas = 0 WHERE id = $1', [id]);
  await avisarMudanca(office, id);
  return m;
}

export async function responderMidia(office, id, usuario, arquivo, legenda) {
  let a = await buscarAtendimento(office, id);
  if (!a) throw new Error('Atendimento não encontrado.');
  travar(a, usuario);
  if (!a.grupo && (a.status !== 'atendimento' || !a.atendente_id)) a = await assumir(office, id, usuario, { cumprimentar: false });
  const assinado = await assinatura(office, usuario);
  const r = await whatsapp.enviarMidia(a.conexao_id, a.telefone, arquivo, assinado ? (legenda ? `${assinado}\n${legenda}` : assinado.replace(/:\*$/, '*')) : legenda);
  const m = await gravarMensagem({
    atendimento: a, autor: 'atendente', autorId: usuario.id, autorNome: usuario.nome,
    corpo: r.tipo === 'documento' ? (legenda ? `[Documento] ${arquivo.nome} - ${legenda}` : arquivo.nome) : legenda || '', waId: r.waId, midia: { tipo: r.tipo, arquivo: r.arquivo },
  });
  await q('UPDATE atendimentos SET primeira_resposta_em = COALESCE(primeira_resposta_em, NOW()), nao_lidas = 0 WHERE id = $1', [id]);
  await avisarMudanca(office, id);
  return m;
}

// Apagar mensagem: as enviadas para o cliente somem do WhatsApp dele ("apagar para todos",
// até 2 dias depois); a nota interna só sai da conversa. O texto continua guardado.
export const PRAZO_APAGAR_MS = 48 * 3600 * 1000;

// Encaminhar: manda o texto (ou o arquivo) da mensagem para outro contato, abrindo
// (ou usando) a conversa com ele, como em "Nova conversa"
const MIME = { jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', webp: 'image/webp', gif: 'image/gif', ogg: 'audio/ogg', mp3: 'audio/mpeg', m4a: 'audio/mp4', webm: 'audio/webm', mp4: 'video/mp4', pdf: 'application/pdf' };
export async function encaminhar(office, msgId, usuario, { numero, nome, conexaoId }) {
  const m = await um('SELECT * FROM mensagens WHERE office = $1 AND id = $2', [office, msgId]);
  if (!m || m.autor === 'nota') throw new Error('Mensagem não encontrada.');
  const destino = await iniciarConversa(office, usuario, { conexaoId, numero, nome });
  let nova;
  if (m.midia_url) {
    const arquivo = path.basename(m.midia_url);
    let buffer;
    try { buffer = fs.readFileSync(path.join(PASTA_UPLOADS, arquivo)); } catch { throw new Error('O arquivo desta mensagem não está mais no sistema.'); }
    const ext = (arquivo.split('.').pop() || '').toLowerCase();
    const doc = m.midia_tipo === 'documento';
    const nomeArq = doc ? nomeDoDocumento(m.corpo, ext) || arquivo : arquivo;
    nova = await responderMidia(office, destino.id, usuario, { buffer, mimetype: MIME[ext] || 'application/octet-stream', nome: nomeArq }, doc ? '' : String(m.corpo || '').replace(/^\[(Vídeo|Figurinha)\]\s*/, ''));
  } else {
    if (!String(m.corpo || '').trim()) throw new Error('Esta mensagem não tem texto para encaminhar.');
    nova = await responder(office, destino.id, usuario, m.corpo);
  }
  return { atendimento: await buscarAtendimento(office, destino.id), mensagem: nova };
}
export async function apagarMensagem(office, msgId, usuario) {
  const m = await um('SELECT * FROM mensagens WHERE office = $1 AND id = $2', [office, msgId]);
  if (!m) throw new Error('Mensagem não encontrada.');
  if (m.apagada_em) throw new Error('Esta mensagem já foi apagada.');
  if (m.autor === 'cliente') throw new Error('Mensagem do cliente não pode ser apagada.');
  const gestor = usuario.papel === 'gestor';
  if (!gestor && m.autor_id !== usuario.id) throw new Error('Você só pode apagar as suas mensagens. O gestor pode apagar qualquer uma.');
  const a = await buscarAtendimento(office, m.atendimento_id);
  if (!a) throw new Error('Atendimento não encontrado.');
  if (!gestor) travar(a, usuario);
  if (m.autor !== 'nota') {
    if (!m.wa_id) throw new Error('Esta mensagem não chegou ao WhatsApp do cliente.');
    if (Date.now() - new Date(m.criado_em).getTime() > PRAZO_APAGAR_MS) throw new Error('O WhatsApp só deixa apagar para todos até 2 dias depois do envio.');
    await whatsapp.apagar(m.conexao_id || a.conexao_id, a.telefone, m.wa_id);
  }
  return marcarApagada(office, m, usuario.nome || 'Equipe');
}

async function marcarApagada(office, m, por) {
  const b = await um('UPDATE mensagens SET apagada_em = NOW(), apagada_por = $2 WHERE id = $1 AND apagada_em IS NULL RETURNING *', [m.id, por]);
  if (!b) return m;
  const dono = await um(`SELECT id, setor_id, atendente_id, status, grupo, conexao_id, ${SETORES_DO_ATENDENTE} FROM atendimentos WHERE id = $1`, [b.atendimento_id]);
  emitir(office, 'mensagem-apagada', b, dono);
  return b;
}

// Apagada no WhatsApp: pelo cliente, ou pelo celular da conexão
export async function mensagemApagadaNoWhatsApp({ conexaoId, office, waId, deMim }) {
  const m = await um('SELECT * FROM mensagens WHERE conexao_id = $1 AND wa_id = $2 AND apagada_em IS NULL', [conexaoId, waId]);
  if (!m) return;
  await marcarApagada(office, m, deMim ? 'Pelo celular' : 'Cliente');
}

// Editar mensagem: no WhatsApp do cliente só até 15 minutos depois do envio (regra do WhatsApp);
// nota interna, a qualquer hora. Mídia não se edita.
export const PRAZO_EDITAR_MS = 15 * 60 * 1000;
export async function editarMensagem(office, msgId, usuario, texto) {
  texto = String(texto || '').trim();
  if (!texto) throw new Error('Escreva a mensagem.');
  const m = await um('SELECT * FROM mensagens WHERE office = $1 AND id = $2', [office, msgId]);
  if (!m) throw new Error('Mensagem não encontrada.');
  if (m.apagada_em) throw new Error('Esta mensagem foi apagada.');
  if (m.autor === 'cliente') throw new Error('Mensagem do cliente não pode ser editada.');
  if (m.midia_url) throw new Error('Arquivo, foto e áudio não podem ser editados.');
  const gestor = usuario.papel === 'gestor';
  if (!gestor && m.autor_id !== usuario.id) throw new Error('Você só pode editar as suas mensagens. O gestor pode editar qualquer uma.');
  if (texto === m.corpo) return m;
  const a = await buscarAtendimento(office, m.atendimento_id);
  if (!a) throw new Error('Atendimento não encontrado.');
  if (!gestor) travar(a, usuario);
  if (m.autor !== 'nota') {
    if (!m.wa_id) throw new Error('Esta mensagem não chegou ao WhatsApp do cliente.');
    if (Date.now() - new Date(m.criado_em).getTime() > PRAZO_EDITAR_MS) throw new Error('O WhatsApp só deixa editar até 15 minutos depois do envio.');
    // mantém a assinatura ("*Nome:*") como foi enviada
    const assinado = m.autor === 'atendente' ? await assinatura(office, { nome: m.autor_nome }) : '';
    await whatsapp.editar(m.conexao_id || a.conexao_id, a.telefone, m.wa_id, assinado ? `${assinado}\n${texto}` : texto);
  }
  return marcarEditada(office, m, texto);
}

async function marcarEditada(office, m, texto) {
  const b = await um('UPDATE mensagens SET corpo = $2, editada_em = NOW() WHERE id = $1 RETURNING *', [m.id, texto]);
  const dono = await um(`SELECT id, setor_id, atendente_id, status, grupo, conexao_id, ${SETORES_DO_ATENDENTE} FROM atendimentos WHERE id = $1`, [b.atendimento_id]);
  emitir(office, 'mensagem-alterada', b, dono);
  return b;
}

// Editada no WhatsApp: pelo cliente, ou pelo celular da conexão
export async function mensagemEditadaNoWhatsApp({ conexaoId, office, waId, texto }) {
  const m = await um('SELECT * FROM mensagens WHERE conexao_id = $1 AND wa_id = $2 AND apagada_em IS NULL', [conexaoId, waId]);
  if (!m) return;
  // a assinatura volta junto quando a edição foi feita no celular: tira para guardar só o texto
  const limpo = m.autor === 'atendente' ? String(texto).replace(/^\*[^*\n]+:\*\n/, '') : String(texto);
  if (limpo === m.corpo) return;
  await marcarEditada(office, m, limpo);
}

export async function nota(office, id, usuario, texto) {
  const a = await buscarAtendimento(office, id);
  if (!a) throw new Error('Atendimento não encontrado.');
  return gravarMensagem({ atendimento: a, autor: 'nota', autorId: usuario.id, autorNome: usuario.nome, corpo: texto });
}

// Puxar: a conversa está com outra pessoa (que não finalizou) e passa para quem pediu.
// O cliente não recebe mensagem automática; fica nota interna e a pessoa anterior é avisada.
export async function puxar(office, id, usuario, { motivo = '' } = {}) {
  if (!pode(usuario, 'puxar')) throw new Error('Você não tem permissão para puxar atendimentos. Fale com um gestor.');
  const a = await buscarAtendimento(office, id);
  if (!a || a.grupo) throw new Error('Atendimento não encontrado.');
  if (!podeUsarConexao(usuario, a.conexao_id)) throw new Error(`Este atendimento está na conexão ${a.conexao_nome || 'de outro número'}, que não está liberada para você. Peça ao gestor em Ajustes › Equipe.`);
  if (a.status === 'finalizado') throw new Error('Este atendimento já foi finalizado. Use Reabrir.');
  if (!comOutro(a, usuario)) return a.atendente_id === usuario.id && a.status === 'atendimento' ? a : assumir(office, id, usuario);
  // só muda se ainda está com a mesma pessoa (duas pessoas puxando juntas: vale a primeira)
  const ok = await um(
    `UPDATE atendimentos SET atendente_id = $2 WHERE id = $1 AND status = 'atendimento' AND atendente_id = $3 RETURNING id`, [id, usuario.id, a.atendente_id]);
  if (!ok) throw new Error('O atendimento acabou de mudar de mãos. Veja com quem está agora.');
  const b = await avisarMudanca(office, id);
  const porque = String(motivo || '').trim().slice(0, 500);
  await gravarMensagem({ atendimento: b, autor: 'nota', autorId: usuario.id, autorNome: usuario.nome, corpo: `${usuario.nome} puxou o atendimento, que estava com ${a.atendente_nome || 'outra pessoa'}.${porque ? `\nMotivo: ${porque}` : ''}` });
  emitirPara(office, [a.atendente_id], 'puxado', { id, por: usuario.nome, por_id: usuario.id, cliente: a.contato_nome || a.telefone, motivo: porque });
  return b;
}

export async function transferir(office, id, usuario, { setorId = null, atendenteId = null, motivo = '' }) {
  const a = await buscarAtendimento(office, id);
  if (!a) throw new Error('Atendimento não encontrado.');
  if (a.grupo) throw new Error('Conversas de grupo ficam sempre abertas para toda a equipe: não são assumidas, transferidas nem finalizadas.');
  // transferir para si mesmo o que está com outra pessoa é puxar
  if (atendenteId === usuario.id && comOutro(a, usuario) && !pode(usuario, 'puxar')) throw new Error('Você não tem permissão para puxar atendimentos. Fale com um gestor.');
  if (setorId) {
    const s = await um('SELECT id FROM setores WHERE office = $1 AND id = $2', [office, setorId]);
    if (!s) throw new Error('Setor não encontrado.');
  }
  if (atendenteId) {
    const u = await um('SELECT id FROM usuarios WHERE office = $1 AND id = $2 AND ativo', [office, atendenteId]);
    if (!u) throw new Error('Atendente não encontrado.');
  }
  await q(
    `UPDATE atendimentos SET setor_id = COALESCE($2, setor_id), atendente_id = $3,
            status = CASE WHEN $3::int IS NULL THEN 'fila' ELSE 'atendimento' END,
            fila_em = COALESCE(fila_em, NOW()), assumido_em = CASE WHEN $3::int IS NULL THEN assumido_em ELSE COALESCE(assumido_em, NOW()) END
      WHERE id = $1`,
    [id, setorId || null, atendenteId || null]
  );
  const b = await avisarMudanca(office, id);
  const destino = [b.setor_nome && `setor ${b.setor_nome}`, b.atendente_nome].filter(Boolean).join(' · ');
  await gravarMensagem({ atendimento: b, autor: 'nota', autorId: usuario.id, autorNome: usuario.nome, corpo: `Transferido por ${usuario.nome} para ${destino || 'a fila'}.${motivo ? `\nMotivo: ${motivo}` : ''}` });
  if (!atendenteId) await avisarEquipe(b, await lerConfig(office), 'Atendimento transferido').catch(() => {});
  return b;
}

export async function finalizar(office, id, { usuario = null, porIA = false, enviarMensagem = true, motivo = null } = {}) {
  const a = await buscarAtendimento(office, id);
  if (!a) throw new Error('Atendimento não encontrado.');
  if (a.status === 'finalizado') return a;
  if (a.grupo) throw new Error('Conversas de grupo ficam sempre abertas para toda a equipe: não são assumidas, transferidas nem finalizadas.');
  const cfg = await lerConfig(office);
  const pedir = enviarMensagem && !a.grupo && ligado(cfg.pedir_avaliacao);
  await q(
    `UPDATE atendimentos SET status = 'finalizado', finalizado_em = NOW(), nao_lidas = 0,
            avaliacao_pedida_em = CASE WHEN $2 THEN NOW() ELSE NULL END WHERE id = $1`,
    [id, pedir]
  );
  const b = await avisarMudanca(office, id);
  await gravarMensagem({ atendimento: b, autor: 'nota', autorId: usuario?.id || null, autorNome: usuario?.nome || 'Sistema', corpo: porIA ? `Finalizado pela assistente (${motivo || 'atendimento concluído'}).` : `Finalizado por ${usuario?.nome || 'Sistema'}.` });
  if (enviarMensagem && !b.grupo) { // grupo: sem despedida nem pedido de avaliação automáticos
    const v = valoresMensagem(b, { atendente: primeiroNome(usuario?.nome) });
    const despedida = porIA ? '' : preencher(cfg.msg_finalizar, v);
    const texto = [despedida, pedir ? preencher(cfg.msg_avaliacao, v) : ''].filter(Boolean).join('\n\n');
    await enviarAoCliente(b, texto, { autor: 'sistema' }).catch(() => {});
  }
  return b;
}

export async function reabrir(office, id, usuario) {
  const a = await buscarAtendimento(office, id);
  if (!a) throw new Error('Atendimento não encontrado.');
  const outro = await abertoDoContato(office, a, usuario);
  // na mesma conexão não abre dois; em outra conexão, só segura se está com outra pessoa
  if (outro && (outro.conexao_id === a.conexao_id || outro.com_outro)) {
    // a tela leva até o atendimento aberto (ou oferece puxar, se está com outra pessoa)
    throw Object.assign(new Error(`Este contato já tem o atendimento ${outro.protocolo} aberto${outro.com_outro ? ` com ${outro.atendente || 'outra pessoa'}` : ''}.`), { dados: { aberto: outro } });
  }
  if (a.grupo) await q(`UPDATE atendimentos SET status = 'fila', atendente_id = NULL, finalizado_em = NULL, avaliacao_pedida_em = NULL WHERE id = $1`, [id]);
  else await q(`UPDATE atendimentos SET status = 'atendimento', atendente_id = $2, finalizado_em = NULL, avaliacao_pedida_em = NULL WHERE id = $1`, [id, usuario.id]);
  const b = await avisarMudanca(office, id);
  await gravarMensagem({ atendimento: b, autor: 'nota', autorId: usuario.id, autorNome: usuario.nome, corpo: `Reaberto por ${usuario.nome}.` });
  return b;
}

// Outro atendimento aberto do mesmo contato, em qualquer conexão (primeiro o desta).
// O finalizado é só histórico.
export async function abertoDoContato(office, a, usuario) {
  if (!a || a.grupo) return null;
  const o = await um(
    `SELECT x.id, x.protocolo, x.status, x.grupo, x.atendente_id, x.conexao_id, x.setor_id, x.ultima_mensagem_em,
            u.nome AS atendente_nome, u.setores AS atendente_setores, s.nome AS setor_nome, cx.nome AS conexao_nome
       FROM atendimentos x LEFT JOIN usuarios u ON u.id = x.atendente_id LEFT JOIN setores s ON s.id = x.setor_id
       LEFT JOIN conexoes cx ON cx.id = x.conexao_id
      WHERE x.office = $1 AND (x.telefone = $3 OR x.contato_id = $5) AND NOT x.grupo AND x.status <> 'finalizado' AND x.id <> $4 AND x.unido_a IS NULL
      ORDER BY (x.conexao_id = $2) DESC, x.ultima_mensagem_em DESC NULLS LAST LIMIT 1`,
    [office, a.conexao_id, a.telefone, a.id, a.contato_id]
  );
  if (!o) return null;
  return {
    id: o.id, protocolo: o.protocolo, status: o.status, telefone: a.telefone, conexao_id: o.conexao_id,
    atendente: o.atendente_nome, atendente_id: o.atendente_id, setor: o.setor_nome, ultima: o.ultima_mensagem_em,
    conexao: o.conexao_nome, outra_conexao: o.conexao_id !== a.conexao_id,
    com_outro: comOutro(o, usuario), pode_puxar: pode(usuario, 'puxar') && podeUsarConexao(usuario, o.conexao_id),
    pode_ver: podeVer(usuario, o),
  };
}

export async function marcarLido(office, id) {
  await q('UPDATE atendimentos SET nao_lidas = 0 WHERE office = $1 AND id = $2', [office, id]);
  return avisarMudanca(office, id);
}

// Atendente inicia a conversa com um número (nada é enviado até ele escrever)
// "Adicionar contato" (contato compartilhado no WhatsApp): cria ou acha pelo número
export async function salvarContato(office, { numero, nome }) {
  let digitos = String(numero || '').replace(/\D/g, '');
  if (digitos.length === 10 || digitos.length === 11) digitos = `55${digitos}`;
  if (digitos.length < 12) throw new Error('Informe o número com DDD.');
  const existia = !!(await um('SELECT 1 FROM contatos WHERE office = $1 AND telefone = $2', [office, digitos]));
  const c0 = await garantirContato(office, digitos, String(nome || '').trim() || null);
  const c = { ...c0, existia };
  if (nome && !c.nome) return { ...(await um('UPDATE contatos SET nome = $2, nome_manual = TRUE WHERE id = $1 RETURNING *', [c.id, String(nome).trim()])), existia };
  return c;
}

export async function iniciarConversa(office, usuario, { conexaoId, numero, nome, setorId, puxarDeOutro = false, motivo = '' }) {
  const conexao = await um('SELECT * FROM conexoes WHERE office = $1 AND id = $2', [office, conexaoId]);
  if (!conexao) throw new Error('Escolha a conexão de WhatsApp.');
  let digitos = String(numero || '').replace(/\D/g, '');
  if (digitos.length === 10 || digitos.length === 11) digitos = `55${digitos}`;
  if (digitos.length < 12) throw new Error('Informe o número com DDD.');
  const contato = await garantirContato(office, digitos, nome);
  if (nome && !contato.nome) await q('UPDATE contatos SET nome = $2 WHERE id = $1', [contato.id, nome]);
  // o cliente já está conversando com outra pessoa (em qualquer conexão): não abre outra conversa por cima
  const ocupado = await um(
    `SELECT a.id, a.conexao_id, a.atendente_id, a.status, a.grupo, a.ultima_mensagem_em, u.nome AS atendente_nome, s.nome AS setor_nome
       FROM atendimentos a LEFT JOIN setores s ON s.id = a.setor_id LEFT JOIN usuarios u ON u.id = a.atendente_id
      WHERE a.office = $1 AND a.telefone = $2 AND a.status = 'atendimento' AND NOT a.grupo AND a.atendente_id IS NOT NULL AND a.atendente_id <> $3
      ORDER BY (a.conexao_id = $4) DESC, a.ultima_mensagem_em DESC LIMIT 1`,
    [office, digitos, usuario.id, conexao.id]
  );
  if (ocupado && puxarDeOutro) return puxar(office, ocupado.id, usuario, { motivo });
  if (ocupado) {
    // a tela oferece puxar (ou falar com a pessoa pelo chat)
    throw Object.assign(new Error(avisoComOutro(ocupado)), { dados: { ocupado: {
      atendente: ocupado.atendente_nome, atendente_id: ocupado.atendente_id, setor: ocupado.setor_nome, ultima: ocupado.ultima_mensagem_em,
      pode_puxar: pode(usuario, 'puxar') && podeUsarConexao(usuario, ocupado.conexao_id),
    } } });
  }
  const aberto = await um(`SELECT id FROM atendimentos WHERE conexao_id = $1 AND telefone = $2 AND status <> 'finalizado'`, [conexao.id, digitos]);
  if (aberto) return buscarAtendimento(office, aberto.id);
  const a = await um(
    `INSERT INTO atendimentos (office, protocolo, conexao_id, contato_id, telefone, setor_id, atendente_id, status, fila_em, assumido_em, origem)
       VALUES ($1, $2, $3, $4, $5, $6, $7, 'atendimento', NOW(), NOW(), 'equipe') RETURNING id`,
    [office, await novoProtocolo(office), conexao.id, contato.id, digitos, setorId || conexao.setor_id, usuario.id]
  );
  return avisarMudanca(office, a.id);
}

export async function mensagensDo(office, id) {
  return todos('SELECT * FROM mensagens WHERE office = $1 AND atendimento_id = $2 ORDER BY criado_em, id', [office, id]);
}
