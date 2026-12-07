// Relatórios de atendimento. Período pela data de abertura, no fuso de Brasília.
//   TME  - tempo médio de espera na fila (entrou na fila -> uma pessoa assumiu)
//   TPR  - tempo até a primeira resposta de uma pessoa
//   TMA  - tempo médio de atendimento (assumiu -> finalizou)
//   CSAT - nota média dada pelos clientes (1 a 5) e % de notas 4 e 5
import { todos, um } from './db.js';
import { condicaoSQL } from './acesso.js';

const TZ = 'America/Sao_Paulo';
// No SQL, fuso fixo de Brasília (sem horário de verão desde 2019): não depende
// da tabela de fusos do Postgres.
const TZ_SQL = "INTERVAL '-03:00'";
const min = (a, b) => `EXTRACT(EPOCH FROM (${b} - ${a})) / 60.0`;

export function filtros(office, f = {}, usuario = null) {
  const hoje = new Intl.DateTimeFormat('en-CA', { timeZone: TZ }).format(new Date());
  const valida = (d) => (/^\d{4}-\d{2}-\d{2}$/.test(d || '') ? d : null);
  const ate = valida(f.ate) || hoje;
  const de = valida(f.de) || (() => {
    const d = new Date(`${ate}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() - 29);
    return d.toISOString().slice(0, 10);
  })();
  const params = [office, de, ate];
  const cond = [
    'a.office = $1',
    'NOT a.grupo',
    "a.origem NOT IN ('celular', 'lote')",
    `a.criado_em >= ($2::date)::timestamp AT TIME ZONE ${TZ_SQL}`,
    `a.criado_em < ($3::date + 1)::timestamp AT TIME ZONE ${TZ_SQL}`,
  ];
  for (const [campo, coluna] of [['setor', 'a.setor_id'], ['atendente', 'a.atendente_id'], ['conexao', 'a.conexao_id']]) {
    const v = Number(f[campo]);
    if (v) {
      params.push(v);
      cond.push(`${coluna} = $${params.length}`);
    }
  }
  const soMeusSetores = condicaoSQL(usuario, params);
  if (soMeusSetores) cond.push(soMeusSetores);
  return { de, ate, params, where: cond.join(' AND ') };
}

export async function relatorio(office, f = {}, usuario = null) {
  const { de, ate, params, where } = filtros(office, f, usuario);
  const base = `FROM atendimentos a WHERE ${where}`;

  const resumo = await um(
    `SELECT COUNT(*)::int AS total,
            COUNT(*) FILTER (WHERE status = 'finalizado')::int AS finalizados,
            COUNT(*) FILTER (WHERE status <> 'finalizado')::int AS abertos,
            COUNT(*) FILTER (WHERE resolvido_por_ia)::int AS resolvidos_ia,
            COUNT(*) FILTER (WHERE fila_em IS NOT NULL OR status IN ('fila','atendimento'))::int AS passaram_fila,
            COUNT(*) FILTER (WHERE protocolo_registrado)::int AS protocolos,
            COUNT(DISTINCT telefone)::int AS contatos,
            AVG(${min('fila_em', 'assumido_em')}) FILTER (WHERE assumido_em >= fila_em) AS tme,
            AVG(${min('COALESCE(fila_em, criado_em)', 'primeira_resposta_em')}) FILTER (WHERE primeira_resposta_em IS NOT NULL) AS tpr,
            AVG(${min('assumido_em', 'finalizado_em')}) FILTER (WHERE finalizado_em >= assumido_em) AS tma,
            AVG(avaliacao)::float AS csat,
            COUNT(avaliacao)::int AS avaliados,
            COUNT(*) FILTER (WHERE avaliacao >= 4)::int AS satisfeitos
       ${base}`,
    params
  );

  const porDia = await todos(
    `SELECT to_char(a.criado_em AT TIME ZONE ${TZ_SQL}, 'YYYY-MM-DD') AS dia,
            COUNT(*)::int AS total,
            COUNT(*) FILTER (WHERE resolvido_por_ia)::int AS ia
       ${base} GROUP BY 1 ORDER BY 1`,
    params
  );

  const porSetor = await todos(
    `SELECT COALESCE(s.nome, 'Sem setor') AS nome, s.cor, COUNT(*)::int AS total,
            AVG(${min('a.fila_em', 'a.assumido_em')}) FILTER (WHERE a.assumido_em >= a.fila_em) AS tme,
            AVG(${min('a.assumido_em', 'a.finalizado_em')}) FILTER (WHERE a.finalizado_em >= a.assumido_em) AS tma,
            AVG(a.avaliacao)::float AS csat
       FROM atendimentos a LEFT JOIN setores s ON s.id = a.setor_id
      WHERE ${where} GROUP BY s.nome, s.cor ORDER BY total DESC`,
    params
  );

  const porAtendente = await todos(
    `SELECT COALESCE(u.nome, CASE WHEN a.resolvido_por_ia THEN 'Assistente de IA' ELSE 'Sem atendente' END) AS nome,
            COUNT(*)::int AS total,
            COUNT(*) FILTER (WHERE a.status = 'finalizado')::int AS finalizados,
            AVG(${min('a.fila_em', 'a.assumido_em')}) FILTER (WHERE a.assumido_em >= a.fila_em) AS tme,
            AVG(${min('a.assumido_em', 'a.finalizado_em')}) FILTER (WHERE a.finalizado_em >= a.assumido_em) AS tma,
            AVG(a.avaliacao)::float AS csat,
            COUNT(a.avaliacao)::int AS avaliados
       FROM atendimentos a LEFT JOIN usuarios u ON u.id = a.atendente_id
      WHERE ${where} GROUP BY 1 ORDER BY total DESC`,
    params
  );

  const porConexao = await todos(
    `SELECT COALESCE(x.nome, 'Conexão removida') AS nome, COUNT(*)::int AS total
       FROM atendimentos a LEFT JOIN conexoes x ON x.id = a.conexao_id
      WHERE ${where} GROUP BY 1 ORDER BY total DESC`,
    params
  );

  // horários de pico: dia da semana (0 = domingo) x hora
  const mapaCalor = await todos(
    `SELECT EXTRACT(DOW FROM a.criado_em AT TIME ZONE ${TZ_SQL})::int AS dow,
            EXTRACT(HOUR FROM a.criado_em AT TIME ZONE ${TZ_SQL})::int AS hora,
            COUNT(*)::int AS total
       ${base} GROUP BY 1, 2`,
    params
  );

  const notas = await todos(
    `SELECT avaliacao AS nota, COUNT(*)::int AS total ${base} AND avaliacao IS NOT NULL GROUP BY 1 ORDER BY 1`,
    params
  );

  return {
    periodo: { de, ate },
    resumo: {
      ...resumo,
      taxa_ia: resumo.total ? resumo.resolvidos_ia / resumo.total : null,
      taxa_satisfacao: resumo.avaliados ? resumo.satisfeitos / resumo.avaliados : null,
      tme: num(resumo.tme), tpr: num(resumo.tpr), tma: num(resumo.tma),
    },
    porDia: completarDias(porDia, de, ate),
    porSetor: porSetor.map(numeros),
    porAtendente: porAtendente.map(numeros),
    porConexao,
    mapaCalor,
    notas,
  };
}

// Situação agora (não depende do período)
export async function agora(office, usuario = null) {
  const params = [office];
  const soMeusSetores = condicaoSQL(usuario, params, 'atendimentos');
  return um(
    `SELECT COUNT(*) FILTER (WHERE status = 'ia' AND NOT grupo)::int AS com_ia,
            COUNT(*) FILTER (WHERE status = 'fila' AND NOT grupo)::int AS na_fila,
            COUNT(*) FILTER (WHERE status = 'atendimento' AND NOT grupo)::int AS em_atendimento,
            MAX(${min('fila_em', 'NOW()')}) FILTER (WHERE status = 'fila' AND NOT grupo) AS maior_espera,
            COUNT(*) FILTER (WHERE grupo AND status <> 'finalizado')::int AS grupos_abertos,
            COUNT(*) FILTER (WHERE status = 'finalizado' AND NOT grupo AND finalizado_em >= date_trunc('day', NOW() AT TIME ZONE ${TZ_SQL}) AT TIME ZONE ${TZ_SQL})::int AS finalizados_hoje
       FROM atendimentos WHERE office = $1 AND origem NOT IN ('celular', 'lote')${soMeusSetores ? ` AND ${soMeusSetores}` : ''}`,
    params
  );
}

// Painel: situação agora + indicadores do período (hoje, 7 ou 30 dias)
export async function painel(office, periodo = 'hoje', usuario = null, online = new Set()) {
  const dias = periodo === '30' ? 30 : periodo === '7' ? 7 : 1;
  const hoje = new Intl.DateTimeFormat('en-CA', { timeZone: TZ }).format(new Date());
  const d0 = new Date(`${hoje}T12:00:00Z`);
  d0.setUTCDate(d0.getUTCDate() - (dias - 1));
  const de = d0.toISOString().slice(0, 10);
  const { params, where } = filtros(office, { de, ate: hoje }, usuario);
  const base = `FROM atendimentos a WHERE ${where}`;

  const [rel, situacao, extra, porHora, porAtendente, mensagens, contatos] = await Promise.all([
    relatorio(office, { de, ate: hoje }, usuario),
    agora(office, usuario),
    um(
      `SELECT COUNT(*) FILTER (WHERE a.origem = 'equipe')::int AS ativos,
              COUNT(*) FILTER (WHERE a.origem <> 'equipe')::int AS passivos,
              COUNT(*) FILTER (WHERE a.avaliacao IS NULL AND a.avaliacao_pedida_em IS NOT NULL)::int AS aguardando_avaliacao,
              COUNT(*) FILTER (WHERE a.status = 'finalizado' AND a.avaliacao IS NULL AND a.avaliacao_pedida_em IS NULL)::int AS sem_avaliacao,
              COUNT(*) FILTER (WHERE a.avaliacao >= 4)::int AS satisfeitos,
              COUNT(*) FILTER (WHERE a.avaliacao = 3)::int AS neutros,
              COUNT(*) FILTER (WHERE a.avaliacao <= 2)::int AS insatisfeitos,
              COUNT(*) FILTER (WHERE a.status = 'finalizado' AND NOT a.resolvido_por_ia)::int AS finalizados_equipe,
              COUNT(*) FILTER (WHERE a.status = 'finalizado' AND a.resolvido_por_ia)::int AS finalizados_ia
         ${base}`,
      params
    ),
    dias === 1
      ? todos(
        `SELECT EXTRACT(HOUR FROM a.criado_em AT TIME ZONE ${TZ_SQL})::int AS hora,
                COUNT(*)::int AS total, COUNT(*) FILTER (WHERE a.resolvido_por_ia)::int AS ia
           ${base} GROUP BY 1 ORDER BY 1`,
        params
      )
      : null,
    todos(
      `SELECT u.id, u.nome, u.papel,
              COUNT(a.id)::int AS total,
              COUNT(a.id) FILTER (WHERE a.status = 'finalizado')::int AS finalizados,
              AVG(${min('a.fila_em', 'a.assumido_em')}) FILTER (WHERE a.assumido_em >= a.fila_em) AS tme,
              AVG(${min('a.assumido_em', 'a.finalizado_em')}) FILTER (WHERE a.finalizado_em >= a.assumido_em) AS tma,
              AVG(a.avaliacao)::float AS csat,
              COUNT(a.avaliacao)::int AS avaliados,
              (SELECT COUNT(*)::int FROM atendimentos x WHERE x.office = $1 AND x.atendente_id = u.id AND x.status = 'atendimento' AND NOT x.grupo) AS agora
         FROM usuarios u
         LEFT JOIN atendimentos a ON a.atendente_id = u.id AND ${where}
        WHERE u.office = $1 AND u.ativo
        GROUP BY u.id, u.nome, u.papel
        ORDER BY COUNT(a.id) DESC, u.nome`,
      params
    ),
    (() => {
      const p = [office, de, hoje];
      const cond = condicaoSQL(usuario, p, 'a');
      return um(
        `SELECT COUNT(*) FILTER (WHERE m.autor = 'cliente')::int AS recebidas,
                COUNT(*) FILTER (WHERE m.autor IN ('atendente', 'ia'))::int AS enviadas,
                COUNT(*) FILTER (WHERE m.autor = 'ia')::int AS pela_ia
           FROM mensagens m JOIN atendimentos a ON a.id = m.atendimento_id
          WHERE m.office = $1 AND NOT a.grupo
            AND m.criado_em >= ($2::date)::timestamp AT TIME ZONE ${TZ_SQL}
            AND m.criado_em < ($3::date + 1)::timestamp AT TIME ZONE ${TZ_SQL}${cond ? ` AND ${cond}` : ''}`,
        p
      );
    })(),
    um(
      `SELECT COUNT(*)::int AS novos FROM contatos
        WHERE office = $1
          AND NOT EXISTS (SELECT 1 FROM atendimentos g WHERE g.contato_id = contatos.id AND g.grupo)
          AND criado_em >= ($2::date)::timestamp AT TIME ZONE ${TZ_SQL}
          AND criado_em < ($3::date + 1)::timestamp AT TIME ZONE ${TZ_SQL}`,
      [office, de, hoje]
    ),
  ]);

  const equipe = porAtendente.map((u) => ({ ...numeros(u), online: online.has(u.id) }));
  return {
    periodo: { de, ate: hoje, dias },
    agora: { ...situacao, online: equipe.filter((u) => u.online).length, equipe: equipe.length },
    resumo: { ...rel.resumo, ...extra, mensagens, novos_contatos: contatos.novos },
    porHora: porHora ? completarHoras(porHora) : null,
    porDia: dias > 1 ? rel.porDia : null,
    porSetor: rel.porSetor,
    notas: rel.notas,
    equipe,
  };
}

export function completarHoras(linhas) {
  const mapa = new Map(linhas.map((l) => [l.hora, l]));
  return Array.from({ length: 24 }, (_, hora) => ({ hora, total: mapa.get(hora)?.total || 0, ia: mapa.get(hora)?.ia || 0 }));
}

// Linhas para exportar (CSV)
export async function linhasExportacao(office, f = {}, usuario = null) {
  const { params, where } = filtros(office, f, usuario);
  return todos(
    `SELECT a.protocolo, to_char(a.criado_em AT TIME ZONE ${TZ_SQL}, 'DD/MM/YYYY HH24:MI') AS aberto_em,
            a.status, COALESCE(c.nome, '') AS contato, COALESCE(c.empresa, '') AS empresa, a.telefone,
            COALESCE(s.nome, '') AS setor, COALESCE(u.nome, '') AS atendente, COALESCE(x.nome, '') AS conexao,
            COALESCE(a.assunto, '') AS assunto,
            ROUND((${min('a.fila_em', 'a.assumido_em')})::numeric, 1) AS espera_min,
            ROUND((${min('a.assumido_em', 'a.finalizado_em')})::numeric, 1) AS atendimento_min,
            CASE WHEN a.resolvido_por_ia THEN 'sim' ELSE 'não' END AS resolvido_ia,
            a.avaliacao,
            to_char(a.finalizado_em AT TIME ZONE ${TZ_SQL}, 'DD/MM/YYYY HH24:MI') AS finalizado_em
       FROM atendimentos a
       LEFT JOIN contatos c ON c.id = a.contato_id
       LEFT JOIN setores s ON s.id = a.setor_id
       LEFT JOIN usuarios u ON u.id = a.atendente_id
       LEFT JOIN conexoes x ON x.id = a.conexao_id
      WHERE ${where} ORDER BY a.criado_em`,
    params
  );
}

export function paraCSV(linhas) {
  if (!linhas.length) return '﻿sem dados\n';
  const cols = Object.keys(linhas[0]);
  const esc = (v) => {
    const s = v == null ? '' : String(v);
    return /[;"\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return '﻿' + [cols.join(';'), ...linhas.map((l) => cols.map((c) => esc(l[c])).join(';'))].join('\n') + '\n';
}

function num(v) {
  return v == null ? null : Number(v);
}

function numeros(l) {
  return { ...l, tme: num(l.tme), tma: num(l.tma), csat: num(l.csat) };
}

// Dias sem atendimento aparecem com zero no gráfico
export function completarDias(linhas, de, ate) {
  const mapa = new Map(linhas.map((l) => [l.dia, l]));
  const out = [];
  const d = new Date(`${de}T12:00:00Z`);
  const fim = new Date(`${ate}T12:00:00Z`);
  for (let i = 0; d <= fim && i < 400; i++) {
    const dia = d.toISOString().slice(0, 10);
    out.push(mapa.get(dia) || { dia, total: 0, ia: 0 });
    d.setUTCDate(d.getUTCDate() + 1);
  }
  return out;
}
