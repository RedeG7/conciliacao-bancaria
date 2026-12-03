// Avisos em tempo real para as telas abertas (Server-Sent Events), separados
// por escritório: mensagem nova, atendimento mudou, conexão mudou, QR Code.
const clientes = new Map(); // office -> Set<res>

export function assinar(office, res) {
  res.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'Cache-Control': 'no-cache, no-transform',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
  });
  res.write('retry: 3000\n\n');
  if (!clientes.has(office)) clientes.set(office, new Set());
  clientes.get(office).add(res);
  const ping = setInterval(() => res.write(': ping\n\n'), 25000);
  res.on('close', () => {
    clearInterval(ping);
    clientes.get(office)?.delete(res);
  });
}

export function emitir(office, tipo, dados = {}) {
  const lista = clientes.get(office);
  if (!lista?.size) return;
  const msg = `event: ${tipo}\ndata: ${JSON.stringify(dados)}\n\n`;
  for (const res of lista) res.write(msg);
}
