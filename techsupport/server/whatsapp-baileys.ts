import makeWASocket, { 
  DisconnectReason, 
  useMultiFileAuthState,
  WASocket,
  proto,
  makeCacheableSignalKeyStore,
  jidNormalizedUser,
  fetchLatestBaileysVersion,
  downloadMediaMessage,
  WAMessage
} from '@whiskeysockets/baileys';
import { Boom } from '@hapi/boom';
import QRCode from 'qrcode';
import pino from 'pino';
import fs from 'fs';
import { execFile } from 'child_process';
import os from 'os';
import path from 'path';
import { fileURLToPath } from 'url';
import { pool } from './db';
import { mergeWhatsAppConversations } from './whatsapp-conversations';
import { aiService, WhatsAppConversationContext } from './aiService';
import { transcribeAudio, type AIImage } from './aiProvider';
import { storage } from './storage';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// Sessão do WhatsApp: no Docker fica direto no volume (WHATSAPP_AUTH_DIR=
// /data/whatsapp-auth). Antes ia por um link /app/whatsapp-auth -> /data, e a
// limpeza da sessão apagava o link e criava uma pasta comum no lugar: a
// sessão nova sumia a cada deploy e era preciso ler o QR Code de novo.
const AUTH_DIR = process.env.WHATSAPP_AUTH_DIR || path.join(__dirname, '../whatsapp-auth');

if (!fs.existsSync(AUTH_DIR)) {
  fs.mkdirSync(AUTH_DIR, { recursive: true });
}

// Arquivo de mídia do WhatsApp em uploads ("whatsapp-<hora>-<id>.<ext>"): o
// Chat mostra/toca pelo endereço /uploads/<arquivo>
function saveUpload(buffer: Buffer, ext: string, id?: string | null): string {
  const safeExt = (ext || 'bin').replace(/[^a-z0-9]/gi, '').slice(0, 5).toLowerCase() || 'bin';
  const filename = `whatsapp-${Date.now()}-${String(id || Math.random().toString(36).slice(2)).replace(/[^A-Za-z0-9]/g, '').slice(0, 20)}.${safeExt}`;
  const dir = path.join(process.cwd(), 'uploads');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, filename), buffer);
  return filename;
}

// Áudio gravado no navegador (webm/mp4) -> OGG/Opus, o formato da mensagem de
// voz do WhatsApp. Sem ffmpeg devolve null (vai como arquivo de áudio comum).
function toOggOpus(input: Buffer): Promise<Buffer | null> {
  return new Promise((resolve) => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-audio-'));
    const src = path.join(tmp, 'in'); const dst = path.join(tmp, 'out.ogg');
    fs.writeFileSync(src, input);
    execFile('ffmpeg', ['-y', '-i', src, '-vn', '-c:a', 'libopus', '-b:a', '32k', '-ac', '1', '-ar', '48000', dst], { timeout: 60000 }, (err) => {
      const out = !err && fs.existsSync(dst) ? fs.readFileSync(dst) : null;
      if (err) console.error('[WA] ffmpeg não converteu o áudio:', err.message);
      fs.rmSync(tmp, { recursive: true, force: true });
      resolve(out);
    });
  });
}

// foto/áudio recebido: texto mostrado no Chat, texto para a IA, imagem e anexo
interface IncomingMedia {
  display: string;
  botText: string;
  images: AIImage[];
  attachment?: { id: number; filename: string; size: number };
}

interface StoredMessage {
  id: string;
  remoteJid: string;
  fromMe: boolean;
  body: string;
  timestamp: number;
  contactName: string;
}

interface StoredContact {
  id: string;
  name: string;
  number: string;
  profilePictureUrl: string | null;
  lastMessageTime: number;
  unreadCount: number;
  status: string;
  conversationId: number | null;
}

interface Conversation {
  id: number;
  phoneNumber: string;
  contactName: string | null;
  status: string;
  attendantId: number | null;
  clientId: number | null;
  ticketId: number | null;
  lastMessageAt: Date | null;
  startedAt: Date | null;
  finishedAt: Date | null;
}

class WhatsAppBaileysService {
  private socket: WASocket | null = null;
  private qrCode: string | null = null;
  private connectionStatus: 'disconnected' | 'connecting' | 'authenticating' | 'connected' = 'disconnected';
  private onQrCodeUpdateCallbacks: ((qrCode: string) => void)[] = [];
  private onConnectionCallbacks: ((isConnected: boolean) => void)[] = [];
  private onMessageCallbacks: ((message: StoredMessage) => void)[] = [];
  private isInitializing = false;
  private reconnectAttempts = 0;
  private maxReconnectAttempts = 5;
  
  private messages: Map<string, StoredMessage[]> = new Map();
  private contacts: Map<string, StoredContact> = new Map();
  private lastError: string | null = null;
  // Conversation context per JID (phone number) for AI flow
  private waContexts: Map<string, WhatsAppConversationContext> = new Map();
  // Mensagens enviadas pelo próprio sistema (bot, avisos): o eco delas não
  // conta como "atendente respondeu"
  private systemSentIds: Set<string> = new Set();
  // Conversas em que uma pessoa respondeu (tela do chat ou celular): o G7Bot
  // fica quieto até este horário
  private botPausedUntil: Map<string, number> = new Map();
  private static BOT_PAUSE_MS = 2 * 60 * 60 * 1000;
  // cliente pediu atendente: o bot espera até alguém Finalizar (ou 12h)
  private static HUMAN_WAIT_MS = 12 * 60 * 60 * 1000;

  constructor() {
    console.log('WhatsApp Baileys Service inicializado');
    // Tentar auto-reconexão ao iniciar
    this.tryAutoReconnect();
  }

  private async tryAutoReconnect(): Promise<void> {
    const credsPath = path.join(AUTH_DIR, 'creds.json');
    
    if (fs.existsSync(credsPath)) {
      try {
        const credsContent = fs.readFileSync(credsPath, 'utf-8');
        const creds = JSON.parse(credsContent);
        
        // Verificar se há credenciais registradas (me.id indica que já foi autenticado)
        if (creds && creds.me && creds.me.id) {
          console.log('Sessão WhatsApp encontrada, tentando reconectar automaticamente...');
          setTimeout(async () => {
            try {
              const result = await this.initialize();
              if (result.success || result.status === 'connecting') {
                console.log('Auto-reconexão do WhatsApp iniciada com sucesso');
              } else {
                console.log('Auto-reconexão falhou:', result.message);
              }
            } catch (error) {
              console.error('Erro na auto-reconexão:', error);
            }
          }, 3000); // Aguardar 3 segundos após iniciar o servidor
        } else {
          console.log('Nenhuma sessão WhatsApp ativa encontrada. Escaneie o QR Code para conectar.');
        }
      } catch (error) {
        console.log('Erro ao ler credenciais do WhatsApp:', error);
      }
    } else {
      console.log('Nenhuma sessão WhatsApp salva. Escaneie o QR Code para conectar.');
    }
  }

  async initialize(): Promise<{ success: boolean; message: string; hasQrCode?: boolean; status: string }> {
    if (this.isInitializing) {
      return { success: false, message: 'Inicialização já em andamento', status: this.connectionStatus };
    }

    if (this.connectionStatus === 'connected' && this.socket) {
      return { success: true, message: 'WhatsApp já conectado', status: 'connected' };
    }

    this.isInitializing = true;
    this.connectionStatus = 'connecting';
    this.lastError = null;

    try {
      const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
      const { version } = await fetchLatestBaileysVersion();
      console.log(`Usando WhatsApp Web versão: ${version.join('.')}`);
      
      const logger = pino({ level: 'silent' });

      this.socket = makeWASocket({
        version,
        auth: {
          creds: state.creds,
          keys: makeCacheableSignalKeyStore(state.keys, logger)
        },
        printQRInTerminal: false,
        logger,
        browser: ['Chrome (Linux)', 'Chrome', '124.0.0'],
        connectTimeoutMs: 60000,
        defaultQueryTimeoutMs: 60000,
        keepAliveIntervalMs: 30000,
        emitOwnEvents: true,
        markOnlineOnConnect: false
      });

      this.socket.ev.on('creds.update', saveCreds);

      this.socket.ev.on('connection.update', async (update) => {
        const { connection, lastDisconnect, qr } = update;

        if (qr) {
          console.log('Novo QR Code recebido');
          this.connectionStatus = 'authenticating';
          try {
            this.qrCode = await QRCode.toDataURL(qr, {
              errorCorrectionLevel: 'M',
              margin: 2,
              width: 256
            });
            this.onQrCodeUpdateCallbacks.forEach(cb => cb(this.qrCode!));
          } catch (err) {
            console.error('Erro ao gerar QR Code:', err);
          }
        }

        if (connection === 'close') {
          const reason = (lastDisconnect?.error as Boom)?.output?.statusCode;
          const shouldReconnect = reason !== DisconnectReason.loggedOut;
          
          console.log('Conexão fechada, motivo:', reason);
          this.connectionStatus = 'disconnected';
          this.qrCode = null;
          this.isInitializing = false;

          if (reason === 405) {
            this.lastError = 'Conexão recusada pelo WhatsApp (erro 405). Tente novamente em alguns minutos.';
          } else if (reason === 401) {
            this.lastError = 'Sessão expirada. Escaneie o QR Code novamente.';
          } else if (reason) {
            this.lastError = `Conexão encerrada (código ${reason})`;
          }
          
          this.onConnectionCallbacks.forEach(cb => cb(false));

          if (reason === DisconnectReason.connectionReplaced) {
            // a mesma sessão foi aberta em outro lugar: reconectar só brigaria com ela
            this.lastError = 'O WhatsApp foi aberto em outro lugar com esta mesma sessão. Clique em Conectar para voltar.';
            console.log('Sessão substituída em outro lugar (440): sem reconexão automática');
          } else if (shouldReconnect) {
            // queda de rede/servidor do WhatsApp: tenta sempre, esperando cada vez
            // mais (5s, 10s, 20s... até 1 min) - antes desistia na 5ª tentativa
            this.reconnectAttempts++;
            const delay = Math.min(60000, 5000 * 2 ** Math.min(this.reconnectAttempts - 1, 4));
            console.log(`Tentando reconectar em ${delay / 1000}s... (tentativa ${this.reconnectAttempts})`);
            setTimeout(() => this.initialize(), delay);
          } else if (reason === DisconnectReason.loggedOut) {
            console.log('Usuário deslogou, limpando sessão...');
            await this.clearSession();
          }
        }

        if (connection === 'open') {
          console.log('WhatsApp conectado com sucesso!');
          this.connectionStatus = 'connected';
          this.qrCode = null;
          this.isInitializing = false;
          this.reconnectAttempts = 0;
          
          this.onConnectionCallbacks.forEach(cb => cb(true));
        }
      });

      this.socket.ev.on('messages.upsert', async (m) => {
        // isHistory: mensagens do histórico não disparam bot, apenas armazenamento
        const isHistory = m.type !== 'notify';

        for (const msg of m.messages) {
          if (msg.message && msg.key.remoteJid) {
            let messageText = this.extractMessageText(msg.message);
            // foto/áudio que o cliente mandou: baixa, transcreve o áudio e guarda a
            // foto (o G7Bot vê a imagem e ela vai anexada ao chamado)
            let media: IncomingMedia | null = null;
            if (!msg.key.fromMe && !isHistory && (msg.message.imageMessage || msg.message.audioMessage)) {
              media = await this.readIncomingMedia(msg);
              if (media) messageText = media.display;
            }
            if (messageText) {
              // contato "@lid": usa o número real (remoteJidAlt) como chave da
              // conversa - o mesmo cliente não vira duas conversas
              const chatJid = await this.resolveChatJid(msg.key.remoteJid, (msg.key as any).remoteJidAlt);
              // eco de aviso interno enviado em silêncio: não entra no Chat
              if (msg.key.fromMe && (this.silentPending.delete(`${chatJid}|${messageText}`) || (msg.key.id && this.silentSentIds.delete(msg.key.id)))) continue;
              const storedMessage: StoredMessage = {
                id: msg.key.id || Date.now().toString(),
                remoteJid: chatJid,
                fromMe: msg.key.fromMe || false,
                body: messageText,
                timestamp: (msg.messageTimestamp as number) * 1000 || Date.now(),
                // em mensagem nossa o pushName é o nosso, não o do cliente
                contactName: (!msg.key.fromMe && msg.pushName) || this.formatPhoneNumber(chatJid)
              };
              
              // resposta de nota (1 a 5) a uma conversa finalizada: grava a
              // avaliação e a conversa continua finalizada (não chama o G7Bot)
              const ratingCaptured = !msg.key.fromMe && !isHistory
                ? await this.tryCaptureRating(chatJid, messageText).catch((err) => {
                    console.error('[WA] Erro ao gravar a avaliação:', err);
                    return false;
                  })
                : false;
              await this.storeMessage(storedMessage, ratingCaptured);
              this.updateContact(chatJid, msg.key.fromMe ? '' : msg.pushName || '', storedMessage.timestamp, !msg.key.fromMe);
              this.onMessageCallbacks.forEach(cb => cb(storedMessage));
              
              // Resposta de uma pessoa pelo celular/WhatsApp Web: o G7Bot sai da conversa
              if (msg.key.fromMe && !isHistory && msg.key.id && !this.systemSentIds.has(msg.key.id)) {
                this.pauseBot(chatJid);
              }

              // Só responde via bot para mensagens NOVAS (não histórico) recebidas de terceiros
              if (!msg.key.fromMe && !isHistory && !ratingCaptured) {
                await this.runBot(chatJid, media ? media.botText : messageText, storedMessage.contactName, media);
              }
            }
          }
        }
      });

      return { 
        success: true, 
        message: 'WhatsApp inicializando, aguarde o QR Code', 
        hasQrCode: false,
        status: this.connectionStatus 
      };

    } catch (error) {
      console.error('Erro ao inicializar WhatsApp Baileys:', error);
      this.connectionStatus = 'disconnected';
      this.isInitializing = false;
      return { 
        success: false, 
        message: `Erro: ${error instanceof Error ? error.message : 'desconhecido'}`,
        status: 'disconnected'
      };
    }
  }

  private extractMessageText(message: proto.IMessage): string | null {
    if (message.conversation) return message.conversation;
    if (message.extendedTextMessage?.text) return message.extendedTextMessage.text;
    if (message.imageMessage?.caption) return `[Imagem] ${message.imageMessage.caption}`;
    if (message.videoMessage?.caption) return `[Vídeo] ${message.videoMessage.caption}`;
    if (message.documentMessage?.fileName) return `[Documento] ${message.documentMessage.fileName}`;
    if (message.audioMessage) return '[Áudio]';
    if (message.stickerMessage) return '[Sticker]';
    if (message.contactMessage?.displayName) return `[Contato] ${message.contactMessage.displayName}`;
    if (message.locationMessage) return '[Localização]';
    return null;
  }

  // número digitado -> conta real no WhatsApp ("...@s.whatsapp.net")
  private sendJidCache: Map<string, string> = new Map();
  // envios silenciosos ainda sem eco ("jid|texto")
  private silentPending: Set<string> = new Set();
  private silentSentIds: Set<string> = new Set();

  // Conta real do número no WhatsApp. Muitos celulares antigos estão
  // cadastrados sem o 9 (ex.: 55 62 9277-1254): mandar para o número com o 9
  // "funciona" mas não chega. Pergunta ao WhatsApp e, se não existir, tenta
  // a outra forma (com/sem o 9).
  private async resolveSendJid(to: string): Promise<string> {
    if (to.includes('@')) return to.trim();
    let digits = to.replace(/\D/g, '');
    if (digits.length === 10 || digits.length === 11) digits = `55${digits}`;
    const fallback = `${digits}@s.whatsapp.net`;
    const cached = this.sendJidCache.get(digits);
    if (cached) return cached;
    const candidates = [digits];
    if (/^55\d{2}9\d{8}$/.test(digits)) candidates.push(digits.slice(0, 4) + digits.slice(5)); // sem o 9
    else if (/^55\d{2}\d{8}$/.test(digits)) candidates.push(digits.slice(0, 4) + '9' + digits.slice(4)); // com o 9
    try {
      for (const c of candidates) {
        const r = await this.socket?.onWhatsApp(c);
        const hit = r?.find((x) => x.exists);
        if (hit?.jid) {
          this.sendJidCache.set(digits, hit.jid);
          if (c !== digits) console.log(`[WA] ${digits} está no WhatsApp como ${hit.jid}`);
          return hit.jid;
        }
      }
    } catch (err: any) {
      console.error('[WA] Não foi possível conferir o número no WhatsApp:', err?.message || err);
    }
    return fallback;
  }

  // "@lid" -> número real ("...@s.whatsapp.net"), aprendido do remoteJidAlt
  private lidToPhone: Map<string, string> = new Map();

  // JID usado como chave da conversa: o número real quando o WhatsApp mandou
  // o identificador "@lid". Ao descobrir o número, junta a conversa antiga do
  // "@lid" na do número.
  private async resolveChatJid(remoteJid: string, remoteJidAlt?: string | null): Promise<string> {
    if (!remoteJid.endsWith('@lid')) return remoteJid;
    if (remoteJidAlt && remoteJidAlt.endsWith('@s.whatsapp.net')) {
      if (this.lidToPhone.get(remoteJid) !== remoteJidAlt) {
        this.lidToPhone.set(remoteJid, remoteJidAlt);
        await mergeWhatsAppConversations(this.formatPhoneNumber(remoteJid), this.formatPhoneNumber(remoteJidAlt))
          .catch((err) => console.error('[WA] Erro ao juntar conversas do mesmo contato:', err));
      }
      return remoteJidAlt;
    }
    return this.lidToPhone.get(remoteJid) || remoteJid;
  }

  // G7Bot: responde a mensagem do cliente (ou fica quieto), abre o chamado e,
  // depois do chamado, finaliza a conversa - a não ser que o cliente peça
  // para falar com um atendente
  // Baixa a foto ou o áudio da mensagem. Foto: salva em uploads (anexo do
  // chamado) e vai para a IA. Áudio: transcrito pela OpenAI (o Claude não ouve).
  private async readIncomingMedia(msg: WAMessage): Promise<IncomingMedia | null> {
    const image = msg.message?.imageMessage;
    const audio = msg.message?.audioMessage;
    try {
      const buffer = (await downloadMediaMessage(msg, 'buffer', {}, {
        logger: pino({ level: 'silent' }) as any,
        reuploadRequest: this.socket!.updateMediaMessage,
      })) as Buffer;
      if (image) {
        const caption = (image.caption || '').trim();
        const mediaType = (image.mimetype || 'image/jpeg').split(';')[0];
        const ext = mediaType.split('/')[1]?.replace('jpeg', 'jpg') || 'jpg';
        const filename = saveUpload(buffer, ext, msg.key.id);
        return {
          // o endereço da foto vai no texto: o Chat mostra a imagem para o atendente
          display: `📷 Imagem${caption ? `: ${caption}` : ''}\n/uploads/${filename}`,
          botText: caption || '(o cliente enviou uma foto, sem texto)',
          images: buffer.length <= 5 * 1024 * 1024 ? [{ mediaType, base64: buffer.toString('base64') }] : [],
          attachment: { id: Date.now(), filename, size: buffer.length },
        };
      }
      if (audio) {
        const text = await transcribeAudio(buffer, audio.mimetype || 'audio/ogg').catch((err) => {
          console.error('[WA] Erro ao transcrever áudio:', err?.message || err);
          return null;
        });
        // guarda o áudio: o atendente ouve no Chat
        const audioFile = saveUpload(buffer, 'ogg', msg.key.id);
        return text
          ? { display: `🎤 Áudio: "${text}"\n/uploads/${audioFile}`, botText: text, images: [] }
          : { display: `🎤 Áudio\n/uploads/${audioFile}`, botText: '(áudio não transcrito)', images: [] };
      }
    } catch (err: any) {
      console.error('[WA] Erro ao baixar mídia:', err?.message || err);
    }
    return null;
  }

  private async runBot(jid: string, messageText: string, contactName: string, media: IncomingMedia | null = null): Promise<void> {
    console.log(`[WA-BOT] Mensagem recebida de ${contactName} (${jid}): "${messageText.substring(0, 80)}"`);
    try {

      const botBlock = await this.botBlockReason(jid);
      if (botBlock) {
        console.log(`[WA-BOT] Bot não responde ${jid}: ${botBlock}`);
        return;
      }

      let context: WhatsAppConversationContext | undefined = this.waContexts.get(jid);
      if (!context) {
        // número cadastrado como contato de um cliente: já sabe a empresa
        const known = await this.findClientContactByJid(jid);
        context = {
          history: [],
          identifiedClientId: known?.clientId ?? null,
          identifiedClientName: known?.clientName ?? null,
          identifiedContactId: known?.contactId ?? null,
        };
        if (known) console.log(`[WA-BOT] Número reconhecido: contato #${known.contactId} da empresa #${known.clientId}`);
      }

      if (media?.attachment) {
        context.pendingAttachments = [...(context.pendingAttachments || []), media.attachment];
      }
      console.log(`[WA-BOT] Contexto: empresa=${context.identifiedClientName || 'não identificada'}, histórico=${context.history.length} msgs`);
      console.log(`[WA-BOT] Chamando IA...`);

      const { reply, updatedContext, ticketCreated, humanRequested } = await aiService.handleWhatsAppMessage(
        messageText,
        context,
        storage,
        contactName,
        media?.images || []
      );

      // IA desligada ou sem chave (Configurações > Integrações): não responde
      if (!reply) {
        console.log('[WA-BOT] IA desligada ou sem chave - mensagem fica para o atendente');
        return;
      }
      console.log(`[WA-BOT] Resposta da IA: "${reply.substring(0, 100)}"`);

      if (updatedContext.history.length > 20) {
        updatedContext.history = updatedContext.history.slice(-20);
      }
      this.waContexts.set(jid, updatedContext);

      await this.sendMessage(jid, reply);
      console.log(`[WA-BOT] Resposta enviada para ${jid}`);

      if (ticketCreated) {
        console.log(`[WA-BOT] Chamado #${ticketCreated.id} criado via WhatsApp para ${contactName}`);
        // liga a conversa do Chat WhatsApp ao chamado e à empresa
        await pool.query(
          `UPDATE whatsapp_conversations SET ticket_id = $1, client_id = COALESCE($2, client_id), updated_at = NOW()
            WHERE id = (SELECT id FROM whatsapp_conversations WHERE phone_number = $3 ORDER BY created_at DESC LIMIT 1)`,
          [ticketCreated.id, updatedContext.identifiedClientId, this.formatPhoneNumber(jid)]
        ).catch((err) => console.error('[WA-BOT] Erro ao ligar a conversa ao chamado:', err));
      }
      if (updatedContext.identifiedClientId && !context.identifiedClientId) {
        console.log(`[WA-BOT] Empresa identificada: ${updatedContext.identifiedClientName} (ID: ${updatedContext.identifiedClientId})`);
      }

      if (humanRequested) {
        // cliente quer uma pessoa: bot sai e a conversa fica "Aguardando"
        // até alguém assumir (Finalizar devolve a conversa ao bot)
        this.pauseBot(jid, WhatsAppBaileysService.HUMAN_WAIT_MS);
        await this.notifyHumanRequested(jid, contactName, humanRequested.motivo)
          .catch((err) => console.error('[WA-BOT] Erro ao avisar sobre o pedido de atendente:', err));
      } else if (ticketCreated) {
        // chamado aberto: a conversa com o bot termina (vai para Finalizadas);
        // se o cliente escrever de novo, ela volta para Aguardando
        const conv = await pool.query(
          `SELECT id FROM whatsapp_conversations WHERE phone_number = $1 ORDER BY created_at DESC LIMIT 1`,
          [this.formatPhoneNumber(jid)]
        );
        if (conv.rows[0]) await this.finishConversation(conv.rows[0].id, false);
        this.waContexts.delete(jid);
        console.log(`[WA-BOT] Conversa ${jid} finalizada depois de abrir o chamado #${ticketCreated.id}`);
      }
    } catch (aiError: any) {
      console.error('[WA-BOT] ERRO ao gerar resposta via IA:', aiError?.message || aiError);
      console.error('[WA-BOT] Stack:', aiError?.stack?.split('\n').slice(0, 3).join(' | '));
    }
  }

  // Aviso ao número do administrador (Configurações > Integrações) de que um
  // cliente pediu para falar com uma pessoa no WhatsApp
  private async notifyHumanRequested(jid: string, contactName: string, motivo: string): Promise<void> {
    const phone = this.formatPhoneNumber(jid).replace('@lid', '');
    for (const to of await this.supportAlertNumbers()) {
      await this.sendMessage(
        to,
        `👤 *Cliente pedindo atendente no WhatsApp*\n\n${contactName} (${phone}) quer falar com uma pessoa.` +
          (motivo ? `\n📝 ${motivo}` : '') +
          `\n\nAbra o Chat WhatsApp e clique em Iniciar Atendimento.`,
        false
      );
    }
  }

  // Nota do cliente depois de Finalizar ("De 1 a 5..."): aceita "5", "nota 4",
  // "3 estrelas", "⭐⭐⭐⭐". Vale por 2 dias após o pedido.
  private async tryCaptureRating(jid: string, text: string): Promise<boolean> {
    const t = (text || '').trim();
    const stars = (t.match(/⭐/g) || []).length;
    const m = t.match(/^(?:nota\s*)?([1-5])(?:\s*(?:estrelas?|\/\s*5|de\s*5))?\s*[!.]*$/i);
    const rating = m ? Number(m[1]) : stars >= 1 && stars <= 5 && t.replace(/⭐|\s/g, '') === '' ? stars : 0;
    if (!rating) return false;
    const conv = await pool.query(
      `SELECT id, ticket_id, client_id, attendant_id, contact_name, farewell_after_rating
         FROM whatsapp_conversations
        WHERE phone_number = $1 AND status = 'finalizado'
          AND rating_requested_at > NOW() - INTERVAL '2 days'
        ORDER BY created_at DESC LIMIT 1`,
      [this.formatPhoneNumber(jid)]
    );
    const c = conv.rows[0];
    if (!c) return false;
    await this.saveRating({
      conversationId: c.id,
      ticketId: c.ticket_id || undefined,
      clientId: c.client_id || undefined,
      attendantId: c.attendant_id || undefined,
      rating,
    });
    await pool.query('UPDATE whatsapp_conversations SET rating_requested_at = NULL WHERE id = $1', [c.id]);
    const name = String(c.contact_name || '').trim().split(/\s+/)[0] || 'Cliente';
    let thanks = `Obrigado pela avaliação, ${name}! ${'⭐'.repeat(rating)}`;
    if (c.farewell_after_rating) {
      thanks += `\n\n👋🏻 Atendimento finalizado!\nObrigado por escolher a RedeG7 Soluções em TI 🔰🔐\nEstamos sempre à disposição 😉`;
    }
    await this.sendMessage(jid, thanks);
    console.log(`[WA] Avaliação ${rating}/5 gravada para a conversa #${c.id}`);
    return true;
  }

  // DDD + 8 últimos dígitos: compara números com/sem 55 e com/sem o 9
  private phoneKey(raw: string | null | undefined): string | null {
    let d = String(raw || '').split('@')[0].split(':')[0].replace(/\D/g, '');
    if (d.length >= 12 && d.startsWith('55')) d = d.slice(2);
    return d.length >= 10 ? d.slice(0, 2) + d.slice(-8) : null;
  }

  // é o número do próprio WhatsApp conectado ao sistema? (mensagem para si
  // mesmo cai em "Você" e não toca no celular de ninguém)
  isOwnNumber(phone: string | null | undefined): boolean {
    const own = this.phoneKey(this.socket?.user?.id);
    return !!own && own === this.phoneKey(phone);
  }

  // Quem recebe os avisos internos (chamado sem responsável, cliente pedindo
  // atendente): o "WhatsApp do Administrador" de Configurações > Integrações e
  // toda a equipe com WhatsApp no cadastro do usuário - nunca o próprio número
  // do sistema (mensagem para si mesmo não toca em ninguém)
  async supportAlertNumbers(): Promise<string[]> {
    const setting = await pool.query("SELECT value FROM system_settings WHERE key = 'whatsappAdminNumber'");
    const users = await pool.query(
      `SELECT phone FROM users
        WHERE role <> 'client' AND COALESCE(is_active, true) AND NOT COALESCE(is_blocked, false)
          AND COALESCE(phone, '') <> ''`
    );
    const seen = new Set<string>();
    const numbers: string[] = [];
    for (const raw of [String(setting.rows[0]?.value || '').trim(), ...users.rows.map((r: any) => r.phone)]) {
      const key = this.phoneKey(raw);
      if (!key || seen.has(key) || this.isOwnNumber(raw)) continue;
      seen.add(key);
      numbers.push(raw);
    }
    if (numbers.length === 0) console.log('[WA] Avisos internos: ninguém da equipe tem WhatsApp cadastrado (fora o próprio número do sistema)');
    return numbers;
  }

  // G7Bot pausado nesta conversa (uma pessoa respondeu) ou voltando a responder
  pauseBot(jidOrPhone: string, ms: number = WhatsAppBaileysService.BOT_PAUSE_MS): void {
    const jid = jidOrPhone.includes('@') ? jidOrPhone : `${jidOrPhone.replace(/\D/g, '')}@s.whatsapp.net`;
    this.botPausedUntil.set(jid, Date.now() + ms);
    console.log(`[WA-BOT] G7Bot pausado em ${jid} (atendente na conversa)`);
  }

  resumeBot(jidOrPhone: string): void {
    const jid = jidOrPhone.includes('@') ? jidOrPhone : `${jidOrPhone.replace(/\D/g, '')}@s.whatsapp.net`;
    this.botPausedUntil.delete(jid);
  }

  // Motivo para o G7Bot NÃO responder esta conversa (null = pode responder)
  private async botBlockReason(jid: string): Promise<string | null> {
    if (!jid.endsWith('@s.whatsapp.net') && !jid.endsWith('@lid')) return 'grupo, lista ou canal';
    const pausedUntil = this.botPausedUntil.get(jid);
    if (pausedUntil && pausedUntil > Date.now()) return 'atendente respondeu há pouco';
    if (pausedUntil) this.botPausedUntil.delete(jid);
    const conv = await pool.query(
      `SELECT status FROM whatsapp_conversations WHERE phone_number = $1 ORDER BY created_at DESC LIMIT 1`,
      [this.formatPhoneNumber(jid)]
    );
    if (conv.rows[0]?.status === 'atendendo') return 'conversa em atendimento por uma pessoa';
    return null;
  }

  // Contato de cliente com este WhatsApp (DDD + 8 últimos dígitos: com ou sem
  // 55 e com ou sem o 9 extra do celular)
  private async findClientContactByJid(jid: string): Promise<{ contactId: number; clientId: number; clientName: string } | null> {
    const key = (raw: string | null | undefined) => {
      let d = (raw || '').replace(/\D/g, '');
      if (d.length >= 12 && d.startsWith('55')) d = d.slice(2);
      return d.length >= 10 ? d.slice(0, 2) + d.slice(-8) : null;
    };
    const target = key(this.formatPhoneNumber(jid));
    if (!target) return null;
    const result = await pool.query(
      `SELECT cc.id, cc.client_id, cc.whatsapp, cc.phone, c.trade_name, c.business_name
         FROM client_contacts cc JOIN clients c ON c.id = cc.client_id
        WHERE COALESCE(cc.is_active, true) AND COALESCE(c.is_active, true)
          AND (COALESCE(cc.whatsapp, '') <> '' OR COALESCE(cc.phone, '') <> '')
        ORDER BY cc.is_primary DESC NULLS LAST, cc.id`
    );
    const row = result.rows.find((r: any) => key(r.whatsapp) === target || key(r.phone) === target);
    return row ? { contactId: row.id, clientId: row.client_id, clientName: row.trade_name || row.business_name } : null;
  }

  private formatPhoneNumber(jid: string): string {
    return jid.replace('@s.whatsapp.net', '').replace('@g.us', '');
  }

  private async storeMessage(message: StoredMessage, keepStatus = false): Promise<void> {
    const jid = message.remoteJid;
    const phoneNumber = this.formatPhoneNumber(jid);
    console.log(`Armazenando mensagem para ${jid}: "${message.body.substring(0, 30)}..." fromMe: ${message.fromMe}`);
    
    if (!this.messages.has(jid)) {
      this.messages.set(jid, []);
    }
    const messages = this.messages.get(jid)!;
    const exists = messages.find(m => m.id === message.id);
    if (!exists) {
      messages.push(message);
      messages.sort((a, b) => a.timestamp - b.timestamp);
      if (messages.length > 100) {
        messages.shift();
      }
      console.log(`Total de mensagens armazenadas para ${jid}: ${messages.length}`);
    }

    try {
      // mensagem nossa não dá nome ao cliente (antes a conversa virava "Você")
      let conversation = await this.getOrCreateConversation(phoneNumber, message.fromMe ? undefined : message.contactName);
      
      await pool.query(
        `INSERT INTO whatsapp_messages (conversation_id, phone_number, message_id, body, from_me, timestamp)
         VALUES ($1, $2, $3, $4, $5, $6)
         ON CONFLICT DO NOTHING`,
        [conversation.id, phoneNumber, message.id, message.body, message.fromMe, new Date(message.timestamp)]
      );

      await pool.query(
        `UPDATE whatsapp_conversations SET last_message_at = $1, updated_at = NOW() WHERE id = $2`,
        [new Date(message.timestamp), conversation.id]
      );

      if (!message.fromMe && conversation.status === 'finalizado' && !keepStatus) {
        await pool.query(
          // novo atendimento: solta o chamado e a avaliação do atendimento anterior
          `UPDATE whatsapp_conversations
              SET status = 'aguardando', ticket_id = NULL, attendant_id = NULL,
                  rating_requested_at = NULL, rating_token = NULL, rating_value = NULL,
                  rating_feedback = NULL, updated_at = NOW()
            WHERE id = $1`,
          [conversation.id]
        );
      }
    } catch (error) {
      console.error('Erro ao salvar mensagem no banco:', error);
    }
  }

  private async getOrCreateConversation(phoneNumber: string, contactName?: string): Promise<Conversation> {
    const result = await pool.query(
      `SELECT * FROM whatsapp_conversations WHERE phone_number = $1 ORDER BY created_at DESC LIMIT 1`,
      [phoneNumber]
    );
    
    if (result.rows.length > 0) {
      return result.rows[0] as Conversation;
    }

    // número cadastrado como contato de um cliente: a conversa já nasce
    // ligada à empresa (e com o nome do cadastro)
    const known = phoneNumber.includes('@') ? null : await this.findClientContactByJid(`${phoneNumber}@s.whatsapp.net`).catch(() => null);
    const insertResult = await pool.query(
      `INSERT INTO whatsapp_conversations (phone_number, contact_name, status, client_id)
       VALUES ($1, $2, 'aguardando', $3)
       RETURNING *`,
      [phoneNumber, contactName || null, known?.clientId ?? null]
    );
    
    return insertResult.rows[0] as Conversation;
  }

  // Abre (ou cria) a conversa com um número para o atendente escrever a
  // primeira mensagem - nada é enviado ao cliente aqui
  async openConversation(phone: string, contactName?: string | null): Promise<Conversation> {
    let key: string;
    if (phone.includes('@')) {
      key = this.formatPhoneNumber(phone);
    } else {
      // conta real no WhatsApp (com ou sem o 9), para cair na mesma conversa
      // em que o cliente responde
      const jid = this.connectionStatus === 'connected' ? await this.resolveSendJid(phone) : null;
      let digits = phone.replace(/\D/g, '');
      if (digits.length === 10 || digits.length === 11) digits = `55${digits}`;
      key = jid ? this.formatPhoneNumber(jid) : digits;
    }
    const conv: any = await this.getOrCreateConversation(key, contactName || undefined);
    if (contactName && !conv.contact_name) {
      await pool.query('UPDATE whatsapp_conversations SET contact_name = $1 WHERE id = $2', [contactName, conv.id]);
      conv.contact_name = contactName;
    }
    return conv;
  }

  // DDD + 8 últimos dígitos (público: a agenda do Chat compara números)
  phoneMatchKey(raw: string | null | undefined): string | null {
    return this.phoneKey(raw);
  }

  private async updateContact(jid: string, name: string, timestamp: number, incrementUnread: boolean): Promise<void> {
    const existing = this.contacts.get(jid);
    const phoneNumber = this.formatPhoneNumber(jid);
    
    this.contacts.set(jid, {
      id: jid,
      name: name || existing?.name || phoneNumber,
      number: phoneNumber,
      profilePictureUrl: existing?.profilePictureUrl || null,
      lastMessageTime: Math.max(timestamp, existing?.lastMessageTime || 0),
      unreadCount: incrementUnread ? (existing?.unreadCount || 0) + 1 : (existing?.unreadCount || 0),
      status: existing?.status || 'aguardando',
      conversationId: existing?.conversationId || null
    });

    if (name) {
      try {
        await pool.query(
          `UPDATE whatsapp_conversations SET contact_name = $1, updated_at = NOW() 
           WHERE phone_number = $2 AND (contact_name IS NULL OR contact_name = '')`,
          [name, phoneNumber]
        );
      } catch (error) {
        console.error('Erro ao atualizar nome do contato:', error);
      }
    }
  }

  async getConversationsByStatus(status: string, tenantId?: number | null): Promise<Conversation[]> {
    if (tenantId !== undefined && tenantId !== null) {
      const result = await pool.query(
        `SELECT * FROM whatsapp_conversations WHERE status = $1 AND tenant_id = $2 ORDER BY last_message_at DESC`,
        [status, tenantId]
      );
      return result.rows as Conversation[];
    }
    const result = await pool.query(
      `SELECT * FROM whatsapp_conversations WHERE status = $1 ORDER BY last_message_at DESC`,
      [status]
    );
    return result.rows as Conversation[];
  }

  async getAllConversations(tenantId?: number | null): Promise<Conversation[]> {
    if (tenantId !== undefined && tenantId !== null) {
      const result = await pool.query(
        `SELECT * FROM whatsapp_conversations WHERE tenant_id = $1 ORDER BY last_message_at DESC`,
        [tenantId]
      );
      return result.rows as Conversation[];
    }
    const result = await pool.query(
      `SELECT * FROM whatsapp_conversations ORDER BY last_message_at DESC`
    );
    return result.rows as Conversation[];
  }

  // Atendente respondeu pela tela do Chat: a conversa "aguardando" passa a ser
  // dele ("Em atendimento"), sem mensagem de apresentação
  async claimConversation(to: string, attendantId: number, tenantId?: number | null): Promise<void> {
    const phoneNumber = to.includes('@') ? this.formatPhoneNumber(to) : to.replace(/\D/g, '');
    await pool.query(
      `UPDATE whatsapp_conversations
          SET status = 'atendendo', attendant_id = $1, tenant_id = COALESCE(tenant_id, $3), started_at = NOW(), updated_at = NOW()
        WHERE id = (SELECT id FROM whatsapp_conversations WHERE phone_number = $2 ORDER BY created_at DESC LIMIT 1)
          AND status <> 'atendendo'`,
      [attendantId, phoneNumber, tenantId ?? null]
    );
  }

  async startAttending(conversationId: number, attendantId: number, attendantName: string, tenantId?: number | null): Promise<{ success: boolean; message: string }> {
    try {
      const convResult = await pool.query(
        `SELECT phone_number, contact_name, status FROM whatsapp_conversations WHERE id = $1`,
        [conversationId]
      );
      
      if (convResult.rows.length === 0) {
        return { success: false, message: 'Conversa não encontrada' };
      }
      
      const conversation = convResult.rows[0];
      // conversa já finalizada iniciada de novo pelo atendente: é um novo
      // atendimento, sem o chamado/avaliação do anterior
      if (conversation.status === 'finalizado') {
        await pool.query(
          `UPDATE whatsapp_conversations SET ticket_id = NULL, rating_requested_at = NULL,
                  rating_token = NULL, rating_value = NULL, rating_feedback = NULL WHERE id = $1`,
          [conversationId]
        );
      }
      
      await pool.query(
        `UPDATE whatsapp_conversations 
         SET status = 'atendendo', attendant_id = $1, tenant_id = $3, started_at = NOW(), updated_at = NOW() 
         WHERE id = $2`,
        [attendantId, conversationId, tenantId ?? null]
      );
      
      const greetingMessage = `Olá! Meu nome é ${attendantName} e darei continuidade em seu atendimento.`;
      await this.sendMessage(conversation.phone_number, greetingMessage);
      
      return { success: true, message: 'Atendimento iniciado' };
    } catch (error) {
      console.error('Erro ao iniciar atendimento:', error);
      return { success: false, message: `Erro: ${error}` };
    }
  }

  async finishConversation(conversationId: number, sendFarewellMessage: boolean = false, clientName?: string): Promise<{ success: boolean; message: string }> {
    try {
      const convResult = await pool.query(
        `SELECT phone_number, contact_name FROM whatsapp_conversations WHERE id = $1`,
        [conversationId]
      );
      
      if (convResult.rows.length === 0) {
        return { success: false, message: 'Conversa não encontrada' };
      }
      
      const conversation = convResult.rows[0];
      const name = clientName || conversation.contact_name || 'Cliente';
      
      await pool.query(
        `UPDATE whatsapp_conversations 
         SET status = 'finalizado', finished_at = NOW(), updated_at = NOW() 
         WHERE id = $1`,
        [conversationId]
      );
      
      if (sendFarewellMessage) {
        const farewellMessage = `👋🏻 Atendimento finalizado!\n${name}, obrigado por escolher a RedeG7 Soluções em TI 🔰🔐\nEstamos sempre à disposição 😉`;
        await this.sendMessage(conversation.phone_number, farewellMessage);
      }
      
      return { success: true, message: 'Conversa finalizada' };
    } catch (error) {
      console.error('Erro ao finalizar conversa:', error);
      return { success: false, message: `Erro: ${error}` };
    }
  }

  async saveRating(data: { conversationId: number; ticketId?: number; clientId?: number; attendantId?: number; rating: number; comment?: string }): Promise<{ success: boolean; message: string }> {
    try {
      await pool.query(
        `INSERT INTO service_ratings (conversation_id, ticket_id, client_id, attendant_id, rating, comment)
         VALUES ($1, $2, $3, $4, $5, $6)`,
        [data.conversationId, data.ticketId || null, data.clientId || null, data.attendantId || null, data.rating, data.comment || null]
      );
      return { success: true, message: 'Avaliação salva' };
    } catch (error) {
      console.error('Erro ao salvar avaliação:', error);
      return { success: false, message: `Erro: ${error}` };
    }
  }

  async getRatingsStats(): Promise<{ totalRatings: number; averageRating: number; ratingsByScore: Record<number, number> }> {
    try {
      const totalResult = await pool.query(`SELECT COUNT(*) as total, AVG(rating) as average FROM service_ratings`);
      const byScoreResult = await pool.query(`SELECT rating, COUNT(*) as count FROM service_ratings GROUP BY rating ORDER BY rating`);
      
      const ratingsByScore: Record<number, number> = {};
      byScoreResult.rows.forEach((row: { rating: number; count: string }) => {
        ratingsByScore[row.rating] = parseInt(row.count);
      });
      
      return {
        totalRatings: parseInt(totalResult.rows[0]?.total || '0'),
        averageRating: parseFloat(totalResult.rows[0]?.average || '0'),
        ratingsByScore
      };
    } catch (error) {
      console.error('Erro ao buscar estatísticas:', error);
      return { totalRatings: 0, averageRating: 0, ratingsByScore: {} };
    }
  }

  async linkTicketToConversation(conversationId: number, ticketId: number): Promise<{ success: boolean; message: string }> {
    try {
      await pool.query(
        `UPDATE whatsapp_conversations SET ticket_id = $1, updated_at = NOW() WHERE id = $2`,
        [ticketId, conversationId]
      );
      return { success: true, message: 'Chamado vinculado à conversa' };
    } catch (error) {
      console.error('Erro ao vincular chamado:', error);
      return { success: false, message: `Erro: ${error}` };
    }
  }

  async getConversationMessages(conversationId: number): Promise<StoredMessage[]> {
    try {
      const result = await pool.query(
        `SELECT * FROM whatsapp_messages WHERE conversation_id = $1 ORDER BY timestamp ASC`,
        [conversationId]
      );
      return result.rows.map(row => ({
        id: row.message_id || row.id.toString(),
        remoteJid: `${row.phone_number}@s.whatsapp.net`,
        fromMe: row.from_me,
        body: row.body,
        timestamp: new Date(row.timestamp).getTime(),
        contactName: row.from_me ? 'Você' : row.phone_number
      }));
    } catch (error) {
      console.error('Erro ao buscar mensagens:', error);
      return [];
    }
  }

  // Envia foto, arquivo ou áudio pelo Chat WhatsApp (o atendente). A cópia
  // fica em uploads e a mensagem no Chat aponta para ela.
  async sendMedia(
    to: string,
    file: { buffer: Buffer; mimetype: string; fileName: string },
    caption = ''
  ): Promise<{ success: boolean; message: string }> {
    if (!this.socket || this.connectionStatus !== 'connected') {
      return { success: false, message: 'WhatsApp não está conectado' };
    }
    try {
      const jid = await this.resolveSendJid(to);
      const mimetype = (file.mimetype || 'application/octet-stream').split(';')[0];
      const ext = (file.fileName.split('.').pop() || mimetype.split('/')[1] || 'bin').toLowerCase();
      let content: any;
      let display: string;
      if (mimetype.startsWith('image/')) {
        const saved = saveUpload(file.buffer, ext === 'jpeg' ? 'jpg' : ext);
        content = { image: file.buffer, caption: caption || undefined, mimetype };
        display = `📷 Imagem${caption ? `: ${caption}` : ''}\n/uploads/${saved}`;
      } else if (mimetype.startsWith('audio/')) {
        const ogg = mimetype === 'audio/ogg' ? file.buffer : await toOggOpus(file.buffer);
        const audio = ogg || file.buffer;
        const saved = saveUpload(audio, ogg ? 'ogg' : ext);
        content = ogg
          ? { audio, mimetype: 'audio/ogg; codecs=opus', ptt: true }
          : { audio, mimetype };
        display = `🎤 Áudio\n/uploads/${saved}`;
      } else {
        const saved = saveUpload(file.buffer, ext);
        content = { document: file.buffer, mimetype, fileName: file.fileName, caption: caption || undefined };
        display = `📎 ${file.fileName}${caption ? ` - ${caption}` : ''}\n/uploads/${saved}`;
      }
      const sent = await this.socket.sendMessage(jid, content);
      const id = sent?.key?.id || `media-${Date.now()}`;
      this.systemSentIds.add(id);
      await this.storeMessage({ id, remoteJid: jid, fromMe: true, body: display, timestamp: Date.now(), contactName: 'Você' });
      // o eco do WhatsApp pode ter gravado antes o texto sem o arquivo
      await pool.query('UPDATE whatsapp_messages SET body = $1 WHERE message_id = $2', [display, id]);
      this.updateContact(jid, '', Date.now(), false);
      console.log(`Mídia enviada para ${jid} (${mimetype})`);
      return { success: true, message: 'Enviado' };
    } catch (error) {
      console.error('Erro ao enviar mídia:', error);
      return { success: false, message: `Erro: ${error instanceof Error ? error.message : 'desconhecido'}` };
    }
  }

  async sendMessage(to: string, message: string, storeInternally: boolean = true): Promise<{ success: boolean; message: string }> {
    if (!this.socket || this.connectionStatus !== 'connected') {
      return { success: false, message: 'WhatsApp não está conectado' };
    }

    try {
      // JID completo (ex.: "...@lid", identificador que o WhatsApp usa no lugar
      // do número em alguns contatos) vai como está; só dígitos = número, com a
      // conta real conferida no WhatsApp (com ou sem o 9 do celular)
      const formattedNumber = await this.resolveSendJid(to);
      // aviso interno (técnico, administrador): o eco não vira mensagem do Chat
      if (!storeInternally) {
        this.silentPending.add(`${formattedNumber}|${message}`);
        if (this.silentPending.size > 200) this.silentPending.delete(this.silentPending.values().next().value as string);
      }

      const sentMsg = await this.socket.sendMessage(formattedNumber, { text: message });
      if (sentMsg?.key?.id) {
        this.systemSentIds.add(sentMsg.key.id);
        if (!storeInternally) this.silentSentIds.add(sentMsg.key.id);
        if (this.systemSentIds.size > 1000) {
          this.systemSentIds.delete(this.systemSentIds.values().next().value as string);
        }
      }
      
      if (storeInternally) {
        const storedMessage: StoredMessage = {
          id: sentMsg?.key?.id || Date.now().toString(),
          remoteJid: formattedNumber,
          fromMe: true,
          body: message,
          timestamp: Date.now(),
          contactName: 'Você'
        };
        this.storeMessage(storedMessage);
        this.updateContact(formattedNumber, '', Date.now(), false);
      }
      
      console.log(`Mensagem enviada para ${formattedNumber}${storeInternally ? '' : ' (silenciosa)'}`);
      return { success: true, message: 'Mensagem enviada com sucesso' };
    } catch (error) {
      console.error('Erro ao enviar mensagem:', error);
      return { success: false, message: `Erro: ${error instanceof Error ? error.message : 'desconhecido'}` };
    }
  }

  async getContacts(): Promise<StoredContact[]> {
    const contactsList = Array.from(this.contacts.values());
    contactsList.sort((a, b) => b.lastMessageTime - a.lastMessageTime);
    return contactsList;
  }

  async getMessages(jid: string): Promise<StoredMessage[]> {
    let normalizedJid = jid;
    if (!jid.includes('@')) {
      normalizedJid = `${jid.replace(/\D/g, '')}@s.whatsapp.net`;
    }
    const messages = this.messages.get(normalizedJid) || [];
    console.log(`getMessages para ${normalizedJid}: ${messages.length} mensagens encontradas`);
    console.log(`Todas as chaves de mensagens: ${Array.from(this.messages.keys()).join(', ')}`);
    return messages;
  }

  markAsRead(jid: string): void {
    const contact = this.contacts.get(jid);
    if (contact) {
      contact.unreadCount = 0;
      this.contacts.set(jid, contact);
    }
  }

  onMessage(callback: (message: StoredMessage) => void): void {
    this.onMessageCallbacks.push(callback);
  }

  // conectado ao WhatsApp agora? (usado ao finalizar conversa/chamado - o
  // método não existia e o envio de avaliação/despedida falhava em silêncio)
  isConnected(): boolean {
    return this.connectionStatus === 'connected' && !!this.socket;
  }

  async getStatus(): Promise<any> {
    const statusMessages: Record<string, string> = {
      'disconnected': 'Desconectado',
      'connecting': 'Conectando...',
      'authenticating': 'Aguardando escaneamento do QR Code',
      'connected': 'Conectado ao WhatsApp'
    };

    return {
      isInitialized: this.socket !== null,
      connectionStatus: this.connectionStatus,
      hasQrCode: this.qrCode !== null,
      qrCode: this.qrCode,
      statusMessage: statusMessages[this.connectionStatus] || 'Status desconhecido',
      lastError: this.lastError,
      reconnectAttempts: this.reconnectAttempts,
      maxReconnectAttempts: this.maxReconnectAttempts,
      connectionFailed: this.reconnectAttempts >= this.maxReconnectAttempts && this.connectionStatus === 'disconnected',
      isConnected: this.connectionStatus === 'connected',
      clientReady: this.connectionStatus === 'connected',
      dependencies: { available: true, missingDependencies: [] },
      totalContacts: this.contacts.size,
      totalMessages: Array.from(this.messages.values()).reduce((acc, msgs) => acc + msgs.length, 0)
    };
  }

  async getQrCode(): Promise<{ success: boolean; qrCode: string | null }> {
    return {
      success: this.qrCode !== null,
      qrCode: this.qrCode
    };
  }

  onQrCodeUpdate(callback: (qrCode: string) => void): void {
    this.onQrCodeUpdateCallbacks.push(callback);
  }

  onConnection(callback: (isConnected: boolean) => void): void {
    this.onConnectionCallbacks.push(callback);
    if (this.connectionStatus === 'connected') {
      callback(true);
    }
  }

  async disconnect(): Promise<{ success: boolean; message: string }> {
    try {
      if (this.socket) {
        await this.socket.logout();
        this.socket = null;
      }
      this.connectionStatus = 'disconnected';
      this.qrCode = null;
      this.messages.clear();
      this.contacts.clear();
      await this.clearSession();
      return { success: true, message: 'Desconectado com sucesso' };
    } catch (error) {
      console.error('Erro ao desconectar:', error);
      return { success: false, message: `Erro: ${error instanceof Error ? error.message : 'desconhecido'}` };
    }
  }

  private async clearSession(): Promise<void> {
    try {
      // apaga o conteúdo, nunca a pasta (pode ser o volume ou um link para ele)
      fs.mkdirSync(AUTH_DIR, { recursive: true });
      for (const name of fs.readdirSync(AUTH_DIR)) {
        fs.rmSync(path.join(AUTH_DIR, name), { recursive: true, force: true });
      }
    } catch (error) {
      console.error('Erro ao limpar sessão:', error);
    }
  }

  async sendTicketNotification(ticketData: {
    ticketId: number;
    title: string;
    description: string;
    category: string;
    priority: string;
    clientName: string;
    clientPhone?: string;
    contactName?: string;
  }): Promise<{ success: boolean; message: string }> {
    try {
      const { pool } = await import('./db');
      const settingsResult = await pool.query(
        "SELECT value FROM system_settings WHERE key = 'whatsappAdminNumber'"
      );
      
      const adminPhone = settingsResult.rows[0]?.value;
      
      if (!adminPhone) {
        return { success: false, message: 'Número do administrador não configurado' };
      }

      const message = `🎫 *NOVO CHAMADO #${ticketData.ticketId}*\n\n` +
        `📋 *Título:* ${ticketData.title}\n` +
        `🏢 *Cliente:* ${ticketData.clientName}\n` +
        (ticketData.clientPhone ? `📞 *Telefone:* ${ticketData.clientPhone}\n` : '') +
        (ticketData.contactName ? `👤 *Contato:* ${ticketData.contactName}\n` : '') +
        `📁 *Categoria:* ${ticketData.category}\n` +
        `⚡ *Prioridade:* ${ticketData.priority}\n` +
        `📅 *Data:* ${new Date().toLocaleString('pt-BR')}\n\n` +
        `📝 *Descrição:*\n${ticketData.description.substring(0, 300)}${ticketData.description.length > 300 ? '...' : ''}`;

      return await this.sendMessage(adminPhone, message);
    } catch (error) {
      console.error('Erro ao enviar notificação:', error);
      return { success: false, message: String(error) };
    }
  }
}

export const whatsappBaileysService = new WhatsAppBaileysService();
