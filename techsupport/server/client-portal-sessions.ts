import { createHash, randomBytes } from "crypto";
import { pool } from "./db";

// Login do portal do cliente: chave aleatória por login ("cp_" + 64 hex),
// guardada só como hash (sha256) e válida por 30 dias. Antes a "chave" era
// "client_<id do contato>": qualquer um entrava como qualquer cliente.

const PREFIX = "cp_";
const TTL_DAYS = 30;

const hashToken = (token: string) => createHash("sha256").update(token).digest("hex");

export async function ensureClientPortalSessionsTable(): Promise<void> {
  await pool.query(`
    CREATE TABLE IF NOT EXISTS client_portal_sessions (
      token_hash TEXT PRIMARY KEY,
      contact_id INTEGER NOT NULL,
      created_at TIMESTAMP NOT NULL DEFAULT NOW(),
      expires_at TIMESTAMP NOT NULL
    )`);
  await pool.query("DELETE FROM client_portal_sessions WHERE expires_at < NOW()");
}

export async function createClientPortalSession(contactId: number): Promise<string> {
  const token = PREFIX + randomBytes(32).toString("hex");
  await pool.query(
    `INSERT INTO client_portal_sessions (token_hash, contact_id, expires_at)
     VALUES ($1, $2, NOW() + ($3 || ' days')::interval)`,
    [hashToken(token), contactId, String(TTL_DAYS)]
  );
  return token;
}

// id do contato dono da chave, ou null (chave inválida, vencida ou no formato antigo)
export async function contactIdFromClientPortalToken(token: string): Promise<number | null> {
  if (!token.startsWith(PREFIX) || token.length !== PREFIX.length + 64) return null;
  const r = await pool.query(
    "SELECT contact_id FROM client_portal_sessions WHERE token_hash = $1 AND expires_at > NOW()",
    [hashToken(token)]
  );
  return r.rows[0]?.contact_id ?? null;
}

export async function deleteClientPortalSession(token: string): Promise<void> {
  await pool.query("DELETE FROM client_portal_sessions WHERE token_hash = $1", [hashToken(token)]);
}

// senha trocada ou acesso removido: derruba os logins abertos desse contato
export async function deleteClientPortalSessionsOfContact(contactId: number): Promise<void> {
  await pool.query("DELETE FROM client_portal_sessions WHERE contact_id = $1", [contactId]);
}
