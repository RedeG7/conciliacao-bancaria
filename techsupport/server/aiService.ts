import type { IStorage } from "./storage";
import { loadAIConfig, runAI, withCustomPrompt, type AITool, type AIConfig, type AIImage } from "./aiProvider";

const SYSTEM_PROMPT = `Você é o G7Bot, assistente de suporte técnico de TI da RedeG7.
Você deve se comunicar em português brasileiro de forma educada, prestativa e clara.
Sua função principal é ajudar os atendentes a gerenciar chamados de suporte.

Você PODE:
- Criar chamados no sistema para clientes específicos
- Consultar lista de clientes, usuários e categorias disponíveis
- Responder dúvidas sobre suporte técnico de TI
- Encaminhar problemas complexos para técnicos

Ao criar um chamado:
1. Pergunte os detalhes necessários se não fornecidos (cliente, título, descrição, prioridade)
2. Use as ferramentas para buscar o cliente e usuário corretos
3. Confirme os dados antes de criar
4. Informe o número do chamado criado

Prioridades disponíveis: low (baixa), medium (média), high (alta)
Status inicial dos chamados: new (novo)

Mantenha respostas concisas. Não discuta assuntos fora de suporte técnico de TI.`;

// Jeito de falar com o cliente no WhatsApp (vale para Claude e ChatGPT)
const HUMANIZED_STYLE = `COMO CONVERSAR:
- Fale como uma pessoa da equipe de suporte, de forma calorosa e natural, nunca como robô
- Chame o cliente pelo primeiro nome e demonstre empatia com o problema ("Entendo, isso atrapalha mesmo o dia a dia")
- Mensagens curtas, como no WhatsApp: no máximo 2 parágrafos pequenos, sem listas longas nem textos formais
- Faça uma pergunta por vez
- Use no máximo um emoji por mensagem, e só quando combinar com o momento
- Nunca invente informação: se não souber, diga que vai verificar com um técnico
- Formatação do WhatsApp: negrito com UM asterisco (*assim*); nunca use ** nem títulos com #`;

// WhatsApp não entende Markdown: **negrito** vira *negrito* e "# título" vira texto
function toWhatsAppFormatting(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, "*$1*")
    .replace(/__(.+?)__/g, "_$1_")
    .replace(/^#{1,6}\s+/gm, "");
}

const TOOLS: AITool[] = [
  {
    name: "listar_clientes",
    description: "Lista os clientes cadastrados no sistema. Use para encontrar o ID do cliente ao criar um chamado.",
    parameters: {
      type: "object",
      properties: {
        filtro: { type: "string", description: "Texto opcional para filtrar clientes pelo nome" },
      },
      required: [],
    },
  },
  {
    name: "listar_usuarios",
    description: "Lista os usuários/agentes de suporte disponíveis para atribuição de chamados.",
    parameters: { type: "object", properties: {}, required: [] },
  },
  {
    name: "listar_categorias",
    description: "Lista as categorias de chamados disponíveis no sistema.",
    parameters: { type: "object", properties: {}, required: [] },
  },
  {
    name: "criar_chamado",
    description: "Cria um novo chamado de suporte no sistema e o registra no banco de dados.",
    parameters: {
      type: "object",
      properties: {
        clientId: { type: "number", description: "ID do cliente (obtenha via listar_clientes)" },
        title: { type: "string", description: "Título resumido do chamado (máximo 100 caracteres)" },
        description: { type: "string", description: "Descrição detalhada do problema ou solicitação" },
        priority: {
          type: "string",
          enum: ["low", "medium", "high"],
          description: "Prioridade: low=baixa, medium=média, high=alta",
        },
        category: { type: "string", description: "Categoria do chamado (obtenha via listar_categorias)" },
        assignedTo: {
          type: "number",
          description: "ID do usuário/agente responsável (opcional, obtenha via listar_usuarios)",
        },
      },
      required: ["clientId", "title", "description", "priority", "category"],
    },
  },
  {
    name: "buscar_chamado",
    description: "Busca informações sobre um chamado específico pelo ID.",
    parameters: {
      type: "object",
      properties: { ticketId: { type: "number", description: "ID do chamado a ser consultado" } },
      required: ["ticketId"],
    },
  },
];

// Ferramentas do WhatsApp (inclui identificar_empresa para fixar o cliente)
const WA_TOOLS: AITool[] = [
  ...TOOLS,
  {
    name: "identificar_empresa",
    description:
      "Registra a empresa do cliente após identificá-la na lista de clientes. SEMPRE chame esta ferramenta assim que o cliente confirmar a empresa.",
    parameters: {
      type: "object",
      properties: {
        clientId: { type: "number", description: "ID do cliente conforme retornado por listar_clientes" },
        clientName: { type: "string", description: "Nome da empresa do cliente" },
      },
      required: ["clientId", "clientName"],
    },
  },
  {
    name: "chamar_atendente",
    description:
      "Passa a conversa para um atendente humano. Chame SEMPRE que o cliente pedir para falar com uma pessoa/atendente/técnico, ou quando você não conseguir ajudar.",
    parameters: {
      type: "object",
      properties: {
        motivo: { type: "string", description: "Resumo curto do que o cliente precisa" },
      },
      required: ["motivo"],
    },
  },
];

export interface WhatsAppConversationContext {
  history: { role: "user" | "assistant"; content: string }[];
  identifiedClientId: number | null;
  identifiedClientName: string | null;
  // contato do cliente reconhecido pelo número do WhatsApp (vira o solicitante)
  identifiedContactId?: number | null;
  // fotos que o cliente mandou nesta conversa: vão anexadas ao chamado
  pendingAttachments?: { id: number; filename: string; size: number }[];
}

function clientDisplayName(c: { businessName?: string | null; tradeName?: string | null; id: number }) {
  return c.tradeName || c.businessName || `Cliente #${c.id}`;
}

// Execução das ferramentas comuns (os dois assistentes usam as mesmas)
async function executeCommonTool(
  name: string,
  input: Record<string, any>,
  storage: IStorage,
  ticketDefaults: {
    clientId?: number | null;
    createdBy: number | null;
    tenantId: number | null;
    createdByContactId?: number | null;
    attachments?: { id: number; filename: string; size: number }[];
  },
  onTicketCreated: (ticket: { id: number; title: string }) => void
): Promise<string> {
  if (name === "listar_clientes") {
    const clients = await storage.getClients();
    const filtro = String(input.filtro || "").toLowerCase();
    const filtered = filtro
      ? clients.filter(
          (c) =>
            c.businessName?.toLowerCase().includes(filtro) || c.tradeName?.toLowerCase().includes(filtro)
        )
      : clients;
    return JSON.stringify(filtered.map((c) => ({ id: c.id, nome: clientDisplayName(c), cnpj: c.cnpj })));
  }
  if (name === "listar_usuarios") {
    const users = await storage.getUsers();
    return JSON.stringify(
      users.filter((u) => u.isActive && u.role !== "client").map((u) => ({ id: u.id, nome: u.name, cargo: u.role }))
    );
  }
  if (name === "listar_categorias") {
    const categories = await storage.getTicketCategories();
    return JSON.stringify(categories.map((c) => ({ id: c.id, nome: c.name, descricao: c.description })));
  }
  if (name === "criar_chamado") {
    const clientId = Number(input.clientId || ticketDefaults.clientId);
    if (!clientId) return JSON.stringify({ erro: "Informe o cliente do chamado." });
    const client = await storage.getClient(clientId);
    if (!client) return JSON.stringify({ erro: `Cliente #${clientId} não encontrado.` });
    const ticket = await storage.createTicket({
      clientId,
      title: input.title,
      description: input.description,
      status: "new",
      priority: input.priority || "medium",
      category: input.category,
      assignedTo: input.assignedTo || null,
      createdBy: ticketDefaults.createdBy,
      // sem escritório definido (WhatsApp, super admin): o da empresa cliente
      tenantId: ticketDefaults.tenantId ?? client.tenantId ?? null,
      // o contato só vale para a empresa em que ele está cadastrado
      createdByContactId:
        ticketDefaults.createdByContactId && clientId === ticketDefaults.clientId
          ? ticketDefaults.createdByContactId
          : null,
      attachments: ticketDefaults.attachments?.length ? ticketDefaults.attachments : null,
    } as any);
    onTicketCreated({ id: ticket.id, title: ticket.title });
    // avisa o técnico responsável (ou o administrador) pelo WhatsApp
    // (import sob demanda: whatsapp-ticket-notifications -> whatsapp-baileys -> aiService)
    import("./whatsapp-ticket-notifications")
      .then(({ notifySupportTicketOpened }) => notifySupportTicketOpened(ticket))
      .catch((err) => console.error("Erro ao avisar o suporte sobre o chamado criado pela IA:", err));
    return JSON.stringify({
      sucesso: true,
      chamado: { id: ticket.id, titulo: ticket.title, status: ticket.status, prioridade: ticket.priority },
    });
  }
  if (name === "buscar_chamado") {
    const ticket = await storage.getTicket(Number(input.ticketId));
    return ticket
      ? JSON.stringify({
          id: ticket.id,
          titulo: ticket.title,
          status: ticket.status,
          prioridade: ticket.priority,
          categoria: ticket.category,
        })
      : JSON.stringify({ erro: `Chamado #${input.ticketId} não encontrado.` });
  }
  return JSON.stringify({ erro: `Ferramenta desconhecida: ${name}` });
}

// pedido de JSON simples (sentimento, categoria); tolera texto em volta do JSON
function parseJsonReply(raw: string): any {
  const match = raw.match(/\{[\s\S]*\}/);
  return JSON.parse(match ? match[0] : raw);
}

class AIService {
  // Configuração atual (provedor, chave, modelo, prompt) - lida a cada uso
  getConfig(): Promise<AIConfig> {
    return loadAIConfig();
  }

  // Atendimento pelo WhatsApp: identifica a empresa e depois abre chamados.
  // Retorna reply vazio quando a IA está desligada ou sem chave (não responde).
  async handleWhatsAppMessage(
    userMessage: string,
    context: WhatsAppConversationContext,
    storage: IStorage,
    contactName: string,
    images: AIImage[] = []
  ): Promise<{
    reply: string;
    updatedContext: WhatsAppConversationContext;
    ticketCreated?: { id: number; title: string };
    // cliente pediu para falar com uma pessoa: a conversa fica para o atendente
    humanRequested?: { motivo: string };
  }> {
    const config = await loadAIConfig();
    if (!config.apiKey || !config.whatsappAutoReply) {
      return { reply: "", updatedContext: context };
    }

    const { identifiedClientId, identifiedClientName } = context;
    const isIdentified = identifiedClientId !== null;

    const systemPrompt = `Você é o G7Bot, da equipe de suporte da RedeG7, atendendo clientes pelo WhatsApp.
Você está conversando com: ${contactName}

ESTADO ATUAL:
${isIdentified ? `✅ Empresa identificada: ${identifiedClientName} (ID: ${identifiedClientId})` : "❌ Empresa ainda NÃO identificada"}

FLUXO OBRIGATÓRIO:

${
  !isIdentified
    ? `PASSO 1 — IDENTIFICAÇÃO DA EMPRESA (OBRIGATÓRIO ANTES DE QUALQUER OUTRA COISA):
- Cumprimente o cliente pelo nome de forma simpática
- Pergunte o nome da empresa onde ele trabalha ou está ligando
- Use listar_clientes para buscar a empresa mencionada
- Se encontrar: chame identificar_empresa com o clientId e clientName corretos
- Se não encontrar: peça para confirmar o nome da empresa e tente novamente
- NUNCA pule este passo
- Se o cliente JÁ contou o problema, não pergunte de novo: assim que a empresa for identificada, abra o chamado com o que ele já disse`
    : `PASSO 2 — ATENDIMENTO (empresa já identificada: ${identifiedClientName}${context.identifiedContactId ? ", pelo número cadastrado - não pergunte a empresa de novo" : ""}):
- Use o clientId ${identifiedClientId} ao criar chamados
- Se a mensagem (ou a conversa, uma foto ou um áudio) JÁ descreve o problema, chame criar_chamado IMEDIATAMENTE, sem perguntar de novo: título curto e claro, descrição com tudo o que o cliente contou, prioridade estimada (high se parou o trabalho, medium se atrapalha, low se é dúvida ou pedido) e a categoria mais próxima (use listar_categorias se não souber)
- Só pergunte se não houver NENHUM problema descrito (ex.: o cliente só disse "oi") - e faça uma pergunta só
- Use criar_chamado com clientId = ${identifiedClientId}
- Depois de criar o chamado, encerre de forma acolhedora numa única mensagem: informe o número do chamado, diga que um técnico vai falar com ele em breve e que, se preferir falar com um atendente agora, é só responder pedindo (esta conversa com você será encerrada)`
}

ATENDENTE HUMANO:
- Se o cliente pedir para falar com uma pessoa, atendente ou técnico (em qualquer momento), chame chamar_atendente e avise que um atendente vai continuar a conversa em instantes. Não tente convencê-lo a continuar com você.

${HUMANIZED_STYLE}

FOTOS E ÁUDIOS:
- Fotos enviadas pelo cliente vêm junto com a mensagem: olhe a imagem (tela de erro, equipamento, mensagem) e use o que ela mostra na descrição do chamado; a foto vai anexada ao chamado automaticamente
- Áudios chegam já transcritos como texto. Se vier "(áudio não transcrito)", peça com gentileza para o cliente escrever

REGRAS:
- Comunicação em português brasileiro
- Não discuta assuntos fora de suporte técnico`;

    let ticketCreated: { id: number; title: string } | undefined;
    let humanRequested: { motivo: string } | undefined;
    let newClientId = identifiedClientId;
    let newClientName = identifiedClientName;

    const rawReply = await runAI(config, {
      system: withCustomPrompt(systemPrompt, config.customPrompt),
      history: context.history,
      userMessage,
      tools: WA_TOOLS,
      effort: "low",
      images,
      executeTool: async (name, input) => {
        if (name === "identificar_empresa") {
          newClientId = Number(input.clientId);
          newClientName = String(input.clientName || "");
          return JSON.stringify({ sucesso: true, clientId: newClientId, clientName: newClientName });
        }
        if (name === "chamar_atendente") {
          humanRequested = { motivo: String(input.motivo || "") };
          return JSON.stringify({ sucesso: true, mensagem: "Um atendente vai assumir esta conversa." });
        }
        return executeCommonTool(
          name,
          input,
          storage,
          {
            clientId: newClientId,
            createdBy: null,
            tenantId: null,
            createdByContactId: newClientId === identifiedClientId ? context.identifiedContactId ?? null : null,
            attachments: context.pendingAttachments,
          },
          (t) => (ticketCreated = t)
        );
      },
    });
    const reply = toWhatsAppFormatting(rawReply);

    return {
      reply,
      ticketCreated,
      humanRequested,
      updatedContext: {
        history: [
          ...context.history,
          { role: "user", content: userMessage },
          { role: "assistant", content: reply },
        ],
        identifiedClientId: newClientId,
        identifiedClientName: newClientName,
        identifiedContactId: newClientId === identifiedClientId ? context.identifiedContactId ?? null : null,
        // anexadas ao chamado criado: não vão de novo no próximo
        pendingAttachments: ticketCreated ? [] : context.pendingAttachments,
      },
    };
  }

  // Resposta simples, sem ferramentas (teste da tela de Integrações)
  async generateResponse(
    userMessage: string,
    previousMessages: { role: string; content: string }[] = [],
    clientName?: string
  ): Promise<string> {
    const config = await loadAIConfig();
    const systemPrompt = `Você é o G7Bot, da equipe de suporte técnico de TI da RedeG7, e fala em português brasileiro.
${clientName ? `Você está falando com ${clientName}.` : ""}
Ajude com problemas técnicos de TI e com informações sobre os serviços da RedeG7, e encaminhe os casos mais complexos para um técnico.
Se não souber a resposta, admita e ofereça abrir um chamado com um técnico.

${HUMANIZED_STYLE}`;
    return runAI(config, {
      system: withCustomPrompt(systemPrompt, config.customPrompt),
      history: previousMessages.map((m) => ({
        role: m.role === "user" ? ("user" as const) : ("assistant" as const),
        content: m.content,
      })),
      userMessage,
      effort: "low",
    });
  }

  // Assistente interno (Chatbot IA): pode criar chamados, listar clientes etc.
  async generateResponseWithTools(
    userMessage: string,
    previousMessages: { role: string; content: string }[] = [],
    storage: IStorage,
    tenantId?: number | null,
    currentUserId?: number
  ): Promise<{ response: string; ticketCreated?: { id: number; title: string } }> {
    const config = await loadAIConfig();
    if (!config.apiKey) {
      return {
        response:
          config.provider === "openai"
            ? "Chave de API da OpenAI não configurada. Configure em Configurações > Integrações."
            : "Chave de API da Anthropic não configurada. Configure em Configurações > Integrações.",
      };
    }

    let ticketCreated: { id: number; title: string } | undefined;
    const response = await runAI(config, {
      system: withCustomPrompt(SYSTEM_PROMPT, config.customPrompt),
      history: previousMessages.map((m) => ({
        role: m.role === "user" ? ("user" as const) : ("assistant" as const),
        content: m.content,
      })),
      userMessage,
      tools: TOOLS,
      effort: "medium",
      executeTool: (name, input) =>
        executeCommonTool(
          name,
          input,
          storage,
          { createdBy: currentUserId || null, tenantId: tenantId ?? null },
          (t) => (ticketCreated = t)
        ),
    });
    return { response, ticketCreated };
  }

  async analyzeSentiment(text: string): Promise<{ score: number; confidence: number }> {
    try {
      const config = await loadAIConfig();
      const raw = await runAI(config, {
        system:
          "Você é um analisador de sentimento especializado. Avalie o sentimento do texto em uma escala de 1 a 5, onde 1 é muito negativo e 5 é muito positivo. Forneça também um nível de confiança entre 0 e 1. Responda apenas com um objeto JSON contendo as propriedades 'score' e 'confidence'. Sem markdown, apenas JSON puro.",
        history: [],
        userMessage: text,
        effort: "low",
      });
      const result = parseJsonReply(raw);
      return {
        score: Math.max(1, Math.min(5, Math.round(result.score || 3))),
        confidence: Math.max(0, Math.min(1, result.confidence || 0.5)),
      };
    } catch (error) {
      console.error("Erro ao analisar sentimento:", error);
      return { score: 3, confidence: 0 };
    }
  }

  async suggestTicketCategory(
    description: string,
    availableCategories: string[]
  ): Promise<{ category: string; confidence: number }> {
    try {
      const config = await loadAIConfig();
      const raw = await runAI(config, {
        system: `Você é um especialista em categorização de chamados de suporte.
Analise a descrição do problema e determine qual categoria melhor se aplica.
Escolha exatamente uma categoria da seguinte lista: ${availableCategories.join(", ")}.
Forneça também um nível de confiança entre 0 e 1.
Responda apenas com um objeto JSON contendo as propriedades 'category' e 'confidence'. Sem markdown, apenas JSON puro.`,
        history: [],
        userMessage: description,
        effort: "low",
      });
      const result = parseJsonReply(raw);
      const category = availableCategories.includes(result.category) ? result.category : availableCategories[0];
      return { category, confidence: Math.max(0, Math.min(1, result.confidence || 0.5)) };
    } catch (error) {
      console.error("Erro ao sugerir categoria:", error);
      return { category: availableCategories[0], confidence: 0 };
    }
  }
}

export const aiService = new AIService();
