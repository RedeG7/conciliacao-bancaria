// Quem vê o quê e quem pode o quê (Ajustes > Equipe > Permissões).
// Setores marcados no cadastro limitam os atendimentos que a pessoa enxerga;
// as permissões ligam/desligam o resto. O que está com a própria pessoa ela
// sempre vê. Ajustes (setores, equipe, IA...) continua só para gestor.

// [chave, título, explicação]
export const PERMISSOES = [
  ['ver_fila', 'Ver a fila', 'Conversas aguardando atendente e as que estão com a IA.'],
  ['ver_sem_setor', 'Ver atendimentos sem setor', 'Conversas que ainda não têm setor definido. Se já estão com alguém, só aparecem as de colegas do mesmo setor.'],
  ['ver_outros_setores', 'Ver atendimentos de outros setores', 'Desligado: vê só os setores marcados na aba Geral. Sem nenhum setor marcado, a pessoa vê todos.'],
  ['ver_outros_atendentes', 'Ver conversas de outros atendentes', 'Conversas dos colegas do mesmo setor. Desligado: vê só a fila e as conversas dela.'],
  ['grupos', 'Ver e responder grupos', 'Conversas de grupos do WhatsApp.'],
  ['finalizar_fila', 'Finalizar atendimentos da fila', 'Finalizar sem antes assumir a conversa.'],
  ['transferir', 'Transferir atendimentos', 'Para outro setor ou outra pessoa.'],
  ['puxar', 'Puxar atendimento de outra pessoa', 'Assumir um cliente que está com outro atendente, mesmo de outro setor.'],
  ['iniciar', 'Iniciar conversa nova', 'Chamar um número pelo botão +.'],
  ['conexoes', 'Ações nas conexões', 'Conectar, ler o QR Code e desconectar os números de WhatsApp.'],
  ['painel', 'Ver Painel', 'Visão geral da fila e da equipe.'],
  ['contatos', 'Ver Contatos', 'Lista e cadastro de contatos.'],
  ['relatorios', 'Ver Relatórios', 'Relatórios e exportação.'],
  ['envio_lote', 'Envio em lote', 'Enviar vários PDFs de uma vez; o sistema acha o cliente pelo CPF, CNPJ e outros identificadores.'],
];
const CHAVES = PERMISSOES.map(([k]) => k);

const PADRAO = {
  atendente: {
    ver_fila: true, ver_sem_setor: true, ver_outros_setores: false, ver_outros_atendentes: true, grupos: true,
    finalizar_fila: true, transferir: true, puxar: true, iniciar: true, conexoes: false, painel: true, contatos: true, relatorios: false, envio_lote: false,
  },
  gestor: {
    ver_fila: true, ver_sem_setor: true, ver_outros_setores: false, ver_outros_atendentes: true, grupos: true,
    finalizar_fila: true, transferir: true, puxar: true, iniciar: true, conexoes: true, painel: true, contatos: true, relatorios: true, envio_lote: true,
  },
};

// Padrão do papel. Quem tem setores marcados, por padrão, não vê os sem setor.
export function permissoesPadrao(papel, setores = []) {
  const p = { ...PADRAO[papel === 'gestor' ? 'gestor' : 'atendente'] };
  if (Array.isArray(setores) && setores.length) p.ver_sem_setor = false;
  return p;
}

export function permissoesEfetivas(papel, salvas, setores = []) {
  const p = permissoesPadrao(papel, setores);
  for (const k of CHAVES) if (typeof salvas?.[k] === 'boolean') p[k] = salvas[k];
  return p;
}

// Só as chaves conhecidas, como true/false (para gravar)
export function limparPermissoes(obj) {
  const out = {};
  for (const k of CHAVES) if (typeof obj?.[k] === 'boolean') out[k] = obj[k];
  return out;
}

export const restrito = (u) => Array.isArray(u?.setores) && u.setores.length > 0;
// conexões marcadas no cadastro: a pessoa só enxerga atendimentos delas (vazio = todas)
export const limitaConexoes = (u) => Array.isArray(u?.conexoes) && u.conexoes.length > 0;
export const podeUsarConexao = (u, id) => !limitaConexoes(u) || u.conexoes.map(Number).includes(Number(id));
const perms = (u) => u?.permissoes || permissoesEfetivas(u?.papel, null, u?.setores);
export const pode = (u, chave) => !!perms(u)[chave];

// setores de quem está com a conversa (para as que não têm setor definido)
export const SETORES_DO_ATENDENTE = '(SELECT sa.setores FROM usuarios sa WHERE sa.id = atendente_id) AS atendente_setores';

// a: { setor_id, atendente_id, atendente_setores, status, grupo }
export function podeVer(u, a) {
  if (!a) return false;
  if (a.atendente_id != null && Number(a.atendente_id) === Number(u?.id)) return true;
  // conexão fora das liberadas: não vê (vale junto com setores e permissões)
  if (a.conexao_id != null && !podeUsarConexao(u, a.conexao_id)) return false;
  const p = perms(u);
  // grupo fica aberto para toda a equipe: basta a permissão de grupos
  if (a.grupo) return !!p.grupos;
  if (a.setor_id == null) {
    if (!p.ver_sem_setor) return false;
    // sem setor, mas já com alguém: conta o setor de quem está atendendo
    if (a.atendente_id != null && restrito(u) && !p.ver_outros_setores) {
      const meus = u.setores.map(Number);
      if (!(a.atendente_setores || []).some((s) => meus.includes(Number(s)))) return false;
    }
  } else if (restrito(u) && !p.ver_outros_setores && !u.setores.map(Number).includes(Number(a.setor_id))) {
    return false;
  }
  if (a.atendente_id != null) return !!p.ver_outros_atendentes;
  if ((a.status === 'fila' || a.status === 'ia') && !p.ver_fila) return false;
  return true;
}

// Mesmo critério em SQL (alias = tabela atendimentos). Põe os parâmetros no
// fim de params e devolve a condição, ou null se a pessoa vê tudo.
export function condicaoSQL(u, params, alias = 'a') {
  const base = condicaoBase(u, params, alias);
  if (!u || !limitaConexoes(u)) return base;
  params.push(u.conexoes.map(Number));
  const conexao = `${alias}.conexao_id = ANY($${params.length}::int[])`;
  return base ? `(${conexao} AND ${base})` : conexao;
}

function condicaoBase(u, params, alias) {
  if (!u) return null;
  const p = perms(u);
  const t = alias;
  const conds = [];
  const semSetor = !!p.ver_sem_setor;
  const todosSetores = !restrito(u) || !!p.ver_outros_setores;
  if (!(semSetor && todosSetores)) {
    const partes = [];
    if (todosSetores) partes.push(`${t}.setor_id IS NOT NULL`);
    else {
      params.push(u.setores.map(Number));
      const n = params.length;
      partes.push(`${t}.setor_id = ANY($${n}::int[])`);
      // sem setor: as que ninguém pegou e as que estão com colega do mesmo setor
      if (semSetor) partes.push(`(${t}.setor_id IS NULL AND (${t}.atendente_id IS NULL OR EXISTS (SELECT 1 FROM usuarios sa WHERE sa.id = ${t}.atendente_id AND sa.setores && $${n}::int[])))`);
    }
    conds.push(`(${partes.join(' OR ')})`);
  }
  if (!p.ver_outros_atendentes) conds.push(`${t}.atendente_id IS NULL`);
  if (!p.ver_fila) conds.push(`NOT (${t}.atendente_id IS NULL AND ${t}.status IN ('ia', 'fila'))`);
  if (!conds.length) return p.grupos ? null : `NOT ${t}.grupo`;
  params.push(Number(u.id));
  const individual = `(${t}.atendente_id = $${params.length} OR (${conds.join(' AND ')}))`;
  return p.grupos ? `(${t}.grupo OR ${individual})` : `(NOT ${t}.grupo AND ${individual})`;
}
