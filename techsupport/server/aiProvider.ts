import Anthropic from "@anthropic-ai/sdk";
import OpenAI, { toFile } from "openai";
import { pool } from "./db";

// Provedor de IA configurável pela tela (Configurações > Integrações):
// Claude (Anthropic) ou ChatGPT (OpenAI), com a chave, o modelo e o prompt de
// atendimento guardados em system_settings. A chave da Anthropic também pode
// vir do ambiente (ANTHROPIC_API_KEY), como antes.

export type AIProviderName = "anthropic" | "openai";

export const DEFAULT_MODELS: Record<AIProviderName, string> = {
  anthropic: "claude-opus-5-5",
  openai: "gpt-4o",
};

// chaves de system_settings usadas aqui
export const AI_SETTING_KEYS = [
  "aiProvider",
  "aiAnthropicApiKey",
  "aiAnthropicModel",
  "aiOpenaiApiKey",
  "aiOpenaiModel",
  "aiCustomPrompt",
  "aiWhatsappAutoReply",
] as const;

// chaves que nunca voltam para a tela (só "configurada: sim/não")
export const AI_SECRET_KEYS = ["aiAnthropicApiKey", "aiOpenaiApiKey"] as const;

export interface AIConfig {
  provider: AIProviderName;
  apiKey: string;
  model: string;
  customPrompt: string;
  whatsappAutoReply: boolean;
}

export async function loadAIConfig(): Promise<AIConfig> {
  const result = await pool.query(
    "SELECT key, value FROM system_settings WHERE key = ANY($1)",
    [AI_SETTING_KEYS as unknown as string[]]
  );
  const s: Record<string, string> = {};
  for (const row of result.rows as { key: string; value: string }[]) s[row.key] = row.value ?? "";

  const provider: AIProviderName = s.aiProvider === "openai" ? "openai" : "anthropic";
  const apiKey =
    provider === "openai"
      ? (s.aiOpenaiApiKey || "").trim()
      : (s.aiAnthropicApiKey || process.env.ANTHROPIC_API_KEY || "").trim();
  const model =
    (provider === "openai" ? s.aiOpenaiModel : s.aiAnthropicModel)?.trim() || DEFAULT_MODELS[provider];

  return {
    provider,
    apiKey,
    model,
    customPrompt: (s.aiCustomPrompt || "").trim(),
    whatsappAutoReply: s.aiWhatsappAutoReply !== "false",
  };
}

// Ferramenta neutra (vale para os dois provedores): JSON Schema dos parâmetros
export interface AITool {
  name: string;
  description: string;
  parameters: {
    type: "object";
    properties: Record<string, unknown>;
    required: string[];
  };
}

export interface AITurn {
  role: "user" | "assistant";
  content: string;
}

export interface RunOptions {
  system: string;
  history: AITurn[];
  userMessage: string;
  tools?: AITool[];
  executeTool?: (name: string, input: Record<string, any>) => Promise<string>;
  // "low" para conversa (WhatsApp), "medium" para o assistente interno
  effort?: "low" | "medium";
  // fotos enviadas junto com a mensagem (o modelo vê a imagem)
  images?: AIImage[];
}

export interface AIImage {
  mediaType: string; // image/jpeg, image/png, image/webp ou image/gif
  base64: string;
}

const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp", "image/gif"];

const MAX_TOOL_ROUNDS = 8;
const REFUSAL_REPLY =
  "Desculpe, não consigo ajudar com isso por aqui. Vou pedir para um de nossos técnicos falar com você.";

export class AINotConfiguredError extends Error {
  constructor(provider: AIProviderName) {
    super(
      provider === "openai"
        ? "Chave de API da OpenAI não configurada"
        : "Chave de API da Anthropic não configurada"
    );
  }
}

// Instruções de quem administra o sistema sobre o jeito de responder
export function withCustomPrompt(system: string, customPrompt: string): string {
  if (!customPrompt) return system;
  return `${system}

INSTRUÇÕES DO ESCRITÓRIO SOBRE COMO RESPONDER (siga sempre, sem contrariar as regras acima):
${customPrompt}`;
}

// Roda a conversa (com ferramentas, se houver) até a resposta final em texto
export async function runAI(config: AIConfig, opts: RunOptions): Promise<string> {
  if (!config.apiKey) throw new AINotConfiguredError(config.provider);
  return config.provider === "openai" ? runOpenAI(config, opts) : runAnthropic(config, opts);
}

async function runAnthropic(config: AIConfig, opts: RunOptions): Promise<string> {
  const client = new Anthropic({ apiKey: config.apiKey });
  const tools: Anthropic.Beta.Messages.BetaTool[] = (opts.tools || []).map((t) => ({
    name: t.name,
    description: t.description,
    input_schema: t.parameters,
  }));
  const images = (opts.images || []).filter((i) => IMAGE_TYPES.includes(i.mediaType));
  const messages: Anthropic.Beta.Messages.BetaMessageParam[] = [
    ...opts.history.map((m) => ({ role: m.role, content: m.content })),
    {
      role: "user",
      content: images.length
        ? [
            ...images.map((i) => ({
              type: "image" as const,
              source: { type: "base64" as const, media_type: i.mediaType as "image/jpeg", data: i.base64 },
            })),
            { type: "text" as const, text: opts.userMessage },
          ]
        : opts.userMessage,
    },
  ];
  // recusa do modelo padrão: a própria API refaz o pedido no modelo reserva
  const fallback =
    config.model === DEFAULT_MODELS.anthropic
      ? { betas: ["server-side-fallback-2026-07-01"], fallbacks: [{ model: "claude-opus-4-8" }] }
      : {};

  for (let round = 0; round < MAX_TOOL_ROUNDS; round++) {
    const response = await client.beta.messages.create({
      model: config.model,
      max_tokens: 16000,
      system: opts.system,
      messages,
      ...(tools.length ? { tools } : {}),
      output_config: { effort: opts.effort || "low" },
      ...fallback,
    });

    if (response.stop_reason === "refusal") return REFUSAL_REPLY;

    const text = response.content
      .filter((b): b is Anthropic.Beta.Messages.BetaTextBlock => b.type === "text")
      .map((b) => b.text)
      .join("\n")
      .trim();

    if (response.stop_reason !== "tool_use" || !opts.executeTool) {
      return text || "Desculpe, não consegui processar sua solicitação.";
    }

    // devolve o turno inteiro (com os blocos de raciocínio) antes dos resultados
    messages.push({ role: "assistant", content: response.content as Anthropic.Beta.Messages.BetaContentBlockParam[] });
    const results: Anthropic.Beta.Messages.BetaToolResultBlockParam[] = [];
    for (const block of response.content) {
      if (block.type !== "tool_use") continue;
      results.push({
        type: "tool_result",
        tool_use_id: block.id,
        content: await safeExecute(opts.executeTool, block.name, block.input as Record<string, any>),
      });
    }
    messages.push({ role: "user", content: results });
  }
  return "Desculpe, não consegui concluir sua solicitação. Por favor, tente novamente.";
}

async function runOpenAI(config: AIConfig, opts: RunOptions): Promise<string> {
  const client = new OpenAI({ apiKey: config.apiKey });
  const tools: OpenAI.Chat.Completions.ChatCompletionTool[] = (opts.tools || []).map((t) => ({
    type: "function",
    function: { name: t.name, description: t.description, parameters: t.parameters },
  }));
  const images = (opts.images || []).filter((i) => IMAGE_TYPES.includes(i.mediaType));
  const messages: OpenAI.Chat.Completions.ChatCompletionMessageParam[] = [
    { role: "system", content: opts.system },
    ...opts.history.map((m) => ({ role: m.role, content: m.content })),
    {
      role: "user",
      content: images.length
        ? [
            { type: "text" as const, text: opts.userMessage },
            ...images.map((i) => ({
              type: "image_url" as const,
              image_url: { url: `data:${i.mediaType};base64,${i.base64}` },
            })),
          ]
        : opts.userMessage,
    },
  ];

  for (let round = 0; round < MAX_TOOL_ROUNDS; round++) {
    const completion = await client.chat.completions.create({
      model: config.model,
      messages,
      ...(tools.length ? { tools } : {}),
    });
    const message = completion.choices[0]?.message;
    if (!message) return "Desculpe, não consegui processar sua solicitação.";
    if (message.refusal) return REFUSAL_REPLY;

    const calls = message.tool_calls || [];
    if (!calls.length || !opts.executeTool) {
      return (message.content || "").trim() || "Desculpe, não consegui processar sua solicitação.";
    }

    messages.push(message);
    for (const call of calls) {
      let input: Record<string, any> = {};
      try {
        input = JSON.parse(call.function.arguments || "{}");
      } catch {
        input = {};
      }
      messages.push({
        role: "tool",
        tool_call_id: call.id,
        content: await safeExecute(opts.executeTool, call.function.name, input),
      });
    }
  }
  return "Desculpe, não consegui concluir sua solicitação. Por favor, tente novamente.";
}

async function safeExecute(
  execute: (name: string, input: Record<string, any>) => Promise<string>,
  name: string,
  input: Record<string, any>
): Promise<string> {
  try {
    return await execute(name, input);
  } catch (err: any) {
    console.error(`Erro ao executar ferramenta ${name}:`, err);
    return JSON.stringify({ erro: err?.message || "Erro ao executar a ferramenta" });
  }
}

// Transcreve áudio (mensagem de voz do WhatsApp) com a chave da OpenAI salva em
// Configurações > Integrações - vale mesmo com o Claude como provedor, que não
// ouve áudio. Sem chave da OpenAI devolve null.
export async function transcribeAudio(audio: Buffer, mimetype: string): Promise<string | null> {
  const r = await pool.query("SELECT value FROM system_settings WHERE key = 'aiOpenaiApiKey'");
  const apiKey = String(r.rows[0]?.value || "").trim();
  if (!apiKey) return null;
  const ext = mimetype.includes("mpeg") ? "mp3" : mimetype.includes("mp4") ? "m4a" : "ogg";
  const client = new OpenAI({ apiKey });
  const result = await client.audio.transcriptions.create({
    file: await toFile(audio, `audio.${ext}`, { type: mimetype.split(";")[0] || "audio/ogg" }),
    model: "whisper-1",
    language: "pt",
  });
  return (result.text || "").trim() || null;
}

