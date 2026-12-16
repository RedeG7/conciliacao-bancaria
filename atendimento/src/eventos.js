// Avisos em tempo real para as telas abertas (Server-Sent Events), separados
// por escritório: mensagem nova, atendimento mudou, conexão mudou, QR Code.
// Aviso de atendimento só chega a quem pode ver aquele setor.
import { podeVer } from './acesso.js';

const clientes = new Map(); // office -> Set<{ res, usuario }>

export function assinar(office, res, usuario = null) {
  res.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'Cache-Control': 'no-cache, no-transform',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
  });
  res.flushHeaders?.();
  res.write('retry: 3000\nevent: ping\ndata: {}\n\n');
  if (!clientes.has(office)) clientes.set(office, new Set());
  const cliente = { res, usuario };
  clientes.get(office).add(cliente);
  const ping = setInterval(() => res.write('event: ping\ndata: {}\n\n'), 15000);
  res.on('close', () => {
    clearInterval(ping);
    clientes.get(office)?.delete(cliente);
  });
}

// ids das pessoas com o sistema aberto agora (online)
export function online(office) {
  const ids = new Set();
  for (const { usuario } of clientes.get(office) || []) if (usuario?.id) ids.add(usuario.id);
  return ids;
}

// O gestor mudou setores, conexões ou permissões: vale na hora para quem já está com a tela aberta
export function atualizarAcesso(office, id, acesso) {
  for (const { usuario } of clientes.get(office) || []) if (usuario?.id === id) Object.assign(usuario, acesso);
}

// Aviso só para algumas pessoas (ids) do escritório; ids = null: todas
export function emitirPara(office, ids, tipo, dados = {}) {
  const msg = `event: ${tipo}\ndata: ${JSON.stringify(dados)}\n\n`;
  for (const { res, usuario } of clientes.get(office) || []) if (!ids || ids.includes(usuario?.id)) res.write(msg);
}

// alvo: o atendimento a que o aviso se refere ({ id, setor_id, atendente_id }).
// Quem não pode vê-lo recebe "oculto" (para sumir da tela) no lugar da mudança.
export function emitir(office, tipo, dados = {}, alvo = null) {
  const lista = clientes.get(office);
  if (!lista?.size) return;
  const msg = `event: ${tipo}\ndata: ${JSON.stringify(dados)}\n\n`;
  const oculto = alvo ? `event: oculto\ndata: ${JSON.stringify({ id: alvo.id })}\n\n` : '';
  for (const { res, usuario } of lista) {
    if (!alvo || podeVer(usuario, alvo)) res.write(msg);
    else if (tipo === 'atendimento') res.write(oculto);
  }
}
