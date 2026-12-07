// Horário de funcionamento (Ajustes › Horário). Fora dele, e no almoço, o cliente
// recebe um aviso com o horário; a IA continua atendendo. Sempre no fuso de Brasília.
const TZ = 'America/Sao_Paulo';
export const DIAS = ['Domingo', 'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado'];
const CURTO = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];

const minutos = (hhmm) => {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(hhmm || '').trim());
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
};
const ligado = (v) => v === true || v === 'true';
export const diasMarcados = (cfg) => String(cfg.horario_dias || '').split(',').map(Number).filter((d) => d >= 0 && d <= 6);

// dia da semana (0 = domingo) e minutos do dia em Brasília
export function agoraEmBrasilia(data = new Date()) {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: TZ, weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
    .formatToParts(data).map((x) => [x.type, x.value]));
  const dia = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(p.weekday);
  return { dia, min: Number(p.hour) * 60 + Number(p.minute) };
}

// null = horário desligado; senão { aberto, motivo: 'almoco' | 'fechado' | null }
export function situacaoHorario(cfg, data = new Date()) {
  if (!ligado(cfg.horario_ativo)) return null;
  const { dia, min } = agoraEmBrasilia(data);
  const ini = minutos(cfg.horario_inicio);
  const fim = minutos(cfg.horario_fim);
  if (!diasMarcados(cfg).includes(dia) || ini == null || fim == null || min < ini || min >= fim) return { aberto: false, motivo: 'fechado' };
  if (ligado(cfg.almoco_ativo)) {
    const ai = minutos(cfg.almoco_inicio);
    const af = minutos(cfg.almoco_fim);
    if (ai != null && af != null && min >= ai && min < af) return { aberto: false, motivo: 'almoco' };
  }
  return { aberto: true, motivo: null };
}

// "segunda a sexta" / "seg, qua e sex"
export function textoDias(cfg) {
  const d = diasMarcados(cfg).sort((a, b) => a - b);
  if (!d.length) return '';
  const seguidos = d.length > 2 && d.every((x, i) => i === 0 || x === d[i - 1] + 1);
  if (seguidos) return `${DIAS[d[0]].toLowerCase()} a ${DIAS[d[d.length - 1]].toLowerCase()}`;
  const n = d.map((x) => CURTO[x]);
  return n.length > 1 ? `${n.slice(0, -1).join(', ')} e ${n[n.length - 1]}` : DIAS[d[0]].toLowerCase();
}
const hora = (hhmm) => String(hhmm || '').replace(/^0(\d)/, '$1').replace(/:00$/, 'h').replace(/^(\d+):(\d+)$/, '$1h$2');

// "segunda a sexta, das 8h às 18h (almoço das 12h às 14h)"
export function textoHorario(cfg) {
  const base = `${textoDias(cfg)}, das ${hora(cfg.horario_inicio)} às ${hora(cfg.horario_fim)}`;
  return ligado(cfg.almoco_ativo) ? `${base} (almoço das ${hora(cfg.almoco_inicio)} às ${hora(cfg.almoco_fim)})` : base;
}
export const textoAlmoco = (cfg) => `${hora(cfg.almoco_inicio)} às ${hora(cfg.almoco_fim)}`;

// Confere o que veio da tela (HH:MM, fim depois do início, almoço dentro do expediente)
export function validarHorario(b) {
  const campos = [['horario_inicio', 'Início'], ['horario_fim', 'Fim'], ['almoco_inicio', 'Início do almoço'], ['almoco_fim', 'Fim do almoço']];
  for (const [k, r] of campos) if (b[k] !== undefined && minutos(b[k]) == null) throw new Error(`${r}: use o formato 08:00.`);
  if (b.horario_inicio !== undefined && minutos(b.horario_fim) <= minutos(b.horario_inicio)) throw new Error('O fim do expediente precisa ser depois do início.');
  if (ligado(b.almoco_ativo) && minutos(b.almoco_fim) <= minutos(b.almoco_inicio)) throw new Error('O fim do almoço precisa ser depois do início.');
  if (ligado(b.horario_ativo) && !String(b.horario_dias || '').trim()) throw new Error('Marque pelo menos um dia de atendimento.');
}
