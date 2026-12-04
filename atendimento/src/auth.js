// Sessões de login. A entrada é só pelo card do Hub (SSO): o bilhete cria ou
// atualiza o usuário no escritório dele. Administrador do escritório no Hub
// entra como "gestor" (vê Configurações e Relatórios); os demais entram como
// "atendente" até um gestor mudar. Super administrador do Hub escolhe o
// escritório no topo da tela.
import crypto from 'node:crypto';
import { um, q } from './db.js';
import { permissoesEfetivas } from './acesso.js';

const COOKIE = 'atend_sessao';
const VALIDADE_MS = 12 * 60 * 60 * 1000;

export function lerCookies(header = '') {
  const out = {};
  for (const parte of String(header).split(';')) {
    const i = parte.indexOf('=');
    if (i < 0) continue;
    const k = parte.slice(0, i).trim();
    if (k) out[k] = decodeURIComponent(parte.slice(i + 1).trim());
  }
  return out;
}

function cookieSessao(token, maxAgeS) {
  const seguro = process.env.COOKIE_SECURE === '1' ? '; Secure' : '';
  return `${COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${maxAgeS}${seguro}`;
}

// usuário do escritório (criado no primeiro acesso)
// Login do Hub sem diferença de maiúsculas/minúsculas ("Dayse" = "dayse").
// O papel do Hub (administrador = gestor) só vale na criação: depois, quem
// manda é o cadastro em Ajustes > Equipe.
export async function garantirUsuario({ office, login, nome, gestor }) {
  const achado = await um(
    `SELECT id FROM usuarios WHERE office = $1 AND lower(login) = lower($2)
      ORDER BY (login = $2) DESC, (ultimo_acesso IS NOT NULL) DESC, id LIMIT 1`,
    [office, login]
  );
  if (achado) {
    return um(
      `UPDATE usuarios SET nome = $2, ultimo_acesso = NOW(),
              login = CASE WHEN EXISTS (SELECT 1 FROM usuarios o WHERE o.office = usuarios.office AND o.login = $3 AND o.id <> usuarios.id)
                           THEN login ELSE $3 END
        WHERE id = $1 RETURNING *`,
      [achado.id, nome || login, login]
    );
  }
  return um(
    `INSERT INTO usuarios (office, login, nome, papel, ultimo_acesso)
       VALUES ($1, $2, $3, $4, NOW()) RETURNING *`,
    [office, login, nome || login, gestor ? 'gestor' : 'atendente']
  );
}

export async function criarSessao(res, usuario, dados = {}) {
  const token = crypto.randomBytes(32).toString('base64url');
  await q(
    `INSERT INTO sessoes (token, usuario_id, office, dados, expira_em) VALUES ($1, $2, $3, $4, $5)`,
    [token, usuario.id, usuario.office, JSON.stringify(dados), new Date(Date.now() + VALIDADE_MS)]
  );
  await q('DELETE FROM sessoes WHERE expira_em < NOW()');
  res.setHeader('Set-Cookie', cookieSessao(token, VALIDADE_MS / 1000));
  return token;
}

export async function encerrarSessao(req, res) {
  const token = lerCookies(req.headers.cookie)[COOKIE];
  if (token) await q('DELETE FROM sessoes WHERE token = $1', [token]);
  res.setHeader('Set-Cookie', cookieSessao('', 0));
}

export async function sessaoDaRequisicao(req) {
  const token = lerCookies(req.headers.cookie)[COOKIE];
  if (!token) return null;
  const s = await um(
    `SELECT s.token, s.dados, s.office, u.*
       FROM sessoes s JOIN usuarios u ON u.id = s.usuario_id
      WHERE s.token = $1 AND s.expira_em > NOW() AND u.ativo`,
    [token]
  );
  if (!s) return null;
  return {
    token: s.token,
    office: s.office,
    dados: s.dados || {},
    usuario: {
      id: s.id, login: s.login, nome: s.nome, papel: s.papel,
      setores: s.setores || [], whatsapp: s.whatsapp, office: s.office,
      conexoes: s.conexoes || [], conexao_padrao: s.conexao_padrao || null,
      permissoes: permissoesEfetivas(s.papel, s.permissoes, s.setores || []),
    },
  };
}

export function exigirLogin(req, res, next) {
  sessaoDaRequisicao(req)
    .then((s) => {
      if (!s) return res.status(401).json({ erro: 'Sessão expirada. Entre de novo pelo Hub.' });
      req.sessao = s;
      req.office = s.office;
      req.usuario = s.usuario;
      next();
    })
    .catch(next);
}

export function exigirGestor(req, res, next) {
  if (req.usuario?.papel !== 'gestor') return res.status(403).json({ erro: 'Só gestores podem fazer isso.' });
  next();
}

// Super administrador troca de escritório: vira gestor no escritório escolhido
export async function trocarEscritorio(req, res, officeId) {
  const d = req.sessao.dados || {};
  if (!d.global) throw new Error('Só o super administrador troca de escritório.');
  const alvo = (d.offices || []).find((o) => o.id === officeId);
  if (!alvo) throw new Error('Escritório não encontrado.');
  const u = await garantirUsuario({ office: alvo.id, login: req.usuario.login, nome: req.usuario.nome, gestor: true });
  await q('DELETE FROM sessoes WHERE token = $1', [req.sessao.token]);
  await criarSessao(res, u, { ...d, office_name: alvo.name });
}
