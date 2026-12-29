// Regras puras (testadas sem banco nem WhatsApp).

// JID do WhatsApp -> chave guardada no banco: número só com dígitos, ou o
// identificador "@lid" inteiro quando o WhatsApp não mostra o número
export function chaveTelefone(jid) {
  const s = String(jid || '');
  if (s.endsWith('@lid')) return `${s.split('@')[0].split(':')[0]}@lid`;
  return s.split('@')[0].split(':')[0].replace(/\D/g, '');
}

// Chave -> JID para enviar
export function jidDaChave(chave) {
  const s = String(chave || '');
  return s.includes('@') ? s : `${s.replace(/\D/g, '')}@s.whatsapp.net`;
}

// DDD + 8 últimos dígitos: compara números com/sem 55 e com/sem o 9
export function chaveComparacao(raw) {
  let d = String(raw || '').split('@')[0].split(':')[0].replace(/\D/g, '');
  if (d.length >= 12 && d.startsWith('55')) d = d.slice(2);
  return d.length >= 10 ? d.slice(0, 2) + d.slice(-8) : null;
}

// Número digitado -> formas possíveis no WhatsApp (com e sem o 9 do celular)
export function candidatosNumero(numero) {
  let d = String(numero || '').replace(/\D/g, '');
  if (d.length === 10 || d.length === 11) d = `55${d}`;
  const out = [d];
  if (/^55\d{2}9\d{8}$/.test(d)) out.push(d.slice(0, 4) + d.slice(5));
  else if (/^55\d{2}\d{8}$/.test(d)) out.push(d.slice(0, 4) + '9' + d.slice(4));
  return out;
}

export function formatarTelefone(chave) {
  const s = String(chave || '');
  if (s.includes('@')) return s.split('@')[0];
  const d = s.replace(/\D/g, '');
  const m = d.match(/^55(\d{2})(\d{4,5})(\d{4})$/);
  return m ? `(${m[1]}) ${m[2]}-${m[3]}` : d;
}

// Nota do cliente depois de finalizar: "5", "nota 4", "3 estrelas", "⭐⭐⭐⭐"
export function lerNota(texto) {
  const t = String(texto || '').trim();
  const m = t.match(/^(?:nota\s*)?([1-5])(?:\s*(?:estrelas?|\/\s*5|de\s*5))?\s*[!.]*$/i);
  if (m) return Number(m[1]);
  const estrelas = (t.match(/⭐/g) || []).length;
  if (estrelas >= 1 && estrelas <= 5 && t.replace(/⭐|\s|️/g, '') === '') return estrelas;
  return 0;
}

export function primeiroNome(nome) {
  return String(nome || '').trim().split(/\s+/)[0] || '';
}

// Texto da mensagem recebida (ou rótulo do tipo de mídia)
export function textoDaMensagem(m) {
  if (!m) return null;
  if (m.conversation) return m.conversation;
  if (m.extendedTextMessage?.text) return m.extendedTextMessage.text;
  if (m.imageMessage) return m.imageMessage.caption || '';
  if (m.videoMessage) return `[Vídeo] ${m.videoMessage.caption || ''}`.trim();
  if (m.documentMessage) return `[Documento] ${m.documentMessage.fileName || ''}`.trim();
  if (m.documentWithCaptionMessage?.message?.documentMessage) {
    const d = m.documentWithCaptionMessage.message.documentMessage;
    const legenda = String(d.caption || '').trim();
    return `[Documento] ${d.fileName || ''}${legenda && legenda !== String(d.fileName || '').trim() ? ` - ${legenda}` : ''}`.trim();
  }
  if (m.audioMessage) return '';
  if (m.stickerMessage) return '[Figurinha]';
  if (m.contactMessage?.displayName) return `[Contato] ${m.contactMessage.displayName}`;
  if (m.contactsArrayMessage?.contacts?.length) return `[Contatos] ${m.contactsArrayMessage.contacts.map((c) => c.displayName).filter(Boolean).join(', ')}`;
  if (m.locationMessage) return '[Localização]';
  if (m.buttonsResponseMessage?.selectedDisplayText) return m.buttonsResponseMessage.selectedDisplayText;
  if (m.listResponseMessage?.title) return m.listResponseMessage.title;
  return null;
}

// Nome do arquivo guardado no texto da mensagem ("[Documento] guia - dezembro.pdf - legenda")
export function nomeDoDocumento(corpo, ext) {
  const t = String(corpo || '').replace(/^\[Documento\]\s*/, '');
  const e = String(ext || '').replace(/[^a-z0-9]/gi, '');
  const p = e && new RegExp(`^([^\\n]+?\\.${e}[a-z0-9]*)(?: - |$)`, 'i').exec(t);
  return p ? p[1] : t.split(' - ')[0];
}

// Contato(s) compartilhado(s): nome e números do vCard (waid = número do WhatsApp)
export function contatosDoVcard(m) {
  const lista = m?.contactsArrayMessage?.contacts || (m?.contactMessage ? [m.contactMessage] : []);
  return lista.map((c) => {
    const v = String(c?.vcard || '');
    const fn = /^FN[^:\n]*:(.*)$/mi.exec(v)?.[1]?.trim();
    const numeros = [];
    for (const l of v.split(/\r?\n/)) {
      if (!/^(item\d+\.)?TEL/i.test(l)) continue;
      const n = /waid=(\d+)/i.exec(l)?.[1] || l.split(':').slice(1).join(':').replace(/\D/g, '');
      if (n.length >= 8 && !numeros.includes(n)) numeros.push(n);
    }
    return { nome: String(c?.displayName || fn || '').trim().slice(0, 120), numeros: numeros.slice(0, 5) };
  }).filter((c) => c.nome || c.numeros.length).slice(0, 10);
}

// Mensagens que vêm "embrulhadas" (efêmeras, visualização única, fotos enviadas juntas)
export function desembrulhar(m) {
  let atual = m;
  for (let i = 0; i < 4 && atual; i++) {
    const dentro = atual.ephemeralMessage?.message || atual.viewOnceMessage?.message
      || atual.viewOnceMessageV2?.message || atual.viewOnceMessageV2Extension?.message
      || atual.associatedChildMessage?.message || atual.groupMentionedMessage?.message || atual.editedMessage?.message || atual.documentWithCaptionMessage?.message;
    if (!dentro || atual.documentWithCaptionMessage) break;
    atual = dentro;
  }
  return atual;
}

// Foto ou vídeo em HD: o WhatsApp manda a mídia normal e, logo depois, a cópia em HD
// (5 vídeo HD, 10 foto HD, 12 foto em movimento, 19 vídeo HEVC). A cópia não é outra foto.
export function copiaEmHD(m) {
  const tipo = (x) => x?.messageContextInfo?.messageAssociation?.associationType;
  const t = tipo(m) ?? tipo(m?.associatedChildMessage?.message) ?? tipo(desembrulhar(m));
  return [5, 10, 12, 19].includes(t);
}

// Minutos entre duas datas (null se faltar alguma)
export function minutosEntre(a, b) {
  if (!a || !b) return null;
  const ms = new Date(b).getTime() - new Date(a).getTime();
  return Number.isFinite(ms) && ms >= 0 ? ms / 60000 : null;
}

export function media(lista) {
  const v = lista.filter((x) => typeof x === 'number' && Number.isFinite(x));
  return v.length ? v.reduce((s, x) => s + x, 0) / v.length : null;
}

export function formatarDuracao(min) {
  if (min == null) return '—';
  if (min < 1) return `${Math.round(min * 60)}s`;
  if (min < 60) return `${Math.round(min)} min`;
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return m ? `${h}h ${m}min` : `${h}h`;
}
