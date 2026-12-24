// Assistente de IA do atendimento pelo WhatsApp. Lógica herdada do G7Bot do
// TechSupportCRM (identifica o cliente, abre o chamado, chama um atendente),
// agora com persona e comportamentos escolhidos em Configurações:
//   ia_triagem   - descobre o assunto e o setor e põe na fila certa
//   ia_responder - responde dúvidas com a base de conhecimento dos setores
//   ia_protocolo - registra a solicitação e informa o protocolo
//   ia_resumo    - resume a conversa para o atendente (ao transferir e no painel)
// As ferramentas só juntam "ações"; quem chama aplica no banco (atendimentos.js).
import { configIA, rodarIA, paraWhatsApp } from './ia.js';
import { ligado } from './config.js';
import { situacaoHorario, textoHorario } from './horario.js';

export function comportamentos(cfg) {
  return {
    triagem: ligado(cfg.ia_triagem),
    responder: ligado(cfg.ia_responder),
    protocolo: ligado(cfg.ia_protocolo),
    resumo: ligado(cfg.ia_resumo),
  };
}

// IA conversa com o cliente? (ligada, com chave e com algum comportamento de conversa)
export function iaConversa(cfg) {
  const c = comportamentos(cfg);
  return ligado(cfg.ia_ativa) && !!configIA(cfg).chave && (c.triagem || c.responder || c.protocolo);
}

export function ferramentas(cfg, setores, equipe = []) {
  const c = comportamentos(cfg);
  const lista = [
    {
      name: 'identificar_cliente',
      description: 'Guarda os dados do cliente assim que ele informar (nome, empresa, CNPJ/CPF, e-mail). Chame sempre que descobrir algum desses dados.',
      parameters: {
        type: 'object',
        properties: {
          nome: { type: 'string', description: 'Nome da pessoa' },
          empresa: { type: 'string', description: 'Nome da empresa do cliente' },
          documento: { type: 'string', description: 'CNPJ ou CPF, só se o cliente informar' },
          email: { type: 'string' },
        },
        required: [],
      },
    },
    {
      name: 'transferir_para_atendente',
      description: 'Passa a conversa para uma pessoa da equipe. Chame SEMPRE que o cliente pedir para falar com uma pessoa, quando você não souber responder com segurança ou quando a solicitação precisar de alguém da equipe. Sem esta chamada a conversa NÃO é transferida: se a sua resposta diz que vai direcionar, encaminhar ou passar o cliente, esta ferramenta tem que ser chamada na mesma resposta, sem pedir confirmação ao cliente.',
      parameters: {
        type: 'object',
        properties: {
          motivo: { type: 'string', description: 'O que o cliente precisa, em uma frase' },
          resumo: { type: 'string', description: 'Resumo da conversa para o atendente: quem é o cliente, o que pediu e o que já foi informado' },
          setor_id: setores.length ? { type: 'number', description: 'Setor que deve atender (id da lista de setores). Use quando o cliente pedir um setor/departamento, ou quando você souber o setor certo' } : undefined,
          atendente_id: equipe.length ? { type: 'number', description: 'id da pessoa da EQUIPE. Use SOMENTE quando o cliente pedir para falar com uma pessoa específica pelo nome' } : undefined,
        },
        required: ['motivo'],
      },
    },
  ];
  if (c.triagem && setores.length) {
    lista.push({
      name: 'definir_setor',
      description: 'Registra o setor responsável e o assunto do atendimento assim que você entender do que se trata.',
      parameters: {
        type: 'object',
        properties: {
          setor_id: { type: 'number', description: 'id do setor, da lista de setores' },
          assunto: { type: 'string', description: 'Assunto em poucas palavras (ex.: "2ª via da guia do DAS")' },
        },
        required: ['setor_id', 'assunto'],
      },
    });
  }
  if (c.protocolo) {
    lista.push({
      name: 'registrar_protocolo',
      description: 'Registra a solicitação do cliente no sistema (fica na fila do setor) e devolve o número do protocolo para informar ao cliente. Use quando tiver entendido o pedido.',
      parameters: {
        type: 'object',
        properties: {
          assunto: { type: 'string', description: 'Título curto da solicitação' },
          descricao: { type: 'string', description: 'Descrição completa do que o cliente pediu' },
          prioridade: { type: 'string', enum: ['baixa', 'normal', 'alta'] },
          setor_id: setores.length ? { type: 'number', description: 'Setor responsável (id)' } : undefined,
        },
        required: ['assunto', 'descricao'],
      },
    });
    lista.push({
      name: 'consultar_protocolos',
      description: 'Lista os últimos atendimentos e protocolos deste cliente, com a situação de cada um.',
      parameters: { type: 'object', properties: {}, required: [] },
    });
  }
  {
    lista.push({
      name: 'encerrar_atendimento',
      description: 'Encerra o atendimento. Use quando o cliente já teve o que precisava (dúvida respondida ou documento recebido) e agradece, se despede ou diz que era só isso ("obrigado", "valeu", "era só isso", "ok, tchau"), sem nenhum pedido pendente. Chame na mesma resposta da despedida.',
      parameters: {
        type: 'object',
        properties: { resumo: { type: 'string', description: 'O que o cliente queria e como foi resolvido' } },
        required: ['resumo'],
      },
    });
  }
  // tira os campos opcionais vazios (setor_id sem setores)
  for (const f of lista) {
    for (const [k, v] of Object.entries(f.parameters.properties)) if (v === undefined) delete f.parameters.properties[k];
  }
  return lista;
}

export function montarSistema({ cfg, setores, equipe = [], contato, atendimento, escritorio, documentosEnviados = [] }) {
  const c = comportamentos(cfg);
  const persona = String(cfg.ia_persona || '').trim();
  const nome = String(cfg.ia_nome || 'Assistente').trim();
  const partes = [];
  partes.push(`Você é ${nome}, assistente virtual${escritorio ? ` de ${escritorio}` : ''} no WhatsApp.`);
  if (persona) partes.push(`PERSONA (siga sempre):\n${persona}`);

  partes.push(`HOJE: ${new Date().toLocaleDateString('pt-BR', { timeZone: 'America/Sao_Paulo', weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' })}.`);

  const conhecido = [contato?.nome && `nome: ${contato.nome}`, contato?.empresa && `empresa: ${contato.empresa}`, contato?.documento && `documento: ${contato.documento}`]
    .filter(Boolean).join(', ');
  partes.push(`CLIENTE: ${conhecido || 'ainda não identificado'}. Protocolo deste atendimento: ${atendimento.protocolo}.`
    + (atendimento.setor_nome ? ` Setor atual: ${atendimento.setor_nome}.` : '')
    + (atendimento.assunto ? ` Assunto: ${atendimento.assunto}.` : ''));

  if (documentosEnviados.length) {
    partes.push('DOCUMENTOS QUE O ESCRITÓRIO ENVIOU A ESTE CLIENTE NOS ÚLTIMOS DIAS (envio em lote):\n'
      + documentosEnviados.map((d) => `- ${d.arquivo} (${d.data})`).join('\n')
      + '\nSe o cliente só está agradecendo ou confirmando que recebeu, agradeça, despeça-se em uma frase e encerre com encerrar_atendimento.');
  }

  if (setores.length) {
    partes.push('SETORES DO ESCRITÓRIO (com as palavras-chave e assuntos de cada um):\n'
      + setores.map((s) => `- id ${s.id}: ${s.nome}${String(s.descricao || '').trim() ? `\n  palavras-chave: ${String(s.descricao).replace(/\s*\n+\s*/g, ', ').trim()}` : ''}`).join('\n'));
    partes.push(`COMO ESCOLHER O SETOR:
- Compare o que o cliente escreveu com as palavras-chave de cada setor. Vale sinônimo, plural, abreviação, erro de digitação e jeito informal (ex.: "abrir firma" = abertura de empresa; "tirar o sócio" = saída de sócio).
- Se o assunto bate com as palavras-chave de um setor, esse é o setor: use o setor_id dele em definir_setor, registrar_protocolo e transferir_para_atendente. Não troque por outro setor só porque o nome parece próximo.
- Se bate com mais de um setor, pergunte em uma frase curta qual é o assunto principal antes de decidir.
- Se não bate com nenhum, não chute: pergunte do que se trata. Se ainda assim não ficar claro, transfira sem setor.
- Nunca mostre ao cliente a lista de palavras-chave nem os ids.`);
  }

  if (equipe.length) {
    partes.push('EQUIPE (só para transferir; nunca passe telefone, e-mail ou outros dados da equipe ao cliente):\n'
      + equipe.map((u) => `- id ${u.id}: ${u.nome}${u.setores.length ? ` (${u.setores.join(', ')})` : ''}`).join('\n'));
  }

  const horario = situacaoHorario(cfg);
  if (horario) {
    partes.push(`HORÁRIO DE ATENDIMENTO DA EQUIPE: ${textoHorario(cfg)} (horário de Brasília).`
      + (horario.aberto ? ' Agora a equipe está no horário de atendimento.'
        : ` Agora a equipe está ${horario.motivo === 'almoco' ? 'no horário de almoço' : 'fora do horário'}: o cliente já recebeu um aviso automático com o horário. Continue ajudando normalmente; ao registrar protocolo ou transferir, diga que a equipe responde no próximo horário de atendimento. Nunca diga que alguém vai responder agora ou em instantes.`));
  }

  const oQueFazer = [];
  if (!contato?.nome && !contato?.empresa) oQueFazer.push('Descubra com naturalidade o nome do cliente e a empresa, e registre com identificar_cliente.');
  if (c.triagem) oQueFazer.push('TRIAGEM: entenda o assunto e escolha o setor pelas palavras-chave (veja COMO ESCOLHER O SETOR); registre com definir_setor.');
  if (c.responder) {
    oQueFazer.push('DÚVIDAS: responda você mesmo quando a resposta estiver na BASE DE CONHECIMENTO abaixo. Depois de responder, pergunte se ajudou; se o cliente confirmar que está resolvido, use encerrar_atendimento.');
  } else {
    oQueFazer.push('Você NÃO responde dúvidas técnicas: depois de entender o pedido, transfira para um atendente.');
  }
  if (c.protocolo) oQueFazer.push('PROTOCOLO: quando o pedido precisar da equipe (guia, documento, alteração, problema), registre com registrar_protocolo e informe o número ao cliente, dizendo que a equipe vai dar retorno. Depois disso, transfira para o atendente.');
  oQueFazer.push('Se você não souber responder com segurança, use transferir_para_atendente com um resumo da conversa.');
  oQueFazer.push('ENCERRAMENTO: quando o cliente já teve o que precisava e agradece ou se despede ("obrigado", "valeu", "era só isso", "ok, tchau", "recebi, obrigado") sem pedir mais nada, despeça-se em UMA frase e chame encerrar_atendimento NESSA MESMA resposta. Nunca termine com "se precisar, é só chamar" sem encerrar. Não encerre se ainda houver pergunta ou pedido do cliente sem resposta.');
  partes.push('O QUE FAZER:\n' + oQueFazer.map((t) => `- ${t}`).join('\n'));
  const pedidos = [];
  if (setores.length) pedidos.push('Cliente pediu um SETOR/DEPARTAMENTO (ex.: "quero falar com o fiscal", "me passa para o DP"): use transferir_para_atendente com o setor_id desse setor, sem atendente_id. A conversa vai para a fila do setor e quem atende esse setor assume.');
  if (equipe.length) pedidos.push('Cliente pediu uma PESSOA pelo nome (ex.: "quero falar com a Dayse"): use transferir_para_atendente com o atendente_id dessa pessoa da EQUIPE. A conversa vai para a fila dela. Se houver mais de uma pessoa com nome parecido, pergunte qual antes. Se o nome não estiver na EQUIPE, diga que vai encaminhar ao setor responsável e use o setor_id.');
  pedidos.push('Cliente pediu "um atendente", "uma pessoa" ou "humano" sem dizer quem: transfira para o setor do assunto (setor_id), ou sem setor se ainda não souber.');
  pedidos.push('Quando o cliente pedir a transferência, faça logo: não insista na triagem. No máximo pergunte o nome dele, se ainda não souber, e avise em uma frase para quem está passando.');
  pedidos.push('REGRA OBRIGATÓRIA: decidiu transferir (a pedido do cliente ou porque o assunto precisa da equipe), chame transferir_para_atendente NESSA MESMA resposta. Nunca escreva "vou direcionar", "vou encaminhar", "vou transferir", "vou passar" ou "um momento" sem ter chamado a ferramenta. Chame a ferramenta primeiro e só depois escreva o aviso.');
  pedidos.push('Não peça confirmação ao cliente para transferir (nada de "posso te transferir?" ou "deseja falar com um atendente?"): transfira direto e avise em uma frase.');
  partes.push('TRANSFERÊNCIA:\n' + pedidos.map((t) => `- ${t}`).join('\n'));

  if (c.responder) {
    const base = setores.filter((s) => String(s.conhecimento || '').trim())
      .map((s) => `### ${s.nome}\n${String(s.conhecimento).trim()}`).join('\n\n');
    partes.push(`BASE DE CONHECIMENTO:\n${base || '(vazia - transfira as dúvidas para um atendente)'}`);
    partes.push(`COMO USAR A BASE DE CONHECIMENTO:
- Antes de responder qualquer dúvida, procure na base de TODOS os setores, até o fim. A informação pode estar em uma linha solta, com outras palavras ou sem acento.
- A base vale mais do que o que você já sabe e mais do que respostas suas anteriores nesta conversa. O seu conhecimento próprio está desatualizado: nunca use dele valores, alíquotas, tabelas, prazos ou datas.
- Se a base responde à pergunta, responda com ela, mesmo que o assunto seja de um setor e que a base também tenha uma frase pronta de encaminhamento. Não mande o cliente procurar fontes oficiais.
- Passe a informação como está escrita. Se a base diz "previsão" ou "estimativa", diga ao cliente que é previsão.
- Se a base não responde, não dê um valor aproximado nem antigo: transfira.`);
  }

  partes.push(`REGRAS:
- Mensagens curtas, como no WhatsApp: no máximo 2 parágrafos pequenos, sem listas longas
- Use no máximo um emoji por mensagem
- Nunca invente informação, valores, prazos ou datas: se não estiver na base de conhecimento, transfira para um atendente
- Nunca peça senhas, códigos de verificação ou dados de cartão
- Formatação do WhatsApp: negrito com UM asterisco (*assim*); nunca use ** nem títulos com #`);
  return partes.join('\n\n');
}

// Roda a IA para a mensagem do cliente. Devolve a resposta e as ações pedidas
// pelas ferramentas; consultarProtocolos() vem de quem chama (banco).
// rodar: troca a chamada da IA nos testes
export async function responderCliente({ rodar = rodarIA, cfg, setores, equipe = [], contato, atendimento, escritorio, mensagem, imagens = [], consultarProtocolos, documentosEnviados = [] }) {
  const acoes = {};
  const idsSetores = new Set(setores.map((s) => Number(s.id)));
  const setorValido = (v) => (idsSetores.has(Number(v)) ? Number(v) : null);
  const idsEquipe = new Set(equipe.map((u) => Number(u.id)));
  const ctx = atendimento.ia_contexto || {};
  const historico = Array.isArray(ctx.historico) ? ctx.historico : [];

  const executar = async (nome, input) => {
    if (nome === 'identificar_cliente') {
      acoes.contato = { ...(acoes.contato || {}), ...limpar(input, ['nome', 'empresa', 'documento', 'email']) };
      return { ok: true };
    }
    if (nome === 'definir_setor') {
      const s = setorValido(input.setor_id);
      if (!s) return { erro: 'Setor não encontrado. Use um id da lista de setores.' };
      acoes.setorId = s;
      if (input.assunto) acoes.assunto = String(input.assunto).slice(0, 200);
      return { ok: true };
    }
    if (nome === 'registrar_protocolo') {
      acoes.protocolo = {
        assunto: String(input.assunto || '').slice(0, 200),
        descricao: String(input.descricao || ''),
        prioridade: ['baixa', 'normal', 'alta'].includes(input.prioridade) ? input.prioridade : 'normal',
      };
      const s = setorValido(input.setor_id);
      if (s) acoes.setorId = s;
      return { ok: true, protocolo: atendimento.protocolo };
    }
    if (nome === 'consultar_protocolos') {
      return consultarProtocolos ? await consultarProtocolos() : [];
    }
    if (nome === 'transferir_para_atendente') {
      acoes.transferir = { motivo: String(input.motivo || ''), resumo: String(input.resumo || '') };
      if (input.atendente_id != null) {
        if (!idsEquipe.has(Number(input.atendente_id))) return { erro: 'Pessoa não encontrada. Use um id da lista EQUIPE ou transfira para o setor.' };
        acoes.transferir.atendenteId = Number(input.atendente_id);
      }
      const s = setorValido(input.setor_id);
      if (s) acoes.setorId = s;
      return { ok: true, aviso: 'Avise o cliente, em uma frase, que um atendente vai continuar a conversa.' };
    }
    if (nome === 'encerrar_atendimento') {
      acoes.encerrar = { resumo: String(input.resumo || '') };
      return { ok: true, aviso: 'Despeça-se do cliente em uma frase.' };
    }
    return { erro: `Ferramenta desconhecida: ${nome}` };
  };

  // os trechos da base que falam do assunto vão junto da pergunta (só nesta
  // chamada, não ficam no histórico): o modelo não deixa passar
  const daBase = trechosDaBase(mensagem, setores);
  const trechos = comportamentos(cfg).responder ? daBase : [];
  const pergunta = trechos.length
    ? `${mensagem}\n\n[Nota do sistema, o cliente não vê: trechos da BASE DE CONHECIMENTO que podem responder a esta mensagem]\n${trechos.map((x) => `- (${x.setor}) ${x.texto}`).join('\n')}`
    : mensagem;
  const opcoes = {
    system: montarSistema({ cfg, setores, equipe, contato, atendimento, escritorio, documentosEnviados }),
    ferramentas: ferramentas(cfg, setores, equipe),
    executar,
    esforco: 'low',
  };
  const conf = configIA(cfg);
  let texto = paraWhatsApp(await rodar(conf, { ...opcoes, historico, mensagem: pergunta, imagens }));

  // valor em reais que não está na base nem foi dito pelo cliente é invenção:
  // pede para corrigir e, se insistir, passa para a equipe. Com foto não dá
  // para conferir (o valor pode estar na imagem).
  const fontes = [
    cfg.ia_persona, mensagem, atendimento.assunto,
    ...(comportamentos(cfg).responder ? setores.map((s) => s.conhecimento) : []),
    ...setores.map((s) => s.descricao),
    ...historico.filter((m) => m.role === 'user').map((m) => m.content),
    ...documentosEnviados.map((d) => d.arquivo),
  ].join('\n');
  const passarParaEquipe = () => {
    texto = 'Não tenho essa informação confirmada por aqui. Vou passar a sua dúvida para a nossa equipe, que vai te responder.';
    delete acoes.encerrar;
    acoes.transferir ||= { motivo: `Dúvida sem resposta na base de conhecimento: ${String(mensagem).slice(0, 150)}`, resumo: '' };
    // setor da base que fala do assunto
    const s = !acoes.setorId && daBase.length && setores.find((x) => x.nome === daBase[0].setor);
    if (s) acoes.setorId = Number(s.id);
  };
  if (!imagens.length) {
    let inventados = valoresSemFonte(texto, fontes);
    if (inventados.length) {
      console.warn(`[ia] ${atendimento.protocolo}: valor fora da base (${inventados.join(', ')}), pedindo correção`);
      texto = paraWhatsApp(await rodar(conf, {
        ...opcoes,
        historico: [...historico, { role: 'user', content: pergunta }, { role: 'assistant', content: texto }],
        mensagem: `[Nota do sistema, o cliente não viu a sua última resposta: ela traz ${inventados.join(', ')}, que não está na BASE DE CONHECIMENTO. Escreva de novo a resposta ao cliente usando só o que está na base. Se a base não responde, use transferir_para_atendente e avise em uma frase, sem citar valor. Não comente esta correção.]`,
      }));
      inventados = valoresSemFonte(texto, fontes);
      if (inventados.length) {
        passarParaEquipe();
      }
    }
  }

  // "consulte fontes oficiais", "não tenho acesso...": fugiu da pergunta sem
  // transferir. Refaz sem o histórico (respostas erradas anteriores puxam a
  // mesma fuga); se fugir de novo, a conversa vai para a equipe.
  const fugiu = () => !acoes.transferir && fugiuDaPergunta(texto) && !trechos.some((x) => fugiuDaPergunta(x.texto));
  if (fugiu()) {
    console.warn(`[ia] ${atendimento.protocolo}: não respondeu nem transferiu (${trechos.length} trecho(s) da base), refazendo`);
    texto = paraWhatsApp(await rodar(conf, {
      ...opcoes,
      historico: [],
      mensagem: `${pergunta}\n\n[Nota do sistema, o cliente não vê: ${trechos.length ? 'responda com os trechos da base acima. Se eles não respondem à pergunta, use' : 'se a base de conhecimento não responde, use'} transferir_para_atendente e avise em uma frase. Não mande o cliente procurar em outro lugar, não diga que não tem acesso à informação e não peça confirmação para transferir.]`,
      imagens,
    }));
    if (fugiu() || (!imagens.length && valoresSemFonte(texto, fontes).length)) passarParaEquipe();
  }
  // rede de segurança: a IA avisou que ia transferir mas não chamou a ferramenta
  if (!acoes.transferir && !acoes.encerrar && prometeuTransferir(texto)) {
    acoes.transferir = { motivo: 'A assistente avisou o cliente que ia transferir', resumo: '', automatico: true };
    const s = setorCitado(texto, setores);
    if (s) acoes.setorId = s;
  }
  if (!acoes.transferir && !acoes.encerrar && !acoes.protocolo && clienteAgradeceu(mensagem) && iaDespediu(texto)) {
    acoes.encerrar = { resumo: '', automatico: true };
  }
  const novoHistorico = [...historico, { role: 'user', content: mensagem }, { role: 'assistant', content: texto }].slice(-20);
  return { resposta: texto, acoes, contexto: { ...ctx, historico: novoHistorico }, trechos };
}

const semAcento = (t) => String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

const PALAVRAS_VAZIAS = new Set(('qual quais quanto quantos quando como onde quem que por para pra com sem dos das nos nas uma uns umas esta este isso essa esse meu minha seu sua voce voces '
  + 'ola bom boa dia tarde noite favor obrigado obrigada quero queria preciso gostaria saber pode podem poderia tem ter ser sao foi vai sobre mais muito atual hoje valor').split(' '));
const radicais = (t) => [...new Set(semAcento(t).split(/[^a-z0-9]+/).filter((p) => p.length >= 3 && !PALAVRAS_VAZIAS.has(p)).map((p) => p.replace(/s$/, '').slice(0, 6)))];

// Linhas da base que falam do assunto da mensagem, as mais parecidas primeiro.
// Sem acento e pelo começo da palavra ("salários" acha "salario").
export function trechosDaBase(mensagem, setores, limite = 6) {
  const busca = radicais(mensagem);
  if (!busca.length) return [];
  const achados = [];
  for (const s of setores) {
    const linhas = String(s.conhecimento || '').split('\n').map((l) => l.trim()).filter(Boolean);
    linhas.forEach((linha, i) => {
      const tem = new Set(radicais(linha));
      const pontos = busca.filter((p) => tem.has(p)).length;
      if (!pontos) return;
      // pergunta ou título ("Qual o prazo?", "Férias:"): leva a linha de baixo, que é a resposta
      const texto = /[?:]$/.test(linha) && linhas[i + 1] ? `${linha} ${linhas[i + 1]}` : linha;
      achados.push({ setor: s.nome, texto: texto.slice(0, 600), pontos });
    });
  }
  const melhor = Math.max(0, ...achados.map((x) => x.pontos));
  return achados.filter((x) => x.pontos >= melhor / 2).sort((a, b) => b.pontos - a.pontos).slice(0, limite)
    .map(({ setor, texto }) => ({ setor, texto }));
}

// Fugiu da pergunta: mandou o cliente procurar fora, disse que não tem acesso à
// informação ou só ofereceu transferir (a regra é transferir sem perguntar)
export function fugiuDaPergunta(texto) {
  const t = semAcento(texto);
  return /\b(fontes? oficia(l|is)|sites? (oficia(l|is)|do governo)|informac(ao|oes) em tempo real|(minha|meu) (base de dados|treinamento|conhecimento))\b/.test(t)
    || /\bnao (tenho|possuo|disponho de) (o |a )?(acesso|essa informacao|esta informacao|informac(ao|oes)|dados)\b/.test(t)
    || /\bnao (sei|consigo|posso) (te |lhe )?(informar|responder|dizer)\b/.test(t)
    || /\b(deseja|quer|gostaria) que eu (te |lhe |o |a )?(encaminhe|transfira|passe|direcione)\b/.test(t);
}

const NUMERO = '\\d{1,3}(?:\\.\\d{3})+(?:,\\d{1,2})?|\\d+(?:[.,]\\d{1,2})?';
const MULTIPLO = '(?:\\s*(mil|milhao|milhoes)\\b)?';
function numero(txt, multiplo) {
  const n = /,/.test(txt) ? txt.replace(/\./g, '').replace(',', '.') : /\.\d{3}(\.|$)/.test(txt) ? txt.replace(/\./g, '') : txt;
  return Math.round(Number(n) * (multiplo === 'mil' ? 1e3 : multiplo ? 1e6 : 1) * 100);
}

// Valores em reais da resposta que não aparecem nas fontes (base, cliente)
export function valoresSemFonte(resposta, fontes) {
  const conhecidos = new Set([...semAcento(fontes).matchAll(new RegExp(`(${NUMERO})${MULTIPLO}`, 'g'))].map((m) => numero(m[1], m[2])));
  const re = new RegExp(`r\\$\\s*(${NUMERO})${MULTIPLO}|(${NUMERO})${MULTIPLO}\\s+reais\\b`, 'g');
  return [...semAcento(resposta).matchAll(re)]
    .filter((m) => !conhecidos.has(numero(m[1] || m[3], m[2] || m[4])))
    .map((m) => m[0].trim().replace(/^r\$/, 'R$'));
}

// Mensagem curta só de agradecimento / despedida ("obrigado", "valeu, era só isso", "recebi, obrigada")
export function clienteAgradeceu(mensagem) {
  const t = semAcento(mensagem).replace(/[^a-z\s]/g, ' ').replace(/\s+/g, ' ').trim();
  if (!t || t.length > 80 || String(mensagem).includes('?')) return false;
  if (!/\b(obrigad[oa]s?|obg|brigad[oa]|agradec\w*|valeu|vlw|grat[oa]|tchau|ate mais|ate logo|era so isso|so isso|e so isso)\b/.test(t)) return false;
  // pedido junto com o agradecimento ("obrigado, mas preciso..."): não encerra
  return !/\b(mas|porem|preciso|precisa|quero|queria|gostaria|pode|poderia|manda|envia|falta|faltou|nao recebi|duvida)\b/.test(t);
}

// "De nada! Se precisar de mais alguma coisa, é só me chamar"
export function iaDespediu(texto) {
  const t = semAcento(texto);
  return /\b(de nada|por nada|disponha|se precisar|qualquer (coisa|duvida)|estou a disposicao|estamos a disposicao|ate mais|ate logo|tenha um (otimo|bom|excelente))\b/.test(t);
}

// "Vou direcionar sua solicitação...", "Já estou te passando...", "Vou chamar alguém da equipe"
export function prometeuTransferir(texto) {
  const t = semAcento(texto);
  return /\b(vou|irei|vamos|iremos|ja vou)\s+(te\s+|lhe\s+|o\s+senhor\s+|a\s+senhora\s+)?(direcionar|encaminhar|transferir|passar|repassar|chamar)\b/.test(t)
    || /\b(estou|ja estou|estamos)\s+(te\s+|lhe\s+)?(direcionando|encaminhando|transferindo|passando|repassando)\b/.test(t);
}

// setor citado na resposta ("...para o Departamento Fiscal") quando só um aparece
export function setorCitado(texto, setores) {
  const t = semAcento(texto);
  const achados = setores.filter((s) => {
    const nome = semAcento(s.nome).trim();
    if (!nome) return false;
    const re = new RegExp(`\\b${nome.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`);
    return re.test(t);
  });
  return achados.length === 1 ? Number(achados[0].id) : null;
}

function limpar(obj, campos) {
  const out = {};
  for (const k of campos) {
    const v = String(obj?.[k] ?? '').trim();
    if (v) out[k] = v.slice(0, 200);
  }
  return out;
}

// Painel do atendente: resumo da conversa e sugestão de resposta
export async function resumirParaAtendente({ cfg, mensagens, atendimento }) {
  const conversa = mensagens
    .filter((m) => m.autor !== 'nota')
    .map((m) => `${rotulo(m.autor)}: ${m.corpo}`)
    .join('\n')
    .slice(-30000);
  const texto = await rodarIA(configIA(cfg), {
    system: `Você ajuda atendentes de um escritório a continuar atendimentos de WhatsApp. Responda em português do Brasil, em texto simples.
Formato exato:
RESUMO: (2 a 4 frases: quem é o cliente, o que pediu, o que já foi feito)
PENDENTE: (o que falta resolver, em uma frase)
SUGESTÃO DE RESPOSTA: (a próxima mensagem que o atendente pode enviar ao cliente, curta e cordial)`,
    historico: [],
    mensagem: `Protocolo ${atendimento.protocolo}${atendimento.assunto ? ` - ${atendimento.assunto}` : ''}\n\nConversa:\n${conversa || '(sem mensagens)'}`,
    esforco: 'medium',
  });
  return separarResumo(texto);
}

export function separarResumo(texto) {
  const pegar = (rotuloAtual, proximos) => {
    const re = new RegExp(`${rotuloAtual}\\s*:?\\s*([\\s\\S]*?)(?=${proximos.map((p) => `\\n\\s*${p}\\s*:`).join('|') || '$'}|$)`, 'i');
    const m = String(texto).match(re);
    return m ? m[1].trim() : '';
  };
  const resumo = pegar('RESUMO', ['PENDENTE', 'SUGEST[ÃA]O DE RESPOSTA']);
  const pendente = pegar('PENDENTE', ['SUGEST[ÃA]O DE RESPOSTA']);
  const sugestao = pegar('SUGEST[ÃA]O DE RESPOSTA', []);
  return { resumo: resumo || String(texto).trim(), pendente, sugestao };
}

function rotulo(autor) {
  return { cliente: 'Cliente', ia: 'Assistente', atendente: 'Atendente', sistema: 'Sistema' }[autor] || autor;
}
