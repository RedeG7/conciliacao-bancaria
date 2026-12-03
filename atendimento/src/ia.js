// Provedor de IA configurável por escritório: Claude (Anthropic) ou ChatGPT
// (OpenAI). Mesma lógica do TechSupportCRM (techsupport/server/aiProvider.ts):
// conversa com ferramentas até a resposta final em texto, fotos para o modelo
// ver e áudio transcrito com a chave da OpenAI.
import Anthropic from '@anthropic-ai/sdk';
import OpenAI, { toFile } from 'openai';

export const MODELOS_PADRAO = {
  anthropic: 'claude-opus-5-5',
  openai: 'gpt-4o',
};

const TIPOS_IMAGEM = ['image/jpeg', 'image/png', 'image/webp', 'image/gif'];
const MAX_RODADAS = 8;
const RESPOSTA_RECUSA = 'Desculpe, não consigo ajudar com isso por aqui. Vou pedir para alguém da equipe falar com você.';

export class IANaoConfiguradaError extends Error {
  constructor(provedor) {
    super(provedor === 'openai' ? 'Chave de API da OpenAI não configurada' : 'Chave de API da Anthropic não configurada');
  }
}

// Provedor, chave e modelo a partir da configuração do escritório. A chave da
// Anthropic também pode vir do ambiente (ANTHROPIC_API_KEY).
export function configIA(cfg) {
  const provedor = cfg.ia_provedor === 'openai' ? 'openai' : 'anthropic';
  const chave = provedor === 'openai'
    ? String(cfg.ia_chave_openai || '').trim()
    : String(cfg.ia_chave_anthropic || process.env.ANTHROPIC_API_KEY || '').trim();
  const modelo = String((provedor === 'openai' ? cfg.ia_modelo_openai : cfg.ia_modelo_anthropic) || '').trim()
    || MODELOS_PADRAO[provedor];
  return { provedor, chave, modelo };
}

// opts: { system, historico:[{role,content}], mensagem, ferramentas:[{name,description,parameters}],
//         executar(name,input)->string, esforco:'low'|'medium', imagens:[{mediaType,base64}] }
export async function rodarIA(conf, opts) {
  if (!conf.chave) throw new IANaoConfiguradaError(conf.provedor);
  return conf.provedor === 'openai' ? rodarOpenAI(conf, opts) : rodarAnthropic(conf, opts);
}

async function rodarAnthropic(conf, opts) {
  const client = new Anthropic({ apiKey: conf.chave });
  const tools = (opts.ferramentas || []).map((t) => ({ name: t.name, description: t.description, input_schema: t.parameters }));
  const imagens = (opts.imagens || []).filter((i) => TIPOS_IMAGEM.includes(i.mediaType));
  const messages = [
    ...(opts.historico || []).map((m) => ({ role: m.role, content: m.content })),
    {
      role: 'user',
      content: imagens.length
        ? [
            ...imagens.map((i) => ({ type: 'image', source: { type: 'base64', media_type: i.mediaType, data: i.base64 } })),
            { type: 'text', text: opts.mensagem },
          ]
        : opts.mensagem,
    },
  ];
  // recusa do modelo: a própria API refaz o pedido em outro modelo
  const reserva = conf.modelo === MODELOS_PADRAO.anthropic
    ? { betas: ['server-side-fallback-2026-07-01'], fallbacks: 'default' }
    : {};

  for (let rodada = 0; rodada < MAX_RODADAS; rodada++) {
    const resp = await client.beta.messages.create({
      model: conf.modelo,
      max_tokens: 16000,
      system: opts.system,
      messages,
      ...(tools.length ? { tools } : {}),
      output_config: { effort: opts.esforco || 'low' },
      ...reserva,
    });
    if (resp.stop_reason === 'refusal') return RESPOSTA_RECUSA;
    const texto = resp.content.filter((b) => b.type === 'text').map((b) => b.text).join('\n').trim();
    if (resp.stop_reason !== 'tool_use' || !opts.executar) {
      return texto || 'Desculpe, não consegui processar sua mensagem.';
    }
    // devolve o turno inteiro (com os blocos de raciocínio) antes dos resultados
    messages.push({ role: 'assistant', content: resp.content });
    const resultados = [];
    for (const bloco of resp.content) {
      if (bloco.type !== 'tool_use') continue;
      resultados.push({
        type: 'tool_result',
        tool_use_id: bloco.id,
        content: await executarSeguro(opts.executar, bloco.name, bloco.input || {}),
      });
    }
    messages.push({ role: 'user', content: resultados });
  }
  return 'Desculpe, não consegui concluir. Vou chamar alguém da equipe.';
}

async function rodarOpenAI(conf, opts) {
  const client = new OpenAI({ apiKey: conf.chave });
  const tools = (opts.ferramentas || []).map((t) => ({
    type: 'function',
    function: { name: t.name, description: t.description, parameters: t.parameters },
  }));
  const imagens = (opts.imagens || []).filter((i) => TIPOS_IMAGEM.includes(i.mediaType));
  const messages = [
    { role: 'system', content: opts.system },
    ...(opts.historico || []).map((m) => ({ role: m.role, content: m.content })),
    {
      role: 'user',
      content: imagens.length
        ? [
            { type: 'text', text: opts.mensagem },
            ...imagens.map((i) => ({ type: 'image_url', image_url: { url: `data:${i.mediaType};base64,${i.base64}` } })),
          ]
        : opts.mensagem,
    },
  ];
  for (let rodada = 0; rodada < MAX_RODADAS; rodada++) {
    const r = await client.chat.completions.create({ model: conf.modelo, messages, ...(tools.length ? { tools } : {}) });
    const msg = r.choices[0]?.message;
    if (!msg) return 'Desculpe, não consegui processar sua mensagem.';
    if (msg.refusal) return RESPOSTA_RECUSA;
    const chamadas = msg.tool_calls || [];
    if (!chamadas.length || !opts.executar) return (msg.content || '').trim() || 'Desculpe, não consegui processar sua mensagem.';
    messages.push(msg);
    for (const c of chamadas) {
      let input = {};
      try { input = JSON.parse(c.function.arguments || '{}'); } catch { input = {}; }
      messages.push({ role: 'tool', tool_call_id: c.id, content: await executarSeguro(opts.executar, c.function.name, input) });
    }
  }
  return 'Desculpe, não consegui concluir. Vou chamar alguém da equipe.';
}

async function executarSeguro(executar, nome, input) {
  try {
    const r = await executar(nome, input);
    return typeof r === 'string' ? r : JSON.stringify(r);
  } catch (err) {
    console.error(`[ia] erro na ferramenta ${nome}:`, err);
    return JSON.stringify({ erro: err?.message || 'Erro ao executar a ferramenta' });
  }
}

// Áudio do WhatsApp -> texto, com a chave da OpenAI do escritório (vale mesmo
// com o Claude como provedor, que não ouve áudio). Sem chave devolve null.
export async function transcreverAudio(cfg, audio, mimetype) {
  const chave = String(cfg.ia_chave_openai || '').trim();
  if (!chave) return null;
  const ext = mimetype.includes('mpeg') ? 'mp3' : mimetype.includes('mp4') ? 'm4a' : 'ogg';
  const client = new OpenAI({ apiKey: chave });
  const r = await client.audio.transcriptions.create({
    file: await toFile(audio, `audio.${ext}`, { type: mimetype.split(';')[0] || 'audio/ogg' }),
    model: 'whisper-1',
    language: 'pt',
  });
  return (r.text || '').trim() || null;
}

// WhatsApp não entende Markdown: **negrito** vira *negrito* e "# título" vira texto
export function paraWhatsApp(texto) {
  return String(texto || '')
    .replace(/\*\*(.+?)\*\*/g, '*$1*')
    .replace(/__(.+?)__/g, '_$1_')
    .replace(/^#{1,6}\s+/gm, '');
}
