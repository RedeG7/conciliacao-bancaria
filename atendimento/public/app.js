// Sistema de Atendimento - tela (SPA sem build). Rotas por hash:
//   #/atendimentos[/id]  #/painel  #/contatos  #/relatorios  #/config/<aba>
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const h = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const ICONES = {
  encaminhar: '<path d="M14 8l5 4.5-5 4.5"/><path d="M18.5 12.5H10a5 5 0 0 0-5 5V19"/>',
  copiar: '<rect x="8" y="8" width="11" height="12" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h8"/>',
  responder: '<path d="M10 8L5 12.5 10 17"/><path d="M5.5 12.5H14a5 5 0 0 1 5 5V19"/>',
  'seta-baixo': '<path d="M7 10l5 5 5-5"/>',
  chat: '<path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v8a2.5 2.5 0 0 1-2.5 2.5H10l-4.5 3.5V17H6.5A2.5 2.5 0 0 1 4 14.5z"/>',
  painel: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="4" rx="1.5"/><rect x="13" y="10" width="7" height="10" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/>',
  contatos: '<circle cx="9" cy="8.5" r="3.5"/><path d="M3 19c.8-3.2 3.2-5 6-5s5.2 1.8 6 5"/><path d="M16 5.5a3.2 3.2 0 0 1 0 6.2M18 14.3c1.6.7 2.6 2.4 3 4.7"/>',
  relatorios: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
  config: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  busca: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  enviar: '<path d="M4 12 20 4l-6 16-2.5-6.5z"/>',
  clipe: '<path d="m20 11.5-8.2 8.2a5 5 0 0 1-7-7l8.5-8.5a3.3 3.3 0 0 1 4.7 4.7l-8.4 8.4a1.7 1.7 0 0 1-2.4-2.4l7.7-7.7"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  check2: '<path d="m2 12.5 4.5 4.5L15 7.5"/><path d="m10.5 16 1 1L20 7.5"/>',
  seta: '<path d="M15 5l-7 7 7 7"/>',
  mais: '<path d="M12 5v14M5 12h14"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  ia: '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M18 15l.9 2.1L21 18l-2.1.9L18 21l-.9-2.1L15 18l2.1-.9z"/>',
  transferir: '<path d="M4 8h13l-3-3M20 16H7l3 3"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  lote: '<path d="M9 3h7l4 4v10a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M16 3v4h4"/><path d="M4 7v12a2 2 0 0 0 2 2h9"/>',
  pontos: '<circle cx="12" cy="5" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="12" cy="19" r="1.4"/>',
  lapis: '<path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="m13.5 6.5 4 4"/>',
  wa: '<path d="M12 3.5a8.5 8.5 0 0 0-7.4 12.7L3.5 20.5l4.4-1.1A8.5 8.5 0 1 0 12 3.5z"/><path d="M9 8.5c.2 2.7 2.8 5.3 5.5 5.6l1.2-1.3-1.7-.9-.8.7c-.9-.4-1.8-1.3-2.2-2.2l.7-.8-.9-1.7z"/>',
  sair: '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10"/>',
  lua: '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
  baixar: '<path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14"/>',
  estrela: '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z"/>',
  lixo: '<path d="M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13"/>',
  relogio: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2M9 2h6"/>',
  ampulheta: '<path d="M6 3h12M6 21h12M7 3c0 5 10 5 10 9s-10 4-10 9M17 3c0 5-10 5-10 9s10 4 10 9"/>',
  grupo: '<circle cx="9" cy="8" r="3"/><circle cx="17" cy="9" r="2.5"/><path d="M3 19a6 6 0 0 1 12 0M14.5 14.5A5 5 0 0 1 21 19"/>',
  contatoMais: '<circle cx="9" cy="8.5" r="3.5"/><path d="M3 19a6 6 0 0 1 12 0M18 8v6M15 11h6"/>',
  entrada: '<path d="M12 4v12m0 0-5-5m5 5 5-5M5 20h14"/>',
  equipe: '<path d="M4 4h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H9l-4 3.5V14H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"/><path d="M20 9a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-1v3l-3.6-3H12"/>',
  saida: '<path d="M7 17 17 7M9 7h8v8"/>',
};
const ic = (n, extra = '') => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" ${extra}>${ICONES[n] || ''}</svg>`;

const STATUS = { ia: 'Com a IA', fila: 'Na fila', atendimento: 'Em atendimento', finalizado: 'Finalizado' };
const CORES_AVATAR = ['#2563eb', '#7c3aed', '#0891b2', '#db2777', '#ea580c', '#16a34a', '#4f46e5', '#0d9488'];

const E = {
  eu: null, setores: [], equipe: [], conexoes: [], respostas: [],
  lista: [], abertos: [], filtro: (() => { try { return localStorage.getItem('atend.filtro') || 'fila'; } catch { return 'fila'; } })(), busca: '', setorFiltro: '', conexaoGrupo: '',
  atualId: null, detalhe: null, modoCompositor: 'msg', resumoIA: null, mostrarDetalhe: false,
  rel: { de: '', ate: '', setor: '', atendente: '', conexao: '' },
};

// ------------------------------------------------------------------ util
async function api(caminho, opts = {}) {
  const init = { method: opts.method || 'GET', headers: {} };
  if (opts.body instanceof FormData) init.body = opts.body;
  else if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(`/api${caminho}`, init);
  if (r.status === 401) { telaSemSessao(); throw new Error('Sessão expirada'); }
  const dados = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(dados.erro || `Erro ${r.status}`), { dados });
  return dados;
}

function toast(msg, erro = false) {
  const t = document.createElement('div');
  t.className = `toast${erro ? ' erro' : ''}`;
  t.textContent = msg;
  $('#toasts').append(t);
  setTimeout(() => t.remove(), erro ? 6000 : 3200);
}
const falhou = (e) => toast(e.message || String(e), true);

function iniciais(nome) {
  const p = String(nome || '?').trim().split(/\s+/);
  return ((p[0]?.[0] || '') + (p.length > 1 ? p[p.length - 1][0] : '')).toUpperCase() || '?';
}
function corDe(txt) {
  let n = 0;
  for (const c of String(txt)) n = (n * 31 + c.charCodeAt(0)) >>> 0;
  return CORES_AVATAR[n % CORES_AVATAR.length];
}
const avatar = (nome, cls = '', foto = '', contato = null) => foto
  ? `<div class="avatar ${cls} com-foto"${contato ? ` data-ampliar="${Number(contato)}" data-nome="${h(nome)}" role="button" tabindex="0" title="Ver foto"` : ''} style="background:${corDe(nome)}"><img src="${h(foto)}" alt="" loading="lazy" data-ini="${h(iniciais(nome))}" onerror="this.parentNode.classList.remove('com-foto');this.replaceWith(this.dataset.ini)"></div>`
  : `<div class="avatar ${cls}" style="background:${corDe(nome)}">${h(iniciais(nome))}</div>`;
// clicar na foto do contato: amplia (miniatura na hora, a grande quando chegar)
function ampliarFoto(av) {
  fecharFoto();
  const peq = av.querySelector('img')?.src;
  if (!peq) return;
  const el = document.createElement('div');
  el.className = 'foto-ampliada';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', `Foto de ${av.dataset.nome || 'contato'}`);
  el.innerHTML = `<figure><img src="${h(peq)}" alt=""><figcaption>${h(av.dataset.nome || '')}</figcaption></figure><button type="button" class="fechar" aria-label="Fechar">✕</button>`;
  document.body.append(el);
  const grande = new Image();
  grande.onload = () => { const i = el.querySelector('img'); if (i) i.src = grande.src; };
  grande.src = `/api/contatos/${av.dataset.ampliar}/foto-grande`;
  el.addEventListener('click', fecharFoto);
  el.querySelector('.fechar').focus();
}
function fecharFoto() { document.querySelector('.foto-ampliada')?.remove(); }
document.addEventListener('click', (e) => {
  const av = e.target.closest?.('[data-ampliar]');
  if (!av) return;
  e.preventDefault(); e.stopPropagation(); // na lista, não abre a conversa
  ampliarFoto(av);
}, true);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && document.querySelector('.foto-ampliada')) { e.stopPropagation(); fecharFoto(); return; }
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches?.('[data-ampliar]')) { e.preventDefault(); e.stopPropagation(); ampliarFoto(e.target); }
}, true);

// foto da pessoa da equipe (pelo id, ou pelo nome quando a lista não traz o id)
const fotoDe = (id, nome) => (E.equipe || []).find((x) => (id != null && x.id === id) || (id == null && nome && x.nome === nome))?.foto || '';

function telefoneBonito(t) {
  const s = String(t || '');
  if (s.endsWith('@g.us')) return 'Grupo do WhatsApp';
  if (s.includes('@')) return s.split('@')[0];
  const m = s.match(/^55(\d{2})(\d{4,5})(\d{4})$/);
  return m ? `(${m[1]}) ${m[2]}-${m[3]}` : s;
}
const nomeContato = (a) => a.contato_nome || telefoneBonito(a.telefone);

function hora(d) {
  const dt = new Date(d);
  const hoje = new Date();
  if (dt.toDateString() === hoje.toDateString()) return dt.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  const ontem = new Date(hoje); ontem.setDate(ontem.getDate() - 1);
  if (dt.toDateString() === ontem.toDateString()) return 'ontem';
  return dt.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
}
function duracao(min) {
  if (min != null) min = Number(min);
  if (min == null || !Number.isFinite(min)) return '—';
  if (min < 1) return `${Math.max(1, Math.round(min * 60))}s`;
  const total = Math.round(min);
  if (total < 60) return `${total} min`;
  const hh = Math.floor(total / 60); const mm = total % 60;
  if (hh >= 48) return `${Math.round(hh / 24)} dias`;
  return mm ? `${hh}h ${mm}min` : `${hh}h`;
}
const minutosDesde = (d) => (d ? (Date.now() - new Date(d).getTime()) / 60000 : null);
const pct = (v) => (v == null ? '—' : `${Math.round(v * 100)}%`);
const ehGestor = () => E.eu?.usuario?.papel === 'gestor';
const pode = (k) => !!E.eu?.usuario?.permissoes?.[k];
// setores que a pessoa enxerga (sem setores no cadastro = todos)
const meusSetores = () => {
  const ids = (E.eu?.usuario?.setores || []).map(Number);
  return ids.length && !pode('ver_outros_setores') ? E.setores.filter((s) => ids.includes(Number(s.id))) : E.setores;
};

function modal({ titulo, corpo, pe = '', largo = false, aoAbrir }) {
  const fundo = document.createElement('div');
  fundo.className = 'fundo-modal';
  fundo.innerHTML = `<div class="modal ${largo ? 'largo' : ''}" role="dialog" aria-modal="true">
    <div class="cab"><h3>${h(titulo)}</h3><button class="btn fantasma icone p" data-fechar aria-label="Fechar">${ic('x')}</button></div>
    <div class="corpo">${corpo}</div>${pe ? `<div class="pe">${pe}</div>` : ''}</div>`;
  const fechar = () => fundo.remove();
  fundo.addEventListener('click', (e) => { if (e.target === fundo || e.target.closest('[data-fechar]')) fechar(); });
  document.addEventListener('keydown', function esc(e) { if (e.key === 'Escape') { fechar(); document.removeEventListener('keydown', esc); } });
  document.body.append(fundo);
  aoAbrir?.(fundo, fechar);
  $('input, textarea, select', fundo)?.focus();
  return { el: fundo, fechar };
}

function confirmar(titulo, texto, botao = 'Confirmar', perigo = false) {
  return new Promise((ok) => {
    modal({
      titulo, corpo: `<p style="margin:0;color:var(--text-2)">${h(texto)}</p>`,
      pe: `<button class="btn" data-fechar>Cancelar</button><button class="btn ${perigo ? 'perigo cheio' : 'primario'}" data-sim>${h(botao)}</button>`,
      aoAbrir: (el, fechar) => {
        $('[data-sim]', el).onclick = () => { fechar(); ok(true); };
        el.addEventListener('click', (e) => { if (e.target.closest('[data-fechar]')) ok(false); });
      },
    });
  });
}

// dica (tooltip) dos gráficos
document.addEventListener('mousemove', (e) => {
  const alvo = e.target.closest('[data-dica]');
  const d = $('#dica');
  if (!alvo) { d.hidden = true; return; }
  d.innerHTML = alvo.dataset.dica;
  d.hidden = false;
  const r = d.getBoundingClientRect();
  let x = e.clientX + 14; let y = e.clientY + 14;
  if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
  d.style.left = `${x}px`; d.style.top = `${y}px`;
});

// tema
function aplicarTema() {
  let t = null;
  try { t = localStorage.getItem('atend_tema'); } catch { /* sem storage */ }
  if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
}
function alternarTema() {
  const escuroAgora = document.documentElement.dataset.theme
    ? document.documentElement.dataset.theme === 'dark'
    : matchMedia('(prefers-color-scheme: dark)').matches;
  const novo = escuroAgora ? 'light' : 'dark';
  try { localStorage.setItem('atend_tema', novo); } catch { /* sem storage */ }
  document.documentElement.dataset.theme = novo;
}
aplicarTema();

// ------------------------------------------------------------------ início
function telaSemSessao() {
  const hub = E.eu?.hub || 'https://hub.redeg7.com';
  $('#app').className = '';
  $('#app').innerHTML = `<div class="tela-carregando"><div class="cartao" style="max-width:420px;text-align:center"><div class="corpo" style="padding:28px">
    <div class="marca" style="margin:0 auto 14px">${ic('chat', 'width="22" height="22"')}</div>
    <h2 style="margin:0 0 8px;font-size:18px">Sistema de Atendimento</h2>
    <p style="color:var(--text-2);margin:0 0 16px">Entre pelo card <b>Atendimento</b> do Hub para acessar.</p>
    <a class="btn primario" href="${h(hub)}" style="text-decoration:none">Ir para o Hub</a>
    <p style="margin:12px 0 0;font-size:12.5px"><a href="${h(hub)}" style="color:var(--accent)">${h(hub.replace(/^https?:\/\//, '').replace(/\/$/, ''))}</a></p></div></div></div>`;
}

async function iniciar() {
  try {
    E.eu = await api('/eu');
    aplicarMarca();
  } catch {
    return telaSemSessao();
  }
  await carregarCadastros();
  montarLayout();
  conectarEventos();
  vigiarConexao();
  window.addEventListener('hashchange', rotear);
  if ('Notification' in window && Notification.permission === 'default') {
    setTimeout(() => Notification.requestPermission().catch(() => {}), 4000);
  }
  rotear();
}

async function carregarCadastros() {
  const [setores, equipe, conexoes, respostas] = await Promise.all([
    api('/setores'), api('/equipe'), api('/conexoes'), api('/respostas'),
  ]);
  Object.assign(E, { setores, equipe, conexoes, respostas });
  desenharAvatarEu();
}

function desenharAvatarEu() {
  const b = $('#avatar-eu');
  if (b && E.eu) b.innerHTML = avatar(E.eu.usuario.nome, '', fotoDe(E.eu.usuario.id));
}

// reduz a foto para 256x256 (recorte quadrado no centro) antes de enviar
function reduzirFoto(arq) {
  return new Promise((ok, erro) => {
    const img = new Image();
    img.onload = () => {
      const lado = Math.min(img.width, img.height);
      const cv = document.createElement('canvas'); cv.width = cv.height = 256;
      cv.getContext('2d').drawImage(img, (img.width - lado) / 2, (img.height - lado) / 2, lado, lado, 0, 0, 256, 256);
      URL.revokeObjectURL(img.src);
      cv.toBlob((b) => (b ? ok(b) : erro(new Error('Não deu para ler a imagem.'))), 'image/jpeg', 0.88);
    };
    img.onerror = () => erro(new Error('Não deu para ler a imagem. Use PNG, JPG ou WebP.'));
    img.src = URL.createObjectURL(arq);
  });
}

// bloco de foto (no cadastro da pessoa e em "Minha foto")
function blocoFoto(u) {
  return `<div class="bloco-foto"><div data-foto-prev>${avatar(u.nome, 'gg', u.foto)}</div><div style="display:flex;gap:8px;flex-wrap:wrap">
    <label class="btn p">${u.foto ? 'Trocar foto' : 'Colocar foto'}<input type="file" accept="image/png,image/jpeg,image/webp" data-foto-arq hidden></label>
    ${u.foto ? '<button type="button" class="btn p fantasma" data-foto-tirar>Tirar foto</button>' : ''}</div></div>`;
}
function ligarFoto(el, u, depois) {
  const caixa = $('.bloco-foto', el);
  if (!caixa) return;
  const pronto = async (foto) => {
    u.foto = foto;
    await carregarCadastros();
    caixa.outerHTML = blocoFoto(u);
    ligarFoto(el, u, depois);
    depois?.();
  };
  $('[data-foto-arq]', caixa).onchange = async (e) => {
    const arq = e.target.files[0];
    if (!arq) return;
    try {
      const fd = new FormData();
      fd.append('foto', await reduzirFoto(arq), 'foto.jpg');
      const r = await api(`/equipe/${u.id}/foto`, { method: 'POST', body: fd });
      await pronto(r.foto); toast('Foto salva.');
    } catch (err) { falhou(err); }
  };
  $('[data-foto-tirar]', caixa)?.addEventListener('click', async () => {
    try { await api(`/equipe/${u.id}/foto`, { method: 'DELETE' }); await pronto(null); toast('Foto retirada.'); } catch (err) { falhou(err); }
  });
}
function minhaFoto() {
  const eu = E.equipe.find((x) => x.id === E.eu.usuario.id) || { ...E.eu.usuario };
  modal({
    titulo: 'Minha foto',
    corpo: `<p style="margin:0 0 12px;color:var(--text-2)">Aparece para a equipe no lugar das iniciais.</p>${blocoFoto(eu)}`,
    pe: '<button class="btn" data-fechar>Fechar</button>',
    aoAbrir: (el) => ligarFoto(el, eu, () => { if ($('#nova-pessoa')) cfgEquipe(); }),
  });
}

function montarLayout() {
  const u = E.eu.usuario;
  const itens = [
    ['atendimentos', 'chat', 'Atender'],
    ['chat', 'equipe', 'Chat'],
    ...(pode('painel') ? [['painel', 'painel', 'Painel']] : []),
    ...(pode('contatos') ? [['contatos', 'contatos', 'Contatos']] : []),
    ...(pode('envio_lote') ? [['lotes', 'lote', 'Envio']] : []),
    ...(pode('relatorios') ? [['relatorios', 'relatorios', 'Relatórios']] : []),
    ...(ehGestor() || pode('conexoes') ? [['config', 'config', 'Ajustes']] : []),
  ];
  const escritorios = E.eu.escritorios;
  $('#app').className = '';
  $('#app').innerHTML = `<div class="layout">
    <nav class="lateral" aria-label="Menu">
      <button type="button" class="puxador" id="puxador"><i></i></button>
      <div class="marca" title="Atendimento">${ic('chat', 'width="22" height="22"')}</div>
      ${itens.map(([r, i, t]) => `<a class="nav-item" href="#/${r}" data-rota="${r}">${ic(i)}<span>${t}</span>${r === 'atendimentos' ? '<span class="bolinha" id="bolinha-fila" hidden></span>' : r === 'chat' ? '<span class="bolinha" id="bolinha-chat" hidden></span>' : ''}</a>`).join('')}
      <div class="espaco"></div>
      <button class="nav-item" data-acao="tema" title="Tema claro/escuro">${ic('lua')}<span>Tema</span></button>
      <button class="rodape-versao" data-acao="novidades" title="Novidades">v${h(E.eu.versao)}</button>
    </nav>
    <div class="principal">
      <header class="topo">
        <img class="logo-topo" id="logo-topo" alt="" hidden>
        <div style="min-width:0"><h1 id="titulo">Atendimento</h1></div>
        <span class="sub" id="subtitulo"></span>
        <div class="direita">
          ${escritorios ? `<select class="entrada" id="sel-escritorio" style="width:220px" aria-label="Escritório">${escritorios.map((o) => `<option value="${h(o.id)}" ${o.id === E.eu.escritorio.id ? 'selected' : ''}>${h(o.name)}</option>`).join('')}</select>`
            : `<span class="sub">${h(E.eu.escritorio.nome)}</span>`}
          <button type="button" class="botao-avatar" id="avatar-eu" title="Minha foto" aria-label="Trocar minha foto">${avatar(u.nome, '', fotoDe(u.id))}</button>
          <div style="line-height:1.2"><b style="font-size:13px">${h(u.nome)}</b><div class="sub" style="font-size:11.5px">${u.papel === 'gestor' ? 'Gestor' : 'Atendente'}</div></div>
          ${E.eu.hub ? `<a class="btn fantasma icone" href="${h(E.eu.hub)}" title="Voltar ao Hub">${ic('sair')}</a>` : ''}
        </div>
      </header>
      <main class="conteudo" id="conteudo"></main>
    </div></div>`;
  $('#avatar-eu')?.addEventListener('click', minhaFoto);
  $('#sel-escritorio')?.addEventListener('change', async (e) => {
    try { await api('/escritorio', { method: 'POST', body: { office: e.target.value } }); location.hash = '#/atendimentos'; location.reload(); } catch (err) { falhou(err); }
  });
  document.addEventListener('click', aoClicarGlobal);
  ligarPuxador();
  atualizarBolinha();
  carregarChat();
}

// Celular: o traço acima da barra de baixo recolhe e puxa a barra de volta,
// com toque ou arrastando. A escolha fica guardada no aparelho.
function ligarPuxador() {
  const barra = $('.lateral');
  const puxador = $('#puxador');
  let inicio = null;
  let arrastouEm = 0;
  const recolher = (sim) => {
    barra.classList.toggle('recolhida', sim);
    const texto = sim ? 'Mostrar a barra do menu' : 'Esconder a barra do menu';
    puxador.title = texto;
    puxador.setAttribute('aria-label', texto);
    puxador.setAttribute('aria-expanded', String(!sim));
    gravarPreferencia('atend.barra', sim ? 'recolhida' : '');
  };
  recolher(lerPreferencia('atend.barra') === 'recolhida');
  puxador.addEventListener('click', () => {
    if (Date.now() - arrastouEm > 400) recolher(!barra.classList.contains('recolhida'));
  });
  barra.addEventListener('touchstart', (e) => { inicio = e.touches[0].clientY; }, { passive: true });
  barra.addEventListener('touchend', (e) => {
    if (inicio === null) return;
    const andou = e.changedTouches[0].clientY - inicio;
    inicio = null;
    if (Math.abs(andou) < 18) return;
    arrastouEm = Date.now();
    recolher(andou > 0);
  });
}

function aoClicarGlobal(e) {
  const b = e.target.closest('[data-acao]');
  if (!b) return;
  const acao = b.dataset.acao;
  if (acao === 'tema') alternarTema();
  if (acao === 'apagar-msg') apagarMensagem(Number(b.dataset.id));
  if (acao === 'menu-msg') { e.stopPropagation(); abrirMenuMensagem(b, Number(b.dataset.id)); }
  if (acao === 'ir-msg') irParaMensagem(Number(b.dataset.id));
  if (acao === 'vc-msg') novaConversa(telefoneBonito(b.dataset.num), b.dataset.nome || '');
  if (acao === 'vc-add') {
    api('/contatos', { method: 'POST', body: { numero: b.dataset.num, nome: b.dataset.nome } })
      .then((c) => { toast('Contato salvo. Complete os dados se quiser.'); editarContato(c, () => {}); })
      .catch(falhou);
  }
  if (acao === 'novidades') {
    modal({
      titulo: `Novidades · versão ${E.eu.versao}`,
      corpo: E.eu.novidades.map((n) => `<div><b>Versão ${h(n.versao)}</b> <span class="sub" style="color:var(--text-3)">${h(n.data)}</span><ul style="margin:6px 0 0;padding-left:18px;color:var(--text-2)">${n.itens.map((i) => `<li>${h(i)}</li>`).join('')}</ul></div>`).join(''),
    });
  }
}

function definirTitulo(t, sub = '') {
  E.titulo = [t, sub];
  const nome = String(E.eu?.marca?.nome || '').trim();
  $('#titulo').innerHTML = `${h(t)}${nome ? ` <span class="titulo-marca">${h(nome)}</span>` : ''}`;
  $('#subtitulo').textContent = sub;
  document.title = `${t} · ${nome || 'Atendimento'}`;
}

function rotear() {
  guardarRascunhoChat();
  aplicarMarca(); // desfaz prévia de cor não salva
  const [rota = 'atendimentos', p1, p2] = location.hash.replace(/^#\/?/, '').split('/');
  $$('.nav-item[data-rota]').forEach((a) => a.classList.toggle('ativo', a.dataset.rota === rota));
  const c = $('#conteudo');
  c.className = 'conteudo';
  if (rota === 'atendimentos') return telaAtendimentos(p1 ? Number(p1) : null);
  if (rota === 'chat') return telaChat(p1 ? Number(p1) : null);
  if (rota === 'painel' && pode('painel')) return telaPainel();
  if (rota === 'contatos' && pode('contatos')) return telaContatos();
  if (rota === 'lotes' && pode('envio_lote')) return telaLotes(p1 ? Number(p1) : null);
  if (rota === 'relatorios' && pode('relatorios')) return telaRelatorios();
  if (rota === 'config' && ehGestor()) return telaConfig(p1 || 'conexoes', p2);
  if (rota === 'config' && pode('conexoes')) return telaConfig('conexoes');
  location.hash = '#/atendimentos';
}

// ------------------------------------------------------------------ tempo real
// A ligação em tempo real pode cair sem aviso (rede, proxy, computador que
// dormiu). Por isso: o servidor manda "ping" a cada 15s; sem sinal por 40s a
// tela reconecta. Toda reconexão, volta à aba e a cada 30s a tela também
// busca o que mudou (sincronizar), então nada fica faltando até atualizar.
let fonte;
let ultimoSinal = Date.now();
let jaAbriu = false;
function conectarEventos() {
  fonte?.close();
  fonte = new EventSource('/api/eventos');
  ultimoSinal = Date.now();
  const ouvir = (tipo, fn) => fonte.addEventListener(tipo, (e) => {
    ultimoSinal = Date.now();
    try { fn(JSON.parse(e.data || '{}')); } catch (err) { console.error(err); }
  });
  ouvir('ping', () => {});
  ouvir('atendimento', aoMudarAtendimento);
  ouvir('mensagem', aoChegarMensagem);
  ouvir('mensagem-apagada', aoApagarMensagem);
  ouvir('mensagem-alterada', aoApagarMensagem);
  ouvir('conexao', aoMudarConexao);
  ouvir('oculto', aoOcultarAtendimento);
  ouvir('chat', aoChegarChat);
  ouvir('chat-lido', aoLerChat);
  ouvir('chat-apagada', aoApagarChat);
  ouvir('puxado', aoPuxarem);
  fonte.onopen = () => {
    ultimoSinal = Date.now();
    if (jaAbriu) sincronizar(); // voltou depois de cair: busca o que perdeu
    jaAbriu = true;
  };
}

function vigiarConexao() {
  setInterval(() => {
    if (document.hidden) return;
    if (Date.now() - ultimoSinal > 40000) { conectarEventos(); sincronizar(); }
  }, 10000);
  setInterval(() => { if (!document.hidden) sincronizar(); }, 30000);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return;
    if (Date.now() - ultimoSinal > 40000) conectarEventos();
    sincronizar();
  });
  window.addEventListener('online', () => { conectarEventos(); sincronizar(); });
}

let sincronizando = false;
async function sincronizar() {
  if (sincronizando || !E.eu) return;
  sincronizando = true;
  try {
    if (rotaAtual() === 'atendimentos') {
      await carregarLista(true);
      const id = E.detalhe?.atendimento?.id;
      if (id) {
        const d = await api(`/atendimentos/${id}`).catch(() => null);
        if (d && E.detalhe?.atendimento?.id === id) {
          const msgsMudaram = d.mensagens.length !== E.detalhe.mensagens.length
            || d.mensagens.some((m) => !E.detalhe.mensagens.some((x) => x.id === m.id));
          const atMudou = JSON.stringify(d.atendimento) !== JSON.stringify(E.detalhe.atendimento);
          const histMudou = (d.historico || []).length !== (E.detalhe.historico || []).length;
          if (histMudou) E.detalhe.historico = d.historico;
          if (msgsMudaram) E.detalhe.mensagens = d.mensagens;
          if (msgsMudaram || histMudou) desenharMensagens(true);
          if (atMudou) {
            Object.assign(E.detalhe, { atendimento: d.atendimento, contato: d.contato, anteriores: d.anteriores });
            desenharCabecalhoChat(); desenharFaixa(); desenharDetalhe();
          }
        }
      }
    }
    await carregarChat();
    if (rotaAtual() === 'chat' && E.chat.com != null) {
      const com = E.chat.com;
      const d = await api(`/chat/${com}`).catch(() => null);
      const ult = E.chat.msgs[E.chat.msgs.length - 1]?.id || 0;
      if (d && E.chat.com === com && ((d.mensagens[d.mensagens.length - 1]?.id || 0) > ult || d.lidoAte > E.chat.lidoAte)) {
        Object.assign(E.chat, { msgs: d.mensagens, lidoAte: d.lidoAte, mais: d.mais });
        desenharMsgsChat();
      }
      lerChat();
    }
    await atualizarBolinha();
  } catch { /* tenta de novo na próxima */ } finally { sincronizando = false; }
}

function aoMudarAtendimento(a) {
  const i = E.lista.findIndex((x) => x.id === a.id);
  if (i >= 0) E.lista[i] = a; else E.lista.unshift(a);
  if (E.lista !== E.abertos) {
    E.abertos = E.abertos.filter((x) => x.id !== a.id);
    if (a.status !== 'finalizado') E.abertos.unshift(a);
  }
  if (E.detalhe?.atendimento?.id === a.id) {
    E.detalhe.atendimento = a;
    if (rotaAtual() === 'atendimentos') { desenharCabecalhoChat(); desenharDetalhe(); desenharFaixa(); }
  }
  if (rotaAtual() === 'atendimentos') desenharLista();
  atualizarBolinha();
}

// foi para um setor que a pessoa não atende: sai da tela
function aoOcultarAtendimento({ id }) {
  const antes = E.lista.length;
  E.lista = E.lista.filter((x) => x.id !== id);
  E.abertos = E.abertos.filter((x) => x.id !== id);
  if (E.detalhe?.atendimento?.id === id && rotaAtual() === 'atendimentos') {
    toast('Este atendimento foi para outro setor.');
    location.hash = '#/atendimentos';
  }
  if (antes !== E.lista.length && rotaAtual() === 'atendimentos') desenharLista();
  atualizarBolinha();
}

function aoChegarMensagem(m) {
  if (E.detalhe?.atendimento?.id === m.atendimento_id) {
    if (!E.detalhe.mensagens.some((x) => x.id === m.id)) {
      E.detalhe.mensagens.push(m);
      desenharMensagens(true);
    }
    if (m.autor === 'cliente' && document.hasFocus()) api(`/atendimentos/${m.atendimento_id}/lido`, { method: 'POST' }).catch(() => {});
  }
  if (m.autor === 'cliente') avisarNova(m);
  // a conversa sobe na lista assim que chega ou sai mensagem
  if (m.autor === 'nota') return;
  let mudou = false;
  for (const item of [...(E.lista || []), ...(E.abertos || [])].filter((x) => x.id === m.atendimento_id)) {
    if (new Date(m.criado_em) <= new Date(item.ultima_mensagem_em || 0)) continue;
    item.ultima_mensagem_em = m.criado_em;
    item.ultima_mensagem = m.corpo;
    item.ultima_midia = m.midia_tipo;
    mudou = true;
  }
  if (mudou) desenharLista();
}

const msgDoDetalhe = (id) => [...(E.detalhe?.mensagens || []), ...(E.detalhe?.historico || [])].find((x) => x.id === id);
function nomeAutorCitada(c) {
  if (c.autor === 'cliente') return c.autor_nome || nomeContato(E.detalhe?.atendimento || {}) || 'Cliente';
  if (c.autor === 'ia') return c.autor_nome || 'Assistente';
  if (c.autor === 'sistema') return 'Mensagem automática';
  if (c.autor === 'atendente') return c.autor_nome || 'Atendente';
  return 'Mensagem';
}

// menu da seta: Responder, Copiar, Encaminhar, Apagar
function fecharMenuMensagem() { $('.menu-msg')?.remove(); document.removeEventListener('click', fecharMenuMensagem); }
function abrirMenuMensagem(botao, id) {
  fecharMenuMensagem();
  const m = msgDoDetalhe(id);
  if (!m) return;
  const itens = [];
  if (m.autor !== 'nota' && !m.apagada_em) itens.push(['responder', 'Responder', 'responder']);
  if (String(m.corpo || '').trim() && !(m.midia_url && m.corpo === '[Figurinha]')) itens.push(['copiar', 'Copiar', 'copiar']);
  if (m.autor !== 'nota' && (String(m.corpo || '').trim() || m.midia_url)) itens.push(['encaminhar', 'Encaminhar', 'encaminhar']);
  if (podeEditar(m)) itens.push(['editar', 'Editar', 'lapis']);
  if (podeApagar(m)) itens.push(['apagar', 'Apagar', 'lixo']);
  if (!itens.length) return;
  const menu = document.createElement('div');
  menu.className = 'menu-msg';
  menu.setAttribute('role', 'menu');
  menu.innerHTML = itens.map(([k, t, i]) => `<button type="button" role="menuitem" data-op="${k}" class="${k === 'apagar' ? 'perigo' : ''}">${ic(i, 'width="17" height="17"')}<span>${t}</span></button>`).join('');
  document.body.append(menu);
  const r = botao.getBoundingClientRect();
  const w = menu.offsetWidth; const hgt = menu.offsetHeight;
  menu.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w))}px`;
  menu.style.top = `${r.bottom + 4 + hgt > window.innerHeight - 8 ? Math.max(8, r.top - hgt - 4) : r.bottom + 4}px`;
  $$('[data-op]', menu).forEach((x) => x.onclick = (ev) => { ev.stopPropagation(); fecharMenuMensagem(); acaoMensagem(x.dataset.op, m); });
  menu.querySelector('button')?.focus();
  menu.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') { fecharMenuMensagem(); botao.focus(); } });
  setTimeout(() => document.addEventListener('click', fecharMenuMensagem), 0);
}

async function acaoMensagem(op, m) {
  if (op === 'apagar') return apagarMensagem(m.id);
  if (op === 'editar') return editarMensagem(m);
  if (op === 'copiar') {
    try { await navigator.clipboard.writeText(m.corpo || ''); toast('Mensagem copiada.'); } catch { toast('Não deu para copiar.', true); }
    return;
  }
  if (op === 'responder') {
    const a = E.detalhe?.atendimento;
    if (comOutro(a)) return toast(`${a.atendente_nome || 'Outra pessoa'} está atendendo este cliente. ${pode('puxar') ? 'Puxe o atendimento' : 'Peça para transferir o atendimento'} para você responder.`, true);
    E.respondendo = m;
    E.modoCompositor = 'msg';
    desenharCompositor();
    $('#texto')?.focus();
    return;
  }
  if (op === 'encaminhar') encaminharMensagem(m);
}

function irParaMensagem(id) {
  const el = document.querySelector(`.msg[data-mid="${id}"]`);
  if (!el) return toast('A mensagem citada não está nesta conversa.');
  el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  el.classList.add('destaque');
  setTimeout(() => el.classList.remove('destaque'), 1600);
}

function encaminharMensagem(m) {
  const minhas = minhasConexoes();
  const conectadas = minhas.filter((c) => c.status === 'conectado');
  if (!conectadas.length) return toast('Nenhuma conexão de WhatsApp conectada para encaminhar.', true);
  const atual = E.detalhe?.atendimento?.conexao_id;
  const escolhida = (conectadas.find((c) => c.id === atual) || conectadas[0]).id;
  const previa = m.midia_url ? `📎 ${h(m.corpo || 'Arquivo')}` : h(String(m.corpo || '').slice(0, 200));
  modal({
    titulo: 'Encaminhar mensagem',
    corpo: `<div class="citacao" style="margin:0"><span>${previa}</span></div>
      <label class="campo"><span>Para (WhatsApp com DDD)</span><input class="entrada" id="n-num" placeholder="(62) 99999-9999"></label>
      <label class="campo"><span>Nome</span><input class="entrada" id="n-nome" placeholder="Digite o nome ou o número para buscar nos contatos"></label>
      <label class="campo"><span>Enviar pela conexão</span><select class="entrada" id="n-con">${minhas.map((c) => `<option value="${c.id}" ${c.id === escolhida ? 'selected' : ''} ${c.status !== 'conectado' ? 'disabled' : ''}>${h(c.nome)}${c.status !== 'conectado' ? ' (desconectada)' : ''}</option>`).join('')}</select></label>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="n-ok">Encaminhar</button>',
    aoAbrir: (el, fechar) => {
      sugerirContatos(el, fechar, { encaminhar: true });
      $('#n-ok', el).onclick = async () => {
        const btn = $('#n-ok', el); btn.disabled = true;
        try {
          const r = await api(`/mensagens/${m.id}/encaminhar`, { method: 'POST', body: { numero: $('#n-num', el).value, nome: $('#n-nome', el).value, conexaoId: $('#n-con', el).value } });
          fechar();
          aoMudarAtendimento(r.atendimento);
          toast(`Encaminhada para ${nomeContato(r.atendimento)}.`);
        } catch (e) { falhou(e); btn.disabled = false; }
      };
    },
  });
}

async function apagarMensagem(id) {
  const m = [...(E.detalhe?.mensagens || []), ...(E.detalhe?.historico || [])].find((x) => x.id === id);
  if (!m) return;
  const nota = m.autor === 'nota';
  const ok = await confirmar('Apagar mensagem', nota
    ? 'A nota interna sai da conversa para todos da equipe.'
    : 'A mensagem será apagada para todos: some do WhatsApp do cliente e fica "Mensagem apagada" no lugar. No sistema, a equipe continua vendo o texto, marcado como apagado.', 'Apagar', true);
  if (!ok) return;
  try { aoApagarMensagem(await api(`/mensagens/${id}`, { method: 'DELETE' })); toast('Mensagem apagada.'); } catch (e) { falhou(e); }
}

function aoApagarMensagem(m) {
  if (!E.detalhe) return;
  let mudou = false;
  for (const lista of [E.detalhe.mensagens, E.detalhe.historico || []]) {
    const i = lista.findIndex((x) => x.id === m.id);
    if (i >= 0) { lista[i] = m; mudou = true; }
  }
  if (mudou) desenharMensagens();
}

// tiques como no WhatsApp: ✓ enviada, ✓✓ entregue, ✓✓ azul lida
function tiques(m) {
  if (m.autor === 'cliente' || m.autor === 'nota' || !m.wa_id || m.apagada_em) return '';
  const st = Number(m.status_wa) || 1;
  const t = st >= 3 ? 'Lida' : st === 2 ? 'Entregue' : 'Enviada';
  return ` <span class="tique${st >= 3 ? ' lida' : ''}" title="${t}" aria-label="${t}">${ic(st >= 2 ? 'check2' : 'check', 'width="16" height="16"')}</span>`;
}

// pode editar: texto (sem arquivo) das suas (o gestor, qualquer uma da equipe); para o cliente, só até 15 minutos
function podeEditar(m) {
  if (m.apagada_em || m.autor === 'cliente' || m.midia_url || !String(m.corpo || '').trim()) return false;
  if (!ehGestor() && m.autor_id !== E.eu.usuario.id) return false;
  if (m.autor === 'nota') return true;
  return !!m.wa_id && Date.now() - new Date(m.criado_em).getTime() < 15 * 60 * 1000;
}

function editarMensagem(m) {
  modal({
    titulo: 'Editar mensagem',
    corpo: `<textarea class="entrada" id="ed-texto" rows="4">${h(m.corpo || '')}</textarea>`
      + `<small style="color:var(--text-3)">${m.autor === 'nota' ? 'A nota muda para toda a equipe.' : 'O cliente vê a mensagem corrigida, marcada como "Editada". O WhatsApp só deixa editar até 15 minutos depois do envio.'}</small>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="ed-ok">Salvar</button>',
    aoAbrir: (el, fechar) => {
      const t = $('#ed-texto', el);
      setTimeout(() => { t.focus(); t.setSelectionRange(t.value.length, t.value.length); }, 30);
      const salvar = async () => {
        try { aoApagarMensagem(await api(`/mensagens/${m.id}`, { method: 'PUT', body: { texto: t.value } })); fechar(); toast('Mensagem editada.'); } catch (e) { falhou(e); }
      };
      $('#ed-ok', el).onclick = salvar;
      t.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); salvar(); } });
    },
  });
}

// pode apagar: as suas (o gestor, qualquer uma da equipe); para o cliente, só até 2 dias
function podeApagar(m) {
  if (m.apagada_em || m.autor === 'cliente') return false;
  if (!ehGestor() && m.autor_id !== E.eu.usuario.id) return false;
  if (m.autor === 'nota') return true;
  return !!m.wa_id && Date.now() - new Date(m.criado_em).getTime() < 48 * 3600 * 1000;
}

// som de mensagem nova (public/sons/notificacao.mp3); se o navegador bloquear, um bipe curto
let somAviso = null;
function tocarAviso() {
  try {
    if (!somAviso) { somAviso = new Audio('/sons/notificacao.mp3'); somAviso.volume = 0.7; }
    somAviso.currentTime = 0;
    somAviso.play().catch(bipe);
  } catch { bipe(); }
}
function bipe() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator(); const g = ctx.createGain();
    o.connect(g); g.connect(ctx.destination); o.frequency.value = 880; g.gain.value = 0.05;
    o.start(); o.stop(ctx.currentTime + 0.12);
  } catch { /* sem som */ }
}

function avisarNova(m) {
  const a = E.lista.find((x) => x.id === m.atendimento_id);
  if (a && a.atendente_id && a.atendente_id !== E.eu.usuario.id) return; // de outro atendente
  if (document.hasFocus() && E.detalhe?.atendimento?.id === m.atendimento_id) return;
  tocarAviso();
  if ('Notification' in window && Notification.permission === 'granted' && !document.hasFocus()) {
    const n = new Notification(a ? nomeContato(a) : 'Nova mensagem', { body: m.corpo || 'Arquivo', tag: `at-${m.atendimento_id}` });
    n.onclick = () => { window.focus(); location.hash = `#/atendimentos/${m.atendimento_id}`; };
  }
}

function aoMudarConexao(d) {
  const c = E.conexoes.find((x) => x.id === d.id);
  if (d.numero == null) delete d.numero;
  if (c) Object.assign(c, d);
  if (rotaAtual() === 'config' && $('#lista-conexoes')) desenharConexoes();
}

const rotaAtual = () => location.hash.replace(/^#\/?/, '').split('/')[0] || 'atendimentos';

async function atualizarBolinha() {
  try {
    const ag = await api('/agora');
    const b = $('#bolinha-fila');
    if (b) { b.hidden = !ag.na_fila; b.textContent = ag.na_fila; }
  } catch { /* ignora */ }
}

// ------------------------------------------------------------------ puxar atendimento
// A conversa está com outra pessoa que não finalizou: quem tem permissão assume
const avisoPuxar = (nome) => `<p style="margin:0;color:var(--text-2)">O atendimento sai de <b>${h(nome || 'outra pessoa')}</b> e passa para você. O cliente não recebe nenhum aviso; fica uma nota interna para a equipe, e quem estava atendendo recebe um aviso na tela.</p>
  <label class="campo"><span>Motivo (opcional)</span><input class="entrada" id="px-motivo" maxlength="300" placeholder="Ex.: vou seguir com a rescisão"></label>`;

function puxarModal() {
  const a = E.detalhe.atendimento;
  modal({
    titulo: 'Puxar atendimento',
    corpo: avisoPuxar(a.atendente_nome),
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="px-ok">Puxar para mim</button>',
    aoAbrir: (el, fechar) => {
      $('#px-ok', el).onclick = async () => {
        const b = $('#px-ok', el); b.disabled = true;
        try {
          aoMudarAtendimento(await api(`/atendimentos/${a.id}/puxar`, { method: 'POST', body: { motivo: $('#px-motivo', el).value } }));
          fechar(); toast('O atendimento agora é seu.');
          if (E.atualId === a.id) abrirAtendimento(a.id);
        } catch (e) { falhou(e); b.disabled = false; }
      };
    },
  });
}

// Nova conversa com um cliente que já está com outra pessoa
function ocupadoModal(o, dados) {
  modal({
    titulo: `${o.atendente || 'Outra pessoa'} está com este cliente`,
    corpo: `<p style="margin:0;color:var(--text-2)">${o.setor ? `Setor <b>${h(o.setor)}</b> · ` : ''}última mensagem há ${duracao(minutosDesde(o.ultima))}.</p>${o.pode_puxar ? avisoPuxar(o.atendente) : '<p style="margin:0;color:var(--text-2)">Você não tem permissão para puxar este atendimento. Fale com a pessoa pelo Chat.</p>'}`,
    pe: `<button class="btn" data-fechar>Cancelar</button><button class="btn" id="px-falar">${ic('equipe')} Falar com ${h((o.atendente || 'a pessoa').split(' ')[0])}</button>${o.pode_puxar ? '<button class="btn primario" id="px-ok">Puxar para mim</button>' : ''}`,
    aoAbrir: (el, fechar) => {
      $('#px-falar', el).onclick = () => { fechar(); falarCom(o.atendente_id, `Preciso falar com o cliente ${dados.nome || dados.numero}, que está com você. `); };
      $('#px-ok', el)?.addEventListener('click', async () => {
        const b = $('#px-ok', el); b.disabled = true;
        try {
          const a = await api('/conversas', { method: 'POST', body: { ...dados, puxar: true, motivo: $('#px-motivo', el).value } });
          fechar(); E.filtro = 'meus'; aoMudarAtendimento(a); location.hash = `#/atendimentos/${a.id}`; toast('O atendimento agora é seu.');
        } catch (e) { falhou(e); b.disabled = false; }
      });
    },
  });
}

// ------------------------------------------------------------------ chat interno da equipe
E.chat = { lista: [], com: null, msgs: [], lidoAte: 0, mais: false, busca: '', rascunhos: {} };
const comDaMensagem = (m) => (m.para_id == null ? 0 : m.de_id === E.eu.usuario.id ? m.para_id : m.de_id);
const avatarChat = (c) => (c.id === 0
  ? `<span class="avatar" style="background:var(--accent)">${ic('equipe', 'width="18" height="18"')}</span>`
  : `<span class="avatar-chat${c.online ? ' online' : ''}">${avatar(c.nome, '', c.foto)}</span>`);

function falarCom(id, rascunho = '') {
  if (rascunho && !E.chat.rascunhos[id]) E.chat.rascunhos[id] = rascunho;
  location.hash = `#/chat/${id}`;
}

async function carregarChat() {
  try { E.chat.lista = await api('/chat'); } catch { return; }
  desenharBolinhaChat();
  if (rotaAtual() === 'chat') { desenharListaChat(); desenharCabChat(); }
}

function desenharBolinhaChat() {
  const n = E.chat.lista.reduce((s, c) => s + c.nao_lidas, 0);
  const b = $('#bolinha-chat');
  if (b) { b.hidden = !n; b.textContent = n > 99 ? '99+' : n; }
}

async function telaChat(id) {
  definirTitulo('Chat', 'Conversa interna da equipe · o cliente não vê');
  const c = $('#conteudo');
  c.className = 'conteudo cheio';
  if (!$('.caixa-chat', c)) {
    c.innerHTML = `<div class="caixa caixa-chat sem-detalhe">
      <section class="lista-col">
        <div class="lista-topo"><div class="busca">${ic('busca')}<input class="entrada" id="ci-busca" placeholder="Buscar colega" value="${h(E.chat.busca)}"></div></div>
        <div class="lista" id="ci-lista"></div>
      </section>
      <section class="chat-col" id="ci-chat"></section>
    </div>`;
    $('#ci-busca').addEventListener('input', (e) => { E.chat.busca = e.target.value; desenharListaChat(); });
    E.chat.com = null;
    await carregarChat();
  }
  if (rotaAtual() !== 'chat') return;
  if (id != null && E.chat.lista.some((x) => x.id === id)) return abrirChat(id);
  E.chat.com = null;
  $('.caixa-chat')?.classList.remove('com-chat');
  if ($('#ci-chat')) $('#ci-chat').innerHTML = `<div class="vazio" style="margin:auto">${ic('equipe')}<h3 style="margin:6px 0;color:var(--text)">Escolha um colega</h3><div>As mensagens daqui são só da equipe: não vão para o WhatsApp.</div></div>`;
  desenharListaChat();
}

function desenharListaChat() {
  const el = $('#ci-lista');
  if (!el) return;
  const semAcento = (t) => String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  const b = semAcento(E.chat.busca.trim());
  const itens = E.chat.lista.filter((c) => !b || semAcento(c.nome).includes(b));
  el.innerHTML = itens.map((c) => {
    const quem = c.ultima_de == null ? '' : c.ultima_de === E.eu.usuario.id ? 'Você: ' : c.id === 0 ? `${String(c.ultima_de_nome || '').split(' ')[0]}: ` : '';
    const previa = c.ultima_de == null ? (c.id === 0 ? 'Mensagem para todos do escritório' : c.online ? 'Online' : '') : c.ultima_apagada ? `${quem}mensagem apagada` : quem + (c.ultima || '');
    return `<div class="item ${c.id === E.chat.com ? 'ativo' : ''}" data-com="${c.id}" role="button" tabindex="0">${avatarChat(c)}
      <div class="meio"><div class="l1"><span class="nome">${h(c.nome)}${c.id === 0 ? ' (todos)' : ''}</span>${c.ultima_em ? `<span class="hora">${h(hora(c.ultima_em))}</span>` : ''}</div>
        <div class="l1"><div class="previa" style="flex:1;margin:2px 0 0">${h(previa.split('\n')[0]) || '&nbsp;'}</div>${c.nao_lidas ? `<span class="naolidas">${c.nao_lidas > 99 ? '99+' : c.nao_lidas}</span>` : ''}</div></div></div>`;
  }).join('') || '<div class="vazio">Ninguém encontrado.</div>';
  $$('.item', el).forEach((it) => {
    const ir = () => { location.hash = `#/chat/${it.dataset.com}`; };
    it.onclick = ir;
    it.onkeydown = (e) => { if (e.key === 'Enter') ir(); };
  });
}

function guardarRascunhoChat() {
  const ta = $('#ci-texto');
  if (ta && E.chat.com != null) E.chat.rascunhos[E.chat.com] = ta.value;
}

async function abrirChat(id) {
  guardarRascunhoChat();
  let d;
  try { d = await api(`/chat/${id}`); } catch (e) { return falhou(e); }
  if (rotaAtual() !== 'chat' || location.hash !== `#/chat/${id}`) return; // já foi para outra conversa
  Object.assign(E.chat, { com: id, msgs: d.mensagens, lidoAte: d.lidoAte, mais: d.mais });
  $('.caixa-chat').classList.add('com-chat');
  $('#ci-chat').innerHTML = `<div class="chat-cab" id="ci-cab"></div><div class="mensagens" id="ci-msgs"></div>
    <div class="compositor"><div class="linha">
      <label class="btn fantasma icone" title="Enviar arquivo">${ic('clipe')}<input type="file" id="ci-arquivo" hidden></label>
      <textarea id="ci-texto" rows="1" placeholder="Mensagem para a equipe…" aria-label="Mensagem"></textarea>
      <button class="btn primario icone" id="ci-enviar" title="Enviar">${ic('enviar')}</button></div></div>`;
  const ta = $('#ci-texto');
  const crescer = () => { ta.style.height = 'auto'; ta.style.height = `${Math.min(160, ta.scrollHeight)}px`; };
  ta.value = E.chat.rascunhos[id] || '';
  ta.addEventListener('input', crescer);
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); enviarChat(); } });
  ta.addEventListener('paste', (e) => { const f = [...(e.clipboardData?.files || [])][0]; if (f) { e.preventDefault(); colarArquivo(f, enviarArquivoChat); } });
  $('#ci-enviar').onclick = enviarChat;
  $('#ci-arquivo').addEventListener('change', (e) => { const f = e.target.files[0]; e.target.value = ''; if (f) enviarArquivoChat(f); });
  desenharCabChat(); desenharMsgsChat(); lerChat(); desenharListaChat();
  crescer();
  if (telaLarga()) ta.focus();
}

function desenharCabChat() {
  const el = $('#ci-cab');
  const c = E.chat.lista.find((x) => x.id === E.chat.com);
  if (!el || !c) return;
  el.innerHTML = `<button class="btn fantasma icone voltar-lista" aria-label="Voltar">${ic('seta')}</button>${avatarChat(c)}
    <div class="info"><b>${h(c.nome)}${c.id === 0 ? ' (todos)' : ''}</b><small>${c.id === 0 ? 'Todos do escritório recebem' : c.online ? 'Online agora' : 'Fora do sistema: vê quando entrar'}</small></div>`;
  $('button', el).onclick = () => { location.hash = '#/chat'; };
  const ta = $('#ci-texto');
  if (ta) ta.placeholder = c.id === 0 ? 'Mensagem para toda a equipe…' : `Mensagem para ${c.nome.split(' ')[0]}…`;
}

function corpoChat(m) {
  if (m.apagada_em) return '<span class="aviso-apagada">🚫 Mensagem apagada</span>';
  const url = `/api/chat/arquivos/${m.id}`;
  const arq = m.arquivo_tipo === 'imagem' ? `<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="${h(m.arquivo_nome || 'Imagem')}"></a>`
    : m.arquivo_tipo ? `<a class="anexo" href="${url}" target="_blank" rel="noopener">${ic('clipe', 'width="16" height="16"')} ${h(m.arquivo_nome || 'Arquivo')}</a>` : '';
  const texto = h(m.corpo).replace(/\bhttps?:\/\/[^\s<]+/g, (u) => `<a href="${u}" target="_blank" rel="noopener">${u}</a>`);
  return arq + (arq && texto ? `<div>${texto}</div>` : texto);
}

function desenharMsgsChat({ manter = false } = {}) {
  const el = $('#ci-msgs');
  if (!el) return;
  const fundo = el.scrollHeight - el.scrollTop;
  const eu = E.eu.usuario.id;
  let dia = ''; let anterior = null;
  el.innerHTML = (E.chat.mais ? '<button class="btn p" id="ci-mais" style="align-self:center">Ver mensagens anteriores</button>' : '')
    + (E.chat.msgs.map((m) => {
      const d = new Date(m.criado_em);
      const dd = d.toLocaleDateString('pt-BR', { weekday: 'short', day: '2-digit', month: 'short' });
      const sep = dd !== dia ? `<div class="dia-sep">${h(dd)}</div>` : '';
      const meu = m.de_id === eu;
      const nome = E.chat.com === 0 && !meu && (sep || anterior !== m.de_id) ? `<div class="autor">${h(m.de_nome || '')}</div>` : '';
      dia = dd; anterior = m.de_id;
      const lida = m.id <= E.chat.lidoAte;
      const tique = meu && !m.apagada_em && E.chat.com !== 0 ? ` <span class="tique${lida ? ' lida' : ''}" title="${lida ? 'Lida' : 'Enviada'}">${ic(lida ? 'check2' : 'check', 'width="16" height="16"')}</span>` : '';
      const lixo = meu && !m.apagada_em ? `<button type="button" class="msg-apagar" data-ci-apagar="${m.id}" title="Apagar mensagem" aria-label="Apagar mensagem">${ic('lixo', 'width="16" height="16"')}</button>` : '';
      return `${sep}<div class="msg ${meu ? 'eu' : 'cliente'}">${lixo}${nome}${corpoChat(m)}<div class="rod">${d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}${tique}</div></div>`;
    }).join('') || '<div class="vazio">Nenhuma mensagem ainda. Escreva a primeira.</div>');
  el.scrollTop = manter ? el.scrollHeight - fundo : el.scrollHeight;
  if (!manter) $$('img', el).forEach((img) => img.addEventListener('load', () => { el.scrollTop = el.scrollHeight; }, { once: true }));
  $$('[data-ci-apagar]', el).forEach((b) => b.onclick = async () => {
    if (!await confirmar('Apagar mensagem', 'A mensagem some para todos da conversa.', 'Apagar', true)) return;
    try { await api(`/chat/mensagens/${b.dataset.ciApagar}`, { method: 'DELETE' }); } catch (e) { falhou(e); }
  });
  $('#ci-mais', el)?.addEventListener('click', async () => {
    const com = E.chat.com;
    try {
      const d = await api(`/chat/${com}?antes=${E.chat.msgs[0]?.id || 0}`);
      if (E.chat.com !== com) return;
      E.chat.msgs = [...d.mensagens, ...E.chat.msgs]; E.chat.mais = d.mais;
      desenharMsgsChat({ manter: true });
    } catch (e) { falhou(e); }
  });
}

const chatNaTela = (com) => rotaAtual() === 'chat' && E.chat.com === com && document.hasFocus();
function lerChat() {
  const c = E.chat.lista.find((x) => x.id === E.chat.com);
  if (!c?.nao_lidas || !chatNaTela(c.id)) return;
  c.nao_lidas = 0;
  desenharBolinhaChat(); desenharListaChat();
  api(`/chat/${c.id}/lido`, { method: 'POST' }).catch(() => {});
}
window.addEventListener('focus', () => { if (E.eu) lerChat(); });

function juntarMsgChat(m) {
  if (comDaMensagem(m) !== E.chat.com || E.chat.msgs.some((x) => x.id === m.id)) return;
  E.chat.msgs.push(m);
  desenharMsgsChat();
}

async function enviarChat() {
  const ta = $('#ci-texto');
  const texto = ta.value.trim();
  const com = E.chat.com;
  if (!texto || com == null) return;
  const btn = $('#ci-enviar');
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    const m = await api(`/chat/${com}`, { method: 'POST', body: { texto } });
    delete E.chat.rascunhos[com];
    if (E.chat.com === com) { ta.value = ''; ta.style.height = 'auto'; }
    juntarMsgChat(m);
  } catch (e) { falhou(e); } finally { btn.disabled = false; ta.focus(); }
}

async function enviarArquivoChat(arquivo, legenda = '') {
  const fd = new FormData();
  fd.append('arquivo', arquivo, arquivo.name || 'arquivo');
  if (legenda) fd.append('legenda', legenda);
  toast('Enviando…');
  try { juntarMsgChat(await api(`/chat/${E.chat.com}/arquivo`, { method: 'POST', body: fd })); } catch (e) { falhou(e); }
}

function aoChegarChat(m) {
  const com = comDaMensagem(m);
  const meu = m.de_id === E.eu.usuario.id;
  const c = E.chat.lista.find((x) => x.id === com);
  if (!c) { carregarChat(); } else {
    Object.assign(c, { ultima: m.corpo || m.arquivo_nome, ultima_em: m.criado_em, ultima_de: m.de_id, ultima_de_nome: m.de_nome, ultima_apagada: false });
    if (!meu) c.nao_lidas += 1;
    // a conversa sobe; a sala da equipe fica sempre no topo
    E.chat.lista.sort((x, y) => (y.id === 0) - (x.id === 0) || new Date(y.ultima_em || 0) - new Date(x.ultima_em || 0) || x.nome.localeCompare(y.nome));
  }
  if (rotaAtual() === 'chat') { juntarMsgChat(m); desenharListaChat(); }
  desenharBolinhaChat();
  if (meu) return;
  if (chatNaTela(com)) return lerChat();
  tocarAviso();
  const titulo = com === 0 ? `${m.de_nome} (Equipe)` : m.de_nome;
  const texto = m.corpo || `📎 ${m.arquivo_nome || 'Arquivo'}`;
  if (document.hasFocus()) { if (rotaAtual() !== 'chat') toast(`💬 ${titulo}: ${texto.slice(0, 120)}`); return; }
  if ('Notification' in window && Notification.permission === 'granted') {
    const n = new Notification(titulo, { body: texto, tag: `chat-${com}` });
    n.onclick = () => { window.focus(); location.hash = `#/chat/${com}`; };
  }
}

function aoLerChat({ quem, com, ate }) {
  if (quem === E.eu.usuario.id) { // li em outra aba ou aparelho
    const c = E.chat.lista.find((x) => x.id === com);
    if (c) { c.nao_lidas = 0; desenharBolinhaChat(); desenharListaChat(); }
  } else if (E.chat.com === quem) { E.chat.lidoAte = Math.max(E.chat.lidoAte, ate); desenharMsgsChat({ manter: true }); }
}

function aoApagarChat({ id }) {
  const m = E.chat.msgs.find((x) => x.id === id);
  if (m) { Object.assign(m, { apagada_em: new Date().toISOString(), corpo: '', arquivo_tipo: null }); desenharMsgsChat({ manter: true }); }
  carregarChat();
}

// alguém puxou um atendimento que estava comigo
function aoPuxarem(d) {
  tocarAviso();
  toast(`${d.por} puxou o atendimento de ${d.cliente}.${d.motivo ? ` Motivo: ${d.motivo}` : ''}`, true);
}

// ------------------------------------------------------------------ atendimentos
async function telaAtendimentos(id) {
  definirTitulo('Atendimentos');
  const c = $('#conteudo');
  c.className = 'conteudo cheio';
  if (!$('.caixa:not(.caixa-chat)', c)) {
    c.innerHTML = `<div class="caixa sem-detalhe">
      <section class="lista-col">
        <div class="lista-topo">
          <div style="display:flex;gap:8px">
            <div class="busca" style="flex:1">${ic('busca')}<input class="entrada" id="busca" placeholder="Buscar nome, empresa, número, protocolo" value="${h(E.busca)}"></div>
            ${pode('iniciar') ? `<button class="btn primario icone" data-nova title="Nova conversa">${ic('mais')}</button>` : ''}
          </div>
          <div class="filtros-fila" id="filtros"></div>
          <div class="filtros-fila" id="filtros-conexao" hidden></div>
          ${meusSetores().length > 1 ? `<select class="entrada" id="setor-filtro" style="height:32px;font-size:13px"><option value="">${meusSetores().length < E.setores.length ? 'Todos os meus setores' : 'Todos os setores'}</option>${meusSetores().map((s) => `<option value="${s.id}" ${String(s.id) === E.setorFiltro ? 'selected' : ''}>${h(s.nome)}</option>`).join('')}</select>` : ''}
        </div>
        <div class="lista" id="lista"></div>
      </section>
      <section class="chat-col" id="chat"></section>
      <div class="fundo-detalhe" data-fundo-detalhe></div>
      <aside class="detalhe-col" id="detalhe" aria-label="Dados do atendimento"></aside>
    </div>`;
    let t;
    $('#busca').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { E.busca = e.target.value; carregarLista(); }, 250); });
    $('#setor-filtro')?.addEventListener('change', (e) => { E.setorFiltro = e.target.value; carregarLista(); });
    $('[data-nova]')?.addEventListener('click', novaConversa);
    await carregarLista();
  } else {
    desenharLista();
  }
  if (id) await abrirAtendimento(id);
  else { E.atualId = null; E.detalhe = null; desenharChatVazio(); }
}

// Grupos do WhatsApp ficam só na aba Grupos (e em Finalizados), fora da fila
const FILTROS = [['fila', 'Fila'], ['meus', 'Meus'], ['atendimento', 'Em atendimento'], ['ia', 'Com a IA'], ['grupos', '👥 Grupos'], ['finalizado', 'Finalizados']];

// qual lista a aba precisa: busca (tudo), finalizados ou abertos (as outras abas filtram na tela)
const tipoLista = () => (E.busca.trim() ? 'todos' : E.filtro === 'finalizado' ? 'finalizado' : 'abertos');

async function carregarLista(silencioso = false) {
  const p = new URLSearchParams();
  const tipo = tipoLista(); // 'todos' = busca: abertos, finalizados e envios em lote
  p.set('status', tipo);
  if (E.busca) p.set('busca', E.busca);
  if (E.setorFiltro) p.set('setor', E.setorFiltro);
  try {
    const pa = new URLSearchParams({ status: 'abertos' });
    if (E.setorFiltro) pa.set('setor', E.setorFiltro);
    // os números das abas contam sempre os abertos, mesmo em Finalizados ou na busca
    const [lista, abertos] = await Promise.all([api(`/atendimentos?${p}`), tipo === 'abertos' ? null : api(`/atendimentos?${pa}`)]);
    E.tipoCarregado = tipo;
    // sincronização: só redesenha se algo mudou (não perde a rolagem à toa)
    if (silencioso && JSON.stringify(lista) === JSON.stringify(E.lista) && (!abertos || JSON.stringify(abertos) === JSON.stringify(E.abertos))) return;
    E.lista = lista;
    E.abertos = abertos || lista;
    desenharLista();
  } catch (e) { if (!silencioso) falhou(e); }
}

// um card por contato: dos finalizados de um mesmo telefone fica só o mais
// recente, e nenhum se o contato tem atendimento aberto na lista (o histórico
// todo aparece dentro da conversa)
function umPorContato(lista) {
  const abertos = new Set(lista.filter((a) => a.status !== 'finalizado').map((a) => a.telefone));
  const vistos = new Set();
  return [...lista].sort((x, y) => new Date(y.ultima_mensagem_em) - new Date(x.ultima_mensagem_em)).filter((a) => {
    if (a.status !== 'finalizado') return true;
    if (abertos.has(a.telefone) || vistos.has(a.telefone)) return false;
    vistos.add(a.telefone);
    return true;
  });
}

function filtrar(lista) {
  const meu = E.eu.usuario.id;
  if (E.busca.trim()) return umPorContato(lista.filter((a) => !a.grupo || pode('grupos')));
  if (E.filtro === 'finalizado') return umPorContato(lista.filter((a) => a.status === 'finalizado'));
  if (E.filtro === 'grupos') return lista.filter((a) => a.grupo && a.status !== 'finalizado' && (!E.conexaoGrupo || String(a.conexao_id) === E.conexaoGrupo));
  const individuais = lista.filter((a) => !a.grupo);
  if (E.filtro === 'meus') return individuais.filter((a) => a.atendente_id === meu && a.status !== 'finalizado');
  return individuais.filter((a) => a.status === E.filtro);
}

// aba Grupos com mais de uma conexão: cada conexão com os grupos dela
function desenharConexoesDosGrupos(grupos) {
  const el = $('#filtros-conexao');
  if (!el) return;
  const porConexao = new Map();
  for (const a of grupos) {
    if (a.conexao_id == null) continue;
    const c = porConexao.get(String(a.conexao_id)) || { nome: a.conexao_nome, n: 0 };
    c.n++;
    porConexao.set(String(a.conexao_id), c);
  }
  if (E.conexaoGrupo && !porConexao.has(E.conexaoGrupo)) E.conexaoGrupo = '';
  el.hidden = E.filtro !== 'grupos' || !!E.busca.trim() || porConexao.size < 2;
  if (el.hidden) { if (porConexao.size < 2) E.conexaoGrupo = ''; return; }
  const opcoes = [['', 'Todos', grupos.length], ...[...porConexao].map(([id, c]) => [id, c.nome, c.n]).sort((x, y) => String(x[1]).localeCompare(String(y[1])))];
  el.innerHTML = opcoes.map(([id, nome, n]) => `<button class="pilula ${E.conexaoGrupo === id ? 'ativa' : ''}" data-conexao-grupo="${h(id)}">${id ? '📱 ' : ''}${h(nome)} <b>${n}</b></button>`).join('');
  $$('[data-conexao-grupo]', el).forEach((b) => b.onclick = () => { E.conexaoGrupo = b.dataset.conexaoGrupo; desenharLista(); });
}

function desenharLista() {
  const el = $('#lista');
  if (!el) return;
  if (!FILTROS.some(([k]) => k === E.filtro) || (E.filtro === 'grupos' && !pode('grupos'))) E.filtro = 'fila';
  const base = E.tipoCarregado === 'abertos' ? E.lista : E.abertos;
  const grupos = base.filter((a) => a.grupo && a.status !== 'finalizado');
  const abertos = base.filter((a) => a.status !== 'finalizado' && !a.grupo);
  const conta = {
    grupos: grupos.length,
    fila: abertos.filter((a) => a.status === 'fila').length,
    meus: abertos.filter((a) => a.atendente_id === E.eu.usuario.id).length,
    atendimento: abertos.filter((a) => a.status === 'atendimento').length,
    ia: abertos.filter((a) => a.status === 'ia').length,
  };
  $('#filtros').innerHTML = FILTROS.filter(([k]) => k !== 'grupos' || pode('grupos')).map(([k, t]) => `<button class="pilula ${E.filtro === k ? 'ativa' : ''}" data-filtro="${k}">${t}${conta[k] != null ? ` <b>${conta[k]}</b>` : ''}</button>`).join('');
  $$('#filtros [data-filtro]').forEach((b) => b.onclick = () => {
    const antes = E.filtro;
    E.filtro = b.dataset.filtro;
    try { localStorage.setItem('atend.filtro', E.filtro); } catch { /* sem armazenamento */ }
    if (E.busca.trim()) { E.busca = ''; $('#busca').value = ''; carregarLista(); } // trocar de aba limpa a busca
    else if (tipoLista() !== E.tipoCarregado) carregarLista(); else desenharLista();
  });
  desenharConexoesDosGrupos(grupos);
  // fila: quem chegou primeiro em cima; grupos e o resto: última mensagem em cima
  const itens = filtrar(E.lista).sort((x, y) => (x.status === 'fila' && y.status === 'fila' && !x.grupo && !y.grupo
    ? new Date(x.fila_em || x.criado_em) - new Date(y.fila_em || y.criado_em)
    : new Date(y.ultima_mensagem_em) - new Date(x.ultima_mensagem_em)));
  if (!itens.length) {
    el.innerHTML = `<div class="vazio">${ic('chat')}<div>${E.busca.trim() ? 'Nada encontrado para esta busca.' : E.filtro === 'fila' ? 'Ninguém aguardando na fila. 🎉' : E.filtro === 'grupos' ? 'Nenhuma conversa de grupo aberta.' : 'Nenhum atendimento aqui.'}</div></div>`;
    return;
  }
  el.innerHTML = itens.map((a) => {
    const espera = a.status === 'fila' && !a.grupo ? minutosDesde(a.fila_em || a.criado_em) : null;
    const previa = a.ultima_midia && !a.ultima_mensagem ? `[${a.ultima_midia}]` : (a.ultima_mensagem || '');
    return `<div class="item ${a.id === E.atualId ? 'ativo' : ''}" data-id="${a.id}">
      ${avatar(nomeContato(a), '', a.contato_foto, a.contato_id)}
      <div class="meio">
        <div class="l1"><span class="nome">${h(nomeContato(a))}</span><span class="hora">${h(hora(a.ultima_mensagem_em))}</span></div>
        <div class="previa">${h(previa.split('\n')[0])}</div>
        <div class="l3">
          ${a.grupo && E.filtro !== 'grupos' ? '<span class="etiqueta grupo">👥 Grupo</span>' : ''}
          ${a.grupo && a.conexao_nome && !$('#filtros-conexao')?.hidden ? `<span class="etiqueta" title="Conexão do grupo">📱 ${h(a.conexao_nome)}</span>` : ''}
          ${a.setor_nome ? `<span class="etiqueta"><span class="cor-ponto" style="background:${h(a.setor_cor)}"></span>${h(a.setor_nome)}</span>` : ''}
          ${a.origem === 'celular' ? '<span class="etiqueta">📱 Do celular</span>' : ''}
          ${a.origem === 'lote' ? '<span class="etiqueta finalizado">📎 Envio em lote</span>' : E.filtro !== a.status || E.busca.trim() ? `<span class="etiqueta ${a.status}">${STATUS[a.status]}</span>` : ''}
          ${a.prioridade === 'alta' ? '<span class="etiqueta alta">Alta</span>' : ''}
          ${a.total_atendimentos > 1 ? `<span class="etiqueta" title="Abra para ver o histórico completo">🗂 ${a.total_atendimentos} atendimentos</span>` : ''}
          ${a.atendente_nome && a.status === 'atendimento' && E.filtro !== 'meus' ? `<span class="etiqueta">${h(a.atendente_nome.split(' ')[0])}</span>` : ''}
          ${a.atendente_id && a.status === 'fila' ? `<span class="etiqueta fila">Para ${a.atendente_id === E.eu.usuario.id ? 'você' : h(a.atendente_nome.split(' ')[0])}</span>` : ''}
          ${espera != null ? `<span class="espera">⏱ ${duracao(espera)}</span>` : ''}
          ${a.nao_lidas ? `<span class="naolidas">${a.nao_lidas}</span>` : ''}
        </div>
      </div></div>`;
  }).join('');
  $$('.item', el).forEach((it) => it.onclick = () => { location.hash = `#/atendimentos/${it.dataset.id}`; });
}

function desenharChatVazio() {
  const caixa = $('.caixa');
  caixa?.classList.add('sem-detalhe');
  caixa?.classList.remove('com-chat');
  $('#chat').innerHTML = `<div class="vazio" style="margin:auto">${ic('chat')}<h3 style="margin:6px 0;color:var(--text)">Escolha um atendimento</h3><div>As conversas da fila aparecem à esquerda, em tempo real.</div></div>`;
  $('#detalhe').innerHTML = '';
  desenharLista();
}

async function abrirAtendimento(id) {
  E.atualId = id;
  E.resumoIA = null;
  E.modoCompositor = 'msg';
  try {
    E.detalhe = await api(`/atendimentos/${id}`);
  } catch (e) { falhou(e); return; }
  const caixa = $('.caixa');
  caixa.classList.remove('sem-detalhe');
  caixa.classList.add('com-chat');
  $('#chat').innerHTML = `<div class="chat-cab" id="chat-cab"></div><div id="faixa"></div><div class="mensagens" id="mensagens"></div><div class="compositor" id="compositor" style="position:relative"></div>`;
  caixa.classList.toggle('mostrar-detalhe', telaLarga() && lerPreferencia('atend.detalhe') === '1');
  $('[data-fundo-detalhe]')?.addEventListener('click', () => alternarDetalhe(false));
  desenharCabecalhoChat();
  desenharFaixa();
  desenharMensagens();
  desenharCompositor();
  desenharDetalhe();
  desenharLista();
  if (E.detalhe.atendimento.nao_lidas) api(`/atendimentos/${id}/lido`, { method: 'POST' }).catch(() => {});
}

function desenharCabecalhoChat() {
  const a = E.detalhe.atendimento;
  const el = $('#chat-cab');
  if (!el) return;
  const aberto = a.status !== 'finalizado';
  el.innerHTML = `
    <button class="btn fantasma icone voltar-lista" data-voltar aria-label="Voltar">${ic('seta')}</button>
    ${avatar(nomeContato(a), '', a.contato_foto, a.contato_id)}
    <div class="info" data-abrir-detalhe role="button" tabindex="0" title="Ver dados do contato e do atendimento"><b>${h(nomeContato(a))}${a.contato_empresa ? ` · <span style="font-weight:500;color:var(--text-2)">${h(a.contato_empresa)}</span>` : ''}</b>
      <small>${a.grupo ? 'Grupo do WhatsApp' : h(telefoneBonito(a.telefone))} · Protocolo ${h(a.protocolo)}${a.conexao_nome ? ` · ${h(a.conexao_nome)}` : ''}</small></div>
    <div class="acoes">
      ${aberto && !a.grupo && a.status !== 'atendimento' ? `<button class="btn primario" data-assumir title="Assumir">${ic('contatos')}<span class="txt">Assumir</span></button>` : ''}
      ${comOutro(a) && pode('puxar') ? `<button class="btn primario" data-puxar title="Puxar atendimento">${ic('entrada')}<span class="txt">Puxar</span></button>` : ''}
      ${aberto && !a.grupo && pode('transferir') ? `<button class="btn" data-transferir>${ic('transferir')}<span class="txt">Transferir</span></button>` : ''}
      ${aberto ? (!a.grupo && podeFinalizar(a) ? `<button class="btn ok" data-finalizar>${ic('check')}<span class="txt">Finalizar</span></button>` : '') : `<button class="btn" data-reabrir>Reabrir</button>`}
      <button class="btn fantasma icone" data-info title="Dados do atendimento" aria-label="Dados do atendimento">${ic('pontos')}</button>
    </div>`;
  $('[data-voltar]', el).onclick = () => { location.hash = '#/atendimentos'; };
  $('[data-assumir]', el)?.addEventListener('click', () => acao('assumir'));
  $('[data-puxar]', el)?.addEventListener('click', puxarModal);
  $('[data-transferir]', el)?.addEventListener('click', transferirModal);
  $('[data-finalizar]', el)?.addEventListener('click', finalizarModal);
  $('[data-reabrir]', el)?.addEventListener('click', () => acao('reabrir'));
  $('[data-info]', el).onclick = () => alternarDetalhe();
  const nome = $('[data-abrir-detalhe]', el);
  nome.onclick = () => alternarDetalhe();
  nome.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); alternarDetalhe(); } };
}

const podeFinalizar = (a) => !['ia', 'fila'].includes(a.status) || a.atendente_id === E.eu.usuario.id || pode('finalizar_fila');

function desenharFaixa() {
  const a = E.detalhe?.atendimento;
  const el = $('#faixa');
  if (!el || !a) return;
  if (a.status === 'ia') el.innerHTML = `<div class="faixa ia">${ic('ia', 'width="18" height="18"')} A assistente de IA está conversando com o cliente. Se você responder, assume o atendimento.<button class="btn p" data-faixa-assumir>Assumir agora</button></div>`;
  else if (a.grupo && a.status !== 'finalizado') el.innerHTML = '<div class="faixa grupo-aberto">👥 Conversa de grupo · fica sempre aberta para toda a equipe, sem dono. Qualquer pessoa com acesso a grupos pode responder; a IA não participa.</div>';
  else if (a.status === 'fila' && a.atendente_id) el.innerHTML = `<div class="faixa fila">⏱ O cliente pediu para falar com ${a.atendente_id === E.eu.usuario.id ? '<b>você</b>' : `<b>${h(a.atendente_nome || 'um atendente')}</b>`} · aguardando há ${duracao(minutosDesde(a.fila_em || a.criado_em))}${a.assunto ? ` · ${h(a.assunto)}` : ''}<button class="btn p primario" data-faixa-assumir>Assumir</button></div>`;
  else if (a.status === 'fila') el.innerHTML = `<div class="faixa fila">⏱ Aguardando atendente há ${duracao(minutosDesde(a.fila_em || a.criado_em))}${a.assunto ? ` · ${h(a.assunto)}` : ''}<button class="btn p primario" data-faixa-assumir>Assumir</button></div>`;
  else if (comOutro(a)) el.innerHTML = `<div class="faixa fila">🔒 <span><b>${h(a.atendente_nome || 'Outra pessoa')}</b> está atendendo este cliente. Você pode ler e deixar nota interna; para conversar com o cliente, ${pode('puxar') ? 'puxe o atendimento' : 'peça que transfira o atendimento para você'}.</span><button class="btn p" data-faixa-falar>Falar com ${h((a.atendente_nome || 'a pessoa').split(' ')[0])}</button>${pode('puxar') ? '<button class="btn p primario" data-faixa-puxar style="margin-left:0">Puxar atendimento</button>' : ''}</div>`;
  else if (a.status === 'finalizado' && E.detalhe.aberto) {
    const o = E.detalhe.aberto;
    el.innerHTML = `<div class="faixa fila">📂 <span>Este cliente tem o atendimento <b>${h(o.protocolo)}</b> aberto, ${situacaoAberto(o, true)}${o.outra_conexao && o.conexao ? `, na conexão <b>${h(o.conexao)}</b>` : ''}. Esta conversa é o histórico.</span><button class="btn p primario" data-faixa-aberto>${o.com_outro ? (o.pode_puxar ? 'Puxar atendimento' : 'Ver opções') : 'Ir para o atendimento aberto'}</button></div>`;
  } else if (a.origem === 'celular' && a.status === 'finalizado') el.innerHTML = `<div class="faixa fim">📱 Conversa importada do celular (últimos 30 dias). Não abriu atendimento; se o cliente escrever, começa um novo.</div>`;
  else if (a.origem === 'lote' && a.status === 'finalizado') el.innerHTML = `<div class="faixa fim">📎 Documentos enviados pelo envio em lote${a.atendente_nome ? ` por ${h(a.atendente_nome)}` : ''}. Não abriu atendimento; se o cliente responder, começa um novo.</div>`;
  else if (a.status === 'finalizado') el.innerHTML = `<div class="faixa fim">${ic('check', 'width="18" height="18"')} Finalizado ${a.finalizado_em ? `em ${new Date(a.finalizado_em).toLocaleString('pt-BR')}` : ''}${a.avaliacao ? ` · Nota do cliente: ${'★'.repeat(a.avaliacao)}` : ''}${a.resolvido_por_ia ? ' · resolvido pela IA' : ''}</div>`;
  else el.innerHTML = '';
  // × para esconder o aviso; volta sozinho quando a situação muda (outra pessoa assume, finaliza...)
  const chave = `${a.id}|${a.status}|${a.atendente_id || ''}|${E.detalhe.aberto?.id || ''}|${E.detalhe.aberto?.atendente_id || ''}`;
  const fechadas = JSON.parse(sessionStorage.getItem('faixasFechadas') || '[]');
  const faixa = $('.faixa', el);
  if (faixa && fechadas.includes(chave)) el.innerHTML = '';
  else if (faixa) {
    faixa.insertAdjacentHTML('beforeend', '<button type="button" class="faixa-x" title="Fechar aviso" aria-label="Fechar aviso">✕</button>');
    $('.faixa-x', faixa).onclick = () => {
      sessionStorage.setItem('faixasFechadas', JSON.stringify([...fechadas, chave].slice(-200)));
      el.innerHTML = '';
    };
  }
  $('[data-faixa-assumir]', el)?.addEventListener('click', () => acao('assumir'));
  $('[data-faixa-puxar]', el)?.addEventListener('click', puxarModal);
  $('[data-faixa-aberto]', el)?.addEventListener('click', () => irParaAberto(E.detalhe.aberto));
  $('[data-faixa-falar]', el)?.addEventListener('click', () => falarCom(a.atendente_id, `Sobre o atendimento de ${nomeContato(a)} (protocolo ${a.protocolo}): `));
  // a conversa travou ou destravou (transferência, alguém assumiu): refaz o campo de mensagem
  if (!!E.compositorTravado !== comOutro(a)) desenharCompositor();
}

// conversa em andamento com outra pessoa: só leitura e nota interna
const comOutro = (a) => !!a && !a.grupo && a.status === 'atendimento' && a.atendente_id != null && a.atendente_id !== E.eu.usuario.id;

// texto de mensagem com arquivo: sem o rótulo do tipo, e o nome do documento separado da legenda
function textoDoArquivo(m) {
  const cru = String(m.corpo || '');
  let texto = cru.replace(/^\[(Documento|Vídeo|Figurinha|Foto|Áudio)\]\s*/, '');
  // nome de arquivo enviado antes da 1.21.1 com acento embaralhado ("SimulaÃ§Ã£o"): mostra certo
  if (/Ã[\u0080-¿]/.test(texto)) { try { texto = decodeURIComponent(escape(texto)); } catch { /* fica como está */ } }
  if (['imagem', 'audio', 'video'].includes(m.midia_tipo)) return { nome: '', legenda: texto };
  const ext = (/\.([a-z0-9]+)$/i.exec(m.midia_url) || [])[1] || 'pdf';
  const p = new RegExp(`^([^\\n]+?\\.${ext}[a-z0-9]*)(?: - ([\\s\\S]+))?$`, 'i').exec(texto);
  if (p) return { nome: p[1], legenda: p[2] || '' };
  return cru.startsWith('[Documento]') ? { nome: texto, legenda: '' } : { nome: '', legenda: texto };
}
// "[5] [4] guia.pdf" (numeração que vem no nome do arquivo): mostra só "guia.pdf"
const nomeLimpo = (n) => n.replace(/^(?:\[\d{1,3}\]\s*)+(?=\S)/, '');

function corpoMensagem(m) {
  let midia = '';
  const arq = m.midia_url ? textoDoArquivo(m) : null;
  if (m.midia_url) {
    const url = h(m.midia_url);
    if (m.midia_tipo === 'imagem') midia = `<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="Imagem" loading="lazy"></a>`;
    else if (m.midia_tipo === 'audio') midia = `<audio controls preload="none" src="${url}"></audio>`;
    else if (m.midia_tipo === 'video') midia = `<video controls preload="none" src="${url}" style="max-width:280px;border-radius:10px"></video>`;
    else midia = `<a class="anexo" href="${url}" target="_blank" rel="noopener" title="${h(arq.nome || 'Abrir arquivo')}">${ic('clipe', 'width="16" height="16"')}<span>${h(nomeLimpo(arq.nome) || 'Abrir arquivo')}</span></a>`;
  }
  // contato compartilhado: cartão com "Enviar mensagem" e "Adicionar contato"
  const vcs = m.dados?.contatos;
  if (Array.isArray(vcs) && vcs.length) {
    return midia + vcs.map((c) => {
      const num = (c.numeros || [])[0] || '';
      const ini = String(c.nome || '?').trim().split(/\s+/).slice(0, 2).map((p) => p[0] || '').join('').toUpperCase();
      return `<div class="vcard"><div class="vcard-topo"><span class="vcard-av">${h(ini || '?')}</span><div class="vcard-txt"><b>${h(c.nome || 'Contato')}</b>`
        + `<small>${(c.numeros || []).map((n) => h(telefoneBonito(n))).join(' · ') || 'Sem número'}</small></div></div>`
        + (num ? `<div class="vcard-acoes"><button type="button" data-acao="vc-msg" data-num="${h(num)}" data-nome="${h(c.nome || '')}">Enviar mensagem</button>`
          + (pode('contatos') ? `<button type="button" data-acao="vc-add" data-num="${h(num)}" data-nome="${h(c.nome || '')}">Adicionar contato</button>` : '') + '</div>' : '')
        + '</div>';
    }).join('');
  }
  // com o arquivo na tela, só aparece texto se alguém escreveu junto (legenda)
  const texto = h(arq ? arq.legenda : m.corpo).replace(/\*([^*\n]+)\*/g, '<b>$1</b>');
  return midia + (midia && texto ? `<div>${texto}</div>` : texto);
}

function desenharMensagens(rolar = false) {
  const el = $('#mensagens');
  if (!el || !E.detalhe) return;
  const perto = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  let dia = '';
  let atendAnterior = null;
  // histórico do contato numa conversa só: mensagens dos outros atendimentos
  // dele + as deste, em ordem, com uma divisória a cada protocolo
  const atual = E.detalhe.atendimento;
  const porId = new Map([...(E.detalhe.anteriores || []), atual].map((x) => [x.id, x]));
  const todas = [...(E.detalhe.historico || []), ...E.detalhe.mensagens]
    .sort((x, y) => new Date(x.criado_em) - new Date(y.criado_em) || x.id - y.id);
  const variosAtendimentos = new Set(todas.map((m) => m.atendimento_id)).size > 1;
  el.innerHTML = todas.map((m) => {
    const d = new Date(m.criado_em);
    const dd = d.toLocaleDateString('pt-BR', { weekday: 'short', day: '2-digit', month: 'short' });
    let sep = '';
    if (variosAtendimentos && m.atendimento_id !== atendAnterior) {
      const at = porId.get(m.atendimento_id);
      const fim = at?.status === 'finalizado' && at.finalizado_em ? ` · finalizado em ${new Date(at.finalizado_em).toLocaleDateString('pt-BR')}` : '';
      sep = `<div class="dia-sep protocolo-sep">${m.atendimento_id === atual.id ? 'Este atendimento' : 'Atendimento'} · protocolo ${h(at?.protocolo || '')}${fim}${at?.avaliacao ? ` · ${'★'.repeat(at.avaliacao)}` : ''}</div>`;
      atendAnterior = m.atendimento_id;
      dia = '';
    }
    if (dd !== dia) sep += `<div class="dia-sep">${h(dd)}</div>`;
    dia = dd;
    const cls = m.autor === 'cliente' ? 'cliente' : m.autor === 'ia' ? 'ia' : m.autor === 'nota' ? 'nota' : m.autor === 'sistema' ? 'sistema' : 'eu';
    const autor = m.autor === 'ia' ? `${ic('ia', 'width="13" height="13"')} ${h(m.autor_nome || 'Assistente')}`
      : m.autor === 'nota' ? `📝 Nota interna · ${h(m.autor_nome || '')}`
        : m.autor === 'sistema' ? 'Mensagem automática'
          : m.autor === 'atendente' ? h(m.autor_nome || 'Atendente')
            : m.autor === 'cliente' && E.detalhe.atendimento.grupo && m.autor_nome ? h(m.autor_nome) : '';
    const cit = m.dados?.resposta && (m.dados.resposta.id || m.dados.resposta.corpo || m.dados.resposta.midia_tipo) ? m.dados.resposta : null;
    const citacao = cit ? `<div class="citacao" ${cit.id ? `data-acao="ir-msg" data-id="${cit.id}"` : ''}><b>${h(nomeAutorCitada(cit))}</b><span>${h(cit.corpo || (cit.midia_tipo ? `[${cit.midia_tipo}]` : ''))}</span></div>` : '';
    const apagada = m.apagada_em ? `<div class="aviso-apagada">🚫 ${m.apagada_por === 'Cliente' ? 'O cliente apagou esta mensagem' : `Mensagem apagada${m.apagada_por ? ` por ${h(m.apagada_por)}` : ''}`}</div>` : '';
    const lixo = podeApagar(m) ? `<button type="button" class="msg-apagar" data-acao="apagar-msg" data-id="${m.id}" title="Apagar mensagem" aria-label="Apagar mensagem">${ic('lixo', 'width="16" height="16"')}</button>` : '';
    const seta = m.apagada_em ? '' : `<button type="button" class="msg-seta" data-acao="menu-msg" data-id="${m.id}" title="Mais opções" aria-label="Mais opções da mensagem">${ic('seta-baixo', 'width="16" height="16"')}</button>`;
    return `${sep}<div class="msg ${cls}${m.apagada_em ? ' apagada' : ''}" data-mid="${m.id}">${lixo}${seta}${autor ? `<div class="autor">${autor}</div>` : ''}${apagada}${citacao}${m.apagada_em ? `<div class="txt-apagado">${corpoMensagem(m)}</div>` : corpoMensagem(m)}<div class="rod">${m.editada_em && !m.apagada_em ? '<span class="editada">Editada</span> ' : ''}${d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}${tiques(m)}</div></div>`;
  }).join('') || '<div class="vazio">Nenhuma mensagem ainda. Escreva a primeira.</div>';
  if (!rolar || perto) el.scrollTop = el.scrollHeight;
  $$('img', el).forEach((img) => img.addEventListener('load', () => { if (!rolar || perto) el.scrollTop = el.scrollHeight; }, { once: true }));
}

function desenharCompositor() {
  const el = $('#compositor');
  if (!el) return;
  const travado = comOutro(E.detalhe?.atendimento);
  E.compositorTravado = travado;
  if (travado) { E.modoCompositor = 'nota'; E.notaPorTrava = true; } else if (E.notaPorTrava) { E.modoCompositor = 'msg'; E.notaPorTrava = false; }
  const nota = E.modoCompositor === 'nota';
  el.className = `compositor${nota ? ' nota' : ''}`;
  const resp = !nota && E.respondendo && msgDoDetalhe(E.respondendo.id) ? E.respondendo : null;
  el.innerHTML = `${resp ? `<div class="respondendo"><div class="citacao"><b>${h(nomeAutorCitada(resp))}</b><span>${h(resp.corpo || (resp.midia_tipo ? `[${resp.midia_tipo}]` : ''))}</span></div><button type="button" class="btn fantasma icone" id="cancelar-resp" title="Cancelar resposta" aria-label="Cancelar resposta">${ic('x')}</button></div>` : ''}
    <div class="modo"><button class="${!nota ? 'ativo' : ''}" data-modo="msg" ${travado ? 'disabled title="Outra pessoa está atendendo este cliente"' : ''}>Mensagem ao cliente</button><button class="${nota ? 'ativo nota' : ''}" data-modo="nota">Nota interna</button>
      <span style="margin-left:auto;font-size:12px;color:var(--text-3);align-self:center">${nota ? 'Só a equipe vê' : 'Digite / para respostas rápidas · Enter envia'}</span></div>
    <div class="linha">
      ${!nota ? `<label class="btn fantasma icone" title="Enviar arquivo">${ic('clipe')}<input type="file" id="arquivo" hidden></label>
      <button class="btn fantasma icone" id="gravar" title="Gravar áudio">${ic('mic')}</button>` : ''}
      <textarea id="texto" rows="1" placeholder="${nota ? 'Escreva uma nota para a equipe…' : 'Escreva sua mensagem…'}"></textarea>
      <button class="btn primario icone" id="enviar" title="Enviar">${ic('enviar')}</button>
    </div>`;
  $$('[data-modo]', el).forEach((b) => b.onclick = () => { E.modoCompositor = b.dataset.modo; desenharCompositor(); $('#texto').focus(); });
  $('#cancelar-resp', el)?.addEventListener('click', () => { E.respondendo = null; desenharCompositor(); $('#texto').focus(); });
  const ta = $('#texto');
  // texto escrito no histórico antes de vir para o atendimento aberto
  if (E.rascunhoAberto && ta && !E.compositorTravado && E.detalhe?.atendimento?.status !== 'finalizado') { ta.value = E.rascunhoAberto; E.rascunhoAberto = null; }
  ta.addEventListener('input', () => { ta.style.height = 'auto'; ta.style.height = `${Math.min(160, ta.scrollHeight)}px`; sugerirRespostas(ta); });
  ta.addEventListener('keydown', (e) => {
    const sug = $('.sugestoes', el);
    if (sug && ['ArrowDown', 'ArrowUp', 'Enter', 'Tab', 'Escape'].includes(e.key)) {
      const itens = $$('[data-r]', sug); let i = itens.findIndex((x) => x.classList.contains('sel'));
      if (e.key === 'Escape') { sug.remove(); return; }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); i = (i + (e.key === 'ArrowDown' ? 1 : -1) + itens.length) % itens.length; itens.forEach((x, j) => x.classList.toggle('sel', j === i)); return; }
      if ((e.key === 'Enter' || e.key === 'Tab') && itens[i]) { e.preventDefault(); itens[i].click(); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); enviar(); }
  });
  $('#enviar').onclick = enviar;
  $('#arquivo')?.addEventListener('change', (e) => enviarArquivo(e.target.files[0]));
  $('#gravar')?.addEventListener('click', gravarAudio);
  // Ctrl+V com imagem (ou arquivo copiado): mostra a prévia para enviar
  $('#texto').addEventListener('paste', (e) => {
    if (E.modoCompositor === 'nota') return;
    const arq = [...(e.clipboardData?.files || [])][0];
    if (!arq) return;
    e.preventDefault();
    colarArquivo(arq);
  });
}

function colarArquivo(arq, mandar = enviarArquivo) {
  const img = arq.type.startsWith('image/');
  const nome = arq.name && arq.name !== 'image.png' ? arq.name : `imagem-${new Date().toISOString().slice(0, 19).replace(/\D/g, '')}.${(arq.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`;
  const arquivo = new File([arq], nome, { type: arq.type });
  const url = img ? URL.createObjectURL(arquivo) : '';
  const { el, fechar } = modal({
    titulo: img ? 'Enviar imagem' : 'Enviar arquivo',
    corpo: `${img ? `<img src="${url}" alt="Imagem colada" style="max-width:100%;max-height:50vh;display:block;margin:0 auto;border-radius:10px">` : `<div class="anexo" style="display:inline-flex">${ic('clipe', 'width="16" height="16"')} ${h(nome)}</div>`}
      <input class="entrada" id="cola-legenda" placeholder="Legenda (opcional)" style="margin-top:12px">`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="cola-ok">Enviar</button>',
  });
  const legenda = $('#cola-legenda', el);
  setTimeout(() => legenda.focus(), 30);
  const ir = () => { fechar(); if (url) URL.revokeObjectURL(url); mandar(arquivo, legenda.value.trim()); };
  $('#cola-ok', el).onclick = ir;
  legenda.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); ir(); } });
}

function sugerirRespostas(ta) {
  const el = $('#compositor');
  $('.sugestoes', el)?.remove();
  const v = ta.value;
  if (!v.startsWith('/') || E.modoCompositor === 'nota') return;
  const termo = v.slice(1).toLowerCase();
  const achadas = E.respostas.filter((r) => r.atalho.toLowerCase().includes(termo) || r.texto.toLowerCase().includes(termo)).slice(0, 8);
  if (!achadas.length) return;
  const box = document.createElement('div');
  box.className = 'sugestoes';
  box.innerHTML = achadas.map((r, i) => `<div data-r="${r.id}" class="${i === 0 ? 'sel' : ''}"><b>/${h(r.atalho)}</b> — ${h(r.texto.slice(0, 120))}</div>`).join('');
  el.append(box);
  $$('[data-r]', box).forEach((d) => d.onclick = () => {
    const r = E.respostas.find((x) => String(x.id) === d.dataset.r);
    const a = E.detalhe.atendimento;
    ta.value = r.texto.replace(/\{cliente\}/g, (a.contato_nome || '').split(' ')[0]).replace(/\{protocolo\}/g, a.protocolo).replace(/\{atendente\}/g, E.eu.usuario.nome.split(' ')[0]);
    box.remove(); ta.focus(); ta.dispatchEvent(new Event('input'));
  });
}

async function enviar() {
  const ta = $('#texto');
  const texto = ta.value.trim();
  if (!texto) return;
  const id = E.detalhe.atendimento.id;
  const btn = $('#enviar');
  btn.disabled = true;
  try {
    const nota = E.modoCompositor === 'nota';
    const responderA = !nota && E.respondendo ? E.respondendo.id : null;
    const m = await api(`/atendimentos/${id}/${nota ? 'nota' : 'mensagem'}`, { method: 'POST', body: { texto, responderA } });
    ta.value = ''; ta.style.height = 'auto';
    if (responderA) { E.respondendo = null; desenharCompositor(); }
    if (m && !E.detalhe.mensagens.some((x) => x.id === m.id)) { E.detalhe.mensagens.push(m); desenharMensagens(); }
  } catch (e) {
    // escreveu no histórico (finalizado) com outro atendimento aberto: leva até ele, com o texto
    if (E.detalhe.aberto && E.detalhe.atendimento.status === 'finalizado') { E.rascunhoAberto = texto; irParaAberto(E.detalhe.aberto); } else falhou(e);
  } finally { btn.disabled = false; ta.focus(); }
}

async function enviarArquivo(arquivo, legenda = '') {
  if (!arquivo) return;
  const fd = new FormData();
  fd.append('arquivo', arquivo, arquivo.name || 'audio.webm');
  if (legenda) fd.append('legenda', legenda);
  toast('Enviando…');
  try {
    const m = await api(`/atendimentos/${E.detalhe.atendimento.id}/arquivo`, { method: 'POST', body: fd });
    if (m && !E.detalhe.mensagens.some((x) => x.id === m.id)) { E.detalhe.mensagens.push(m); desenharMensagens(); }
  } catch (e) { falhou(e); }
}

let gravador = null;
async function gravarAudio() {
  const b = $('#gravar');
  if (gravador) { gravador.stop(); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const partes = [];
    gravador = new MediaRecorder(stream);
    gravador.ondataavailable = (e) => partes.push(e.data);
    gravador.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(partes, { type: gravador.mimeType || 'audio/webm' });
      gravador = null;
      b.classList.remove('perigo'); b.title = 'Gravar áudio';
      enviarArquivo(new File([blob], 'audio.webm', { type: blob.type }));
    };
    gravador.start();
    b.classList.add('perigo'); b.title = 'Parar e enviar';
    toast('Gravando… clique de novo no microfone para enviar.');
  } catch (e) { falhou(new Error('Não foi possível usar o microfone.')); }
}

async function acao(nome, body) {
  try {
    const a = await api(`/atendimentos/${E.detalhe.atendimento.id}/${nome}`, { method: 'POST', body: body || {} });
    if (a?.id) aoMudarAtendimento(a);
    const r = await api(`/atendimentos/${E.detalhe.atendimento.id}`);
    E.detalhe = r; desenharMensagens(); desenharCabecalhoChat(); desenharFaixa(); desenharDetalhe();
  } catch (e) { if (e.dados?.aberto) irParaAberto(e.dados.aberto); else falhou(e); }
}

// com quem está o atendimento aberto do cliente (texto da faixa e dos avisos)
function situacaoAberto(o, html = false) {
  const b = (t) => (html ? `<b>${h(t)}</b>` : t);
  if (o.atendente_id === E.eu.usuario.id) return o.status === 'fila' ? 'aguardando você na fila' : `com ${b('você')}`;
  if (o.status === 'fila') return o.atendente ? `na fila, aguardando ${b(o.atendente)}` : 'na fila, aguardando atendente';
  if (o.status === 'ia') return 'com a assistente de IA';
  return o.atendente ? `com ${b(o.atendente)}` : 'sem atendente';
}

// o cliente já tem outro atendimento aberto: leva até ele; se está com outra pessoa, oferece puxar
function irParaAberto(o) {
  if (o.com_outro) return ocupadoModal(o, { conexaoId: o.conexao_id, numero: o.telefone, nome: nomeContato(E.detalhe.atendimento) });
  if (o.pode_ver === false) return toast(`O atendimento ${o.protocolo} está ${situacaoAberto(o)}${o.setor ? ` (setor ${o.setor})` : ''}, e você não tem acesso a ele. Peça a um gestor para transferir para você.`, true);
  location.hash = `#/atendimentos/${o.id}`;
}

function transferirModal() {
  const a = E.detalhe.atendimento;
  modal({
    titulo: 'Transferir atendimento',
    corpo: `<label class="campo"><span>Setor</span><select class="entrada" id="t-setor"><option value="">Manter (${h(a.setor_nome || 'sem setor')})</option>${E.setores.filter((s) => s.ativo).map((s) => `<option value="${s.id}">${h(s.nome)}</option>`).join('')}</select></label>
      <label class="campo"><span>Atendente</span><select class="entrada" id="t-atendente"><option value="">Ninguém - volta para a fila do setor</option>${E.equipe.filter((u) => u.ativo && u.id !== a.atendente_id && (u.id !== E.eu.usuario.id || (comOutro(a) && pode('puxar')))).map((u) => `<option value="${u.id}">${h(u.nome)}${u.id === E.eu.usuario.id ? ' (eu)' : ''}</option>`).join('')}</select></label>
      <label class="campo"><span>Motivo (nota interna)</span><textarea class="entrada" id="t-motivo" rows="2"></textarea></label>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="t-ok">Transferir</button>',
    aoAbrir: (el, fechar) => {
      $('#t-ok', el).onclick = async () => {
        await acao('transferir', { setorId: $('#t-setor', el).value, atendenteId: $('#t-atendente', el).value, motivo: $('#t-motivo', el).value });
        fechar(); toast('Atendimento transferido.');
      };
    },
  });
}

function finalizarModal() {
  const grupo = E.detalhe.atendimento.grupo;
  modal({
    titulo: 'Finalizar atendimento',
    corpo: grupo ? '<p style="margin:0;color:var(--text-2)">Conversa de grupo: nada é enviado ao grupo ao finalizar.</p>' : `<p style="margin:0;color:var(--text-2)">O cliente recebe a mensagem de encerramento com o protocolo e o pedido de avaliação (Configurações › Mensagens).</p>
      <label class="linha-chave" style="border:0;padding:4px 0"><span class="chave"><input type="checkbox" id="f-silencioso"><span></span></span><span class="txt"><b>Finalizar sem enviar mensagem</b><p>Use quando a conversa já foi encerrada pelo celular.</p></span></label>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn ok" id="f-ok">Finalizar</button>',
    aoAbrir: (el, fechar) => {
      $('#f-ok', el).onclick = async () => { fechar(); await acao('finalizar', { silencioso: !!$('#f-silencioso', el)?.checked }); toast('Atendimento finalizado.'); };
    },
  });
}

// Painel de dados do atendimento: fechado por padrão. No computador a tela
// lembra se ficou aberto; no tablet e no celular abre por cima, como gaveta.
const telaLarga = () => window.matchMedia('(min-width: 1181px)').matches;
function lerPreferencia(k) { try { return localStorage.getItem(k); } catch { return null; } }
function gravarPreferencia(k, v) { try { localStorage.setItem(k, v); } catch { /* sem armazenamento */ } }
function alternarDetalhe(abrir) {
  const caixa = $('.caixa');
  if (!caixa) return;
  const vai = abrir ?? !caixa.classList.contains('mostrar-detalhe');
  caixa.classList.toggle('mostrar-detalhe', vai);
  if (telaLarga()) gravarPreferencia('atend.detalhe', vai ? '1' : '0');
}

function desenharDetalhe() {
  const el = $('#detalhe');
  if (!el || !E.detalhe) return;
  const { atendimento: a, contato: c, anteriores } = E.detalhe;
  const resumoLigado = !a.grupo;
  el.innerHTML = `
    <section style="text-align:center;position:relative">
      <button class="btn fantasma icone p detalhe-fechar" data-fechar-detalhe title="Fechar" aria-label="Fechar dados">${ic('x')}</button>
      ${avatar(nomeContato(a), 'g', a.contato_foto, a.contato_id).replace(/class="avatar g( com-foto)?"/, (x) => x + ' style="margin:0 auto 8px;background:' + corDe(nomeContato(a)) + '"')}
      <b style="font-size:15px">${h(nomeContato(a))}</b>
      <div style="color:var(--text-3);font-size:13px">${h(telefoneBonito(a.telefone))}</div>
      <div style="margin-top:8px"><span class="etiqueta ${a.status}">${STATUS[a.status]}</span></div>
    </section>
    <section>
      <h4>Atendimento <button class="btn p suave" data-editar-assunto>${ic('lapis')} Editar</button></h4>
      <dl class="dados">
        <dt>Protocolo</dt><dd><b>${h(a.protocolo)}</b></dd>
        <dt>Assunto</dt><dd>${h(a.assunto || '—')}</dd>
        <dt>Setor</dt><dd>${a.setor_nome ? `<span class="cor-ponto" style="background:${h(a.setor_cor)}"></span> ${h(a.setor_nome)}` : '—'}</dd>
        <dt>Atendente</dt><dd>${h(a.atendente_nome || '—')}</dd>
        <dt>Prioridade</dt><dd>${h(a.prioridade)}</dd>
        <dt>Conexão</dt><dd>${h(a.conexao_nome || '—')}</dd>
        <dt>Aberto</dt><dd>${new Date(a.criado_em).toLocaleString('pt-BR')}</dd>
      </dl>
    </section>
    ${resumoLigado ? `<section>
      <h4>${ic('ia', 'width="14" height="14" style="margin-right:6px;color:var(--ia)"')}Resumo da IA <button class="btn p suave ia" data-resumo>${ic('ia')} ${E.resumoIA ? 'Atualizar' : 'Gerar resumo'}</button></h4>
      ${E.resumoIA ? `<div class="resumo-ia"><b>Resumo</b>${h(E.resumoIA.resumo)}${E.resumoIA.pendente ? `<b>Pendente</b>${h(E.resumoIA.pendente)}` : ''}${E.resumoIA.sugestao ? `<b>Sugestão de resposta</b>${h(E.resumoIA.sugestao)}<div style="margin-top:8px"><button class="btn p" data-usar-sugestao>Usar sugestão</button></div>` : ''}</div>`
        : a.resumo ? `<div class="resumo-ia">${h(a.resumo)}</div>` : '<div style="color:var(--text-3);font-size:13px">Peça um resumo da conversa e uma sugestão de resposta.</div>'}
    </section>` : ''}
    <section>
      <h4>${a.grupo ? 'Grupo' : 'Contato'} <button class="btn p suave" data-editar-contato>${ic('lapis')} Editar</button></h4>
      <dl class="dados">
        <dt>Nome</dt><dd>${h(c?.nome || '—')}</dd>
        <dt>Empresa</dt><dd>${h(c?.empresa || '—')}</dd>
        <dt>Identificadores</dt><dd>${h(textoIds(idsDoContato(c)) || '—')}</dd>
        <dt>E-mail</dt><dd>${h(c?.email || '—')}</dd>
      </dl>
      ${c?.observacoes ? `<p style="font-size:13px;color:var(--text-2);white-space:pre-wrap;margin:10px 0 0">${h(c.observacoes)}</p>` : ''}
    </section>
    <section class="anteriores">
      <h4>Atendimentos anteriores</h4>
      ${anteriores.length ? anteriores.map((p) => `<a href="#/atendimentos/${p.id}"><span>${h(p.protocolo)}<br><small style="color:var(--text-3)">${h(p.assunto || STATUS[p.status])}</small></span><span style="color:var(--text-3);font-size:12px">${new Date(p.criado_em).toLocaleDateString('pt-BR')}${p.avaliacao ? `<br>${'★'.repeat(p.avaliacao)}` : ''}</span></a>`).join('') : '<div style="color:var(--text-3);font-size:13px">Primeiro atendimento deste contato.</div>'}
    </section>`;
  if ($('[data-resumo]', el)) $('[data-resumo]', el).onclick = async (e) => {
    e.target.disabled = true; e.target.textContent = 'Gerando…';
    try { E.resumoIA = await api(`/atendimentos/${a.id}/resumo`, { method: 'POST' }); desenharDetalhe(); } catch (err) { falhou(err); e.target.disabled = false; e.target.textContent = 'Gerar resumo'; }
  };
  $('[data-usar-sugestao]', el)?.addEventListener('click', () => {
    E.modoCompositor = 'msg'; desenharCompositor();
    const ta = $('#texto'); ta.value = E.resumoIA.sugestao; ta.focus(); ta.dispatchEvent(new Event('input'));
  });
  $('[data-fechar-detalhe]', el).onclick = () => alternarDetalhe(false);
  $('[data-editar-contato]', el).onclick = () => editarContato(c, async () => { E.detalhe = await api(`/atendimentos/${a.id}`); desenharDetalhe(); desenharCabecalhoChat(); });
  $('[data-editar-assunto]', el).onclick = () => modal({
    titulo: 'Assunto e prioridade',
    corpo: `<label class="campo"><span>Assunto</span><input class="entrada" id="a-assunto" value="${h(a.assunto || '')}"></label>
      <label class="campo"><span>Prioridade</span><select class="entrada" id="a-prio">${['baixa', 'normal', 'alta'].map((p) => `<option ${p === a.prioridade ? 'selected' : ''}>${p}</option>`).join('')}</select></label>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="a-ok">Salvar</button>',
    aoAbrir: (m, fechar) => { $('#a-ok', m).onclick = async () => { try { const r = await api(`/atendimentos/${a.id}/assunto`, { method: 'POST', body: { assunto: $('#a-assunto', m).value, prioridade: $('#a-prio', m).value } }); aoMudarAtendimento(r); fechar(); } catch (e) { falhou(e); } }; },
  });
}

function editarContato(c, depois) {
  if (!c) return;
  const novo = !c.id;
  modal({
    titulo: novo ? 'Adicionar contato' : 'Editar contato',
    corpo: `<div class="grade-form">
      ${novo ? '<label class="campo"><span>WhatsApp (com DDD)</span><input class="entrada" id="c-num" placeholder="(62) 99999-9999" inputmode="tel"></label>' : ''}
      <label class="campo"><span>Nome</span><input class="entrada" id="c-nome" value="${h(c.nome || '')}"></label>
      <label class="campo"><span>Empresa</span><input class="entrada" id="c-empresa" value="${h(c.empresa || '')}"></label>
      <label class="campo"><span>E-mail</span><input class="entrada" id="c-email" value="${h(c.email || '')}"></label></div>
      <div class="campo"><span>Identificadores</span><div id="c-ids" class="lista-ids"></div>
        <div><button type="button" class="btn p suave" id="c-add-id">+ Adicionar identificador</button></div>
        <small>CPF, CNPJ, inscrição estadual e municipal, CEI, CAEPF... Pode ter quantos precisar. O envio em lote usa esses números para achar o cliente dentro dos PDFs.</small></div>
      <label class="campo"><span>Observações</span><textarea class="entrada" id="c-obs">${h(c.observacoes || '')}</textarea></label>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="c-ok">Salvar</button>',
    aoAbrir: (el, fechar) => {
      montarIdentificadores(el, idsDoContato(c));
      if (novo) setTimeout(() => $('#c-num', el)?.focus(), 30);
      $('#c-ok', el).onclick = async () => {
        try {
          if (novo) {
            if (!$('#c-nome', el).value.trim()) throw new Error('Informe o nome do contato.');
            const criado = await api('/contatos', { method: 'POST', body: { numero: $('#c-num', el).value, nome: $('#c-nome', el).value } });
            if (criado.existia) { fechar(); toast('Esse número já está nos contatos. Abri o cadastro dele.', true); editarContato(criado, depois); depois?.(); return; }
            c.id = criado.id;
          }
          await api(`/contatos/${c.id}`, { method: 'PUT', body: { nome: $('#c-nome', el).value, empresa: $('#c-empresa', el).value, identificadores: lerIdentificadores(el), email: $('#c-email', el).value, observacoes: $('#c-obs', el).value } });
          fechar(); toast('Contato salvo.'); depois?.();
        } catch (e) { falhou(e); }
      };
    },
  });
}

// conexões liberadas para quem está usando (cadastro da equipe; nada marcado = todas)
function minhasConexoes() {
  const ids = (E.eu?.usuario?.conexoes || []).map(Number);
  return ids.length ? E.conexoes.filter((c) => ids.includes(c.id)) : E.conexoes;
}

function novaConversa(numero = '', nome = '') {
  const minhas = minhasConexoes();
  const conectadas = minhas.filter((c) => c.status === 'conectado');
  if (!E.conexoes.length) return toast('Cadastre uma conexão de WhatsApp em Ajustes › Conexões.', true);
  if (!minhas.length) return toast('Nenhuma conexão liberada para você. Peça ao gestor em Ajustes › Equipe.', true);
  const padrao = Number(E.eu?.usuario?.conexao_padrao) || 0;
  const escolhida = (conectadas.find((c) => c.id === padrao) || conectadas[0] || minhas[0]).id;
  modal({
    titulo: 'Nova conversa',
    corpo: `<div class="ajuda" style="margin:0">Comece a digitar o número ou o nome: os contatos já cadastrados aparecem para escolher.</div>
      <label class="campo"><span>WhatsApp do cliente (com DDD)</span><input class="entrada" id="n-num" value="${h(typeof numero === 'string' ? numero : '')}" placeholder="(62) 99999-9999"></label>
      <label class="campo"><span>Nome</span><input class="entrada" id="n-nome" placeholder="Digite o nome ou o número para buscar nos contatos" value="${h(typeof nome === 'string' ? nome : '')}"></label>
      <label class="campo"><span>Enviar pela conexão</span><select class="entrada" id="n-con">${minhas.map((c) => `<option value="${c.id}" ${c.id === escolhida ? 'selected' : ''} ${c.status !== 'conectado' ? 'disabled' : ''}>${h(c.nome)}${c.status !== 'conectado' ? ' (desconectada)' : ''}</option>`).join('')}</select></label>
      ${!conectadas.length ? '<div class="ajuda">Nenhuma conexão está conectada agora.</div>' : ''}`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="n-ok">Abrir conversa</button>',
    aoAbrir: (el, fechar) => {
      sugerirContatos(el, fechar);
      $('#n-ok', el).onclick = async () => {
        const dados = { numero: $('#n-num', el).value, nome: $('#n-nome', el).value, conexaoId: $('#n-con', el).value };
        try {
          const a = await api('/conversas', { method: 'POST', body: dados });
          fechar(); E.filtro = 'meus'; aoMudarAtendimento(a); location.hash = `#/atendimentos/${a.id}`;
        } catch (e) {
          if (e.dados?.ocupado) { fechar(); ocupadoModal(e.dados.ocupado, dados); } else falhou(e);
        }
      };
    },
  });
}

// Ao digitar nome ou número no "Nova conversa", mostra os contatos já
// cadastrados; escolher um preenche o número e o nome.
function sugerirContatos(el, fechar, { encaminhar = false } = {}) {
  const num = $('#n-num', el); const nome = $('#n-nome', el);
  const lista = document.createElement('div');
  lista.className = 'sug-contatos'; lista.hidden = true; lista.setAttribute('role', 'listbox');
  let itens = []; let atual = -1; let espera = null; let pedido = 0; let campo = null;

  const esconder = () => { lista.hidden = true; itens = []; atual = -1; };
  const marcar = (i) => {
    atual = i;
    $$('.sug', lista).forEach((b, j) => b.classList.toggle('ativa', j === i));
    $$('.sug', lista)[i]?.scrollIntoView({ block: 'nearest' });
  };
  const escolher = (c) => {
    if (c.aberto && !encaminhar) { fechar(); location.hash = `#/atendimentos/${c.aberto}`; return; }
    num.value = telefoneBonito(c.telefone);
    nome.value = c.nome || '';
    esconder();
    $('#n-ok', el)?.focus();
  };
  const desenhar = () => {
    if (!itens.length) { esconder(); return; }
    lista.innerHTML = itens.map((c, i) => `<button type="button" class="sug" data-i="${i}" role="option">
        ${avatar(c.nome || c.telefone, 'p', c.foto)}
        <span class="txt"><b>${h(c.nome || 'Sem nome')}</b><small>${h(telefoneBonito(c.telefone))}${c.empresa ? ` · ${h(c.empresa)}` : ''}</small></span>
        ${c.com_outro ? `<span class="etiqueta fila">🔒 com ${h(c.com_outro)}</span>` : c.aberto ? '<span class="etiqueta fila">conversa aberta</span>' : ''}</button>`).join('');
    lista.hidden = false;
    campo.closest('.campo').after(lista);
    $$('.sug', lista).forEach((b) => {
      b.onmousedown = (e) => e.preventDefault(); // não tira o foco do campo antes do clique
      b.onclick = () => escolher(itens[Number(b.dataset.i)]);
    });
    marcar(-1);
  };
  const buscar = (alvo) => {
    campo = alvo;
    clearTimeout(espera);
    const texto = alvo.value.trim();
    if (texto.length < 2) { esconder(); return; }
    espera = setTimeout(async () => {
      const meu = ++pedido;
      try {
        const r = await api(`/contatos/sugestoes?q=${encodeURIComponent(texto)}`);
        if (meu !== pedido) return; // chegou uma busca mais nova
        itens = r; desenhar();
      } catch { esconder(); }
    }, 220);
  };
  for (const alvo of [num, nome]) {
    alvo.setAttribute('autocomplete', 'off');
    alvo.addEventListener('input', () => buscar(alvo));
    alvo.addEventListener('focus', () => { if (alvo.value.trim().length >= 2 && campo !== alvo) buscar(alvo); });
    alvo.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== num && document.activeElement !== nome) esconder(); }, 150));
    alvo.addEventListener('keydown', (e) => {
      if (lista.hidden || !itens.length) return;
      if (e.key === 'ArrowDown') { e.preventDefault(); marcar((atual + 1) % itens.length); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); marcar((atual - 1 + itens.length) % itens.length); }
      else if (e.key === 'Enter' && atual >= 0) { e.preventDefault(); escolher(itens[atual]); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); esconder(); }
    });
  }
}

// ------------------------------------------------------------------ painel
const PERIODOS_PAINEL = [['hoje', 'Hoje'], ['7', '7 dias'], ['30', '30 dias']];
let relogioPainel = null;

async function telaPainel() {
  definirTitulo('Painel', 'Situação agora e indicadores do período');
  const c = $('#conteudo');
  let periodo = 'hoje';
  try { periodo = localStorage.getItem('atend.painel') || 'hoje'; } catch { /* sem armazenamento */ }
  if (!PERIODOS_PAINEL.some(([k]) => k === periodo)) periodo = 'hoje';
  c.innerHTML = '<div class="spinner" style="margin:40px auto"></div>';

  const desenhar = async (silencioso) => {
    try {
      const [p, lista] = await Promise.all([api(`/painel?periodo=${periodo}`), api('/atendimentos?status=abertos')]);
      if (!location.hash.startsWith('#/painel')) return;
      c.innerHTML = montarPainel(p, lista, periodo);
      $$('[data-periodo]', c).forEach((b) => b.onclick = () => {
        periodo = b.dataset.periodo;
        try { localStorage.setItem('atend.painel', periodo); } catch { /* sem armazenamento */ }
        desenhar();
      });
    } catch (e) { if (!silencioso) falhou(e); }
  };
  await desenhar();
  clearInterval(relogioPainel);
  relogioPainel = setInterval(() => {
    if (!location.hash.startsWith('#/painel')) { clearInterval(relogioPainel); return; }
    if (!document.hidden) desenhar(true);
  }, 30000);
}

function montarPainel(p, lista, periodo) {
  const ag = p.agora; const r = p.resumo;
  const nomePeriodo = periodo === 'hoje' ? 'hoje' : `nos últimos ${p.periodo.dias} dias`;
  const fila = lista.filter((a) => a.status === 'fila' && !a.grupo).sort((x, y) => new Date(x.fila_em || x.criado_em) - new Date(y.fila_em || y.criado_em));
  const card = (cor, icone, valor, rotulo, det = '') => `<div class="kpi-i"><span class="ico" style="--c:${cor}">${icone}</span><div><div class="val">${valor}</div><div class="rot">${rotulo}</div>${det ? `<div class="det">${det}</div>` : ''}</div></div>`;
  const pct = (v) => (v == null ? '—' : `${Math.round(v * 100)}%`);
  const nota = (v) => (v == null ? '—' : v.toFixed(1).replace('.', ','));

  // quem resolveu (finalizados) + o que ainda está aberto
  const resolvidos = [
    { nome: 'Pela equipe', valor: r.finalizados_equipe, cor: 'var(--serie-1)' },
    { nome: 'Pela IA', valor: r.finalizados_ia, cor: 'var(--serie-2)' },
    { nome: 'Ainda abertos', valor: r.abertos, cor: 'var(--neutro)' },
  ];
  const satisfacao = [
    { nome: 'Satisfeitos (4 e 5)', valor: r.satisfeitos, cor: 'var(--ok)' },
    { nome: 'Neutros (3)', valor: r.neutros, cor: 'var(--warn)' },
    { nome: 'Insatisfeitos (1 e 2)', valor: r.insatisfeitos, cor: 'var(--danger)' },
  ];
  const setores = p.porSetor.map((s) => ({ nome: s.nome, valor: s.total, cor: s.cor || 'var(--neutro)' }));
  const colunas = p.porHora
    ? p.porHora.map((x) => ({ rotulo: `${x.hora}h`, mostrar: x.hora % 3 === 0, total: x.total, ia: x.ia, titulo: `${x.hora}h às ${x.hora + 1}h` }))
    : p.porDia.map((d) => { const [, mm, dd] = d.dia.split('-'); return { rotulo: `${dd}/${mm}`, total: d.total, ia: d.ia, titulo: `${dd}/${mm}` }; });

  return `
    <div class="painel-topo">
      <h2 class="secao">Agora <small>atualiza sozinho</small></h2>
      <div class="pilulas">${PERIODOS_PAINEL.map(([k, t]) => `<button class="pilula ${k === periodo ? 'ativa' : ''}" data-periodo="${k}">${t}</button>`).join('')}</div>
    </div>
    <div class="kpis-i">
      <div class="kpi-i destaque"><span class="ico">${ic('relogio')}</span><div><div class="val">${ag.na_fila}</div><div class="rot">Aguardando na fila</div><div class="det">maior espera: ${duracao(ag.maior_espera)}</div></div></div>
      ${card('var(--serie-1)', ic('chat'), ag.em_atendimento, 'Em atendimento', 'com pessoas da equipe')}
      ${card('var(--ia)', ic('ia'), ag.com_ia, 'Com a IA', 'conversando agora')}
      ${pode('grupos') ? card('var(--grupo, #0891b2)', ic('grupo'), ag.grupos_abertos, 'Grupos abertos') : ''}
      ${card('var(--ok)', ic('contatos'), `${ag.online}<small>/${ag.equipe}</small>`, 'Equipe online', 'com o sistema aberto')}
    </div>

    <h2 class="secao">Indicadores <small>${nomePeriodo}</small></h2>
    <div class="kpis-i">
      ${card('var(--serie-1)', ic('chat'), r.total, 'Atendimentos', `${r.contatos} cliente${r.contatos === 1 ? '' : 's'} diferentes`)}
      ${card('var(--ok)', ic('check'), r.finalizados, 'Finalizados', `${pct(r.taxa_ia)} resolvidos pela IA`)}
      ${card('var(--serie-2)', ic('contatoMais'), r.novos_contatos, 'Novos contatos', 'primeira mensagem no período')}
      ${card('var(--ia)', ic('entrada'), r.mensagens.recebidas, 'Mensagens recebidas', 'dos clientes')}
      ${card('var(--ok)', ic('enviar'), r.mensagens.enviadas, 'Mensagens enviadas', `${r.mensagens.pela_ia} pela IA`)}
      ${card('var(--warn)', ic('relogio'), duracao(r.tme), 'T.M. de espera', 'da fila até alguém assumir')}
      ${card('var(--serie-1)', ic('ampulheta'), duracao(r.tma), 'T.M. de atendimento', 'de assumir até finalizar')}
      ${card('var(--text-2)', ic('saida'), `${r.passivos}<small> · ${r.ativos}</small>`, 'Cliente · Equipe', 'quem começou a conversa')}
    </div>

    <div class="grade-painel">
      <div class="cartao largo"><div class="cab"><h3>Atendimentos ${periodo === 'hoje' ? 'por hora' : 'por dia'}</h3>
        <div class="legenda"><span><i style="background:var(--serie-1)"></i>Com pessoa</span><span><i style="background:var(--serie-2)"></i>Resolvidos pela IA</span></div></div>
        <div class="corpo">${r.total ? graficoColunas(colunas) : '<div class="vazio">Nenhum atendimento no período.</div>'}</div></div>
      <div class="cartao"><div class="cab"><h3>Quem resolveu</h3></div><div class="corpo">
        ${rosca(resolvidos, `${r.total}`, 'atendimentos')}</div></div>
    </div>

    <div class="grade-painel tres">
      <div class="cartao"><div class="cab"><h3>Pesquisa de satisfação</h3></div><div class="corpo">
        ${r.avaliados ? rosca(satisfacao, pct(r.taxa_satisfacao), 'satisfeitos') : '<div class="vazio">Nenhuma avaliação no período.</div>'}
        <div class="nota-media">${ic('estrela')} Nota média <b>${nota(r.csat)}</b> de 5</div>
      </div></div>
      <div class="cartao"><div class="cab"><h3>Avaliações</h3></div><div class="corpo">
        ${barrasH([
          { nome: 'Avaliados', total: r.avaliados },
          { nome: 'Aguardando nota', total: r.aguardando_avaliacao },
          { nome: 'Sem pedido de nota', total: r.sem_avaliacao },
        ], 'total', (v) => v)}
        <div class="ajuda" style="margin-top:12px">Dos ${r.finalizados} finalizados, ${pct(r.finalizados ? r.avaliados / r.finalizados : null)} receberam nota do cliente.</div>
      </div></div>
      <div class="cartao"><div class="cab"><h3>Por setor</h3></div><div class="corpo">
        ${setores.length ? rosca(setores, `${p.porSetor.length}`, p.porSetor.length === 1 ? 'setor' : 'setores') : '<div class="vazio">Nenhum atendimento no período.</div>'}
      </div></div>
    </div>

    <div class="cartao"><div class="cab"><h3>Equipe <small style="font-weight:500;color:var(--text-3)">${nomePeriodo}</small></h3></div><div class="corpo" style="overflow:auto">
      ${p.equipe.length ? `<table class="tabela tabela-equipe"><thead><tr><th>Nome</th><th class="num">Agora</th><th class="num">Atendimentos</th><th class="num">Finalizados</th><th class="num">Nota</th><th class="num">Avaliados</th><th class="num">T.M. espera</th><th class="num">T.M. atendimento</th><th>Status</th></tr></thead><tbody>
        ${p.equipe.map((u) => `<tr><td><div style="display:flex;gap:10px;align-items:center">${avatar(u.nome, 'p', fotoDe(u.id, u.nome))}<b>${h(u.nome)}</b></div></td>
          <td class="num">${u.agora || '—'}</td><td class="num">${u.total}</td><td class="num">${u.finalizados}</td>
          <td class="num">${u.csat != null ? `${nota(u.csat)} <span style="color:var(--warn)">★</span>` : '—'}</td><td class="num">${u.avaliados}</td>
          <td class="num">${duracao(u.tme)}</td><td class="num">${duracao(u.tma)}</td>
          <td><span class="status-pessoa ${u.online ? 'on' : ''}"><i></i>${u.online ? 'Online' : 'Offline'}</span></td></tr>`).join('')}
      </tbody></table>` : '<div class="vazio">Nenhuma pessoa na equipe.</div>'}
    </div></div>

    <div class="grade-2">
      <div class="cartao"><div class="cab"><h3>Fila por ordem de chegada</h3><div class="acoes"><a class="btn p" href="#/atendimentos">Abrir atendimentos</a></div></div><div class="corpo">
        ${fila.length ? `<table class="tabela"><thead><tr><th>Cliente</th><th>Setor</th><th>Assunto</th><th class="num">Espera</th></tr></thead><tbody>${fila.slice(0, 12).map((a) => `<tr style="cursor:pointer" onclick="location.hash='#/atendimentos/${a.id}'"><td>${h(nomeContato(a))}</td><td>${h(a.setor_nome || '—')}</td><td>${h(a.assunto || '—')}</td><td class="num">${duracao(minutosDesde(a.fila_em || a.criado_em))}</td></tr>`).join('')}</tbody></table>` : '<div class="vazio">Ninguém aguardando. 🎉</div>'}
      </div></div>
      <div class="cartao"><div class="cab"><h3>Conexões de WhatsApp</h3>${ehGestor() ? '<div class="acoes"><a class="btn p" href="#/config/conexoes">Gerenciar</a></div>' : ''}</div><div class="corpo">
        ${E.conexoes.length ? `<div class="chips">${E.conexoes.map((x) => `<span class="etiqueta ${x.status === 'conectado' ? 'finalizado' : 'fila'}"><span class="ponto"></span>${h(x.nome)}${x.numero ? ` · ${h(telefoneBonito(x.numero))}` : ''} · ${x.status === 'conectado' ? 'conectada' : 'desconectada'}</span>`).join('')}</div>` : '<div class="vazio">Nenhuma conexão cadastrada.</div>'}
      </div></div>
    </div>`;
}

// rosca (parte de um todo): fatias com 2px de vão, total no meio, legenda com valores
function rosca(fatias, centro, sub) {
  const total = fatias.reduce((s, f) => s + (f.valor || 0), 0);
  const R = 40; const C = 2 * Math.PI * R; const vao = fatias.filter((f) => f.valor).length > 1 ? 2 : 0;
  let ini = 0; let arcos = '';
  for (const f of fatias) {
    if (!f.valor) continue;
    const comp = (f.valor / total) * C;
    const dica = h(`<b>${h(f.nome)}</b>: ${f.valor} (${Math.round((f.valor / total) * 100)}%)`);
    arcos += `<circle r="${R}" cx="50" cy="50" fill="none" stroke="${h(f.cor)}" stroke-width="14" stroke-dasharray="${Math.max(0.5, comp - vao)} ${C}" stroke-dashoffset="${-ini}" data-dica="${dica}"/>`;
    ini += comp;
  }
  if (!total) arcos = `<circle r="${R}" cx="50" cy="50" fill="none" stroke="var(--grade)" stroke-width="14"/>`;
  return `<div class="rosca"><svg viewBox="0 0 100 100" role="img" aria-label="${h(fatias.map((f) => `${f.nome}: ${f.valor}`).join(', '))}"><g transform="rotate(-90 50 50)">${arcos}</g>
      <text x="50" y="50" class="centro">${h(centro)}</text><text x="50" y="63" class="sub">${h(sub)}</text></svg>
    <ul>${fatias.map((f) => `<li><i style="background:${h(f.cor)}"></i><span>${h(f.nome)}</span><b>${f.valor || 0}</b><small>${total ? Math.round(((f.valor || 0) / total) * 100) : 0}%</small></li>`).join('')}</ul></div>`;
}

// colunas empilhadas: pessoa (embaixo) + IA (em cima), 2px de vão; rótulo por coluna
function graficoColunas(itens) {
  const W = 900; const H = 230; const esq = 34; const base = H - 24; const topo = 10;
  const max = Math.max(4, ...itens.map((d) => d.total));
  const mag = Math.pow(10, Math.floor(Math.log10(max)));
  const passo = mag * (max / mag > 5 ? 2 : 1);
  const teto = Math.ceil(max / passo) * passo;
  const y = (v) => base - (v / teto) * (base - topo);
  const larg = (W - esq) / Math.max(1, itens.length);
  const bw = Math.max(2, Math.min(28, larg * 0.62));
  let grade = '';
  for (let v = 0; v <= teto; v += passo) grade += `<line class="${v === 0 ? 'base-l' : 'grade-l'}" x1="${esq}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  const cada = Math.ceil(itens.length / 12);
  let barras = '';
  itens.forEach((d, i) => {
    const x = esq + i * larg + (larg - bw) / 2;
    const pessoa = d.total - d.ia;
    const dica = h(`<b>${d.titulo}</b><br>${d.total} atendimento${d.total === 1 ? '' : 's'}<br>${pessoa} com pessoa · ${d.ia} pela IA`);
    const yP = y(pessoa); const yT = y(d.total);
    if (pessoa > 0) barras += `<path d="${colunaArredondada(x, yP, bw, base - yP, d.ia > 0 ? 0 : 4)}" fill="var(--serie-1)"/>`;
    if (d.ia > 0) barras += `<path d="${colunaArredondada(x, yT, bw, Math.max(1, yP - yT - (pessoa > 0 ? 2 : 0)), 4)}" fill="var(--serie-2)"/>`;
    barras += `<rect x="${esq + i * larg}" y="${topo}" width="${larg}" height="${base - topo}" fill="transparent" data-dica="${dica}"/>`;
    if (d.mostrar ?? i % cada === 0) barras += `<text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle">${d.rotulo}</text>`;
  });
  return `<div class="grafico"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Atendimentos no período">${grade}${barras}</svg></div>`;
}

// ------------------------------------------------------------------ contatos
async function telaContatos() {
  definirTitulo('Contatos');
  const c = $('#conteudo');
  c.innerHTML = `<div class="cartao"><div class="cab" style="flex-wrap:wrap;gap:10px"><div class="busca" style="flex:1;max-width:420px;min-width:200px">${ic('busca')}<input class="entrada" id="c-busca" placeholder="Buscar por nome, empresa, número, CPF ou CNPJ"></div>${pode('contatos') ? '<button class="btn primario" id="c-novo" style="margin-left:auto">+ Adicionar contato</button>' : ''}</div><div class="corpo" id="c-lista"><div class="spinner" style="margin:20px auto"></div></div></div>`;
  const carregar = async () => {
    const lista = await api(`/contatos?busca=${encodeURIComponent($('#c-busca').value)}`);
    $('#c-lista').innerHTML = lista.length ? `<div style="overflow:auto"><table class="tabela"><thead><tr><th>Contato</th><th>Empresa</th><th>WhatsApp</th><th>Identificadores</th><th class="num">Atendimentos</th><th>Último</th><th></th></tr></thead><tbody>
      ${lista.map((x) => `<tr><td><div style="display:flex;gap:10px;align-items:center">${avatar(x.nome || x.telefone, 'p', x.foto, x.id)}<b>${h(x.nome || '—')}</b></div></td><td>${h(x.empresa || '—')}</td><td>${h(telefoneBonito(x.telefone))}</td><td style="font-size:12.5px">${h(textoIds(idsDoContato(x)) || '—')}</td><td class="num">${x.atendimentos}</td><td>${x.ultimo ? new Date(x.ultimo).toLocaleDateString('pt-BR') : '—'}</td>
      <td style="white-space:nowrap"><button class="btn p" data-editar="${x.id}">Editar</button> <button class="btn p" data-conversar="${x.id}">Conversar</button></td></tr>`).join('')}
      </tbody></table></div>` : '<div class="vazio">Nenhum contato ainda. Eles aparecem aqui quando mandam mensagem, ou clique em "Adicionar contato".</div>';
    $$('[data-editar]').forEach((b) => b.onclick = () => editarContato(lista.find((x) => String(x.id) === b.dataset.editar), carregar));
    $$('[data-conversar]').forEach((b) => b.onclick = () => { const x = lista.find((y) => String(y.id) === b.dataset.conversar); novaConversa(x.telefone.includes('@') ? '' : x.telefone, x.nome || ''); });
  };
  $('#c-novo')?.addEventListener('click', () => editarContato({}, carregar));
  let t;
  $('#c-busca').addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => carregar().catch(falhou), 250); });
  carregar().catch(falhou);
}


// ------------------------------------------------------------------ identificadores do cliente
const TIPOS_ID = [['cpf', 'CPF'], ['cnpj', 'CNPJ'], ['ie', 'Inscrição estadual'], ['im', 'Inscrição municipal'], ['cei', 'CEI'], ['caepf', 'CAEPF'], ['cno', 'CNO'], ['nit', 'NIT/PIS'], ['outro', 'Outro']];
const rotuloId = (t) => (TIPOS_ID.find((x) => x[0] === t) || [null, 'Outro'])[1];
function numeroBonito(tipo, n) {
  const s = String(n || '');
  if (tipo === 'cpf' && /^\d{11}$/.test(s)) return s.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, '$1.$2.$3-$4');
  if (tipo === 'cnpj' && /^[A-Z0-9]{12}\d{2}$/.test(s)) return s.replace(/(.{2})(.{3})(.{3})(.{4})(.{2})/, '$1.$2.$3/$4-$5');
  return s;
}
const textoIds = (lista) => (lista || []).map((i) => `${rotuloId(i.tipo)} ${numeroBonito(i.tipo, i.numero)}`).join(' · ');
const idsDoContato = (c) => (c?.identificadores?.length ? c.identificadores
  : c?.documento ? [{ tipo: String(c.documento).replace(/\D/g, '').length === 11 ? 'cpf' : 'cnpj', numero: c.documento }] : []);

function linhaIdentificador(i = { tipo: 'cpf', numero: '' }) {
  return `<div class="linha-id"><select class="entrada" data-id-tipo aria-label="Tipo">${TIPOS_ID.map(([k, r]) => `<option value="${k}" ${k === i.tipo ? 'selected' : ''}>${r}</option>`).join('')}</select><input class="entrada" data-id-num value="${h(numeroBonito(i.tipo, i.numero))}" placeholder="Número" aria-label="Número"><button type="button" class="btn fantasma icone p" data-id-tirar title="Tirar" aria-label="Tirar">${ic('x')}</button></div>`;
}

function montarIdentificadores(el, lista) {
  const caixa = $('#c-ids', el);
  caixa.innerHTML = (lista.length ? lista : [undefined]).map((i) => linhaIdentificador(i)).join('');
  const ligar = () => $$('[data-id-tirar]', caixa).forEach((b) => b.onclick = () => {
    b.closest('.linha-id').remove();
    if (!$('.linha-id', caixa)) { caixa.insertAdjacentHTML('beforeend', linhaIdentificador()); ligar(); }
  });
  ligar();
  $('#c-add-id', el).onclick = () => { caixa.insertAdjacentHTML('beforeend', linhaIdentificador({ tipo: 'cnpj', numero: '' })); ligar(); $$('[data-id-num]', caixa).pop().focus(); };
}
const lerIdentificadores = (el) => $$('.linha-id', el).map((l) => ({ tipo: $('[data-id-tipo]', l).value, numero: $('[data-id-num]', l).value.trim() })).filter((i) => i.numero);

// ------------------------------------------------------------------ envio em lote
const SITUACAO_LOTE = { aguardando: ['fila', 'Na fila'], enviado: ['finalizado', 'Enviado'], sem_cliente: ['alta', 'Sem cliente'], erro: ['alta', 'Erro'] };
let timerLote;
const dataCurta = (d) => new Date(d).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });

async function telaLotes(id) {
  clearTimeout(timerLote);
  definirTitulo('Envio em lote', 'Cada PDF vai para o cliente cujo CPF, CNPJ ou inscrição aparece nele');
  const c = $('#conteudo');
  c.innerHTML = '<div class="spinner" style="margin:40px auto"></div>';
  if (id) return telaLote(id);
  const dados = await api('/lotes').catch(falhou);
  if (!dados || rotaAtual() !== 'lotes') return;
  const minhas = minhasConexoes();
  const conectadas = minhas.filter((x) => x.status === 'conectado');
  const padrao = Number(E.eu?.usuario?.conexao_padrao) || 0;
  const escolhida = (conectadas.find((x) => x.id === padrao) || conectadas[0] || minhas[0])?.id;
  const pend = (l) => [
    l.aguardando ? `<span class="etiqueta fila">${l.aguardando} na fila</span>` : '',
    l.sem_cliente ? `<span class="etiqueta alta">${l.sem_cliente} sem cliente</span>` : '',
    l.erros ? `<span class="etiqueta alta">${l.erros} com erro</span>` : '',
  ].join(' ').trim() || '<span class="etiqueta finalizado">tudo certo</span>';
  let arquivos = [];
  c.innerHTML = `
    <div class="cartao"><div class="cab"><h3>Novo envio</h3></div><div class="corpo lote-novo">
      <label class="zona-pdf" id="l-zona">
        <input type="file" id="l-arquivos" multiple accept="application/pdf,.pdf" hidden>
        ${ic('lote', 'width="28" height="28"')}
        <b id="l-qtd">Escolha os PDFs ou arraste para cá</b>
        <small>O sistema lê cada arquivo e procura os identificadores cadastrados nos clientes (CPF, CNPJ, inscrição estadual e municipal, CEI, CAEPF...). Se aparecer mais de um cliente, o PDF vai para todos eles.</small>
      </label>
      <div class="grade-form">
        <label class="campo"><span>Enviar pela conexão</span><select class="entrada" id="l-con">${minhas.map((x) => `<option value="${x.id}" ${x.id === escolhida ? 'selected' : ''} ${x.status !== 'conectado' ? 'disabled' : ''}>${h(x.nome)}${x.status !== 'conectado' ? ' (desconectada)' : ''}</option>`).join('')}</select></label>
      </div>
      <label class="campo"><span>Mensagem junto com o PDF</span><textarea class="entrada" id="l-msg" rows="2">${h(dados.mensagem)}</textarea>
        <small>Campos: {cliente} primeiro nome, {nome} nome completo, {arquivo} nome do arquivo, {escritorio}. O texto padrão fica em Ajustes › Mensagens.</small></label>
      <div><button class="btn primario" id="l-enviar" disabled>Ler e enviar</button></div>
    </div></div>
    <div class="cartao" style="margin-top:16px"><div class="cab"><h3>Envios</h3></div><div class="corpo" style="overflow:auto">
      ${dados.lotes.length ? `<table class="tabela"><thead><tr><th>Quando</th><th>Por</th><th>Conexão</th><th class="num">PDFs</th><th class="num">Enviados</th><th>Pendências</th><th></th></tr></thead><tbody>
        ${dados.lotes.map((l) => `<tr><td>${dataCurta(l.criado_em)}</td><td>${h(l.usuario_nome || '—')}</td><td>${h(l.conexao_nome || '—')}</td><td class="num">${l.total}</td><td class="num">${l.enviados}</td><td>${pend(l)}</td><td><a class="btn p" href="#/lotes/${l.id}">Abrir</a></td></tr>`).join('')}
      </tbody></table>` : '<div class="vazio">Nenhum envio ainda.</div>'}
    </div></div>`;
  const zona = $('#l-zona');
  const escolher = (lista) => {
    arquivos = [...lista].filter((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf');
    const n = arquivos.length;
    $('#l-qtd').textContent = n ? `${n} PDF${n > 1 ? 's' : ''} escolhido${n > 1 ? 's' : ''}` : 'Escolha os PDFs ou arraste para cá';
    $('#l-enviar').disabled = !n;
  };
  $('#l-arquivos').onchange = (e) => escolher(e.target.files);
  zona.ondragover = (e) => { e.preventDefault(); zona.classList.add('sobre'); };
  zona.ondragleave = () => zona.classList.remove('sobre');
  zona.ondrop = (e) => { e.preventDefault(); zona.classList.remove('sobre'); escolher(e.dataTransfer.files); };
  $('#l-enviar').onclick = async (e) => {
    if (!$('#l-con').value) return toast('Nenhuma conexão liberada para você.', true);
    const fd = new FormData();
    arquivos.forEach((f) => fd.append('arquivos', f, f.name));
    fd.append('conexaoId', $('#l-con').value);
    fd.append('mensagem', $('#l-msg').value);
    e.target.disabled = true; e.target.textContent = 'Lendo os PDFs…';
    try { const r = await api('/lotes', { method: 'POST', body: fd }); location.hash = `#/lotes/${r.lote.id}`; } catch (err) { falhou(err); e.target.disabled = false; e.target.textContent = 'Ler e enviar'; }
  };
}

async function telaLote(id) {
  clearTimeout(timerLote);
  const r = await api(`/lotes/${id}`).catch(falhou);
  if (!r || location.hash !== `#/lotes/${id}`) return;
  const { lote, itens } = r;
  const conta = (s) => itens.filter((i) => i.status === s).length;
  const situacao = (i) => `<span class="etiqueta ${SITUACAO_LOTE[i.status]?.[0] || ''}">${SITUACAO_LOTE[i.status]?.[1] || h(i.status)}</span>${i.detalhe ? `<br><small style="color:var(--text-3)">${h(i.detalhe)}</small>` : ''}`;
  const cliente = (i) => (i.contato_id ? `<b>${h(i.contato_nome || telefoneBonito(i.telefone || ''))}</b>${i.contato_empresa ? `<br><small style="color:var(--text-3)">${h(i.contato_empresa)}</small>` : ''}` : '—');
  const acao = (i) => (i.status === 'sem_cliente' || (i.status === 'erro' && !i.contato_id) ? `<button class="btn p primario" data-escolher="${i.id}">Escolher cliente</button>`
    : i.status === 'erro' ? `<button class="btn p" data-reenviar="${i.id}">Reenviar</button>` : '');
  const c = $('#conteudo');
  c.innerHTML = `<div class="cartao"><div class="cab" style="flex-wrap:wrap"><a class="btn p" href="#/lotes">Voltar</a>
      <h3>Envio de ${dataCurta(lote.criado_em)} <small style="font-weight:500;color:var(--text-3)">por ${h(lote.usuario_nome || '—')}${lote.conexao_nome ? ` · ${h(lote.conexao_nome)}` : ''}</small></h3>
      <div class="acoes">${['enviado', 'aguardando', 'sem_cliente', 'erro'].filter(conta).map((s) => `<span class="etiqueta ${SITUACAO_LOTE[s][0]}">${conta(s)} ${SITUACAO_LOTE[s][1].toLowerCase()}</span>`).join(' ')}</div></div>
    <div class="corpo" style="overflow:auto">
      ${conta('sem_cliente') ? '<div class="ajuda" style="margin-bottom:12px">Os PDFs <b>sem cliente</b> não têm nenhum identificador cadastrado (ou são digitalizados, sem texto). Use <b>Escolher cliente</b> para enviar. Cadastre o CPF/CNPJ no cliente para os próximos lotes acharem sozinhos.</div>' : ''}
      <table class="tabela"><thead><tr><th>Arquivo</th><th>Cliente</th><th>Achado por</th><th>Situação</th><th></th></tr></thead><tbody>
      ${itens.map((i) => `<tr><td><a href="/midia/${h(i.arquivo)}" target="_blank" rel="noopener">${h(i.arquivo_nome)}</a></td><td>${cliente(i)}</td><td style="font-size:12.5px;color:var(--text-2)">${h(i.identificador || '—')}</td><td>${situacao(i)}</td><td style="white-space:nowrap">${acao(i)}</td></tr>`).join('')}
      </tbody></table></div></div>`;
  $$('[data-escolher]', c).forEach((b) => b.onclick = () => escolherClienteLote(itens.find((i) => i.id === Number(b.dataset.escolher)), () => telaLote(id)));
  $$('[data-reenviar]', c).forEach((b) => b.onclick = async () => { try { await api(`/lotes/itens/${b.dataset.reenviar}/reenviar`, { method: 'POST' }); telaLote(id); } catch (e) { falhou(e); } });
  if (conta('aguardando')) timerLote = setTimeout(() => telaLote(id), 3000);
}

function escolherClienteLote(item, depois) {
  const escolhidos = new Map();
  modal({
    titulo: 'Escolher cliente',
    corpo: `<div class="ajuda" style="margin:0">Arquivo: <b>${h(item.arquivo_nome)}</b>. Busque pelo nome, empresa, WhatsApp, CPF ou CNPJ. Pode escolher mais de um cliente.</div>
      <label class="campo"><span>Cliente</span><input class="entrada" id="e-busca" placeholder="Digite para buscar" autocomplete="off"></label>
      <div class="sug-contatos" id="e-res" hidden></div>
      <div id="e-escolhidos" style="display:flex;flex-wrap:wrap;gap:6px"></div>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="e-ok" disabled>Enviar</button>',
    aoAbrir: (el, fechar) => {
      const desenhar = () => {
        $('#e-escolhidos', el).innerHTML = [...escolhidos.values()].map((x) => `<span class="etiqueta atendimento">${h(x.nome || telefoneBonito(x.telefone))}<button type="button" class="btn fantasma icone p" style="height:18px;width:18px" data-solta="${x.id}" aria-label="Tirar">${ic('x', 'width="12" height="12"')}</button></span>`).join('');
        $$('[data-solta]', el).forEach((b) => b.onclick = () => { escolhidos.delete(Number(b.dataset.solta)); desenhar(); });
        $('#e-ok', el).disabled = !escolhidos.size;
      };
      let t;
      $('#e-busca', el).oninput = (e) => {
        clearTimeout(t);
        t = setTimeout(async () => {
          const res = $('#e-res', el);
          const lista = await api(`/lotes-clientes?q=${encodeURIComponent(e.target.value)}`).catch(() => []);
          res.hidden = !lista.length;
          res.innerHTML = lista.map((x) => `<button type="button" class="sug" data-c="${x.id}">${avatar(x.nome || x.telefone, 'p', x.foto)}<span style="min-width:0"><b>${h(x.nome || '—')}</b>${x.empresa ? ` · ${h(x.empresa)}` : ''}<br><small style="color:var(--text-3)">${h(telefoneBonito(x.telefone))}${x.identificadores.length ? ` · ${h(textoIds(x.identificadores))}` : ''}</small></span></button>`).join('');
          $$('[data-c]', res).forEach((b) => b.onclick = () => { const x = lista.find((y) => y.id === Number(b.dataset.c)); escolhidos.set(x.id, x); res.hidden = true; e.target.value = ''; desenhar(); });
        }, 250);
      };
      $('#e-ok', el).onclick = async () => {
        try { await api(`/lotes/itens/${item.id}/cliente`, { method: 'POST', body: { contatoIds: [...escolhidos.keys()] } }); fechar(); toast('Enviando…'); depois?.(); } catch (e) { falhou(e); }
      };
      $('#e-busca', el).focus();
    },
  });
}

// ------------------------------------------------------------------ relatórios
function hojeISO(delta = 0) {
  const d = new Date(); d.setDate(d.getDate() + delta);
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo' }).format(d);
}

async function telaRelatorios() {
  definirTitulo('Relatórios', 'Atendimentos abertos no período');
  if (!E.rel.de) { E.rel.de = hojeISO(-29); E.rel.ate = hojeISO(); }
  const c = $('#conteudo');
  const sel = (id, rot, itens, val) => `<label class="campo"><span>${rot}</span><select class="entrada" id="${id}"><option value="">Todos</option>${itens.map((x) => `<option value="${x.id}" ${String(x.id) === String(val) ? 'selected' : ''}>${h(x.nome)}</option>`).join('')}</select></label>`;
  c.innerHTML = `
    <div class="filtros-rel">
      <div class="presets">${[['Hoje', 0], ['7 dias', -6], ['30 dias', -29], ['90 dias', -89]].map(([t, d]) => `<button class="btn p" data-preset="${d}">${t}</button>`).join('')}</div>
      <label class="campo"><span>De</span><input type="date" class="entrada" id="r-de" value="${E.rel.de}"></label>
      <label class="campo"><span>Até</span><input type="date" class="entrada" id="r-ate" value="${E.rel.ate}"></label>
      ${sel('r-setor', 'Setor', meusSetores(), E.rel.setor)}
      ${sel('r-atendente', 'Atendente', E.equipe, E.rel.atendente)}
      ${sel('r-conexao', 'Conexão', E.conexoes, E.rel.conexao)}
      <button class="btn" id="r-exportar" style="margin-left:auto">${ic('baixar')} Exportar CSV</button>
    </div>
    <div id="r-corpo"><div class="spinner" style="margin:40px auto"></div></div>`;
  const ler = () => { E.rel = { de: $('#r-de').value, ate: $('#r-ate').value, setor: $('#r-setor').value, atendente: $('#r-atendente').value, conexao: $('#r-conexao').value }; };
  $$('#r-de, #r-ate, #r-setor, #r-atendente, #r-conexao').forEach((x) => x.addEventListener('change', () => { ler(); carregarRelatorio(); }));
  $$('[data-preset]').forEach((b) => b.onclick = () => { $('#r-de').value = hojeISO(Number(b.dataset.preset)); $('#r-ate').value = hojeISO(); ler(); carregarRelatorio(); });
  $('#r-exportar').onclick = () => { ler(); location.href = `/api/relatorios/exportar?${new URLSearchParams(E.rel)}`; };
  carregarRelatorio();
}

async function carregarRelatorio() {
  const el = $('#r-corpo');
  try {
    const r = await api(`/relatorios?${new URLSearchParams(E.rel)}`);
    const s = r.resumo;
    el.innerHTML = `
      <div class="kpis">
        <div class="kpi destaque"><div class="rot">Atendimentos</div><div class="val">${s.total}</div><div class="det">${s.contatos} contatos · ${s.finalizados} finalizados</div></div>
        <div class="kpi"><div class="rot">Espera na fila (TME)</div><div class="val">${duracao(s.tme)}</div><div class="det">até uma pessoa assumir</div></div>
        <div class="kpi"><div class="rot">1ª resposta</div><div class="val">${duracao(s.tpr)}</div><div class="det">de uma pessoa da equipe</div></div>
        <div class="kpi"><div class="rot">Duração (TMA)</div><div class="val">${duracao(s.tma)}</div><div class="det">de assumir a finalizar</div></div>
        <div class="kpi"><div class="rot">${ic('ia', 'width="15" height="15" style="color:var(--ia)"')} Resolvidos pela IA</div><div class="val">${pct(s.taxa_ia)}</div><div class="det">${s.resolvidos_ia} sem precisar de pessoa</div></div>
        <div class="kpi"><div class="rot">${ic('estrela', 'width="15" height="15" style="color:var(--warn)"')} Satisfação</div><div class="val">${s.csat ? s.csat.toFixed(1).replace('.', ',') : '—'}</div><div class="det">${s.avaliados ? `${pct(s.taxa_satisfacao)} notas 4-5 · ${s.avaliados} avaliações` : 'sem avaliações'}</div></div>
      </div>
      <div class="cartao" style="margin-bottom:16px"><div class="cab"><h3>Atendimentos por dia</h3></div><div class="corpo">
        <div class="legenda"><span><i style="background:var(--serie-1)"></i>Com pessoa da equipe</span><span><i style="background:var(--serie-2)"></i>Resolvidos pela IA</span></div>
        <div class="grafico">${graficoDias(r.porDia)}</div></div></div>
      <div class="grade-2">
        <div class="cartao"><div class="cab"><h3>Por setor</h3></div><div class="corpo">${r.porSetor.length ? barrasH(r.porSetor, 'total', (v) => v, (l) => `TME ${duracao(l.tme)} · TMA ${duracao(l.tma)}${l.csat ? ` · nota ${l.csat.toFixed(1)}` : ''}`) : '<div class="vazio">Sem dados.</div>'}</div></div>
        <div class="cartao"><div class="cab"><h3>Horários de pico</h3></div><div class="corpo">${mapaCalor(r.mapaCalor)}</div></div>
      </div>
      <div class="grade-2">
        <div class="cartao"><div class="cab"><h3>Notas dos clientes</h3></div><div class="corpo">${barrasH([5, 4, 3, 2, 1].map((n) => ({ nome: `${n} ★`, total: r.notas.find((x) => x.nota === n)?.total || 0 })), 'total', (v) => v)}</div></div>
        <div class="cartao"><div class="cab"><h3>Por conexão</h3></div><div class="corpo">${r.porConexao.length ? barrasH(r.porConexao, 'total', (v) => v) : '<div class="vazio">Sem dados.</div>'}</div></div>
      </div>
      <div class="cartao"><div class="cab"><h3>Desempenho por atendente</h3></div><div class="corpo" style="overflow:auto">
        ${r.porAtendente.length ? `<table class="tabela"><thead><tr><th>Atendente</th><th class="num">Atendimentos</th><th class="num">Finalizados</th><th class="num">Espera (TME)</th><th class="num">Duração (TMA)</th><th class="num">Nota</th><th class="num">Avaliações</th></tr></thead><tbody>
        ${r.porAtendente.map((l) => `<tr><td><div style="display:flex;gap:10px;align-items:center">${avatar(l.nome, 'p', fotoDe(l.id, l.nome))}${h(l.nome)}</div></td><td class="num">${l.total}</td><td class="num">${l.finalizados}</td><td class="num">${duracao(l.tme)}</td><td class="num">${duracao(l.tma)}</td><td class="num">${l.csat ? l.csat.toFixed(1).replace('.', ',') : '—'}</td><td class="num">${l.avaliados}</td></tr>`).join('')}
        </tbody></table>` : '<div class="vazio">Sem dados.</div>'}
      </div></div>`;
  } catch (e) { falhou(e); el.innerHTML = ''; }
}

// barras horizontais (uma série): nome, trilho, valor
function barrasH(linhas, campo, fmt, extra) {
  const max = Math.max(1, ...linhas.map((l) => l[campo] || 0));
  return `<div class="barras-h">${linhas.map((l) => {
    const v = l[campo] || 0;
    const dica = `<b>${h(l.nome)}</b>: ${fmt(v)}${extra ? `<br>${h(extra(l))}` : ''}`;
    return `<div class="linha" data-dica="${h(dica)}"><span>${l.cor ? `<span class="cor-ponto" style="background:${h(l.cor)};margin-right:6px"></span>` : ''}${h(l.nome)}</span><div class="trilho"><div class="enche${v ? '' : ' zero'}" style="width:${(v / max) * 100}%"></div></div><span class="valor">${fmt(v)}</span></div>`;
  }).join('')}</div>`;
}

// colunas empilhadas por dia: pessoa (azul, embaixo) + IA (laranja, em cima), 2px de vão
function graficoDias(dias) {
  const W = 900; const H = 220; const esq = 34; const base = H - 24; const topo = 10;
  const max = Math.max(4, ...dias.map((d) => d.total));
  const passo = Math.pow(10, Math.floor(Math.log10(max))) * (max / Math.pow(10, Math.floor(Math.log10(max))) > 5 ? 2 : 1);
  const teto = Math.ceil(max / passo) * passo;
  const y = (v) => base - (v / teto) * (base - topo);
  const larg = (W - esq) / Math.max(1, dias.length);
  const bw = Math.max(2, Math.min(28, larg * 0.62));
  let grade = '';
  for (let v = 0; v <= teto; v += passo) grade += `<line class="${v === 0 ? 'base-l' : 'grade-l'}" x1="${esq}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  const cada = Math.ceil(dias.length / 10);
  let barras = '';
  dias.forEach((d, i) => {
    const x = esq + i * larg + (larg - bw) / 2;
    const pessoa = d.total - d.ia;
    const [, mm, dd] = d.dia.split('-');
    const dica = h(`<b>${dd}/${mm}</b><br>${d.total} atendimentos<br>${pessoa} com pessoa · ${d.ia} pela IA`);
    const yP = y(pessoa);
    const yT = y(d.total);
    if (pessoa > 0) barras += `<path d="${colunaArredondada(x, yP, bw, base - yP, d.ia > 0 ? 0 : 4)}" fill="var(--serie-1)"/>`;
    if (d.ia > 0) barras += `<path d="${colunaArredondada(x, yT, bw, Math.max(1, yP - yT - (pessoa > 0 ? 2 : 0)), 4)}" fill="var(--serie-2)"/>`;
    barras += `<rect x="${esq + i * larg}" y="${topo}" width="${larg}" height="${base - topo}" fill="transparent" data-dica="${dica}"/>`;
    if (i % cada === 0) barras += `<text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle">${dd}/${mm}</text>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Atendimentos por dia">${grade}${barras}</svg>`;
}
function colunaArredondada(x, y, w, hgt, r) {
  if (hgt <= 0) return '';
  r = Math.min(r, w / 2, hgt);
  return `M${x},${y + hgt}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + hgt}Z`;
}

function mapaCalor(celulas) {
  const dias = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'];
  const mapa = new Map(celulas.map((c) => [`${c.dow}-${c.hora}`, c.total]));
  const max = Math.max(1, ...celulas.map((c) => c.total));
  const nivel = (v) => (v ? Math.min(6, 1 + Math.floor((v / max) * 5.999)) : 0);
  let html = '<div class="calor"><span></span>';
  for (let hr = 0; hr < 24; hr++) html += `<span class="h">${hr % 3 === 0 ? hr : ''}</span>`;
  for (const dow of [1, 2, 3, 4, 5, 6, 0]) {
    html += `<span class="d">${dias[dow]}</span>`;
    for (let hr = 0; hr < 24; hr++) {
      const v = mapa.get(`${dow}-${hr}`) || 0;
      html += `<span class="c" style="background:var(--seq-${nivel(v)})" data-dica="${h(`<b>${dias[dow]} ${hr}h</b>: ${v} atendimento${v === 1 ? '' : 's'}`)}"></span>`;
    }
  }
  html += '</div><div class="escala">menos ' + [0, 1, 2, 3, 4, 5, 6].map((n) => `<i style="background:var(--seq-${n})"></i>`).join('') + ` mais (máx. ${max})</div>`;
  return html;
}

// ------------------------------------------------------------------ configurações
const ABAS_CONFIG = [['conexoes', 'Conexões'], ['setores', 'Setores'], ['equipe', 'Equipe'], ['ia', 'Assistente de IA'], ['mensagens', 'Mensagens automáticas'], ['horario', 'Horário'], ['respostas', 'Respostas rápidas'], ['marca', 'Identidade visual']];

async function telaConfig(aba) {
  definirTitulo('Ajustes');
  const c = $('#conteudo');
  c.innerHTML = `<div class="abas">${ABAS_CONFIG.filter(([k]) => ehGestor() || k === 'conexoes').map(([k, t]) => `<a class="aba ${k === aba ? 'ativa' : ''}" href="#/config/${k}" style="text-decoration:none">${t}</a>`).join('')}</div><div id="cfg"></div>`;
  await carregarCadastros().catch(falhou);
  ({ conexoes: cfgConexoes, setores: cfgSetores, equipe: cfgEquipe, ia: cfgIA, mensagens: cfgMensagens, horario: cfgHorario, respostas: cfgRespostas, marca: cfgMarca }[aba] || cfgConexoes)();
}

function cfgConexoes() {
  $('#cfg').innerHTML = `<div style="display:flex;align-items:center;margin-bottom:14px"><p style="margin:0;color:var(--text-2)">Cada conexão é um número de WhatsApp. Conecte quantos números quiser e escolha o setor que recebe as conversas de cada um.</p>
    ${ehGestor() ? `<button class="btn primario" id="nova-conexao" style="margin-left:auto">${ic('mais')} Nova conexão</button>` : ''}</div><div class="conexoes" id="lista-conexoes"></div>`;
  $('#nova-conexao')?.addEventListener('click', () => editarConexao());
  desenharConexoes();
}

const eventosAbertos = new Set(); // históricos abertos: a tela redesenha a cada QR Code
function desenharConexoes() {
  const el = $('#lista-conexoes');
  if (!el) return;
  const txt = { conectado: 'Conectado', qr: 'Aguardando leitura do QR Code', conectando: 'Conectando…', desconectado: 'Desconectado' };
  el.innerHTML = E.conexoes.length ? E.conexoes.map((x) => `
    <div class="cartao conexao"><div class="corpo">
      <div class="topo-c"><div class="icone-wa">${ic('wa', 'width="24" height="24"')}</div>
        <div style="flex:1;min-width:0"><b style="font-size:15px">${h(x.nome)}</b><div class="status ${x.status}"><i></i>${txt[x.status] || x.status}</div></div>
        ${ehGestor() ? `<button class="btn fantasma p" data-editar-con="${x.id}">Editar</button>` : ''}</div>
      <dl class="dados" style="margin-top:12px"><dt>Número</dt><dd>${x.numero ? h(telefoneBonito(x.numero)) : '—'}</dd><dt>Setor padrão</dt><dd>${h(x.setor_nome || 'Nenhum (a IA faz a triagem)')}</dd><dt>Assistente de IA</dt><dd>${x.ia_ativa ? 'Ligada' : 'Desligada nesta conexão'}</dd><dt>Grupos</dt><dd>${x.grupos ? 'Recebe (sem IA)' : 'Não recebe'}</dd><dt>Histórico do celular</dt><dd>${x.historico_em ? `Importado em ${new Date(x.historico_em).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })} · ${x.historico_conversas || 0} conversas · ${x.historico_mensagens || 0} mensagens` : 'Não importado'}</dd></dl>
      ${x.status === 'conectando' && !x.erro ? '<div class="ajuda" style="margin-top:10px">Conectando ao WhatsApp. Deixe o celular aberto e com internet.</div>' : ''}
      ${x.erro && x.status !== 'conectado' ? `<div class="ajuda" style="margin-top:10px">${h(x.erro)}</div>` : ''}
      ${x.status === 'qr' && x.qr ? `<div class="qr-box"><img src="${h(x.qr)}" alt="QR Code"></div><ol class="passos"><li>Abra o WhatsApp no celular deste número</li><li>Toque em <b>Dispositivos conectados › Conectar dispositivo</b></li><li>Aponte a câmera para o código. Ele muda sozinho: leia sempre o que está na tela</li></ol>` : ''}
      ${x.eventos?.length ? `<details class="eventos-con" data-eventos="${x.id}" ${eventosAbertos.has(x.id) ? 'open' : ''}><summary>Histórico da conexão</summary><ul>${x.eventos.map((v) => `<li><time>${new Date(v.em).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}</time> ${h(v.texto)}${v.vezes > 1 ? ` · ${v.vezes} vezes` : ''}</li>`).join('')}</ul></details>` : ''}
      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:14px">
        ${!pode('conexoes') ? '' : x.status === 'conectado' ? `<button class="btn perigo" data-desc="${x.id}">Desconectar</button><button class="btn" data-hist="${x.id}">Importar conversas (30 dias)</button>` : `<button class="btn primario" data-con="${x.id}" ${x.status === 'conectando' ? 'disabled' : ''}>${x.status === 'qr' ? 'Gerar novo QR Code' : 'Conectar'}</button>`}
      </div></div></div>`).join('') : `<div class="cartao"><div class="vazio">${ic('wa')}<div>Nenhuma conexão ainda. Clique em <b>Nova conexão</b> e leia o QR Code com o celular.</div></div></div>`;
  $$('[data-eventos]', el).forEach((d) => d.addEventListener('toggle', () => eventosAbertos[d.open ? 'add' : 'delete'](Number(d.dataset.eventos))));
  $$('[data-con]', el).forEach((b) => b.onclick = async () => { b.disabled = true; try { const st = await api(`/conexoes/${b.dataset.con}/conectar`, { method: 'POST' }); aoMudarConexao({ id: Number(b.dataset.con), ...st }); } catch (e) { falhou(e); b.disabled = false; } });
  $$('[data-desc]', el).forEach((b) => b.onclick = async () => {
    if (!await confirmar('Desconectar WhatsApp', 'O número sai do sistema e será preciso ler o QR Code de novo para voltar.', 'Desconectar', true)) return;
    try { await api(`/conexoes/${b.dataset.desc}/desconectar`, { method: 'POST' }); await carregarCadastros(); desenharConexoes(); } catch (e) { falhou(e); }
  });
  $$('[data-editar-con]', el).forEach((b) => b.onclick = () => editarConexao(E.conexoes.find((x) => String(x.id) === b.dataset.editarCon)));
  $$('[data-hist]', el).forEach((b) => b.onclick = async () => {
    const ok = await confirmar('Importar conversas do celular',
      'O WhatsApp só manda as conversas antigas quando o QR Code é lido. A conexão vai desconectar e aparece um QR Code novo: leia com o celular deste número (Dispositivos conectados › Conectar dispositivo). O sistema guarda as conversas dos últimos 30 dias como atendimentos já finalizados: aparecem no histórico do cliente e em Finalizados, sem ir para a fila, sem a IA responder e sem mandar nada ao cliente. Enquanto não ler o QR Code, o número fica fora do sistema. Faça de preferência fora do horário de atendimento.',
      'Desconectar e gerar QR Code');
    if (!ok) return;
    try {
      await api(`/conexoes/${b.dataset.hist}/desconectar`, { method: 'POST' });
      const st = await api(`/conexoes/${b.dataset.hist}/conectar`, { method: 'POST' });
      aoMudarConexao({ id: Number(b.dataset.hist), ...st });
      toast('Leia o QR Code com o celular. As conversas chegam alguns minutos depois de conectar.');
    } catch (e) { falhou(e); }
  });
}

function editarConexao(x = null) {
  modal({
    titulo: x ? 'Editar conexão' : 'Nova conexão de WhatsApp',
    corpo: `<label class="campo"><span>Nome</span><input class="entrada" id="x-nome" value="${h(x?.nome || '')}" placeholder="Ex.: Fiscal, Departamento Pessoal, Geral"></label>
      <label class="campo"><span>Setor padrão</span><select class="entrada" id="x-setor"><option value="">Nenhum - a IA faz a triagem</option>${E.setores.map((s) => `<option value="${s.id}" ${s.id === x?.setor_id ? 'selected' : ''}>${h(s.nome)}</option>`).join('')}</select><small>As conversas deste número começam neste setor.</small></label>
      <label class="linha-chave" style="border:0;padding:4px 0"><span class="chave"><input type="checkbox" id="x-ia" ${x ? (x.ia_ativa ? 'checked' : '') : 'checked'}><span></span></span><span class="txt"><b>Assistente de IA nesta conexão</b><p>Desligado, as conversas vão direto para a fila.</p></span></label>
      <label class="linha-chave" style="border:0;padding:4px 0" id="x-bv-linha" ${x ? (x.ia_ativa ? 'hidden' : '') : 'hidden'}><span class="chave"><input type="checkbox" id="x-bv" ${x?.boas_vindas === false ? '' : 'checked'}><span></span></span><span class="txt"><b>Enviar mensagem automática com o protocolo</b><p>Quando o cliente chama, recebe "Recebemos sua mensagem... Seu protocolo é...". Desligado, o cliente não recebe nada até o atendente responder. O texto fica em Ajustes › Mensagens automáticas.</p></span></label>
      <label class="linha-chave" style="border:0;padding:4px 0"><span class="chave"><input type="checkbox" id="x-ah" ${x?.aviso_horario === false ? '' : 'checked'}><span></span></span><span class="txt"><b>Enviar aviso de fora do horário</b><p>Fora do expediente ou no almoço, o cliente recebe o aviso com o horário de atendimento. Desligado, não recebe; a conversa entra na fila normalmente. O horário e o texto ficam em Ajustes › Horário e Mensagens automáticas.</p></span></label>
      <label class="linha-chave" style="border:0;padding:4px 0"><span class="chave"><input type="checkbox" id="x-grupos" ${x?.grupos ? 'checked' : ''}><span></span></span><span class="txt"><b>Receber mensagens de grupos</b><p>As conversas dos grupos em que este número participa entram na fila e podem ser respondidas por aqui. A assistente de IA não participa dos grupos.</p></span></label>`,
    pe: `${x ? '<button class="btn perigo" id="x-del" style="margin-right:auto">Excluir</button>' : ''}<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="x-ok">${x ? 'Salvar' : 'Criar e conectar'}</button>`,
    aoAbrir: (el, fechar) => {
      $('#x-ia', el).addEventListener('change', (e) => { $('#x-bv-linha', el).hidden = e.target.checked; });
      $('#x-ok', el).onclick = async () => {
        try {
          const body = { nome: $('#x-nome', el).value, setorId: $('#x-setor', el).value, iaAtiva: $('#x-ia', el).checked, grupos: $('#x-grupos', el).checked, boasVindas: $('#x-bv', el).checked, avisoHorario: $('#x-ah', el).checked };
          const r = await api(x ? `/conexoes/${x.id}` : '/conexoes', { method: x ? 'PUT' : 'POST', body });
          fechar();
          if (!x) await api(`/conexoes/${r.id}/conectar`, { method: 'POST' });
          await carregarCadastros(); desenharConexoes();
        } catch (e) { falhou(e); }
      };
      $('#x-del', el)?.addEventListener('click', async () => {
        if (!await confirmar('Excluir conexão', `A conexão "${x.nome}" será desconectada e excluída. O histórico dos atendimentos continua.`, 'Excluir', true)) return;
        try { await api(`/conexoes/${x.id}`, { method: 'DELETE' }); fechar(); await carregarCadastros(); desenharConexoes(); } catch (e) { falhou(e); }
      });
    },
  });
}

function cfgSetores() {
  $('#cfg').innerHTML = `<div style="display:flex;align-items:center;margin-bottom:14px"><p style="margin:0;color:var(--text-2)">Setores organizam as filas (ex.: Fiscal, Pessoal, Contábil, Societário, Financeiro). As <b>palavras-chave</b> dizem à IA para qual setor mandar cada assunto; a <b>base de conhecimento</b> é o que ela usa para responder dúvidas.</p>
    <button class="btn primario" id="novo-setor" style="margin-left:auto">${ic('mais')} Novo setor</button></div>
    <div class="cartao"><div class="corpo">${E.setores.length ? `<table class="tabela"><thead><tr><th>Setor</th><th>Palavras-chave</th><th>Base de conhecimento</th><th>Situação</th><th></th></tr></thead><tbody>
    ${E.setores.map((s) => `<tr><td><span class="cor-ponto" style="background:${h(s.cor)}"></span> <b>${h(s.nome)}</b></td><td style="max-width:380px">${String(s.descricao || '').trim() ? `<span class="palavras-resumo" title="${h(s.descricao)}">${h(String(s.descricao).replace(/\s*\n+\s*/g, ', '))}</span>` : '<span style="color:var(--text-3)">nenhuma — a IA só tem o nome do setor</span>'}</td><td>${s.conhecimento ? `${s.conhecimento.length.toLocaleString('pt-BR')} caracteres` : '<span style="color:var(--text-3)">vazia</span>'}</td><td>${s.ativo ? 'Ativo' : 'Inativo'}</td><td><button class="btn p" data-setor="${s.id}">Editar</button></td></tr>`).join('')}
    </tbody></table>` : '<div class="vazio">Nenhum setor ainda.</div>'}</div></div>
    <div class="cartao"><div class="cab"><h3>Testar uma pergunta</h3></div><div class="corpo">
      <p style="margin:0 0 10px;color:var(--text-2)">Pergunte como se fosse um cliente. Nada é enviado no WhatsApp.</p>
      <form id="testar-pergunta" style="display:flex;gap:10px"><input class="entrada" id="tp-texto" placeholder="Ex.: qual o valor do salário mínimo?" style="flex:1;min-width:0"><button class="btn primario">Perguntar</button></form>
      <div id="tp-saida" style="margin-top:12px"></div></div></div>`;
  $('#novo-setor').onclick = () => editarSetor();
  const avisoDuvidas = '<p style="margin:0 0 10px;color:var(--danger, #dc2626)"><b>"Responder dúvidas" está desligado</b> em Ajustes › Assistente de IA: a IA não usa a base de conhecimento, só encaminha para a equipe.</p>';
  api('/config').then((c) => { if (c.ia_responder !== 'true' && $('#testar-pergunta')) $('#testar-pergunta').insertAdjacentHTML('beforebegin', avisoDuvidas); }).catch(() => {});
  $('#testar-pergunta').onsubmit = async (e) => {
    e.preventDefault();
    const pergunta = $('#tp-texto').value.trim();
    if (!pergunta) return;
    const b = $('button', e.target); b.disabled = true;
    const saida = $('#tp-saida'); saida.textContent = 'Perguntando…';
    try {
      const t = await api('/config/testar-pergunta', { method: 'POST', body: { pergunta } });
      saida.innerHTML = `<div style="white-space:pre-wrap;overflow-wrap:anywhere"><b>Resposta:</b> ${h(t.resposta)}</div>
        ${t.transferiu ? `<p style="margin:8px 0 0"><b>Transferiu</b> ${t.setor ? `para o setor ${h(t.setor)}` : 'para a fila, sem setor'}</p>` : ''}
        <p style="margin:8px 0 0;color:var(--text-2)"><b>Encontrado na base:</b> ${!t.responder ? 'a base não foi usada ("Responder dúvidas" está desligado)' : t.trechos.length ? t.trechos.map((x) => `${h(x.setor)}: "${h(x.texto)}"`).join(' · ') : 'nenhuma linha fala deste assunto'}</p>
        <small style="color:var(--text-3)">Modelo: ${h(t.modelo)}</small>`;
    } catch (err) { saida.textContent = ''; falhou(err); }
    b.disabled = false;
  };
  $$('[data-setor]').forEach((b) => b.onclick = () => editarSetor(E.setores.find((s) => String(s.id) === b.dataset.setor)));
}

function editarSetor(s = null) {
  modal({
    titulo: s ? `Setor ${s.nome}` : 'Novo setor', largo: true,
    corpo: `<div class="grade-form"><label class="campo"><span>Nome</span><input class="entrada" id="s-nome" value="${h(s?.nome || '')}"></label>
      <label class="campo"><span>Cor</span><input type="color" class="entrada" id="s-cor" value="${h(s?.cor || '#2563eb')}" style="padding:4px"></label>
      <label class="campo"><span>Ordem</span><input type="number" class="entrada" id="s-ordem" value="${s?.ordem || 0}"></label></div>
      <label class="campo"><span>Palavras-chave e assuntos (a IA usa para mandar o cliente para este setor)</span><textarea class="entrada" id="s-desc" rows="4" placeholder="Separe por vírgula ou uma por linha. Ex.: processos, abertura de empresa, constituição, contrato social, alteração contratual, entrada ou saída de sócio, baixa de empresa, CNPJ, Junta Comercial, alvará">${h(s?.descricao || '')}</textarea>
        <small style="color:var(--text-3)">Use as palavras que o cliente costuma escrever ("abrir empresa", "tirar sócio"), não só os termos técnicos. Evite repetir a mesma palavra em dois setores.</small></label>
      <label class="campo"><span>Base de conhecimento</span><textarea class="entrada" id="s-con" rows="10" placeholder="Perguntas frequentes, prazos, documentos necessários, horários... A IA só responde o que estiver aqui.">${h(s?.conhecimento || '')}</textarea></label>
      ${s ? `<label class="linha-chave" style="border:0;padding:4px 0"><span class="chave"><input type="checkbox" id="s-ativo" ${s.ativo ? 'checked' : ''}><span></span></span><span class="txt"><b>Setor ativo</b></span></label>` : ''}`,
    pe: `${s ? '<button class="btn perigo" id="s-del" style="margin-right:auto">Excluir</button>' : ''}<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="s-ok">Salvar</button>`,
    aoAbrir: (el, fechar) => {
      $('#s-ok', el).onclick = async () => {
        try {
          const body = { nome: $('#s-nome', el).value, cor: $('#s-cor', el).value, ordem: $('#s-ordem', el).value, descricao: $('#s-desc', el).value, conhecimento: $('#s-con', el).value, ativo: s ? $('#s-ativo', el).checked : true };
          await api(s ? `/setores/${s.id}` : '/setores', { method: s ? 'PUT' : 'POST', body });
          fechar(); await carregarCadastros(); cfgSetores(); toast('Setor salvo.');
        } catch (e) { falhou(e); }
      };
      $('#s-del', el)?.addEventListener('click', async () => {
        if (!await confirmar('Excluir setor', 'Os atendimentos deste setor ficam sem setor.', 'Excluir', true)) return;
        try { await api(`/setores/${s.id}`, { method: 'DELETE' }); fechar(); await carregarCadastros(); cfgSetores(); } catch (e) { falhou(e); }
      });
    },
  });
}

function cfgEquipe() {
  const nomeSetores = (ids) => (ids.length ? ids.map((id) => h(E.setores.find((s) => s.id === id)?.nome || '')).join(', ') : '<span style="color:var(--text-3)">Todos os setores</span>');
  const situacao = (u) => {
    if (u.repetido_de && !u.ultimo_acesso) return `<span class="etiqueta alta" title="O login não diferencia maiúsculas: este cadastro é a mesma pessoa de ${h(u.repetido_de)}">Repetido de ${h(u.repetido_de)} · exclua</span>`;
    if (!u.ativo) return '<span class="etiqueta">Desativado</span>';
    return u.ultimo_acesso ? new Date(u.ultimo_acesso).toLocaleDateString('pt-BR') : '<span class="etiqueta fila">Aguardando 1º acesso</span>';
  };
  const variasConexoes = E.conexoes.length > 1;
  const nomeConexoes = (u) => {
    const ids = (u.conexoes || []).map(Number);
    const lista = ids.length ? ids.map((id) => h(E.conexoes.find((c) => c.id === id)?.nome || '')).filter(Boolean).join(', ') : '<span style="color:var(--text-3)">Todas as conexões</span>';
    const padrao = E.conexoes.find((c) => c.id === Number(u.conexao_padrao));
    return `${lista}${padrao ? `<div style="font-size:12px;color:var(--text-3)">Padrão: ${h(padrao.nome)}</div>` : ''}`;
  };
  $('#cfg').innerHTML = `<div style="display:flex;align-items:flex-start;gap:14px;margin-bottom:14px;flex-wrap:wrap">
      <div class="ajuda" style="flex:1;min-width:260px;margin:0">Cada pessoa aparece <b>uma vez</b>, pelo usuário do Hub (maiúsculas e minúsculas não importam). Quem já entrou pelo card aparece sozinho: para mudar papel ou setores, use <b>Editar</b>. Use <b>Nova pessoa</b> só para quem ainda não entrou. No primeiro acesso, administrador do escritório no Hub entra como gestor; depois vale o que estiver aqui. Quem tem setores marcados (atendente ou gestor) <b>só vê os atendimentos desses setores</b>, também nos relatórios; os outros setores ficam ocultos. Sem setor marcado, vê todos.</div>
      <button class="btn primario" id="nova-pessoa">${ic('mais')} Nova pessoa</button></div>
    <div class="cartao"><div class="corpo" style="overflow:auto"><table class="tabela"><thead><tr><th>Pessoa</th><th>Papel</th><th>Setores</th>${variasConexoes ? '<th>Conexões</th>' : ''}<th>WhatsApp para avisos</th><th>Situação</th><th></th></tr></thead><tbody>
    ${E.equipe.map((u) => `<tr style="${u.ativo ? '' : 'opacity:.5'}"><td><div style="display:flex;gap:10px;align-items:center">${avatar(u.nome, 'p', u.foto)}<div><b>${h(u.nome)}</b><div style="font-size:12px;color:var(--text-3)">Hub: ${h(u.login)}</div></div></div></td>
      <td>${u.papel === 'gestor' ? 'Gestor' : 'Atendente'}</td><td>${nomeSetores(u.setores)}</td>${variasConexoes ? `<td>${nomeConexoes(u)}</td>` : ''}
      <td>${u.whatsapp ? h(telefoneBonito(u.whatsapp)) : '<span style="color:var(--text-3)">Sem aviso</span>'}</td><td>${situacao(u)}</td>
      <td><button class="btn p" data-u="${u.id}">Editar</button></td></tr>`).join('') || '<tr><td colspan="6"><div class="vazio">Ninguém na equipe ainda.</div></td></tr>'}</tbody></table></div></div>`;
  $('#nova-pessoa').onclick = () => editarPessoa();
  $$('[data-u]').forEach((b) => b.onclick = () => editarPessoa(E.equipe.find((x) => String(x.id) === b.dataset.u)));
}

function editarPessoa(u = null) {
  const setores = u?.setores || [];
  const cat = E.eu.catalogoPermissoes;
  const padraoDo = (papel, temSetores) => ({ ...cat.padrao[papel === 'gestor' ? 'gestor' : 'atendente'], ...(temSetores ? { ver_sem_setor: false } : {}) });
  const inicial = u?.permissoes || padraoDo('atendente', false);
  modal({
    titulo: u ? u.nome : 'Nova pessoa na equipe',
    largo: true,
    corpo: `<div class="abas" style="margin:-6px 0 14px"><button type="button" class="aba ativa" data-aba-p="geral">Geral</button><button type="button" class="aba" data-aba-p="perm">Permissões</button></div>
      <div data-painel="geral">
      ${u ? blocoFoto(u) : ''}
      <div class="grade-form">
        <label class="campo"><span>Usuário do Hub</span><input class="entrada" id="u-login" value="${h(u?.login || '')}" ${u ? 'disabled' : ''} placeholder="o mesmo login usado no Hub" autocomplete="off">${u ? '' : '<small>O mesmo login usado no Hub (maiúsculas e minúsculas não importam). Se a pessoa já aparece na lista, use Editar.</small>'}</label>
        <label class="campo"><span>Nome</span><input class="entrada" id="u-nome" value="${h(u?.nome || '')}"></label>
      </div>
      <label class="campo"><span>Papel</span><select class="entrada" id="u-papel"><option value="atendente">Atendente</option><option value="gestor" ${u?.papel === 'gestor' ? 'selected' : ''}>Gestor (Ajustes e Relatórios)</option></select></label>
      <div class="campo"><span>Setores que atende</span><div class="chips">${E.setores.map((s) => `<label class="chip-sel"><input type="checkbox" value="${s.id}" ${setores.includes(s.id) ? 'checked' : ''}>${h(s.nome)}</label>`).join('') || '<small>Cadastre setores primeiro.</small>'}</div><small>Marcando setores, a pessoa só vê os atendimentos deles (e os que estiverem com ela). Nenhum marcado = vê todos.</small></div>
      ${E.conexoes.length > 1 ? `<div class="bloco-conexoes">
        <label class="campo"><span>Conexão padrão</span><select class="entrada" id="u-con-padrao"><option value="">Nenhuma (escolhe na hora)</option>${E.conexoes.map((c) => `<option value="${c.id}" ${Number(u?.conexao_padrao) === c.id ? 'selected' : ''}>${h(c.nome)}</option>`).join('')}</select><small>Já vem escolhida quando a pessoa inicia uma conversa nova.</small></label>
        <label class="campo"><span>Conexões que pode ver</span><select class="entrada" id="u-con-modo"><option value="todas">Todas as conexões</option><option value="algumas" ${(u?.conexoes || []).length ? 'selected' : ''}>Somente as selecionadas</option></select>
          <div class="chips" id="u-conexoes" style="margin-top:8px" ${(u?.conexoes || []).length ? '' : 'hidden'}>${E.conexoes.map((c) => `<label class="chip-sel"><input type="checkbox" value="${c.id}" ${(u?.conexoes || []).map(Number).includes(c.id) ? 'checked' : ''}>${h(c.nome)}</label>`).join('')}</div>
          <small>Limita os atendimentos e o histórico que a pessoa enxerga. Vale junto com os setores: ela precisa ter acesso pelo setor <b>e</b> pela conexão.</small></label>
      </div>` : ''}
      <label class="campo"><span>WhatsApp para avisos</span><input class="entrada" id="u-wa" value="${h(u?.whatsapp || '')}" placeholder="62999999999"><small>Recebe aviso quando chega cliente na fila do setor, ou quando o cliente pede para falar com ela.</small></label>
      ${u ? `<label class="linha-chave" style="border:0;padding:4px 0"><span class="chave"><input type="checkbox" id="u-ativo" ${u.ativo ? 'checked' : ''}><span></span></span><span class="txt"><b>Acesso ativo</b></span></label>` : ''}
      </div>
      <div data-painel="perm" hidden>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:6px"><p style="margin:0;color:var(--text-2);flex:1;min-width:220px">O que esta pessoa pode ver e fazer. Ajustes (setores, equipe, IA) é sempre só do gestor.</p><button type="button" class="btn p" id="u-padrao">Voltar ao padrão do papel</button></div>
        <div class="ajuda" id="u-aviso-setor" style="margin:0 0 6px" hidden>Nenhum setor marcado na aba <b>Geral</b>: esta pessoa vê as conversas de <b>todos</b> os departamentos. Marque o setor dela para limitar.</div>
        <div class="grade-perm">${cat.lista.map(([k, t, d]) => `<label class="linha-chave"><span class="chave"><input type="checkbox" data-perm="${k}"><span></span></span><span class="txt"><b>${h(t)}</b><p>${h(d)}</p></span></label>`).join('')}</div>
      </div>`,
    pe: `${u && !u.ultimo_acesso ? '<button class="btn perigo" id="u-del" style="margin-right:auto">Excluir</button>' : ''}<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="u-ok">${u ? 'Salvar' : 'Cadastrar'}</button>`,
    aoAbrir: (el, fechar) => {
      const marcar = (p) => $$('[data-perm]', el).forEach((i) => { i.checked = !!p[i.dataset.perm]; });
      if (u) ligarFoto(el, u, () => cfgEquipe());
      const temSetores = () => $$('[data-painel="geral"] > .campo .chip-sel input:checked', el).length > 0;
      const modo = $('#u-con-modo', el);
      if (modo) modo.onchange = () => { $('#u-conexoes', el).hidden = modo.value !== 'algumas'; };
      marcar(inicial);
      $$('[data-aba-p]', el).forEach((b) => b.onclick = () => {
        $$('[data-aba-p]', el).forEach((x) => x.classList.toggle('ativa', x === b));
        $$('[data-painel]', el).forEach((p) => { p.hidden = p.dataset.painel !== b.dataset.abaP; });
        $('#u-aviso-setor', el).hidden = temSetores();
      });
      $('#u-padrao', el).onclick = () => { marcar(padraoDo($('#u-papel', el).value, temSetores())); toast('Permissões no padrão do papel. Salve para gravar.'); };
      // pessoa nova: as permissões acompanham o papel e os setores escolhidos
      if (!u) {
        const seguir = () => marcar(padraoDo($('#u-papel', el).value, temSetores()));
        $('#u-papel', el).addEventListener('change', seguir);
        $$('[data-painel="geral"] > .campo .chip-sel input', el).forEach((i) => i.addEventListener('change', seguir));
      }
      $('#u-ok', el).onclick = async () => {
        const permissoes = {};
        $$('[data-perm]', el).forEach((i) => { permissoes[i.dataset.perm] = i.checked; });
        const body = {
          nome: $('#u-nome', el).value, papel: $('#u-papel', el).value,
          setores: $$('[data-painel="geral"] > .campo .chip-sel input:checked', el).map((i) => Number(i.value)), whatsapp: $('#u-wa', el).value, permissoes,
        };
        if (modo) {
          body.conexoes = modo.value === 'algumas' ? $$('#u-conexoes input:checked', el).map((i) => Number(i.value)) : [];
          if (modo.value === 'algumas' && !body.conexoes.length) return toast('Marque ao menos uma conexão, ou escolha Todas as conexões.', true);
          body.conexao_padrao = Number($('#u-con-padrao', el).value) || null;
        }
        try {
          if (u) await api(`/equipe/${u.id}`, { method: 'PUT', body: { ...body, ativo: $('#u-ativo', el).checked } });
          else await api('/equipe', { method: 'POST', body: { ...body, login: $('#u-login', el).value } });
          fechar(); await carregarCadastros(); if (u && u.id === E.eu.usuario.id) E.eu = await api('/eu'); cfgEquipe(); toast(u ? 'Salvo.' : 'Pessoa cadastrada.');
        } catch (e) { falhou(e); }
      };
      $('#u-del', el)?.addEventListener('click', async () => {
        if (!await confirmar('Excluir cadastro', `O cadastro de ${u.nome} será excluído.`, 'Excluir', true)) return;
        try { await api(`/equipe/${u.id}`, { method: 'DELETE' }); fechar(); await carregarCadastros(); cfgEquipe(); } catch (e) { falhou(e); }
      });
    },
  });
}

const COMPORTAMENTOS = [
  ['ia_triagem', 'Triagem e setor', 'Entende o assunto, identifica o cliente e coloca o atendimento na fila do setor certo.'],
  ['ia_responder', 'Responder dúvidas', 'Responde sozinha com a base de conhecimento dos setores e passa para uma pessoa quando não souber.'],
  ['ia_protocolo', 'Abrir protocolo', 'Registra a solicitação com assunto, descrição e prioridade e informa o número do protocolo ao cliente.'],
  ['ia_resumo', 'Resumo para o atendente', 'Ao transferir, deixa um resumo da conversa; no painel do atendimento, gera resumo e sugestão de resposta.'],
];

async function cfgIA() {
  const el = $('#cfg');
  el.innerHTML = '<div class="spinner" style="margin:30px auto"></div>';
  const c = await api('/config').catch(falhou);
  if (!c) return;
  const chaveInfo = (k, ok) => (ok ? `<small style="color:var(--ok)">✓ Chave cadastrada (deixe em branco para manter) · <a href="#" data-apagar="${k}">remover</a></small>` : '<small>Nenhuma chave cadastrada.</small>');
  el.innerHTML = `
    <div class="grade-2">
      <div class="cartao"><div class="cab"><h3>Assistente</h3></div><div class="corpo" style="display:flex;flex-direction:column;gap:14px">
        <label class="linha-chave" style="border:0;padding:0"><span class="chave"><input type="checkbox" id="ia_ativa" ${c.ia_ativa === 'true' ? 'checked' : ''}><span></span></span><span class="txt"><b>Assistente de IA ligada</b><p>Desligada, toda conversa nova vai direto para a fila.</p></span></label>
        <label class="campo"><span>Nome da assistente</span><input class="entrada" id="ia_nome" value="${h(c.ia_nome)}"></label>
        <label class="campo"><span>Persona</span><textarea class="entrada" id="ia_persona" rows="8">${h(c.ia_persona)}</textarea><small>Quem ela é, o tom de voz, o que pode ou não dizer. Ex.: "Você é a Clara, do escritório X. Seja objetiva e cordial, trate por você."</small></label>
      </div></div>
      <div class="cartao"><div class="cab"><h3>Como a IA vai atuar</h3></div><div class="corpo">
        ${COMPORTAMENTOS.map(([k, t, d]) => `<label class="linha-chave"><span class="chave"><input type="checkbox" id="${k}" ${c[k] === 'true' ? 'checked' : ''}><span></span></span><span class="txt"><b>${t}</b><p>${d}</p></span></label>`).join('')}
      </div></div>
    </div>
    <div class="cartao"><div class="cab"><h3>Provedor de IA</h3></div><div class="corpo" style="display:flex;flex-direction:column;gap:14px">
      <div class="grade-form">
        <label class="campo"><span>Provedor</span><select class="entrada" id="ia_provedor"><option value="anthropic">Claude (Anthropic)</option><option value="openai" ${c.ia_provedor === 'openai' ? 'selected' : ''}>ChatGPT (OpenAI)</option></select></label>
        <label class="campo"><span>Modelo do Claude</span><input class="entrada" id="ia_modelo_anthropic" value="${h(c.ia_modelo_anthropic)}" placeholder="${h(c.modelos_padrao.anthropic)}"></label>
        <label class="campo"><span>Modelo do ChatGPT</span><input class="entrada" id="ia_modelo_openai" value="${h(c.ia_modelo_openai)}" placeholder="${h(c.modelos_padrao.openai)}"></label>
      </div>
      <div class="grade-form">
        <label class="campo"><span>Chave da Anthropic</span><input type="password" class="entrada" id="ia_chave_anthropic" autocomplete="off" placeholder="sk-ant-...">${c.chave_ambiente && !c.ia_chave_anthropic_configurada ? '<small>Usando a chave do servidor.</small>' : chaveInfo('ia_chave_anthropic', c.ia_chave_anthropic_configurada)}</label>
        <label class="campo"><span>Chave da OpenAI</span><input type="password" class="entrada" id="ia_chave_openai" autocomplete="off" placeholder="sk-...">${chaveInfo('ia_chave_openai', c.ia_chave_openai_configurada)}<small>Também usada para transcrever áudios, mesmo com o Claude.</small></label>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <button class="btn primario" id="ia-salvar">Salvar</button>
        <button class="btn" id="ia-testar">${ic('ia')} Testar a assistente</button>
        <span id="ia-teste" style="color:var(--text-2);font-size:13px"></span>
      </div>
    </div></div>`;
  $$('[data-apagar]', el).forEach((a) => a.onclick = async (e) => { e.preventDefault(); if (!await confirmar('Remover chave', 'A chave de API será apagada.', 'Remover', true)) return; await api(`/config/chave/${a.dataset.apagar}`, { method: 'DELETE' }).catch(falhou); cfgIA(); });
  const salvar = async () => {
    const body = {};
    for (const k of ['ia_nome', 'ia_persona', 'ia_provedor', 'ia_modelo_anthropic', 'ia_modelo_openai', 'ia_chave_anthropic', 'ia_chave_openai']) body[k] = $(`#${k}`, el).value;
    for (const k of ['ia_ativa', ...COMPORTAMENTOS.map((x) => x[0])]) body[k] = $(`#${k}`, el).checked;
    await api('/config', { method: 'PUT', body });
  };
  $('#ia-salvar').onclick = async () => { try { await salvar(); toast('Configuração da IA salva.'); cfgIA(); } catch (e) { falhou(e); } };
  $('#ia-testar').onclick = async (e) => {
    e.target.disabled = true; $('#ia-teste').textContent = 'Perguntando…';
    try { await salvar(); const r = await api('/config/testar-ia', { method: 'POST', body: {} }); $('#ia-teste').textContent = `${r.modelo}: "${r.resposta}"`; } catch (err) { $('#ia-teste').textContent = ''; falhou(err); }
    e.target.disabled = false;
  };
}

// Ajustes › Horário: dias, expediente, almoço e os avisos ao cliente
async function cfgHorario() {
  const el = $('#cfg');
  const c = await api('/config').catch(falhou);
  if (!c) return;
  const dias = String(c.horario_dias || '').split(',').map(Number);
  const NOMES = ['Domingo', 'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado'];
  const ordem = [1, 2, 3, 4, 5, 6, 0]; // a semana começando na segunda
  el.innerHTML = `<div class="ajuda" style="margin-bottom:14px">Fora do horário e no almoço, quem manda mensagem recebe um aviso automático com o horário de atendimento (no máximo um a cada 3 horas por conversa). A assistente de IA continua atendendo e sabe que a equipe só responde no próximo horário. Vale o horário de Brasília.</div>
    <div class="cartao"><div class="corpo" style="display:flex;flex-direction:column;gap:18px">
      <label class="linha-chave"><span class="chave"><input type="checkbox" id="horario_ativo" ${c.horario_ativo === 'true' ? 'checked' : ''}><span></span></span><span class="txt"><b>Usar horário de funcionamento</b><p>Desligado, o sistema funciona como antes, sem aviso de horário.</p></span></label>
      <div class="campo"><span>Dias de atendimento</span><div class="chips" id="h-dias">${ordem.map((d) => `<label class="chip-sel"><input type="checkbox" value="${d}" ${dias.includes(d) ? 'checked' : ''}>${NOMES[d]}</label>`).join('')}</div></div>
      <div class="grade-horario">
        <label class="campo"><span>Abre às</span><input class="entrada" type="time" id="horario_inicio" value="${h(c.horario_inicio)}"></label>
        <label class="campo"><span>Fecha às</span><input class="entrada" type="time" id="horario_fim" value="${h(c.horario_fim)}"></label>
      </div>
      <label class="linha-chave"><span class="chave"><input type="checkbox" id="almoco_ativo" ${c.almoco_ativo === 'true' ? 'checked' : ''}><span></span></span><span class="txt"><b>Horário de almoço</b><p>Pausa no meio do expediente, com aviso próprio.</p></span></label>
      <div class="grade-horario" id="h-almoco">
        <label class="campo"><span>Almoço das</span><input class="entrada" type="time" id="almoco_inicio" value="${h(c.almoco_inicio)}"></label>
        <label class="campo"><span>até</span><input class="entrada" type="time" id="almoco_fim" value="${h(c.almoco_fim)}"></label>
      </div>
      <div class="ajuda" id="h-resumo" style="margin:0"></div>
      <label class="campo"><span>Aviso fora do horário</span><textarea class="entrada" id="msg_fora_horario" rows="3">${h(c.msg_fora_horario)}</textarea>
        <small>Campos: {cliente}, {protocolo}, {horario} (ex.: segunda a sexta, das 8h às 18h), {escritorio}.</small></label>
      <label class="campo" id="h-msg-almoco"><span>Aviso no horário de almoço</span><textarea class="entrada" id="msg_almoco" rows="3">${h(c.msg_almoco)}</textarea>
        <small>Campos: {cliente}, {protocolo}, {almoco} (ex.: 12h às 14h), {horario}, {escritorio}.</small></label>
      <div><button class="btn primario" id="h-salvar">Salvar</button></div>
    </div></div>`;
  const hora = (v) => String(v || '').replace(/^0(\d)/, '$1').replace(/:00$/, 'h').replace(/^(\d+):(\d+)$/, '$1h$2');
  const resumo = () => {
    const marcados = $$('#h-dias input:checked', el).map((i) => Number(i.value));
    const nomes = ordem.filter((d) => marcados.includes(d)).map((d) => NOMES[d].toLowerCase());
    const almoco = $('#almoco_ativo', el).checked;
    $('#h-almoco', el).hidden = !almoco;
    $('#h-msg-almoco', el).hidden = !almoco;
    $('#h-resumo', el).innerHTML = !$('#horario_ativo', el).checked ? 'Horário desligado: nenhum aviso é enviado.'
      : !nomes.length ? 'Marque pelo menos um dia.'
        : `Atendimento: <b>${h(nomes.join(', '))}</b>, das <b>${hora($('#horario_inicio', el).value)}</b> às <b>${hora($('#horario_fim', el).value)}</b>${almoco ? `, almoço das <b>${hora($('#almoco_inicio', el).value)}</b> às <b>${hora($('#almoco_fim', el).value)}</b>` : ''}.`;
  };
  $$('input', el).forEach((i) => i.addEventListener('change', resumo));
  resumo();
  $('#h-salvar', el).onclick = async () => {
    const body = {
      horario_ativo: $('#horario_ativo', el).checked,
      horario_dias: $$('#h-dias input:checked', el).map((i) => i.value).join(','),
      almoco_ativo: $('#almoco_ativo', el).checked,
    };
    for (const k of ['horario_inicio', 'horario_fim', 'almoco_inicio', 'almoco_fim', 'msg_fora_horario', 'msg_almoco']) body[k] = $(`#${k}`, el).value;
    try { await api('/config', { method: 'PUT', body }); toast('Horário salvo.'); } catch (e) { falhou(e); }
  };
}

async function cfgMensagens() {
  const el = $('#cfg');
  const c = await api('/config').catch(falhou);
  if (!c) return;
  const campos = [
    ['msg_assumir', 'Quando um atendente assume', 'Enviada ao clicar em Assumir.'],
    ['msg_finalizar', 'Ao finalizar', 'Despedida com o protocolo.'],
    ['msg_avaliacao', 'Pedido de avaliação', 'O cliente responde com uma nota de 1 a 5.'],
    ['msg_agradece_avaliacao', 'Agradecimento pela avaliação', 'Use {estrelas} para mostrar a nota.'],
    ['msg_sem_ia', 'Recebimento sem a IA', 'Quando a IA está desligada (ou falha), confirma o recebimento com o protocolo.'],
    ['msg_lote', 'Envio em lote de PDFs', 'Vai junto com cada PDF. Campos: {cliente}, {nome} nome completo, {arquivo} nome do arquivo, {escritorio}.'],
  ];
  el.innerHTML = `<div class="ajuda" style="margin-bottom:14px">Campos que você pode usar: <code>{cliente}</code> primeiro nome, <code>{atendente}</code>, <code>{protocolo}</code>, <code>{setor}</code>. Negrito do WhatsApp: <code>*texto*</code>.</div>
    <div class="cartao"><div class="corpo" style="display:flex;flex-direction:column;gap:16px">
      ${campos.map(([k, t, d]) => `<label class="campo"><span>${t}</span><textarea class="entrada" id="${k}" rows="3">${h(c[k])}</textarea><small>${d}</small></label>`).join('')}
      <label class="linha-chave"><span class="chave"><input type="checkbox" id="assinar_mensagens" ${c.assinar_mensagens === 'true' ? 'checked' : ''}><span></span></span><span class="txt"><b>Mostrar ao cliente o nome de quem responde</b><p>As mensagens da equipe chegam no WhatsApp com o nome em negrito na primeira linha, por exemplo: <b>*Priscila:*</b> e a mensagem embaixo.</p></span></label>
      <label class="linha-chave"><span class="chave"><input type="checkbox" id="pedir_avaliacao" ${c.pedir_avaliacao === 'true' ? 'checked' : ''}><span></span></span><span class="txt"><b>Pedir avaliação ao finalizar</b></span></label>
      <label class="linha-chave"><span class="chave"><input type="checkbox" id="avisar_equipe" ${c.avisar_equipe === 'true' ? 'checked' : ''}><span></span></span><span class="txt"><b>Avisar a equipe no WhatsApp</b><p>Quando um cliente entra na fila, avisa quem atende o setor (WhatsApp cadastrado em Equipe).</p></span></label>
      <div><button class="btn primario" id="m-salvar">Salvar</button></div>
    </div></div>`;
  $('#m-salvar').onclick = async () => {
    const body = {};
    for (const [k] of campos) body[k] = $(`#${k}`).value;
    body.pedir_avaliacao = $('#pedir_avaliacao').checked;
    body.assinar_mensagens = $('#assinar_mensagens').checked;
    body.avisar_equipe = $('#avisar_equipe').checked;
    try { await api('/config', { method: 'PUT', body }); toast('Mensagens salvas.'); } catch (e) { falhou(e); }
  };
}

function cfgRespostas() {
  $('#cfg').innerHTML = `<div style="display:flex;align-items:center;margin-bottom:14px"><p style="margin:0;color:var(--text-2)">No atendimento, digite <b>/</b> e o atalho para inserir o texto. Use <code>{cliente}</code>, <code>{protocolo}</code> e <code>{atendente}</code>.</p>
    <button class="btn primario" id="nova-resp" style="margin-left:auto">${ic('mais')} Nova resposta</button></div>
    <div class="cartao"><div class="corpo">${E.respostas.length ? `<table class="tabela"><thead><tr><th>Atalho</th><th>Texto</th><th></th></tr></thead><tbody>${E.respostas.map((r) => `<tr><td><b>/${h(r.atalho)}</b></td><td style="white-space:pre-wrap">${h(r.texto)}</td><td style="white-space:nowrap"><button class="btn p" data-r="${r.id}">Editar</button> <button class="btn p perigo" data-rdel="${r.id}">${ic('lixo')}</button></td></tr>`).join('')}</tbody></table>` : '<div class="vazio">Nenhuma resposta rápida.</div>'}</div></div>`;
  const editar = (r = null) => modal({
    titulo: r ? 'Editar resposta' : 'Nova resposta rápida',
    corpo: `<label class="campo"><span>Atalho</span><input class="entrada" id="r-at" value="${h(r?.atalho || '')}" placeholder="bomdia"></label><label class="campo"><span>Texto</span><textarea class="entrada" id="r-tx" rows="5">${h(r?.texto || '')}</textarea></label>`,
    pe: '<button class="btn" data-fechar>Cancelar</button><button class="btn primario" id="r-ok">Salvar</button>',
    aoAbrir: (el, fechar) => { $('#r-ok', el).onclick = async () => { try { await api(r ? `/respostas/${r.id}` : '/respostas', { method: r ? 'PUT' : 'POST', body: { atalho: $('#r-at', el).value, texto: $('#r-tx', el).value } }); fechar(); await carregarCadastros(); cfgRespostas(); } catch (e) { falhou(e); } }; },
  });
  $('#nova-resp').onclick = () => editar();
  $$('[data-r]').forEach((b) => b.onclick = () => editar(E.respostas.find((r) => String(r.id) === b.dataset.r)));
  $$('[data-rdel]').forEach((b) => b.onclick = async () => { if (!await confirmar('Excluir resposta', 'A resposta rápida será excluída.', 'Excluir', true)) return; await api(`/respostas/${b.dataset.rdel}`, { method: 'DELETE' }).catch(falhou); await carregarCadastros(); cfgRespostas(); });
}

// atualiza os tempos de espera a cada 30s
setInterval(() => { if (rotaAtual() === 'atendimentos') { desenharLista(); desenharFaixa(); } }, 30000);

iniciar();

// ------------------------------------------------------------------ identidade visual
const COR_PADRAO = '#2563eb';
const corValida = (c) => (/^#[0-9a-f]{6}$/i.test(c || '') ? c.toLowerCase() : '');
function luminancia(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const corClara = (hex) => luminancia(hex) > 0.45;

// Cor e logo do escritório (E.eu.marca) na tela toda. previa = sem salvar.
function aplicarMarca(previa = null) {
  const m = previa || E.eu?.marca || {};
  const raiz = document.documentElement.style;
  const cor = corValida(m.cor);
  if (cor) {
    raiz.setProperty('--accent', cor);
    raiz.setProperty('--accent-2', `color-mix(in srgb, ${cor} 80%, #000)`);
    raiz.setProperty('--accent-soft', `color-mix(in srgb, ${cor} 16%, var(--surface))`);
    raiz.setProperty('--on-accent', corClara(cor) ? '#111827' : '#ffffff');
    // texto na cor da marca: escurece/clareia se a cor for muito clara
    raiz.setProperty('--accent-texto', corClara(cor) ? `color-mix(in srgb, ${cor} 55%, var(--text))` : cor);
  } else {
    ['--accent', '--accent-2', '--accent-soft', '--on-accent', '--accent-texto'].forEach((p) => raiz.removeProperty(p));
  }
  $$('.lateral .marca').forEach((el) => {
    el.classList.toggle('com-logo', !!m.logo);
    el.innerHTML = m.logo ? `<img src="${h(m.logo)}" alt="Logo">` : ic('chat', 'width="22" height="22"');
  });
  const topo = $('#logo-topo');
  if (topo) { topo.hidden = !m.logo; if (m.logo) topo.src = m.logo; }
  if (E.titulo && $('#titulo')) {
    const salvo = E.eu?.marca;
    if (previa && E.eu) E.eu.marca = { ...salvo, nome: m.nome };
    definirTitulo(...E.titulo);
    if (previa && E.eu) E.eu.marca = salvo;
  }
}

// Cores mais marcantes de uma imagem (para sugerir a cor pela logo)
function coresDaImagem(img) {
  const n = 64;
  const c = document.createElement('canvas');
  c.width = n; c.height = n;
  const x = c.getContext('2d', { willReadFrequently: true });
  x.drawImage(img, 0, 0, n, n);
  const d = x.getImageData(0, 0, n, n).data;
  const grupos = new Map();
  for (let i = 0; i < d.length; i += 4) {
    const [r, g, b, a] = [d[i], d[i + 1], d[i + 2], d[i + 3]];
    if (a < 128) continue;
    const max = Math.max(r, g, b); const min = Math.min(r, g, b);
    if (max - min < 35 || max < 45 || min > 225) continue; // cinza, preto ou branco
    const k = ((r >> 5) << 6) | ((g >> 5) << 3) | (b >> 5);
    const v = grupos.get(k) || { n: 0, r: 0, g: 0, b: 0 };
    v.n += 1; v.r += r; v.g += g; v.b += b;
    grupos.set(k, v);
  }
  const hex = (v) => '#' + [v.r, v.g, v.b].map((t) => Math.round(t / v.n).toString(16).padStart(2, '0')).join('');
  const lista = [...grupos.values()].sort((p, q) => q.n - p.n).map(hex);
  const dist = (p, q) => Math.hypot(...[1, 3, 5].map((i) => parseInt(p.slice(i, i + 2), 16) - parseInt(q.slice(i, i + 2), 16)));
  const escolhidas = [];
  for (const cor of lista) { if (escolhidas.every((e) => dist(e, cor) > 70)) escolhidas.push(cor); if (escolhidas.length === 5) break; }
  return escolhidas;
}

function cfgMarca() {
  const m = { ...(E.eu.marca || {}) };
  let cor = corValida(m.cor) || COR_PADRAO;
  const SUGESTOES = ['#2563eb', '#0f766e', '#16a34a', '#7c3aed', '#db2777', '#dc2626', '#ea580c', '#ca8a04', '#0f172a'];
  $('#cfg').innerHTML = `<div class="cartao" style="margin-bottom:16px"><div class="corpo">
      <h3 style="margin:0 0 4px">Nome do escritório</h3>
      <p style="margin:0 0 14px;color:var(--text-2);font-size:13px">Aparece ao lado do título de cada tela (ex.: <b>Atendimentos RedeG7</b>, <b>Ajustes RedeG7</b>), na aba do navegador e na apresentação da assistente de IA aos clientes. Deixe em branco para usar só o título.</p>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <input class="entrada" id="m-nome" maxlength="40" value="${h(m.nome || '')}" placeholder="Nome do escritório" style="flex:1;min-width:200px;max-width:360px" aria-label="Nome do escritório">
        <button class="btn primario" id="m-salvar-nome">Salvar nome</button>
      </div>
      <div class="previa-nome"><span>Prévia</span><b id="m-previa-nome"></b></div>
    </div></div>
    <div class="grade-2 marca-cfg">
    <div class="cartao"><div class="corpo">
      <h3 style="margin:0 0 4px">Logo da empresa</h3>
      <p style="margin:0 0 14px;color:var(--text-2);font-size:13px">Aparece no menu lateral e, no celular, no topo da tela. PNG, JPG ou WebP, até 2 MB. Prefira a versão com fundo transparente.</p>
      <div class="logo-previa" id="m-previa">${m.logo ? `<img src="${h(m.logo)}" alt="Logo atual" id="m-img">` : '<span>Nenhuma logo enviada</span>'}</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
        <label class="btn primario" style="cursor:pointer">${ic('clipe')} ${m.logo ? 'Trocar logo' : 'Enviar logo'}<input type="file" id="m-arquivo" accept="image/png,image/jpeg,image/webp" hidden></label>
        ${m.logo ? '<button class="btn perigo" id="m-remover">Remover logo</button>' : ''}
      </div>
      <div id="m-da-logo" style="margin-top:16px"></div>
    </div></div>
    <div class="cartao"><div class="corpo">
      <h3 style="margin:0 0 4px">Cor principal</h3>
      <p style="margin:0 0 14px;color:var(--text-2);font-size:13px">Usada nos botões, no menu, nas abas e nos destaques, para todos do escritório. Você vê o resultado na hora; ela só vale para todos depois de salvar.</p>
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <input type="color" id="m-cor" value="${cor}" aria-label="Escolher cor" class="seletor-cor">
        <input class="entrada" id="m-hex" value="${cor}" maxlength="7" style="width:120px;font-family:ui-monospace,monospace" aria-label="Código da cor">
        <button class="btn" id="m-padrao">Cor padrão</button>
      </div>
      <div class="paleta" style="margin-top:12px">${SUGESTOES.map((c) => `<button class="amostra" data-cor="${c}" style="background:${c}" title="${c}" aria-label="Usar ${c}"></button>`).join('')}</div>
      <div id="m-aviso" class="ajuda" style="margin-top:12px" hidden></div>
      <div class="previa-marca">
        <b style="font-size:12px;color:var(--text-3);text-transform:uppercase;letter-spacing:.05em">Prévia</b>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px">
          <button class="btn primario" type="button">Assumir</button>
          <span class="etiqueta atendimento">Em atendimento</span>
          <span class="pilula" style="border-color:var(--accent);color:var(--accent-texto, var(--accent))">Fila</span>
          <span class="chave"><input type="checkbox" checked tabindex="-1"><span></span></span>
        </div>
      </div>
      <div style="display:flex;gap:8px;margin-top:16px"><button class="btn primario" id="m-salvar">Salvar cor</button></div>
    </div></div></div>`;

  const aviso = () => {
    const el = $('#m-aviso');
    el.hidden = !corClara(cor);
    el.textContent = 'Cor clara: o texto dos botões fica escuro para continuar legível.';
  };
  const usar = (c) => {
    const v = corValida(c);
    if (!v) return;
    cor = v;
    $('#m-cor').value = v; $('#m-hex').value = v;
    aplicarMarca({ ...E.eu.marca, cor: v });
    aviso();
  };
  $('#m-cor').addEventListener('input', (e) => usar(e.target.value));
  $('#m-hex').addEventListener('input', (e) => { const v = e.target.value.trim(); usar(v.startsWith('#') ? v : `#${v}`); });
  $$('[data-cor]').forEach((b) => b.addEventListener('click', () => usar(b.dataset.cor)));
  $('#m-padrao').onclick = () => usar(COR_PADRAO);
  const previaNome = () => {
    const v = $('#m-nome').value.replace(/\s+/g, ' ').trim();
    $('#m-previa-nome').innerHTML = `Atendimentos${v ? ` <span class="titulo-marca">${h(v)}</span>` : ''}`;
    aplicarMarca({ ...E.eu.marca, cor, nome: v });
  };
  $('#m-nome').addEventListener('input', previaNome);
  $('#m-nome').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#m-salvar-nome').click(); });
  $('#m-salvar-nome').onclick = async () => {
    try {
      const cfg = await api('/config', { method: 'PUT', body: { marca_nome: $('#m-nome').value } });
      E.eu.marca = { ...E.eu.marca, nome: String(cfg.marca_nome || '').trim() };
      $('#m-nome').value = E.eu.marca.nome;
      aplicarMarca(); previaNome();
      toast(E.eu.marca.nome ? 'Nome salvo para todo o escritório.' : 'Nome removido.');
    } catch (e) { falhou(e); }
  };
  previaNome();
  $('#m-salvar').onclick = async () => {
    try {
      const salvar = cor === COR_PADRAO ? '' : cor;
      await api('/config', { method: 'PUT', body: { marca_cor: salvar } });
      E.eu.marca = { ...E.eu.marca, cor: salvar };
      aplicarMarca(); toast('Cor salva para todo o escritório.');
    } catch (e) { falhou(e); }
  };
  aviso();

  const sugerirDaLogo = (img) => {
    const mostrar = () => {
      let cores = [];
      try { cores = coresDaImagem(img); } catch { cores = []; }
      $('#m-da-logo').innerHTML = cores.length
        ? `<b style="font-size:13px">Cores da sua logo</b><div style="font-size:12.5px;color:var(--text-3);margin:2px 0 8px">Clique para usar como cor principal.</div><div class="paleta">${cores.map((c) => `<button class="amostra grande" data-cor-logo="${c}" style="background:${c}" title="${c}" aria-label="Usar ${c}"></button>`).join('')}</div>`
        : '';
      $$('[data-cor-logo]').forEach((b) => b.addEventListener('click', () => usar(b.dataset.corLogo)));
    };
    if (img.complete && img.naturalWidth) mostrar(); else img.addEventListener('load', mostrar, { once: true });
  };
  if ($('#m-img')) sugerirDaLogo($('#m-img'));

  $('#m-arquivo').addEventListener('change', async (e) => {
    const arq = e.target.files[0];
    if (!arq) return;
    const fd = new FormData();
    fd.append('logo', arq);
    try {
      E.eu.marca = await api('/identidade/logo', { method: 'POST', body: fd });
      aplicarMarca({ ...E.eu.marca, cor });
      toast('Logo enviada.');
      cfgMarca();
      if (corValida(E.eu.marca.cor) !== cor) usar(cor);
    } catch (err) { falhou(err); }
  });
  $('#m-remover')?.addEventListener('click', async () => {
    if (!await confirmar('Remover logo', 'O menu volta a mostrar o ícone padrão.', 'Remover', true)) return;
    try { E.eu.marca = await api('/identidade/logo', { method: 'DELETE' }); aplicarMarca(); cfgMarca(); } catch (err) { falhou(err); }
  });
}
