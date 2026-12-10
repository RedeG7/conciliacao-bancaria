// Sistema de Atendimento (atendimento.redeg7.com): prepara o banco, sobe o
// servidor e reconecta as conexões de WhatsApp que já leram o QR Code.
import { garantirBanco, migrar, todos } from './src/db.js';
import { unirGruposRepetidos } from './src/grupos.js';
import { app } from './src/server.js';
import { whatsapp } from './src/whatsapp.js';
import { VERSAO } from './src/versao.js';
import { retomarLotes } from './src/lotes.js';

process.removeAllListeners('warning');
process.on('unhandledRejection', (e) => console.error('[processo] promessa rejeitada:', e));

const PORT = Number(process.env.PORT || 3000);

await garantirBanco();
await migrar();
await unirGruposRepetidos().catch((e) => console.error('[grupos] erro ao juntar:', e));
app.listen(PORT, () => console.log(`Atendimento ${VERSAO} rodando em http://localhost:${PORT}`));

const conexoes = await todos('SELECT id, office, grupos FROM conexoes WHERE ativa');
await whatsapp.restaurar(conexoes);
// envios em lote interrompidos pela atualização continuam depois que as conexões sobem
setTimeout(() => retomarLotes().catch((e) => console.error('[lote]', e.message)), 20000);
