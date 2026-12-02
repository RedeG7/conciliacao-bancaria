import { checkDatabaseConnection, pool } from './db';
import { ensureClientPortalSessionsTable } from './client-portal-sessions';
import { mergeLidGhostConversations, cleanupInternalNoticesAndNineDuplicates } from './whatsapp-conversations';

async function createTables() {
  console.log('Skipping table creation - using existing database structure');
  await pool.query(
    'ALTER TABLE tickets ADD COLUMN IF NOT EXISTS reminder_notified_at TIMESTAMP'
  );
  // usada ao assumir/listar conversas do Chat WhatsApp; bancos criados pelo
  // schema antigo não tinham a coluna ("Iniciar Atendimento" falhava)
  await pool.query(
    'ALTER TABLE whatsapp_conversations ADD COLUMN IF NOT EXISTS tenant_id INTEGER'
  );
  // finalizar: comentário interno e pedido de nota ao cliente pelo WhatsApp
  await pool.query(`
    ALTER TABLE whatsapp_conversations
      ADD COLUMN IF NOT EXISTS internal_note TEXT,
      ADD COLUMN IF NOT EXISTS rating_requested_at TIMESTAMP,
      ADD COLUMN IF NOT EXISTS farewell_after_rating BOOLEAN`);
  // link de avaliação com estrelas a cada atendimento finalizado
  await pool.query(`
    ALTER TABLE whatsapp_conversations
      ADD COLUMN IF NOT EXISTS rating_token TEXT,
      ADD COLUMN IF NOT EXISTS rating_value INTEGER,
      ADD COLUMN IF NOT EXISTS rating_feedback TEXT`);
  await pool.query(
    'CREATE INDEX IF NOT EXISTS whatsapp_conversations_rating_token_idx ON whatsapp_conversations (rating_token)'
  );
  // mensagem gravada duas vezes (no envio e no eco do WhatsApp): apaga as
  // repetidas e impede de novo (o "ON CONFLICT DO NOTHING" passa a valer)
  await pool.query(`
    DELETE FROM whatsapp_messages a USING whatsapp_messages b
     WHERE a.conversation_id = b.conversation_id AND a.message_id = b.message_id AND a.id > b.id`);
  await pool.query(
    'CREATE UNIQUE INDEX IF NOT EXISTS whatsapp_messages_conversation_message_uniq ON whatsapp_messages (conversation_id, message_id)'
  );
  // sessões do portal do cliente (chave aleatória por login)
  await ensureClientPortalSessionsTable();
  const merged = await mergeLidGhostConversations();
  if (merged) console.log(`Conversas duplicadas do WhatsApp juntadas: ${merged}`);
  const cleanup = await cleanupInternalNoticesAndNineDuplicates();
  if (cleanup.notices || cleanup.merged) {
    console.log(`Chat WhatsApp: ${cleanup.notices} aviso(s) interno(s) removido(s), ${cleanup.merged} conversa(s) do 9 juntada(s)`);
  }
  return true;
}

async function seedData() {
  console.log('Skipping data seeding - using existing data');
  return true;
}

async function runMigration() {
  console.log('Starting database migration...');
  
  // Check database connection
  const isConnected = await checkDatabaseConnection();
  if (!isConnected) {
    console.error('Failed to connect to the database. Migration aborted.');
    return;
  }
  
  try {
    // Create tables
    await createTables();
    
    // Seed initial data
    await seedData();
    
    console.log('Migration completed successfully!');
  } catch (error) {
    console.error('Migration failed:', error);
    throw error;
  }
}

// Não podemos verificar require.main === module no formato ESM
// Executaremos a migração quando solicitada explicitamente por outras partes do código

export { runMigration };