// Conexões de WhatsApp (Baileys), várias por escritório: cada conexão tem a
// própria sessão em DATA_DIR/wa/<id> e o próprio QR Code. Lógica herdada do
// TechSupportCRM (techsupport/server/whatsapp-baileys.ts): reconexão com
// espera crescente, contato "@lid" trocado pelo número real, número conferido
// com/sem o 9, mídia baixada, eco das mensagens do sistema ignorado.
// Este módulo não conhece atendimentos: entrega cada mensagem ao handler.
import makeWASocket, {
  DisconnectReason,
  useMultiFileAuthState,
  makeCacheableSignalKeyStore,
  fetchLatestBaileysVersion,
  downloadMediaMessage,
  generateMessageIDV2,
} from '@whiskeysockets/baileys';
import QRCode from 'qrcode';
import pino from 'pino';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { chaveTelefone, jidDaChave, candidatosNumero, chaveComparacao, formatarTelefone, textoDaMensagem, desembrulhar, copiaEmHD, contatosDoVcard } from './util.js';

const DATA_DIR = process.env.DATA_DIR || path.resolve('data');
export const PASTA_UPLOADS = path.join(DATA_DIR, 'uploads');
const PASTA_WA = path.join(DATA_DIR, 'wa');
fs.mkdirSync(PASTA_UPLOADS, { recursive: true });
fs.mkdirSync(PASTA_WA, { recursive: true });

const logger = pino({ level: 'silent' });
// mensagens recebidas com o sistema fora do ar: até quanto tempo atrás recuperar
const RECUPERAR_MS = 24 * 3600 * 1000;

export function salvarArquivo(buffer, ext, id) {
  const e = (ext || 'bin').replace(/[^a-z0-9]/gi, '').slice(0, 5).toLowerCase() || 'bin';
  const nome = `${Date.now()}-${String(id || Math.random().toString(36).slice(2)).replace(/[^A-Za-z0-9]/g, '').slice(0, 20)}.${e}`;
  fs.writeFileSync(path.join(PASTA_UPLOADS, nome), buffer);
  return nome;
}

// Áudio gravado no navegador (webm/mp4) -> OGG/Opus (mensagem de voz).
// Sem ffmpeg devolve null (vai como arquivo de áudio comum).
function paraOggOpus(entrada) {
  return new Promise((resolve) => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'atend-audio-'));
    const src = path.join(tmp, 'in');
    const dst = path.join(tmp, 'out.ogg');
    fs.writeFileSync(src, entrada);
    execFile('ffmpeg', ['-y', '-i', src, '-vn', '-c:a', 'libopus', '-b:a', '32k', '-ac', '1', '-ar', '48000', dst], { timeout: 60000 }, (err) => {
      const out = !err && fs.existsSync(dst) ? fs.readFileSync(dst) : null;
      if (err) console.error('[wa] ffmpeg não converteu o áudio:', err.message);
      fs.rmSync(tmp, { recursive: true, force: true });
      resolve(out);
    });
  });
}

export class Conexao {
  constructor(gerenciador, id, office) {
    this.g = gerenciador;
    this.id = id;
    this.office = office;
    this.socket = null;
    this.status = 'desconectado'; // desconectado | conectando | qr | conectado
    this.qr = null;
    this.erro = null;
    this.tentativas = 0;
    this.iniciando = false;
    this.parado = false;
    this.pasta = path.join(PASTA_WA, String(id));
    this.idsDoSistema = new Set(); // mensagens enviadas pelo sistema (o eco não é "atendente pelo celular")
    this.lidParaNumero = new Map();
    this.cacheNumero = new Map();
    this.grupos = false; // recebe mensagens de grupos? (opção da conexão)
    this.nomesGrupos = new Map(); // jid do grupo -> { nome, em }
    this.meusGrupos = null; // grupos em que este número está (null = ainda não consultado)
    this.gruposCriados = new Set(); // grupos que este número criou
  }

  // Nome (assunto) do grupo, guardado por 1 hora
  anotarGrupo(jid, meta) {
    this.meusGrupos?.add(jid);
    if (this.g.ehDaConexao(this, [meta.owner, meta.ownerPn])) this.gruposCriados.add(jid);
    else this.gruposCriados.delete(jid);
  }

  // Ao conectar: em quais grupos este número está e quais foram criados por ele
  async conhecerGrupos() {
    if (!this.grupos || !this.socket || this.status !== 'conectado') return;
    const todos = await this.socket.groupFetchAllParticipating();
    const ids = Object.keys(todos || {});
    if (!ids.length) return; // resposta vazia: não conclui nada
    this.meusGrupos = new Set(ids);
    this.gruposCriados = new Set();
    for (const jid of ids) this.anotarGrupo(jid, todos[jid]);
    console.log(`[wa] conexão #${this.id}: ${ids.length} grupos, ${this.gruposCriados.size} criados por ela`);
    await this.g.aoConhecerGrupos?.(this);
  }

  async nomeDoGrupo(jid) {
    const c = this.nomesGrupos.get(jid);
    if (c && Date.now() - c.em < 3600000) return c.nome;
    try {
      const meta = await this.socket?.groupMetadata(jid);
      const nome = meta?.subject || null;
      if (meta) this.anotarGrupo(jid, meta);
      this.nomesGrupos.set(jid, { nome, em: Date.now() });
      return nome;
    } catch {
      return c?.nome || null;
    }
  }

  temSessao() {
    try {
      const creds = JSON.parse(fs.readFileSync(path.join(this.pasta, 'creds.json'), 'utf8'));
      return !!creds?.me?.id;
    } catch {
      return false;
    }
  }

  mudar(status, extra = {}) {
    this.status = status;
    this.g.avisar(this, { status, ...extra });
  }

  async iniciar() {
    if (this.iniciando || (this.status === 'conectado' && this.socket)) return;
    this.iniciando = true;
    this.parado = false;
    this.erro = null;
    this.mudar('conectando');
    try {
      fs.mkdirSync(this.pasta, { recursive: true });
      // aparelho novo (vai ler o QR Code): se apresenta como WhatsApp Desktop para o
      // celular mandar o histórico completo; o sistema guarda só os últimos 30 dias
      const pareando = !this.temSessao();
      const { state, saveCreds } = await useMultiFileAuthState(this.pasta);
      const { version } = await fetchLatestBaileysVersion().catch(() => ({ version: undefined }));
      const sock = makeWASocket({
        ...(version ? { version } : {}),
        auth: { creds: state.creds, keys: makeCacheableSignalKeyStore(state.keys, logger) },
        printQRInTerminal: false,
        logger,
        browser: pareando ? ['Windows', 'Desktop', '10.0'] : ['Atendimento', 'Chrome', '124.0.0'],
        connectTimeoutMs: 60000,
        defaultQueryTimeoutMs: 60000,
        keepAliveIntervalMs: 30000,
        emitOwnEvents: true,
        markOnlineOnConnect: false,
        syncFullHistory: true,
        shouldSyncHistoryMessage: () => true,
      });
      this.socket = sock;
      this.ligadoEm = Date.now();
      sock.ev.on('creds.update', saveCreds);
      sock.ev.on('connection.update', (u) => this.aoMudarConexao(sock, u).catch((e) => console.error('[wa] connection.update:', e)));
      sock.ev.on('messages.upsert', (m) => this.chegou(m).catch((e) => console.error('[wa] messages.upsert:', e)));
      // tiques: entregue / lida das mensagens que este número enviou
      sock.ev.on('messages.update', (l) => this.aoStatus(l).catch((e) => console.error('[wa] messages.update:', e)));
      sock.ev.on('messaging-history.set', (h) => this.aoHistorico(h).catch((e) => console.error('[wa] histórico:', e)));
      // nomes salvos na agenda do celular (sincronizados depois de ler o QR Code)
      sock.ev.on('contacts.upsert', (l) => this.aoContatos(l).catch((e) => console.error('[wa] contatos:', e)));
      sock.ev.on('contacts.update', (l) => this.aoContatos(l).catch((e) => console.error('[wa] contatos:', e)));
      sock.ev.on('lid-mapping.update', (m) => this.aoContatos([], [m]).catch((e) => console.error('[wa] lid:', e)));
    } catch (err) {
      console.error(`[wa ${this.id}] erro ao iniciar:`, err);
      this.erro = err?.message || String(err);
      this.mudar('desconectado');
    } finally {
      this.iniciando = false;
    }
  }

  async aoMudarConexao(sock, { connection, lastDisconnect, qr }) {
    if (sock !== this.socket) return; // socket antigo
    if (qr) {
      this.qr = await QRCode.toDataURL(qr, { errorCorrectionLevel: 'M', margin: 2, width: 280 });
      this.mudar('qr', { qr: this.qr });
    }
    if (connection === 'open') {
      this.qr = null;
      this.tentativas = 0;
      this.erro = null;
      const numero = chaveTelefone(sock.user?.id || '');
      this.numero = numero;
      this.mudar('conectado', { numero });
      this.g.aoConectar?.(this, numero);
      this.conhecerGrupos().catch((e) => console.error(`[wa] conexão #${this.id}: erro ao consultar os grupos:`, e?.message || e));
    }
    if (connection === 'close') {
      const codigo = lastDisconnect?.error?.output?.statusCode;
      this.qr = null;
      this.socket = null;
      if (this.parado) return this.mudar('desconectado');
      if (codigo === DisconnectReason.loggedOut) {
        this.erro = 'O WhatsApp foi desconectado pelo celular. Leia o QR Code de novo.';
        this.limparSessao();
        return this.mudar('desconectado', { erro: this.erro });
      }
      if (codigo === DisconnectReason.connectionReplaced) {
        this.erro = 'Esta sessão foi aberta em outro lugar. Clique em Conectar para voltar.';
        return this.mudar('desconectado', { erro: this.erro });
      }
      // queda de rede/servidor: tenta sempre, esperando cada vez mais (até 1 min)
      this.tentativas++;
      const espera = Math.min(60000, 5000 * 2 ** Math.min(this.tentativas - 1, 4));
      this.erro = codigo ? `Conexão caiu (código ${codigo}). Reconectando...` : 'Reconectando...';
      this.mudar('conectando', { erro: this.erro });
      setTimeout(() => { if (!this.parado) this.iniciar(); }, espera);
    }
  }

  async parar(apagarSessao = false) {
    this.parado = true;
    const s = this.socket;
    this.socket = null;
    try {
      if (s && apagarSessao) await s.logout();
      else s?.end?.(undefined);
    } catch { /* já caiu */ }
    if (apagarSessao) this.limparSessao();
    this.qr = null;
    this.mudar('desconectado');
  }

  limparSessao() {
    try {
      fs.rmSync(this.pasta, { recursive: true, force: true });
    } catch (e) {
      console.error('[wa] erro ao limpar a sessão:', e.message);
    }
  }

  // JID da conversa: o número real quando o WhatsApp mandou o "@lid"
  chaveDoChat(remoteJid, alt) {
    if (!remoteJid.endsWith('@lid')) return chaveTelefone(remoteJid);
    if (alt && alt.endsWith('@s.whatsapp.net')) {
      this.lidParaNumero.set(remoteJid, alt);
      return chaveTelefone(alt);
    }
    const conhecido = this.lidParaNumero.get(remoteJid);
    return chaveTelefone(conhecido || remoteJid);
  }

  // status do WhatsApp: 2 servidor, 3 entregue, 4 lida, 5 ouvida
  async aoStatus(lista = []) {
    for (const u of lista || []) {
      const st = Number(u?.update?.status);
      if (!u?.key?.fromMe || !u.key.id || !(st >= 2)) continue;
      await this.g.status?.({ conexaoId: this.id, office: this.office, waId: u.key.id, status: st >= 4 ? 3 : st === 3 ? 2 : 1 });
    }
  }

  // Mensagens que chegaram com o sistema fora do ar ("append") são entregues na reconexão:
  // uma por vez, na ordem, para a resposta dada pelo celular entrar depois da pergunta do cliente
  chegou(lote) {
    if (lote.type === 'notify') return this.aoReceber(lote);
    this.filaAtrasadas = (this.filaAtrasadas || Promise.resolve()).then(() => this.aoReceber(lote))
      .catch((e) => console.error('[wa] mensagens atrasadas:', e));
    return this.filaAtrasadas;
  }

  // "append" também traz o eco do que o próprio sistema envia: esse não é atrasado
  valeRecuperar(msg) {
    const ts = Number(msg.messageTimestamp) * 1000;
    if (!ts || Date.now() - ts > RECUPERAR_MS) return false;
    return !msg.key.fromMe || ts < (this.ligadoEm || 0);
  }

  async aoReceber({ messages, type }) {
    const atrasada = type !== 'notify';
    for (const msg of messages || []) {
      const remote = msg.key?.remoteJid;
      if (!remote || !msg.message) continue;
      // grupos só quando a conexão aceita; listas, canais e status ficam de fora
      const grupo = remote.endsWith('@g.us');
      if (grupo ? !this.grupos : !(remote.endsWith('@s.whatsapp.net') || remote.endsWith('@lid'))) continue;
      if (atrasada && !this.valeRecuperar(msg)) continue;
      const conteudo = desembrulhar(msg.message);
      // "apagar para todos" feito no WhatsApp: tipo 0 (REVOKE) com o id da mensagem apagada
      if (conteudo.protocolMessage && Number(conteudo.protocolMessage.type || 0) === 0 && conteudo.protocolMessage.key?.id) {
        await this.g.apagada?.({ conexaoId: this.id, office: this.office, waId: conteudo.protocolMessage.key.id, deMim: !!msg.key.fromMe });
        continue;
      }
      // mensagem editada no WhatsApp: tipo 14 (MESSAGE_EDIT) com o id da original e o texto novo
      if (conteudo.protocolMessage && Number(conteudo.protocolMessage.type) === 14 && conteudo.protocolMessage.key?.id) {
        const novo = textoDaMensagem(desembrulhar(conteudo.protocolMessage.editedMessage || {}));
        if (novo != null) await this.g.editada?.({ conexaoId: this.id, office: this.office, waId: conteudo.protocolMessage.key.id, texto: novo });
        continue;
      }
      // no grupo, a chave da conversa (senderKeyDistributionMessage) vem junto com a primeira mensagem
      // de cada pessoa: não descartar por causa dela, senão a primeira foto sem legenda some
      if (conteudo.protocolMessage || conteudo.reactionMessage || copiaEmHD(msg.message)) continue;
      let texto = textoDaMensagem(conteudo);
      // no grupo, o que sai de outra conexão do escritório também é da equipe, não de um cliente
      const deMim = !!msg.key.fromMe || (grupo && this.g.ehConexaoDoEscritorio(this.office, [msg.key.participant, msg.key.participantAlt, msg.key.participantPn]));
      const waId = msg.key.id;
      if (grupo && waId && this.g.enviadaPeloSistema(this.office, waId)) continue;
      // eco do que o próprio sistema mandou: já está gravado
      if (deMim && waId && this.idsDoSistema.has(waId)) continue;

      let midia = null;
      // PDF com legenda vem embrulhado em documentWithCaptionMessage
      const cm = conteudo.documentWithCaptionMessage?.message || conteudo;
      if (cm.imageMessage || cm.audioMessage || cm.documentMessage || cm.videoMessage || cm.stickerMessage) {
        const baixar = () => this.baixarMidia({ ...msg, message: cm }, cm);
        midia = await baixar().catch(baixar).catch((e) => {
          console.error('[wa] erro ao baixar mídia:', e?.message || e);
          return null;
        });
        // não baixou: a equipe precisa saber que o cliente mandou algo
        if (!midia) texto = `${texto || '[Arquivo]'} (não foi possível baixar, veja no celular)`;
      }
      if (texto === null && !midia) continue;
      const vc = contatosDoVcard(conteudo);
      const contatos = vc.length ? vc : undefined;
      const ctx = Object.values(conteudo).find((v) => v && typeof v === 'object' && v.contextInfo?.stanzaId)?.contextInfo;
      const citacao = ctx ? { waId: ctx.stanzaId, texto: textoDaMensagem(desembrulhar(ctx.quotedMessage || {})) || '' } : undefined;
      const ts = Number(msg.messageTimestamp) ? Number(msg.messageTimestamp) * 1000 : Date.now();
      if (grupo) {
        // no grupo a conversa é o próprio grupo; quem escreveu vai em "remetente"
        const participante = msg.key.participantAlt || msg.key.participantPn || msg.key.participant || '';
        const numero = participante.endsWith('@lid') ? '' : chaveTelefone(participante);
        await this.g.handler?.({
          conexaoId: this.id,
          office: this.office,
          chave: remote,
          grupo: true,
          atrasada,
          nome: await this.nomeDoGrupo(remote),
          remetente: deMim ? null : (msg.pushName || (numero ? formatarTelefone(numero) : null)),
          texto: texto || '',
          deMim,
          waId,
          data: new Date(ts),
          midia,
          contatos,
          citacao,
        });
        continue;
      }
      const chave = this.chaveDoChat(remote, msg.key.remoteJidAlt || msg.key.senderPn);
      await this.g.handler?.({
        conexaoId: this.id,
        office: this.office,
        chave,
        atrasada,
        nome: deMim ? null : msg.pushName || null,
        texto: texto || '',
        deMim,
        waId,
        data: new Date(ts),
        midia,
        contatos,
        citacao,
      });
    }
  }

  // Histórico do celular: só texto (mídia antiga quase nunca baixa mais), últimos 30 dias
  // chave do contato: o número real (o "@lid" vira número quando o WhatsApp informa)
  chaveDoContato(c) {
    const ids = [c?.phoneNumber, c?.id, c?.lid].filter((j) => typeof j === 'string');
    if (ids.some((j) => j.endsWith('@g.us') || j.endsWith('@broadcast') || j.endsWith('@newsletter'))) return null;
    const pn = ids.find((j) => j.endsWith('@s.whatsapp.net'));
    const lid = ids.find((j) => j.endsWith('@lid'));
    if (pn) { if (lid) this.lidParaNumero.set(lid, pn); return chaveTelefone(pn); }
    return lid ? this.chaveDoChat(lid) : null;
  }

  // Nome como está salvo na agenda do celular ("name"; "notify" é o nome de perfil do cliente,
  // usado só em contato sem nome) e a troca do "@lid" pelo número real quando o WhatsApp informa
  async aoContatos(lista = [], mapas = []) {
    const itens = [];
    const trocas = new Map();
    for (const m of mapas || []) {
      if (m?.lid?.endsWith('@lid') && m?.pn?.endsWith('@s.whatsapp.net')) { this.lidParaNumero.set(m.lid, m.pn); trocas.set(chaveTelefone(m.lid), chaveTelefone(m.pn)); }
    }
    for (const c of lista || []) {
      const chave = this.chaveDoContato(c);
      if (!chave) continue;
      const lid = [c.id, c.lid].find((j) => typeof j === 'string' && j.endsWith('@lid'));
      if (lid && !chave.endsWith('@lid')) trocas.set(chaveTelefone(lid), chave);
      const nome = String(c?.name || '').trim();
      const perfil = String(c?.notify || c?.verifiedName || '').trim();
      if (nome || perfil) itens.push({ chave, nome, perfil });
    }
    if (itens.length || trocas.size) {
      await this.g.agenda?.({ conexaoId: this.id, office: this.office, itens, trocas: [...trocas].map(([lid, pn]) => ({ lid, pn })) });
    }
  }

  async aoHistorico({ messages = [], chats = [], contacts = [], lidPnMappings = [] }) {
    // agenda e números antes das conversas: os contatos novos já nascem com o nome e o número certos
    await this.aoContatos(contacts, lidPnMappings);
    const desde = Date.now() - 30 * 24 * 3600 * 1000;
    const nomes = new Map();
    for (const c of contacts) if (c?.id) nomes.set(c.id, c.name || c.notify || c.verifiedName || null);
    for (const c of chats) if (c?.id && c.name) nomes.set(c.id, c.name);
    const itens = [];
    for (const msg of messages) {
      const remote = msg.key?.remoteJid;
      if (!remote || !msg.message) continue;
      const grupo = remote.endsWith('@g.us');
      if (grupo ? !this.grupos : !(remote.endsWith('@s.whatsapp.net') || remote.endsWith('@lid'))) continue;
      const ts = Number(msg.messageTimestamp) * 1000;
      if (!ts || ts < desde) continue;
      const c = desembrulhar(msg.message);
      if (c.protocolMessage || c.reactionMessage) continue;
      let texto = textoDaMensagem(c);
      if (c.imageMessage) texto = `[Foto]${texto ? ` ${texto}` : ''}`;
      else if (c.audioMessage) texto = '[Áudio]';
      if (!texto) continue;
      const deMim = !!msg.key.fromMe;
      const chave = grupo ? remote : this.chaveDoChat(remote, msg.key.remoteJidAlt || msg.key.senderPn);
      itens.push({
        chave, grupo, deMim, texto, waId: msg.key.id, data: new Date(ts),
        nome: deMim || grupo ? null : msg.pushName || nomes.get(remote) || null,
        nomeGrupo: grupo ? nomes.get(remote) || null : null,
        remetente: grupo && !deMim ? msg.pushName || null : null,
      });
    }
    if (itens.length) await this.g.historico?.({ conexaoId: this.id, office: this.office, itens });
  }

  async baixarMidia(msg, c) {
    const buffer = await downloadMediaMessage(msg, 'buffer', {}, { logger, reuploadRequest: this.socket?.updateMediaMessage });
    if (c.imageMessage) {
      const mime = (c.imageMessage.mimetype || 'image/jpeg').split(';')[0];
      const nome = salvarArquivo(buffer, (mime.split('/')[1] || 'jpg').replace('jpeg', 'jpg'), msg.key.id);
      return { tipo: 'imagem', arquivo: nome, mime, buffer: buffer.length <= 5 * 1024 * 1024 ? buffer : null };
    }
    if (c.audioMessage) {
      const mime = c.audioMessage.mimetype || 'audio/ogg';
      return { tipo: 'audio', arquivo: salvarArquivo(buffer, 'ogg', msg.key.id), mime, buffer };
    }
    if (c.stickerMessage) {
      return { tipo: 'imagem', arquivo: salvarArquivo(buffer, 'webp', msg.key.id), mime: 'image/webp', buffer: null };
    }
    const d = c.documentMessage || c.videoMessage;
    const nomeOrig = c.documentMessage?.fileName || 'arquivo';
    const ext = (nomeOrig.split('.').pop() || (d.mimetype || '').split('/')[1] || 'bin');
    return { tipo: c.videoMessage ? 'video' : 'documento', arquivo: salvarArquivo(buffer, ext, msg.key.id), mime: d.mimetype || '', nomeOriginal: nomeOrig, buffer: null };
  }

  // Conta real do número no WhatsApp (muitos celulares estão sem o 9)
  async jidParaEnvio(chave) {
    if (String(chave).includes('@')) return chave;
    const digitos = String(chave).replace(/\D/g, '');
    if (this.cacheNumero.has(digitos)) return this.cacheNumero.get(digitos);
    for (const c of candidatosNumero(digitos)) {
      try {
        const r = await this.socket?.onWhatsApp(c);
        const hit = r?.find((x) => x.exists);
        if (hit?.jid) {
          this.cacheNumero.set(digitos, hit.jid);
          return hit.jid;
        }
      } catch (e) {
        console.error('[wa] não deu para conferir o número:', e?.message || e);
        break;
      }
    }
    return jidDaChave(candidatosNumero(digitos)[0]);
  }

  // editar uma mensagem de texto que esta conexão enviou
  async editar(chave, waId, texto) {
    if (!this.socket || this.status !== 'conectado') throw new Error('Esta conexão de WhatsApp não está conectada.');
    const jid = chave.endsWith('@g.us') ? chave : await this.jidParaEnvio(chave);
    await this.socket.sendMessage(jid, { text: texto, edit: { remoteJid: jid, fromMe: true, id: waId } });
  }

  // apagar para todos uma mensagem que esta conexão enviou
  async apagar(chave, waId) {
    if (!this.socket || this.status !== 'conectado') throw new Error('Esta conexão de WhatsApp não está conectada.');
    const jid = chave.endsWith('@g.us') ? chave : await this.jidParaEnvio(chave);
    await this.socket.sendMessage(jid, { delete: { remoteJid: jid, fromMe: true, id: waId } });
  }

  async enviar(chave, conteudo, { citar = null } = {}) {
    if (!this.socket || this.status !== 'conectado') throw new Error('Esta conexão de WhatsApp não está conectada.');
    const jid = chave.endsWith('@g.us') ? chave : await this.jidParaEnvio(chave);
    const quoted = citar?.waId ? { key: { remoteJid: jid, fromMe: !!citar.deMim, id: citar.waId }, message: { conversation: citar.texto || ' ' } } : undefined;
    // o id é marcado antes de enviar: em grupo, outra conexão do escritório pode receber a mensagem na mesma hora
    const id = generateMessageIDV2(this.socket.user?.id);
    this.idsDoSistema.add(id);
    if (this.idsDoSistema.size > 2000) this.idsDoSistema.delete(this.idsDoSistema.values().next().value);
    const enviada = await this.socket.sendMessage(jid, conteudo, { messageId: id, ...(quoted ? { quoted } : {}) });
    return enviada?.key?.id || null;
  }
}

class Gerenciador {
  constructor() {
    this.conexoes = new Map(); // id -> Conexao
    this.handler = null;
    this.aoMudar = null;
    this.aoConectar = null;
  }

  pegar(id, office) {
    let c = this.conexoes.get(Number(id));
    if (!c) {
      c = new Conexao(this, Number(id), office);
      this.conexoes.set(Number(id), c);
    }
    return c;
  }

  avisar(c, dados) {
    this.aoMudar?.(c.office, { id: c.id, ...dados });
  }

  estado(id) {
    const c = this.conexoes.get(Number(id));
    if (!c) return { status: 'desconectado', qr: null, erro: null };
    return { status: c.status, qr: c.qr, erro: c.erro, numero: c.numero || null };
  }

  // foto do perfil (miniatura): Buffer, ou null se não tem ou está escondida
  async fotoPerfil(id, chave, tipo = 'preview') {
    const c = this.conexoes.get(Number(id));
    if (!c?.socket || c.status !== 'conectado') throw new Error('Conexão fora do ar.');
    const jid = String(chave).includes('@') ? chave : await c.jidParaEnvio(chave);
    let url;
    try { url = await c.socket.profilePictureUrl(jid, tipo); } catch (e) {
      if (/not-authorized|item-not-found|401|404/i.test(`${e?.message} ${e?.output?.statusCode}`)) return null;
      throw e;
    }
    if (!url) return null;
    const r = await fetch(url, { signal: AbortSignal.timeout(15000) });
    if (!r.ok) return null;
    const b = Buffer.from(await r.arrayBuffer());
    return b.length > 0 && b.length < 5 * 1024 * 1024 ? b : null;
  }

  // liga/desliga o recebimento de grupos (opção "Receber grupos" da conexão)
  definirGrupos(id, office, aceita) {
    const c = this.pegar(id, office);
    const ligou = aceita && !c.grupos;
    c.grupos = !!aceita;
    if (ligou) c.conhecerGrupos().catch((e) => console.error('[wa] erro ao consultar os grupos:', e?.message || e));
  }

  async conectar(id, office) {
    await this.pegar(id, office).iniciar();
    return this.estado(id);
  }

  async desconectar(id, apagarSessao = true) {
    const c = this.conexoes.get(Number(id));
    if (c) await c.parar(apagarSessao);
    else if (apagarSessao) fs.rmSync(path.join(PASTA_WA, String(id)), { recursive: true, force: true });
  }

  async remover(id) {
    await this.desconectar(id, true);
    this.conexoes.delete(Number(id));
  }

  // Na subida do servidor: reconecta as conexões que já leram o QR Code
  async restaurar(lista) {
    for (const { id, office, grupos } of lista) {
      const c = this.pegar(id, office);
      c.grupos = !!grupos;
      if (c.temSessao()) {
        console.log(`[wa] restaurando a conexão #${id}`);
        c.iniciar();
      }
    }
  }

  async editar(id, chave, waId, texto) {
    const c = this.conexoes.get(Number(id));
    if (!c) throw new Error('Conexão de WhatsApp não encontrada ou desconectada.');
    return c.editar(chave, waId, texto);
  }

  async apagar(id, chave, waId) {
    const c = this.conexoes.get(Number(id));
    if (!c) throw new Error('Conexão de WhatsApp não encontrada ou desconectada.');
    return c.apagar(chave, waId);
  }

  async enviarTexto(id, chave, texto, opcoes = {}) {
    const c = this.conexoes.get(Number(id));
    if (!c) throw new Error('Conexão de WhatsApp não encontrada ou desconectada.');
    return c.enviar(chave, { text: texto }, opcoes);
  }

  async enviarMidia(id, chave, { buffer, mimetype, nome }, legenda = '') {
    const c = this.conexoes.get(Number(id));
    if (!c) throw new Error('Conexão de WhatsApp não encontrada ou desconectada.');
    const mime = (mimetype || 'application/octet-stream').split(';')[0];
    const ext = (String(nome).split('.').pop() || mime.split('/')[1] || 'bin').toLowerCase();
    let conteudo;
    let tipo;
    let arquivo;
    if (mime.startsWith('image/')) {
      arquivo = salvarArquivo(buffer, ext === 'jpeg' ? 'jpg' : ext);
      conteudo = { image: buffer, caption: legenda || undefined, mimetype: mime };
      tipo = 'imagem';
    } else if (mime.startsWith('audio/')) {
      const ogg = mime === 'audio/ogg' ? buffer : await paraOggOpus(buffer);
      const audio = ogg || buffer;
      arquivo = salvarArquivo(audio, ogg ? 'ogg' : ext);
      conteudo = ogg ? { audio, mimetype: 'audio/ogg; codecs=opus', ptt: true } : { audio, mimetype: mime };
      tipo = 'audio';
    } else {
      arquivo = salvarArquivo(buffer, ext);
      conteudo = { document: buffer, mimetype: mime, fileName: nome, caption: legenda || undefined };
      tipo = 'documento';
    }
    const waId = await c.enviar(chave, conteudo);
    return { waId, arquivo, tipo };
  }

  // a conexão está no ar (ou voltando) e recebe grupos?
  atendeGrupos(id) {
    const c = this.conexoes.get(Number(id));
    return !!c && c.grupos && (c.status === 'conectado' || c.status === 'conectando');
  }

  // a conexão pode responder neste grupo? (no ar, recebendo grupos e dentro dele)
  atendeGrupo(id, jid) {
    return this.atendeGrupos(id) && this.conexoes.get(Number(id)).meusGrupos?.has(jid) !== false;
  }

  // conexão do escritório que criou o grupo (null = outra pessoa criou, ou ainda não se sabe)
  criadoraDoGrupo(office, jid) {
    for (const c of this.conexoes.values()) if (c.office === office && c.gruposCriados.has(jid) && this.atendeGrupo(c.id, jid)) return c.id;
    return null;
  }

  // mensagem enviada pelo sistema por qualquer conexão do escritório
  enviadaPeloSistema(office, waId) {
    for (const c of this.conexoes.values()) if (c.office === office && c.idsDoSistema.has(waId)) return true;
    return false;
  }

  // quem escreveu no grupo é uma das conexões do escritório? (pelo número ou pelo código "@lid")
  ehConexaoDoEscritorio(office, jids) {
    for (const c of this.conexoes.values()) if (c.office === office && this.ehDaConexao(c, jids)) return true;
    return false;
  }

  ehDaConexao(c, jids) {
    const semAparelho = (j) => String(j || '').replace(/:\d+(?=@)/, '');
    const lid = semAparelho(c.socket?.user?.lid);
    const numero = c.numero ? chaveComparacao(c.numero) : '';
    return jids.filter((j) => typeof j === 'string' && j).some((j) => (j.endsWith('@lid')
      ? !!lid && semAparelho(j) === lid
      : !!numero && chaveComparacao(chaveTelefone(j)) === numero));
  }

  // é o número da própria conexão? (avisos internos nunca vão para ele)
  ehNumeroDeConexao(numero) {
    const k = chaveComparacao(numero);
    if (!k) return false;
    for (const c of this.conexoes.values()) if (c.numero && chaveComparacao(c.numero) === k) return true;
    return false;
  }

  conectadaDoEscritorio(office) {
    for (const c of this.conexoes.values()) if (c.office === office && c.status === 'conectado') return c.id;
    return null;
  }
}

export const whatsapp = new Gerenciador();
