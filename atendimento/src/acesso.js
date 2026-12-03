// Quem vê o quê: pessoa com setores marcados no cadastro (Ajustes > Equipe)
// só enxerga os atendimentos desses setores, mais os que estão com ela.
// Sem setores marcados = todos os setores. Vale para atendente e gestor.

export const restrito = (u) => Array.isArray(u?.setores) && u.setores.length > 0;

export function podeVer(u, a) {
  if (!a) return false;
  if (!restrito(u)) return true;
  if (a.atendente_id != null && Number(a.atendente_id) === Number(u.id)) return true;
  return a.setor_id != null && u.setores.map(Number).includes(Number(a.setor_id));
}

// Trecho de SQL com o mesmo critério (alias "a" = atendimentos). Põe os
// parâmetros no fim de params e devolve a condição, ou null se não restringe.
export function condicaoSQL(u, params, alias = 'a') {
  if (!restrito(u)) return null;
  params.push(u.setores.map(Number), Number(u.id));
  return `(${alias}.setor_id = ANY($${params.length - 1}::int[]) OR ${alias}.atendente_id = $${params.length})`;
}
