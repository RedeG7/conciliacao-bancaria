// Banco do Atendimento: um banco próprio ("atendimento") no mesmo Postgres do
// Hub. Na primeira subida o banco e as tabelas são criados sozinhos.
// Todas as tabelas levam o escritório do Hub ("office") e toda consulta filtra
// por ele.
import pg from 'pg';

export const pool = new pg.Pool({
  connectionString: process.env.DATABASE_URL,
  max: 10,
});

pool.on('error', (err) => console.error('[db] erro numa conexão ociosa:', err.message));

export const q = (sql, params) => pool.query(sql, params);

export async function um(sql, params) {
  const r = await pool.query(sql, params);
  return r.rows[0] || null;
}

export async function todos(sql, params) {
  const r = await pool.query(sql, params);
  return r.rows;
}

// Cria o banco do DATABASE_URL se ele ainda não existir (o container "db" só
// cria o banco do Hub). Usa o mesmo usuário conectado ao banco "postgres".
export async function garantirBanco(url = process.env.DATABASE_URL) {
  if (!url) throw new Error('DATABASE_URL não definida');
  const alvo = new URL(url);
  const nome = decodeURIComponent(alvo.pathname.replace(/^\//, ''));
  if (!/^[a-z_][a-z0-9_]*$/.test(nome)) throw new Error(`Nome de banco inválido: ${nome}`);
  const admin = new URL(url);
  admin.pathname = '/postgres';
  for (let tentativa = 1; ; tentativa++) {
    const c = new pg.Client({ connectionString: admin.toString() });
    try {
      await c.connect();
      const r = await c.query('SELECT 1 FROM pg_database WHERE datname = $1', [nome]);
      if (r.rowCount === 0) {
        await c.query(`CREATE DATABASE "${nome}"`);
        console.log(`[db] banco ${nome} criado`);
      }
      await c.end();
      return;
    } catch (err) {
      await c.end().catch(() => {});
      if (tentativa >= 15) throw err;
      console.log(`[db] Postgres ainda não respondeu (tentativa ${tentativa}), aguardando...`);
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
}

const ESQUEMA = `
CREATE TABLE IF NOT EXISTS usuarios (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  login TEXT NOT NULL,
  nome TEXT NOT NULL,
  papel TEXT NOT NULL DEFAULT 'atendente',      -- gestor | atendente
  setores INTEGER[] NOT NULL DEFAULT '{}',      -- vazio = todos os setores
  whatsapp TEXT,
  ativo BOOLEAN NOT NULL DEFAULT TRUE,
  ultimo_acesso TIMESTAMPTZ,
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (office, login)
);

CREATE TABLE IF NOT EXISTS sessoes (
  token TEXT PRIMARY KEY,
  usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  office TEXT NOT NULL,
  dados JSONB NOT NULL DEFAULT '{}',
  expira_em TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS config (
  office TEXT NOT NULL,
  chave TEXT NOT NULL,
  valor TEXT,
  PRIMARY KEY (office, chave)
);

CREATE TABLE IF NOT EXISTS setores (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  nome TEXT NOT NULL,
  descricao TEXT NOT NULL DEFAULT '',
  conhecimento TEXT NOT NULL DEFAULT '',        -- base de conhecimento usada pela IA
  cor TEXT NOT NULL DEFAULT '#2563eb',
  ordem INTEGER NOT NULL DEFAULT 0,
  ativo BOOLEAN NOT NULL DEFAULT TRUE,
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS conexoes (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  nome TEXT NOT NULL,
  setor_id INTEGER REFERENCES setores(id) ON DELETE SET NULL,
  numero TEXT,
  ia_ativa BOOLEAN NOT NULL DEFAULT TRUE,
  ativa BOOLEAN NOT NULL DEFAULT TRUE,
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS contatos (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  telefone TEXT NOT NULL,                       -- chave do WhatsApp (só dígitos ou id@lid)
  nome TEXT,
  empresa TEXT,
  documento TEXT,                               -- CNPJ/CPF
  email TEXT,
  observacoes TEXT NOT NULL DEFAULT '',
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (office, telefone)
);

CREATE TABLE IF NOT EXISTS atendimentos (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  protocolo TEXT NOT NULL,
  conexao_id INTEGER REFERENCES conexoes(id) ON DELETE SET NULL,
  contato_id INTEGER REFERENCES contatos(id) ON DELETE SET NULL,
  telefone TEXT NOT NULL,
  setor_id INTEGER REFERENCES setores(id) ON DELETE SET NULL,
  atendente_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'fila',          -- ia | fila | atendimento | finalizado
  assunto TEXT,
  resumo TEXT,
  prioridade TEXT NOT NULL DEFAULT 'normal',    -- baixa | normal | alta
  protocolo_registrado BOOLEAN NOT NULL DEFAULT FALSE,
  resolvido_por_ia BOOLEAN NOT NULL DEFAULT FALSE,
  ia_contexto JSONB NOT NULL DEFAULT '{}',
  nao_lidas INTEGER NOT NULL DEFAULT 0,
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  fila_em TIMESTAMPTZ,
  assumido_em TIMESTAMPTZ,
  primeira_resposta_em TIMESTAMPTZ,
  ultima_mensagem_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  finalizado_em TIMESTAMPTZ,
  avaliacao INTEGER,
  avaliacao_pedida_em TIMESTAMPTZ,
  UNIQUE (office, protocolo)
);
CREATE INDEX IF NOT EXISTS atendimentos_office_status ON atendimentos (office, status, ultima_mensagem_em DESC);
CREATE INDEX IF NOT EXISTS atendimentos_conexao_tel ON atendimentos (conexao_id, telefone, criado_em DESC);
CREATE INDEX IF NOT EXISTS atendimentos_office_criado ON atendimentos (office, criado_em);
-- 1.24.5: contagem por contato na lista, histórico e atendimento aberto do contato
CREATE INDEX IF NOT EXISTS atendimentos_office_tel ON atendimentos (office, telefone);
CREATE INDEX IF NOT EXISTS atendimentos_contato ON atendimentos (contato_id);

CREATE TABLE IF NOT EXISTS mensagens (
  id SERIAL PRIMARY KEY,
  atendimento_id INTEGER NOT NULL REFERENCES atendimentos(id) ON DELETE CASCADE,
  office TEXT NOT NULL,
  conexao_id INTEGER,
  wa_id TEXT,
  autor TEXT NOT NULL,                          -- cliente | ia | atendente | sistema | nota
  autor_id INTEGER,
  autor_nome TEXT,
  corpo TEXT NOT NULL DEFAULT '',
  midia_url TEXT,
  midia_tipo TEXT,                              -- imagem | audio | documento
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS mensagens_atendimento ON mensagens (atendimento_id, criado_em);
CREATE UNIQUE INDEX IF NOT EXISTS mensagens_wa ON mensagens (conexao_id, wa_id) WHERE wa_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS respostas_rapidas (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  atalho TEXT NOT NULL,
  texto TEXT NOT NULL,
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS protocolo_seq (
  office TEXT NOT NULL,
  dia TEXT NOT NULL,
  ultimo INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (office, dia)
);

-- 1.1.0: grupos do WhatsApp (recebe e responde, sem a assistente de IA)
ALTER TABLE conexoes ADD COLUMN IF NOT EXISTS grupos BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE atendimentos ADD COLUMN IF NOT EXISTS grupo BOOLEAN NOT NULL DEFAULT FALSE;

-- 1.3.0: permissões por pessoa (só as que fogem do padrão do papel)
ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS permissoes JSONB NOT NULL DEFAULT '{}'::jsonb;

-- 1.8.0: conexões por pessoa (vazio = todas) e a conexão padrão para iniciar conversa
ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS conexoes INTEGER[] NOT NULL DEFAULT '{}';
ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS conexao_padrao INTEGER;

-- 1.9.0: identificadores do cliente (CPF, CNPJ, IE, IM, CEI, CAEPF...) e envio em lote de PDFs
CREATE TABLE IF NOT EXISTS contato_identificadores (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  contato_id INTEGER NOT NULL REFERENCES contatos(id) ON DELETE CASCADE,
  tipo TEXT NOT NULL,
  numero TEXT NOT NULL,                        -- só letras e números, em maiúsculas
  UNIQUE (contato_id, tipo, numero)
);
CREATE INDEX IF NOT EXISTS contato_identificadores_office ON contato_identificadores (office, numero);
INSERT INTO contato_identificadores (office, contato_id, tipo, numero)
  SELECT office, id, CASE length(d) WHEN 11 THEN 'cpf' WHEN 14 THEN 'cnpj' ELSE 'outro' END, d
    FROM (SELECT office, id, upper(regexp_replace(COALESCE(documento, ''), '[^A-Za-z0-9]', '', 'g')) AS d FROM contatos) x
   WHERE length(d) >= 5
  ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS lotes (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  usuario_id INTEGER,
  usuario_nome TEXT,
  conexao_id INTEGER,
  mensagem TEXT NOT NULL DEFAULT '',
  total INTEGER NOT NULL DEFAULT 0,
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS lote_itens (
  id SERIAL PRIMARY KEY,
  lote_id INTEGER NOT NULL REFERENCES lotes(id) ON DELETE CASCADE,
  office TEXT NOT NULL,
  arquivo_nome TEXT NOT NULL,
  arquivo TEXT NOT NULL,                       -- nome salvo em uploads
  contato_id INTEGER REFERENCES contatos(id) ON DELETE SET NULL,
  identificador TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,                        -- aguardando | enviado | sem_cliente | erro
  detalhe TEXT NOT NULL DEFAULT '',
  enviado_em TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS lote_itens_lote ON lote_itens (lote_id);
-- 1.9.1: o envio fica num atendimento já finalizado (origem 'lote'), para aparecer no histórico e na busca
ALTER TABLE lote_itens ADD COLUMN IF NOT EXISTS atendimento_id INTEGER;

-- 1.5.0: quem começou a conversa (cliente = passivo, equipe = ativo). As antigas
-- iniciadas pela equipe nasceram já assumidas, no mesmo instante da abertura.
ALTER TABLE atendimentos ADD COLUMN IF NOT EXISTS origem TEXT NOT NULL DEFAULT 'cliente';
-- 1.10.0: quando o cliente recebeu o aviso de fora do horário (manda uma vez por período)
ALTER TABLE atendimentos ADD COLUMN IF NOT EXISTS aviso_horario_em TIMESTAMPTZ;
-- 1.11.0: histórico do celular importado ao ler o QR Code (últimos 30 dias)
ALTER TABLE conexoes ADD COLUMN IF NOT EXISTS historico_em TIMESTAMPTZ;
ALTER TABLE conexoes ADD COLUMN IF NOT EXISTS historico_conversas INTEGER;
ALTER TABLE conexoes ADD COLUMN IF NOT EXISTS historico_mensagens INTEGER;
-- 1.20.0: mensagem automática com o protocolo quando a conversa vai direto para a fila
ALTER TABLE conexoes ADD COLUMN IF NOT EXISTS boas_vindas BOOLEAN NOT NULL DEFAULT TRUE;
-- 1.20.0: mensagem editada (pela equipe ou pelo cliente)
ALTER TABLE mensagens ADD COLUMN IF NOT EXISTS editada_em TIMESTAMPTZ;
-- 1.21.0: situação no WhatsApp das mensagens enviadas (1 enviada, 2 entregue, 3 lida)
ALTER TABLE mensagens ADD COLUMN IF NOT EXISTS status_wa SMALLINT;
-- aviso automático de fora do horário / almoço, por conexão
ALTER TABLE conexoes ADD COLUMN IF NOT EXISTS aviso_horario BOOLEAN NOT NULL DEFAULT TRUE;
-- 1.13.0: nomes como estão salvos na agenda do celular (chegam ao ler o QR Code)
CREATE TABLE IF NOT EXISTS agenda (
  office TEXT NOT NULL,
  telefone TEXT NOT NULL,
  nome TEXT NOT NULL,
  atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (office, telefone)
);
-- nome editado no sistema: a agenda não troca mais
ALTER TABLE contatos ADD COLUMN IF NOT EXISTS nome_manual BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE contatos ADD COLUMN IF NOT EXISTS foto TEXT;
ALTER TABLE contatos ADD COLUMN IF NOT EXISTS foto_em TIMESTAMPTZ;
ALTER TABLE contatos ADD COLUMN IF NOT EXISTS foto_grande TEXT;
-- 1.15.0: dados extras da mensagem (contato compartilhado: nome e números)
ALTER TABLE mensagens ADD COLUMN IF NOT EXISTS dados JSONB;
-- 1.16.0: mensagem apagada (pela equipe, pelo celular ou pelo cliente). O texto fica guardado para a equipe
ALTER TABLE mensagens ADD COLUMN IF NOT EXISTS apagada_em TIMESTAMPTZ;
ALTER TABLE mensagens ADD COLUMN IF NOT EXISTS apagada_por TEXT;
-- 1.19.0: foto de cada pessoa da equipe
ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS foto TEXT;
-- 1.21.2: grupo com várias conexões do escritório = uma conversa só.
-- conexoes_grupo: conexões que já receberam mensagem do grupo; conexao_id é a dona (a que criou o grupo)
-- unido_a: conversa repetida que foi juntada em outra (fica guardada, mas não aparece)
ALTER TABLE atendimentos ADD COLUMN IF NOT EXISTS conexoes_grupo INTEGER[] NOT NULL DEFAULT '{}';
ALTER TABLE atendimentos ADD COLUMN IF NOT EXISTS unido_a INTEGER;
-- 1.23.0: chat interno da equipe (para_id vazio = sala de todos; com_id 0 = sala de todos)
CREATE TABLE IF NOT EXISTS chat_mensagens (
  id SERIAL PRIMARY KEY,
  office TEXT NOT NULL,
  de_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  para_id INTEGER REFERENCES usuarios(id) ON DELETE CASCADE,
  corpo TEXT NOT NULL DEFAULT '',
  arquivo TEXT,
  arquivo_tipo TEXT,
  arquivo_nome TEXT,
  apagada_em TIMESTAMPTZ,
  criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS chat_para ON chat_mensagens (office, para_id, id);
CREATE INDEX IF NOT EXISTS chat_de ON chat_mensagens (office, de_id, id);
CREATE TABLE IF NOT EXISTS chat_lidos (
  usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  com_id INTEGER NOT NULL,
  ate_id INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (usuario_id, com_id)
);
UPDATE atendimentos SET origem = 'equipe' WHERE origem = 'cliente' AND assumido_em = criado_em AND fila_em = criado_em;

-- 1.6.0: grupo fica sempre aberto e sem dono (só na aba Grupos)
UPDATE atendimentos SET status = 'fila', atendente_id = NULL, assumido_em = NULL WHERE grupo AND status IN ('atendimento', 'ia');
UPDATE atendimentos a SET status = 'fila', atendente_id = NULL, assumido_em = NULL, finalizado_em = NULL
  WHERE a.grupo AND a.status = 'finalizado' AND a.unido_a IS NULL
    AND a.id = (SELECT MAX(b.id) FROM atendimentos b WHERE b.office = a.office AND b.telefone = a.telefone AND b.unido_a IS NULL)
    AND NOT EXISTS (SELECT 1 FROM atendimentos c WHERE c.office = a.office AND c.telefone = a.telefone AND c.status <> 'finalizado');
`;

export async function migrar() {
  await pool.query(ESQUEMA);
}

// Protocolo do atendimento: AAAAMMDD-0001 (sequência por escritório e dia)
export async function novoProtocolo(office, agora = new Date()) {
  const dia = diaLocal(agora);
  const r = await pool.query(
    `INSERT INTO protocolo_seq (office, dia, ultimo) VALUES ($1, $2, 1)
       ON CONFLICT (office, dia) DO UPDATE SET ultimo = protocolo_seq.ultimo + 1
     RETURNING ultimo`,
    [office, dia]
  );
  return formatarProtocolo(dia, r.rows[0].ultimo);
}

export function formatarProtocolo(dia, n) {
  return `${dia}-${String(n).padStart(4, '0')}`;
}

// Data no fuso de Brasília (o servidor roda em UTC)
export function diaLocal(d = new Date()) {
  const p = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(d);
  return p.replace(/-/g, '');
}
