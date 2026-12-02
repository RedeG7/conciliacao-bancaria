import type { Ticket } from "@shared/schema";
import { pool } from "./db";
import { storage } from "./storage";
import { whatsappBaileysService } from "./whatsapp-baileys";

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