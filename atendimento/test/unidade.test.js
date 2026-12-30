// Testes das partes puras (sem banco e sem WhatsApp): node --test test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';

import { verificarBilhete } from '../src/sso.js';
import { chaveTelefone, jidDaChave, chaveComparacao, candidatosNumero, formatarTelefone, lerNota, primeiroNome } from '../src/util.js';
import { preencher, PADROES } from '../src/config.js';
import { formatarProtocolo, diaLocal } from '../src/db.js';
import { completarDias, paraCSV } from '../src/relatorios.js';
import { ferramentas, separarResumo, comportamentos, iaConversa, clienteAgradeceu, iaDespediu } from '../src/bot.js';
import { paraWhatsApp } from '../src/ia.js';
import { VERSAO, NOVIDADES } from '../src/versao.js';

function bilhete(payload, segredo) {
  const corpo = Buffer.from(JSON.stringify(payload)).toString('base64url');
  const assinatura = crypto.createHmac('sha256', segredo).update(corpo).digest('base64url');
  return `${corpo}.${assinatura}`;
}

test('bilhete do Hub: aceita válido, recusa adulterado, vencido e repetido', () => {
  const agora = 1_800_000_000;
  const p = { sub: 'ana', name: 'Ana', admin: true, office: 'esc1', exp: agora + 60, jti: 'j1' };
  const b = bilhete(p, 'segredo');
  assert.equal(verificarBilhete(b, 'outro', agora), null);
  assert.equal(verificarBilhete(b.replace(/.$/, 'x'), 'segredo', agora), null);
  assert.equal(verificarBilhete(bilhete({ ...p, jti: 'j2', exp: agora - 1 }, 'segredo'), 'segredo', agora), null);
  assert.equal(verificarBilhete(b, 'segredo', agora)?.sub, 'ana');
  assert.equal(verificarBilhete(b, 'segredo', agora), null, 'o mesmo bilhete não pode ser usado duas vezes');
  assert.equal(verificarBilhete(b, '', agora), null);
});

test('telefones: chave, JID, comparação com e sem o 9', () => {
  assert.equal(chaveTelefone('5562999998888:12@s.whatsapp.net'), '5562999998888');
  assert.equal(chaveTelefone('123456789:3@lid'), '123456789@lid');
  assert.equal(jidDaChave('5562999998888'), '5562999998888@s.whatsapp.net');
  assert.equal(jidDaChave('123@lid'), '123@lid');
  assert.equal(chaveComparacao('5562999998888'), chaveComparacao('556299998888'));
  assert.equal(chaveComparacao('123'), null);
  assert.deepEqual(candidatosNumero('(62) 99999-8888'), ['5562999998888', '556299998888']);
  assert.deepEqual(candidatosNumero('62 9999-8888'), ['556299998888', '5562999998888']);
  assert.equal(formatarTelefone('5562999998888'), '(62) 99999-8888');
  assert.equal(primeiroNome('  Maria  da Silva '), 'Maria');
});

test('nota da avaliação', () => {
  for (const [t, n] of [['5', 5], ['nota 4', 4], ['3 estrelas', 3], ['2/5', 2], ['⭐⭐⭐⭐', 4], ['1!', 1]]) assert.equal(lerNota(t), n, t);
  for (const t of ['6', 'obrigado', '5 reais', '', '10']) assert.equal(lerNota(t), 0, t);
});

test('modelos de mensagem e protocolo', () => {
  assert.equal(preencher('Olá {cliente}, protocolo *{protocolo}*{nada}', { cliente: 'Ana', protocolo: '20261203-0001' }), 'Olá Ana, protocolo *20261203-0001*');
  assert.equal(formatarProtocolo('20261203', 7), '20261203-0007');
  // 02:00 UTC de 4/12 ainda é 3/12 em Brasília
  assert.equal(diaLocal(new Date('2026-12-04T02:00:00Z')), '20261203');
});

test('comportamentos da IA: padrão liga os quatro e as ferramentas seguem o que está marcado', () => {
  const cfg = { ...PADROES };
  assert.deepEqual(comportamentos(cfg), { triagem: true, responder: true, protocolo: true, resumo: true });
  const setores = [{ id: 1, nome: 'Fiscal', descricao: '' }];
  const nomes = (c) => ferramentas(c, setores).map((f) => f.name).sort();
  assert.deepEqual(nomes(cfg), ['consultar_protocolos', 'definir_setor', 'encerrar_atendimento', 'identificar_cliente', 'registrar_protocolo', 'transferir_para_atendente']);
  assert.deepEqual(nomes({ ...cfg, ia_triagem: 'false', ia_protocolo: 'false', ia_responder: 'false' }), ['encerrar_atendimento', 'identificar_cliente', 'transferir_para_atendente']);
  assert.ok(!ferramentas(cfg, []).some((f) => f.name === 'definir_setor'), 'sem setores não há triagem');
  // só o resumo marcado: a IA não conversa com o cliente
  assert.equal(iaConversa({ ...cfg, ia_chave_anthropic: 'x', ia_triagem: 'false', ia_protocolo: 'false', ia_responder: 'false' }), false);
});

test('resumo para o atendente', () => {
  const r = separarResumo('RESUMO: Cliente quer a guia do DAS.\nPENDENTE: enviar a guia\nSUGESTÃO DE RESPOSTA: Oi! Já envio.');
  assert.deepEqual(r, { resumo: 'Cliente quer a guia do DAS.', pendente: 'enviar a guia', sugestao: 'Oi! Já envio.' });
  assert.equal(separarResumo('só texto').resumo, 'só texto');
});

test('relatórios: dias sem atendimento entram zerados; CSV com ; e BOM', () => {
  const dias = completarDias([{ dia: '2026-12-02', total: 3, ia: 1 }], '2026-12-01', '2026-12-03');
  assert.deepEqual(dias.map((d) => [d.dia, d.total]), [['2026-12-01', 0], ['2026-12-02', 3], ['2026-12-03', 0]]);
  const csv = paraCSV([{ a: 'x;y', b: 1 }]);
  assert.ok(csv.startsWith('﻿'));
  assert.ok(csv.includes('"x;y"'));
});

test('markdown vira formatação do WhatsApp', () => {
  assert.equal(paraWhatsApp('## Título\n**negrito**'), 'Título\n*negrito*');
});

test('versão visível bate com a primeira novidade', () => {
  assert.equal(NOVIDADES[0].versao, VERSAO);
});

test('acesso por setor e permissões', async () => {
  const { podeVer, condicaoSQL, permissoesEfetivas } = await import('../src/acesso.js');
  const livre = { id: 1, papel: 'atendente', setores: [] };
  const fiscal = { id: 2, papel: 'atendente', setores: [10] };
  assert.equal(podeVer(livre, { setor_id: 99, atendente_id: null, status: 'fila' }), true);
  assert.equal(podeVer(livre, { setor_id: null, atendente_id: null, status: 'ia' }), true);
  assert.equal(podeVer(fiscal, { setor_id: 10, atendente_id: null, status: 'fila' }), true);
  assert.equal(podeVer(fiscal, { setor_id: 11, atendente_id: null, status: 'fila' }), false);
  assert.equal(podeVer(fiscal, { setor_id: null, atendente_id: null, status: 'ia' }), false);
  assert.equal(podeVer(fiscal, { setor_id: 11, atendente_id: 2, status: 'atendimento' }), true);
  // permissões
  const semGrupo = { ...livre, permissoes: permissoesEfetivas('atendente', { grupos: false }) };
  assert.equal(podeVer(semGrupo, { setor_id: 1, atendente_id: null, status: 'fila', grupo: true }), false);
  const soMeus = { ...livre, permissoes: permissoesEfetivas('atendente', { ver_outros_atendentes: false, ver_fila: false }) };
  assert.equal(podeVer(soMeus, { setor_id: 1, atendente_id: 5, status: 'atendimento' }), false);
  assert.equal(podeVer(soMeus, { setor_id: 1, atendente_id: null, status: 'fila' }), false);
  assert.equal(podeVer(soMeus, { setor_id: 1, atendente_id: 1, status: 'fila' }), true);
  const todos = { ...fiscal, permissoes: permissoesEfetivas('atendente', { ver_outros_setores: true }, [10]) };
  assert.equal(podeVer(todos, { setor_id: 11, atendente_id: null, status: 'fila' }), true);
  // SQL com o mesmo critério
  assert.equal(condicaoSQL(livre, ['x']), null);
  const p = ['x'];
  assert.equal(condicaoSQL(fiscal, p), '(a.grupo OR (a.atendente_id = $3 OR ((a.setor_id = ANY($2::int[])))))');
  // grupo: aberto para quem tem a permissão, de qualquer setor e sem dono
  assert.equal(podeVer(fiscal, { setor_id: 11, atendente_id: null, status: 'fila', grupo: true }), true);
  assert.equal(condicaoSQL(semGrupo, ['x']), 'NOT a.grupo');
  assert.deepEqual(p, ['x', [10], 2]);
  assert.ok(condicaoSQL(soMeus, ['x']).includes("a.atendente_id IS NULL AND NOT (a.atendente_id IS NULL AND a.status IN ('ia', 'fila'))"));
  // conexões: só as marcadas; a própria conversa e conexão desconhecida continuam visíveis
  const soFiscalWa = { ...livre, conexoes: [7] };
  assert.equal(podeVer(soFiscalWa, { setor_id: 1, atendente_id: null, status: 'fila', conexao_id: 7 }), true);
  assert.equal(podeVer(soFiscalWa, { setor_id: 1, atendente_id: null, status: 'fila', conexao_id: 8 }), false);
  assert.equal(podeVer(soFiscalWa, { setor_id: 1, atendente_id: null, status: 'fila', grupo: true, conexao_id: 8 }), false);
  const pc = ['x'];
  assert.equal(condicaoSQL(soFiscalWa, pc), 'a.conexao_id = ANY($2::int[])');
  assert.deepEqual(pc, ['x', [7]]);
  assert.equal(condicaoSQL({ ...fiscal, conexoes: [7] }, ['x']), '(a.conexao_id = ANY($4::int[]) AND (a.grupo OR (a.atendente_id = $3 OR ((a.setor_id = ANY($2::int[]))))))');
  assert.equal(permissoesEfetivas('gestor', {}).relatorios, true);
  assert.equal(permissoesEfetivas('atendente', {}).relatorios, false);
});

test('IA prometeu transferir: o sistema percebe e acha o setor citado', async () => {
  const { prometeuTransferir, setorCitado } = await import('../src/bot.js');
  for (const x of ['Entendi! Vou direcionar sua solicitação para nossa equipe do Departamento Fiscal, que poderá te ajudar.',
    'Já estou te passando para um atendente.', 'Vou te transferir para a Dayse.', 'Estou encaminhando você ao setor Pessoal.',
    'Desculpe, não consegui concluir. Vou chamar alguém da equipe.']) assert.equal(prometeuTransferir(x), true, x);
  for (const x of ['Quer que eu te transfira para um atendente?', 'Posso te encaminhar para o fiscal, se preferir.', 'O valor da guia está no portal.', 'Seu protocolo é 20261204-0001.'])
    assert.equal(prometeuTransferir(x), false, x);
  const setores = [{ id: 1, nome: 'Fiscal' }, { id: 2, nome: 'Pessoal' }, { id: 3, nome: 'Contábil' }];
  assert.equal(setorCitado('Vou direcionar para o Departamento Fiscal, que poderá ajudar.', setores), 1);
  assert.equal(setorCitado('Vou passar para o setor contabil.', setores), 3);
  assert.equal(setorCitado('Vou passar para um atendente.', setores), null);
});

// 1.10.0: horário de funcionamento (fuso de Brasília)
import { situacaoHorario, textoHorario, validarHorario } from '../src/horario.js';
test('horário de funcionamento', () => {
  const cfg = { ...PADROES, horario_ativo: 'true' };
  const em = (iso) => situacaoHorario(cfg, new Date(iso));
  // 07/12/2026 é segunda-feira; Brasília = UTC-3
  assert.deepEqual(em('2026-12-07T10:00:00Z'), { aberto: false, motivo: 'fechado' }); // 7h
  assert.deepEqual(em('2026-12-07T11:00:00Z'), { aberto: true, motivo: null });       // 8h
  assert.deepEqual(em('2026-12-07T15:30:00Z'), { aberto: false, motivo: 'almoco' });  // 12h30
  assert.deepEqual(em('2026-12-07T17:00:00Z'), { aberto: true, motivo: null });       // 14h
  assert.deepEqual(em('2026-12-07T21:00:00Z'), { aberto: false, motivo: 'fechado' }); // 18h
  assert.deepEqual(em('2026-12-12T14:00:00Z'), { aberto: false, motivo: 'fechado' }); // sábado 11h
  assert.equal(situacaoHorario({ ...PADROES }, new Date()), null); // desligado
  assert.equal(textoHorario(cfg), 'segunda a sexta, das 8h às 18h (almoço das 12h às 14h)');
  assert.equal(textoHorario({ ...cfg, horario_dias: '1,3,5', almoco_ativo: 'false', horario_inicio: '07:30' }), 'seg, qua e sex, das 7h30 às 18h');
  assert.throws(() => validarHorario({ ...cfg, horario_fim: '07:00' }), /depois do início/);
  assert.throws(() => validarHorario({ ...cfg, horario_dias: '' }), /pelo menos um dia/);
});

test('IA encerra quando o cliente agradece e ela se despede', () => {
  for (const m of ['obrigado', 'Obrigada!!', 'valeu, era só isso', 'recebi, obrigado 🙏', 'muito obrigado pela ajuda']) assert.ok(clienteAgradeceu(m), m);
  for (const m of ['obrigado, mas preciso da guia do FGTS', 'obrigado? e o boleto', 'Qual o prazo?', 'oi']) assert.ok(!clienteAgradeceu(m), m);
  assert.ok(iaDespediu('De nada! 😊 Se precisar de mais alguma coisa, é só me chamar.'));
  assert.ok(!iaDespediu('O prazo é dia 20.'));
});

test('puxar atendimento: ligado por padrão e o gestor pode desligar', async () => {
  const { permissoesEfetivas } = await import('../src/acesso.js');
  assert.equal(permissoesEfetivas('atendente', null).puxar, true);
  assert.equal(permissoesEfetivas('atendente', { puxar: false }).puxar, false);
});

test('conversa sem setor com outro atendente: só de colega do mesmo setor', async () => {
  const { podeVer, permissoesEfetivas, condicaoSQL } = await import('../src/acesso.js');
  const u = { id: 2, papel: 'atendente', setores: [10], permissoes: permissoesEfetivas('atendente', { ver_sem_setor: true }, [10]) };
  const c = { setor_id: null, atendente_id: 1, status: 'atendimento' };
  assert.equal(podeVer(u, { ...c, atendente_setores: [10, 11] }), true);
  assert.equal(podeVer(u, { ...c, atendente_setores: [11] }), false);
  assert.equal(podeVer(u, { ...c, atendente_setores: [] }), false);
  assert.equal(podeVer(u, { ...c, atendente_id: null, status: 'fila' }), true);
  assert.ok(condicaoSQL(u, ['x']).includes('sa.setores && $2::int[]'));
  // quem pode ver outros setores continua vendo
  assert.equal(podeVer({ ...u, permissoes: { ...u.permissoes, ver_outros_setores: true } }, { ...c, atendente_setores: [11] }), true);
});

test('nome do documento separado da legenda', async () => {
  const { nomeDoDocumento } = await import('../src/util.js');
  assert.equal(nomeDoDocumento('[Documento] guia - dezembro.pdf - Segue a guia', 'pdf'), 'guia - dezembro.pdf');
  assert.equal(nomeDoDocumento('extrato.PDF', 'pdf'), 'extrato.PDF');
  assert.equal(nomeDoDocumento('[Documento] contrato', 'bin'), 'contrato');
});

test('IA: acha na base o trecho da pergunta e não deixa passar valor inventado', async () => {
  const { trechosDaBase, valoresSemFonte, responderCliente } = await import('../src/bot.js');
  const base = 'Verbas rescisórias pendentes;\n\nResposta: Vou direcionar seu atendimento ao departamento pessoal.\n\nSalario mínimo a previsão 1.743,00';
  const setores = [{ id: 1, nome: 'Fiscal', conhecimento: 'DAS vence dia 20' }, { id: 5, nome: 'Departamento Pessoal', conhecimento: base }];
  assert.deepEqual(trechosDaBase('qual o valor do salario minimo ?', setores), [{ setor: 'Departamento Pessoal', texto: 'Salario mínimo a previsão 1.743,00' }]);
  assert.deepEqual(trechosDaBase('bom dia', setores), []);
  assert.deepEqual(valoresSemFonte('É de R$ 1.320,00.', base), ['R$ 1.320,00']);
  assert.deepEqual(valoresSemFonte('É de R$ 1.743,00, ou 1743 reais.', base), []);
  assert.deepEqual(valoresSemFonte('Custa R$ 5.000,00', 'até 5 mil'), []);

  const rodada = async (respostas) => {
    const pedidos = [];
    const r = await responderCliente({
      cfg: { ia_responder: 'true', ia_triagem: 'true' }, setores, atendimento: { protocolo: 'P1' }, mensagem: 'qual o valor do salario minimo ?',
      rodar: async (_c, o) => { pedidos.push(o); return respostas[pedidos.length - 1]; },
    });
    return { r, pedidos };
  };
  const errada = 'Atualmente é de R$ 1.320,00, a partir de maio de 2023.';
  const certa = 'A previsão do salário mínimo é de R$ 1.743,00.';
  const ok = await rodada([certa]);
  assert.equal(ok.pedidos.length, 1);
  assert.match(ok.pedidos[0].mensagem, /Salario mínimo a previsão 1\.743,00/);
  assert.equal(ok.r.contexto.historico[0].content, 'qual o valor do salario minimo ?');
  const corrigida = await rodada([errada, certa]);
  assert.equal(corrigida.r.resposta, certa);
  assert.equal(corrigida.r.acoes.transferir, undefined);
  const insiste = await rodada([errada, errada]);
  assert.doesNotMatch(insiste.r.resposta, /1\.320/);
  assert.ok(insiste.r.acoes.transferir);

  // fugiu da pergunta sem transferir: refaz com a base; se insistir, transfere para o setor da base
  const { fugiuDaPergunta } = await import('../src/bot.js');
  const fuga = 'Atualmente, eu não tenho acesso a informações em tempo real sobre o valor do salário mínimo no Brasil. Recomendo que você consulte fontes oficiais, como o site do governo federal. Se precisar de mais alguma coisa, estou à disposição para ajudar!';
  assert.ok(fugiuDaPergunta(fuga));
  assert.ok(fugiuDaPergunta('Deseja que eu te encaminhe para nossa equipe?'));
  assert.ok(!fugiuDaPergunta(certa) && !fugiuDaPergunta('Olá, Maria! Qual é o nome da sua empresa?'));
  const refeita = await rodada([fuga, certa]);
  assert.equal(refeita.r.resposta, certa);
  assert.deepEqual(refeita.pedidos[1].historico, []);
  assert.match(refeita.pedidos[1].mensagem, /1\.743,00/);
  const foge = await rodada([fuga, fuga]);
  assert.ok(foge.r.acoes.transferir);
  assert.equal(foge.r.acoes.setorId, 5);
  assert.doesNotMatch(foge.r.resposta, /fontes oficiais/);
});

test('WhatsApp: nenhuma foto enviada junto com outras se perde', async () => {
  const { Conexao } = await import('../src/whatsapp.js');
  const chegaram = [];
  const c = new Conexao({
    handler: async (ev) => chegaram.push(ev), ehConexaoDoEscritorio: () => false, enviadaPeloSistema: () => false,
  }, 1, 'esc');
  c.grupos = true;
  c.nomeDoGrupo = async () => 'Grupo';
  let falhas = 0;
  c.baixarMidia = async (msg, cm) => {
    if (falhas > 0) { falhas--; throw new Error('rede'); }
    assert.ok(msg.message.imageMessage || msg.message.audioMessage, 'a mídia vai desembrulhada para o download');
    return { tipo: cm.imageMessage ? 'imagem' : 'audio', arquivo: `${msg.key.id}.jpg` };
  };
  const receber = (id, message) => c.aoReceber({ type: 'notify', messages: [{ key: { remoteJid: '1@g.us', participant: '5562999990000@s.whatsapp.net', id }, message, messageTimestamp: 1_800_000_000 }] });
  const chave = { senderKeyDistributionMessage: { groupId: '1@g.us' } };
  const album = (associationType) => ({ messageContextInfo: { messageAssociation: { associationType, parentMessageKey: { id: 'pai' } } } });

  await receber('so-chave', { ...chave });
  await receber('album', { albumMessage: { expectedImageCount: 2 } });
  await receber('f1', { ...chave, imageMessage: { url: 'x' } }); // a que sumia
  await receber('f2', { imageMessage: { url: 'x' } });
  await receber('f3', { ...album(1), associatedChildMessage: { message: { imageMessage: { url: 'x' } } } });
  await receber('a1', { ...chave, audioMessage: { url: 'x' } });
  await receber('hd', { ...album(10), associatedChildMessage: { message: { imageMessage: { url: 'x' } } } }); // cópia em HD
  await receber('hd2', { associatedChildMessage: { message: { ...album(5), videoMessage: { url: 'x' } } } });
  assert.deepEqual(chegaram.map((e) => e.waId), ['f1', 'f2', 'f3', 'a1']);
  assert.ok(chegaram.every((e) => e.midia));

  chegaram.length = 0;
  falhas = 1; // falha uma vez: tenta de novo
  await receber('f4', { imageMessage: { url: 'x' } });
  assert.equal(chegaram[0].midia.arquivo, 'f4.jpg');
  falhas = 2; // não baixou: avisa em vez de mostrar um balão vazio
  await receber('f5', { imageMessage: { url: 'x' } });
  assert.equal(chegaram[1].midia, null);
  assert.match(chegaram[1].texto, /não foi possível baixar/);
});

test('WhatsApp: recupera o que chegou com o sistema fora do ar, sem repetir o que ele mesmo enviou', async () => {
  const { Conexao } = await import('../src/whatsapp.js');
  const chegaram = [];
  const c = new Conexao({
    handler: async (ev) => { await new Promise((r) => setTimeout(r, ev.waId === 'c1' ? 20 : 0)); chegaram.push(ev); },
    ehConexaoDoEscritorio: () => false, enviadaPeloSistema: () => false,
  }, 1, 'esc');
  const agora = Date.now();
  c.ligadoEm = agora - 5000;
  const msg = (id, minutosAtras, fromMe = false) => ({ key: { remoteJid: '5562999990000@s.whatsapp.net', id, fromMe }, message: { conversation: id }, messageTimestamp: Math.floor((agora - minutosAtras * 60000) / 1000) });
  await Promise.all([
    c.chegou({ type: 'append', messages: [msg('c1', 30)] }),
    c.chegou({ type: 'append', messages: [msg('celular', 20, true)] }), // equipe respondeu pelo celular
    c.chegou({ type: 'append', messages: [msg('antiga', 25 * 60)] }),
    c.chegou({ type: 'append', messages: [msg('eco', 0, true)] }), // enviada agora pelo sistema
  ]);
  assert.deepEqual(chegaram.map((e) => [e.waId, e.deMim, e.atrasada]), [['c1', false, true], ['celular', true, true]]);
  await c.chegou({ type: 'notify', messages: [msg('viva', 0)] });
  assert.equal(chegaram[2].atrasada, false);
});

test('WhatsApp: leitura do QR Code reabre na hora, recusa explica o motivo e QR vencido se renova', async () => {
  const { Conexao } = await import('../src/whatsapp.js');
  const avisos = [];
  const id = 990001;
  const c = new Conexao({ avisar: (_, d) => avisos.push(d), aoConectar() {} }, id, 'esc');
  let inicios = 0;
  const sock = { user: { id: '5562999990000:1@s.whatsapp.net' }, end() {}, groupFetchAllParticipating: async () => ({}) };
  c.iniciar = async () => { inicios++; c.socket = sock; c.status = 'conectando'; };
  const fechar = (codigo) => c.aoMudarConexao(sock, { connection: 'close', lastDisconnect: { error: { message: 'x', output: { statusCode: codigo } } } });
  try {
    await c.iniciar();
    c.tentativas = 5; // já tinha caído várias vezes antes
    await c.aoMudarConexao(sock, { qr: 'https://wa.me/settings/linked_devices#abc' });
    assert.equal(c.status, 'qr');
    await c.aoMudarConexao(sock, { isNewLogin: true, qr: undefined });
    assert.equal(c.qr, null);
    await fechar(515);
    assert.equal(inicios, 2); // sem esperar
    await fechar(401);
    assert.match(c.erro, /leu o QR Code, mas o WhatsApp recusou/);
    assert.equal(c.status, 'desconectado');

    // sem leitura: renova duas vezes na hora e para na terceira, com aviso
    inicios = 0;
    for (let i = 0; i < 3; i++) { c.socket = sock; c.status = 'qr'; await fechar(408); }
    assert.equal(inicios, 2);
    assert.match(c.erro, /venceu/);

    c.socket = sock; c.status = 'qr';
    c.aoPedirPasskey(sock);
    assert.match(avisos.at(-1).erro, /passkey/);

    // desconectar cancela a reconexão agendada
    c.socket = sock; c.status = 'conectado';
    await fechar(503);
    assert.ok(c.religar);
    await c.parar(false);
    assert.equal(c.religar._destroyed, true);
    assert.ok(new Conexao({ avisar() {} }, id, 'esc').lerEventos().some((e) => /503/.test(e.texto))); // continua no arquivo
  } finally {
    clearTimeout(c.religar);
    (await import('node:fs')).rmSync(c.arquivoEventos, { force: true });
  }
});
