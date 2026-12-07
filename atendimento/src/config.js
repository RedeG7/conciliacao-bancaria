// Configurações por escritório (Configurações > Assistente de IA e Mensagens).
import { todos, q } from './db.js';

export const PERSONA_PADRAO = `Você é a assistente virtual do escritório e atende os clientes pelo WhatsApp.
Fale como uma pessoa da equipe: calorosa, objetiva e educada, em português do Brasil.
Chame o cliente pelo primeiro nome, demonstre empatia e faça uma pergunta por vez.`;

export const PADROES = {
  ia_ativa: 'true',
  ia_nome: 'Assistente',
  ia_persona: PERSONA_PADRAO,
  ia_provedor: 'anthropic',
  ia_modelo_anthropic: '',
  ia_modelo_openai: '',
  ia_chave_anthropic: '',
  ia_chave_openai: '',
  // comportamentos da IA (todos ligados por padrão)
  ia_triagem: 'true',
  ia_responder: 'true',
  ia_protocolo: 'true',
  ia_resumo: 'true',
  // mensagens automáticas ({cliente}, {atendente}, {protocolo}, {setor}, {escritorio})
  msg_assumir: 'Olá, {cliente}! Meu nome é {atendente} e vou continuar o seu atendimento. 😊',
  msg_finalizar: 'Atendimento finalizado! Protocolo *{protocolo}*.\nObrigado pelo contato, {cliente}. Estamos sempre à disposição.',
  msg_avaliacao: 'Como você avalia este atendimento? Responda com uma nota de *1 a 5* (5 = excelente).',
  msg_sem_ia: 'Olá, {cliente}! Recebemos sua mensagem e logo um atendente vai falar com você. Seu protocolo é *{protocolo}*.',
  msg_agradece_avaliacao: 'Obrigado pela avaliação, {cliente}! {estrelas}',
  pedir_avaliacao: 'true',
  avisar_equipe: 'true',
  // o cliente vê no WhatsApp quem respondeu: "*Nome:*" antes da mensagem
  assinar_mensagens: 'true',
  // envio em lote de PDFs ({cliente}, {nome}, {arquivo}, {escritorio})
  msg_lote: 'Olá, {nome}! Segue o documento *{arquivo}*.',
  // horário de funcionamento (Ajustes > Horário). Dias: 0 = domingo ... 6 = sábado
  horario_ativo: 'false',
  horario_dias: '1,2,3,4,5',
  horario_inicio: '08:00',
  horario_fim: '18:00',
  almoco_ativo: 'true',
  almoco_inicio: '12:00',
  almoco_fim: '14:00',
  // avisos ({cliente}, {protocolo}, {horario}, {almoco}, {escritorio})
  msg_fora_horario: 'Olá, {cliente}! Recebemos sua mensagem. Nosso horário de atendimento é de {horario}. A equipe responde assim que voltar. Seu protocolo é *{protocolo}*.',
  msg_almoco: 'Olá, {cliente}! Recebemos sua mensagem. A equipe está no horário de almoço (das {almoco}) e responde assim que voltar. Seu protocolo é *{protocolo}*.',
  // identidade visual (Ajustes > Identidade visual)
  marca_cor: '',
  marca_nome: '',
  marca_logo: '',
};

export const CHAVES_SECRETAS = ['ia_chave_anthropic', 'ia_chave_openai'];

export async function lerConfig(office) {
  const linhas = await todos('SELECT chave, valor FROM config WHERE office = $1', [office]);
  const cfg = { ...PADROES };
  for (const l of linhas) if (l.chave in PADROES) cfg[l.chave] = l.valor ?? '';
  return cfg;
}

// Versão para a tela: chaves de API viram só "configurada: sim/não"
export function configParaTela(cfg) {
  const out = { ...cfg };
  for (const k of CHAVES_SECRETAS) {
    out[`${k}_configurada`] = !!String(cfg[k] || '').trim();
    delete out[k];
  }
  return out;
}

export async function salvarConfig(office, valores) {
  for (const [chave, valor] of Object.entries(valores || {})) {
    if (!(chave in PADROES)) continue;
    // chave de API em branco na tela = manter a atual
    if (CHAVES_SECRETAS.includes(chave) && !String(valor || '').trim()) continue;
    await q(
      `INSERT INTO config (office, chave, valor) VALUES ($1, $2, $3)
         ON CONFLICT (office, chave) DO UPDATE SET valor = EXCLUDED.valor`,
      [office, chave, typeof valor === 'boolean' ? String(valor) : String(valor ?? '')]
    );
  }
}

export async function apagarChave(office, chave) {
  if (!CHAVES_SECRETAS.includes(chave)) return;
  await q('DELETE FROM config WHERE office = $1 AND chave = $2', [office, chave]);
}

export const ligado = (v) => String(v) === 'true';

// Troca {campo} pelos valores (campo sem valor fica vazio)
export function preencher(modelo, valores) {
  return String(modelo || '').replace(/\{(\w+)\}/g, (_, k) => (valores[k] ?? '').toString()).trim();
}
