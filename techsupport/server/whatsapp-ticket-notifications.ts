import type { Ticket } from "@shared/schema";
import { pool } from "./db";
import { storage } from "./storage";
import { whatsappBaileysService } from "./whatsapp-baileys";
import fs from "fs";
import path from "path";

async function resolveRecipient(ticket: Pick<Ticket, "clientId" | "createdByContactId">) {
  const client = await storage.getClient(ticket.clientId);
  if (!client) return null;

  if (ticket.createdByContactId) {
    const contact = await storage.getClientContact(ticket.createdByContactId);
    const phone = contact?.whatsapp || contact?.phone;
    if (contact?.isActive !== false && phone) {
      return { phone, name: contact.name || client.tradeName || client.businessName };
    }
  }

  const contacts = await storage.getClientContacts(ticket.clientId);
  const preferredContact =
    contacts.find((contact) => contact.isActive !== false && contact.isPrimary && (contact.whatsapp || contact.phone)) ||
    contacts.find((contact) => contact.isActive !== false && (contact.whatsapp || contact.phone));

  if (preferredContact) {
    return {
      phone: preferredContact.whatsapp || preferredContact.phone!,
      name: preferredContact.name || client.tradeName || client.businessName,
    };
  }

  return client.phone
    ? { phone: client.phone, name: client.tradeName || client.businessName }
    : null;
}

// Número no formato do WhatsApp: só dígitos, com o 55 do Brasil quando a
// pessoa cadastrou só DDD + número
export function normalizeWhatsAppNumber(phone: string): string {
  const digits = phone.replace(/\D/g, "");
  return digits.length === 10 || digits.length === 11 ? `55${digits}` : digits;
}

const PRIORITY_LABELS: Record<string, string> = {
  low: "Baixa", baixa: "Baixa",
  medium: "Média", media: "Média", normal: "Média",
  high: "Alta", alta: "Alta",
  urgent: "Urgente", urgente: "Urgente",
};

function firstName(name: string) {
  return (name || "").trim().split(/\s+/)[0] || name;
}

// Mensagem para o cliente: chamado aberto, em tom de conversa
export async function notifyTicketOpened(ticket: Ticket): Promise<boolean> {
  const recipient = await resolveRecipient(ticket);
  const status = await whatsappBaileysService.getStatus();
  if (!recipient || !status.isConnected) return false;

  const message =
    `Oi, ${firstName(recipient.name)}! Tudo bem? 😊\n\n` +
    `Recebemos o seu chamado e ele já está com a nossa equipe:\n` +
    `*#${ticket.id} - ${ticket.title}*\n\n` +
    `Fique tranquilo(a): em breve um dos nossos técnicos vai falar com você para resolver isso. ` +
    `Se quiser acrescentar alguma informação, é só responder por aqui.\n\n` +
    `Equipe de Suporte RedeG7`;

  const result = await whatsappBaileysService.sendMessage(normalizeWhatsAppNumber(recipient.phone), message, false);
  if (result.success) {
    console.log(`[WHATSAPP-NOTIFY] Abertura do chamado #${ticket.id} enviada para o contato vinculado`);
  }
  return result.success;
}

// Mensagem para o técnico responsável pelo chamado (WhatsApp do cadastro do
// usuário). Sem responsável ou sem WhatsApp cadastrado, vai para o número do
// administrador (Configurações > Integrações) só quando fallbackToAdmin -
// nas rotas da tela esse número já recebe o aviso por conta própria.
export async function notifySupportTicketOpened(
  ticket: Ticket,
  options: { fallbackToAdmin?: boolean } = { fallbackToAdmin: true }
): Promise<boolean> {
  const status = await whatsappBaileysService.getStatus();
  if (!status.isConnected) return false;

  // quem recebe o aviso geral de chamado sem responsável
  const alertNumbers = (await whatsappBaileysService.supportAlertNumbers()).map(normalizeWhatsAppNumber);

  let recipients: string[] = [];
  let name = "";
  if (ticket.assignedTo) {
    const user = await storage.getUser(ticket.assignedTo);
    // o WhatsApp do responsável não pode ser o próprio número do sistema
    if (user?.phone && user.isActive !== false && !whatsappBaileysService.isOwnNumber(user.phone)) {
      recipients = [normalizeWhatsAppNumber(user.phone)];
      name = user.name;
    }
  }
  if (!recipients.length) {
    if (!options.fallbackToAdmin) return false;
    recipients = alertNumbers;
    if (!recipients.length) return false;
  } else if (!options.fallbackToAdmin && alertNumbers.includes(recipients[0])) {
    // o administrador já recebeu o aviso geral de novo chamado
    return false;
  }

  const client = await storage.getClient(ticket.clientId);
  const contact = ticket.createdByContactId ? await storage.getClientContact(ticket.createdByContactId) : null;
  const clientName = client ? client.tradeName || client.businessName : `Cliente #${ticket.clientId}`;
  const appUrl = (process.env.APP_URL || "").replace(/\/$/, "");
  const description = ticket.description || "";

  const message =
    `${name ? `Oi, ${firstName(name)}! ` : ""}Chegou um novo chamado pra você 🛠️\n\n` +
    `*#${ticket.id} - ${ticket.title}*\n` +
    `🏢 Cliente: ${clientName}\n` +
    (contact ? `👤 Contato: ${contact.name}${contact.whatsapp || contact.phone ? ` (${contact.whatsapp || contact.phone})` : ""}\n` : "") +
    `📁 Categoria: ${ticket.category}\n` +
    `⚡ Prioridade: ${PRIORITY_LABELS[(ticket.priority || "").toLowerCase()] || ticket.priority}\n\n` +
    `📝 ${description.substring(0, 300)}${description.length > 300 ? "..." : ""}` +
    (appUrl ? `\n\nAbrir no sistema: ${appUrl}/tickets` : "");

  let sent = false;
  for (const phone of recipients) {
    const result = await whatsappBaileysService.sendMessage(phone, message, false);
    sent = sent || result.success;
  }
  if (sent) {
    console.log(`[WHATSAPP-NOTIFY] Chamado #${ticket.id} avisado ao suporte${name ? ` (${name})` : ""} - ${recipients.length} número(s)`);
  }
  return sent;
}

// Novo chamado aberto pela tela ou pelo portal: avisa o cliente e o técnico
export async function notifyNewTicket(ticket: Ticket): Promise<{ client: boolean; support: boolean }> {
  const [client, support] = await Promise.all([
    notifyTicketOpened(ticket).catch((error) => {
      console.error("Erro ao enviar mensagem para o cliente:", error);
      return false;
    }),
    notifySupportTicketOpened(ticket, { fallbackToAdmin: false }).catch((error) => {
      console.error("Erro ao avisar o técnico responsável:", error);
      return false;
    }),
  ]);
  return { client, support };
}

async function processDueReminders() {
  const status = await whatsappBaileysService.getStatus();
  if (!status.isConnected) return;

  const due = await pool.query(
    `SELECT *
       FROM tickets
      WHERE reminder_date IS NOT NULL
        AND reminder_date <= NOW()
        AND reminder_notified_at IS NULL
        AND status NOT IN ('closed', 'fechado', 'resolved', 'resolvido', 'cancelled', 'cancelado')
      ORDER BY reminder_date
      LIMIT 50`
  );

  for (const row of due.rows) {
    const ticket = await storage.getTicket(row.id);
    if (!ticket) continue;
    const recipient = await resolveRecipient(ticket);
    if (!recipient) continue;

    const reminderDate = new Date(row.reminder_date);
    const message =
      `⏰ *LEMBRETE DE ATENDIMENTO*\n\n` +
      `Olá, ${recipient.name}!\n\n` +
      `📋 *Chamado:* #${ticket.id}\n` +
      `📌 *Título:* ${ticket.title}\n` +
      `📅 *Lembrete:* ${reminderDate.toLocaleString("pt-BR")}\n` +
      (row.reminder_note ? `📝 *Observação:* ${row.reminder_note}\n` : "") +
      `\nEsta é uma notificação automática do Suporte RedeG7.`;

    const result = await whatsappBaileysService.sendMessage(normalizeWhatsAppNumber(recipient.phone), message, false);
    if (result.success) {
      await pool.query(
        `UPDATE tickets SET reminder_notified_at = NOW() WHERE id = $1 AND reminder_notified_at IS NULL`,
        [ticket.id]
      );
      console.log(`[WHATSAPP-NOTIFY] Lembrete do chamado #${ticket.id} enviado para o contato vinculado`);
    }
  }
}

let reminderTimer: NodeJS.Timeout | null = null;

export function startWhatsAppReminderScheduler() {
  if (reminderTimer) return;

  const run = () => {
    processDueReminders().catch((error) =>
      console.error("[WHATSAPP-NOTIFY] Erro ao processar lembretes:", error)
    );
  };

  setTimeout(run, 10_000);
  reminderTimer = setInterval(run, 60_000);
}

// Para onde mandar a mensagem ao cliente: WhatsApp do contato que abriu o
// chamado; senão a conversa do WhatsApp em que o G7Bot abriu o chamado; por
// último o telefone da empresa
async function closingRecipient(ticket: Ticket): Promise<{ to: string; name: string } | null> {
  const client = await storage.getClient(ticket.clientId);
  const clientName = client?.tradeName || client?.businessName || "";
  if (ticket.createdByContactId) {
    const contact = await storage.getClientContact(ticket.createdByContactId);
    const phone = contact?.whatsapp || contact?.phone;
    if (phone) return { to: normalizeWhatsAppNumber(phone), name: contact?.name || clientName };
  }
  const conv = await pool.query(
    "SELECT phone_number, contact_name FROM whatsapp_conversations WHERE ticket_id = $1 ORDER BY created_at DESC LIMIT 1",
    [ticket.id]
  );
  if (conv.rows[0]?.phone_number) {
    const ph: string = conv.rows[0].phone_number;
    return { to: ph.includes("@") ? ph : normalizeWhatsAppNumber(ph), name: conv.rows[0].contact_name || clientName };
  }
  if (client?.phone) return { to: normalizeWhatsAppNumber(client.phone), name: clientName };
  return null;
}

// Chamado finalizado: avisa o cliente no WhatsApp com o que foi feito, o
// anexo da finalização (se houver) e o link de avaliação
export async function notifyTicketClosed(
  ticket: Ticket,
  resolutionNote: string,
  options: { ratingToken?: string | null; attachmentFilename?: string | null } = {}
): Promise<{ sent: boolean; warning: string | null }> {
  if (!whatsappBaileysService.isConnected()) return { sent: false, warning: "WhatsApp não conectado - cliente não avisado" };
  const recipient = await closingRecipient(ticket);
  if (!recipient) return { sent: false, warning: "Cliente sem WhatsApp cadastrado - não avisado" };

  const appUrl = (process.env.APP_URL || "").replace(/\/$/, "");
  const ratingUrl = options.ratingToken && appUrl ? `${appUrl}/avaliacao/${options.ratingToken}` : null;
  const message =
    `Oi, ${firstName(recipient.name || "tudo bem")}! 😊\n\n` +
    `Seu chamado *#${ticket.id} - ${ticket.title}* foi finalizado ✅\n\n` +
    `🛠️ *O que foi feito:*\n${resolutionNote}\n\n` +
    (options.attachmentFilename ? `📎 Segue também o arquivo da finalização.\n\n` : "") +
    (ratingUrl ? `⭐ Como foi o atendimento? Avalie em um clique:\n${ratingUrl}\n\n` : "") +
    `Se o problema voltar, é só responder esta mensagem.\nEquipe de Suporte RedeG7`;

  // vai para a conversa do cliente no Chat (histórico do atendimento)
  const result = await whatsappBaileysService.sendMessage(recipient.to, message, true);
  if (!result.success) return { sent: false, warning: "Falha ao enviar a mensagem no WhatsApp" };

  if (options.attachmentFilename) {
    try {
      const file = path.join(process.cwd(), "uploads", path.basename(options.attachmentFilename));
      const ext = path.extname(file).slice(1).toLowerCase();
      const mime: Record<string, string> = { jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp", gif: "image/gif", pdf: "application/pdf" };
      await whatsappBaileysService.sendMedia(recipient.to, {
        buffer: fs.readFileSync(file),
        mimetype: mime[ext] || "application/octet-stream",
        fileName: path.basename(file),
      });
    } catch (err) {
      console.error("[WHATSAPP-NOTIFY] Erro ao enviar o anexo da finalização:", err);
    }
  }
  console.log(`[WHATSAPP-NOTIFY] Chamado #${ticket.id} finalizado: cliente avisado`);
  return { sent: true, warning: null };
}

