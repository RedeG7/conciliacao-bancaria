import { useState, useEffect, useLayoutEffect, useRef } from "react";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Textarea } from "@/components/ui/textarea";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { apiRequest } from "@/lib/queryClient";
import { useToast } from "@/hooks/use-toast";
import { 
  Loader2, Search, Send, RefreshCw, QrCode, MessageCircle, 
  Plus, User, Clock, Headphones, CheckCircle, Phone,
  Play, Square, Ticket, Star, Users, MessageSquarePlus,
  ArrowLeft, Paperclip, Mic, X, ChevronDown,
} from "lucide-react";

// mídia do WhatsApp: o texto traz "/uploads/whatsapp-..." - mostra a foto,
// toca o áudio ou abre o arquivo
const WA_MEDIA = /(\/uploads\/whatsapp-[A-Za-z0-9-]+\.([a-z0-9]{1,5}))/i;
function renderMessageBody(body: string) {
  const m = body.match(WA_MEDIA);
  if (!m) return body;
  const url = m[1];
  const ext = m[2].toLowerCase();
  const text = body.replace(url, "").trim();
  if (["jpg", "jpeg", "png", "webp", "gif"].includes(ext)) {
    return (
      <>
        <a href={url} target="_blank" rel="noreferrer">
          <img src={url} alt="Imagem" className="mb-1 max-h-64 w-auto max-w-full rounded-md" />
        </a>
        {text.replace(/^📷 Imagem:?\s*/, "")}
      </>
    );
  }
  if (["ogg", "oga", "mp3", "m4a", "webm", "wav", "opus"].includes(ext)) {
    return (
      <>
        <audio controls src={url} className="mb-1 h-10 w-60 max-w-full" />
        {text.replace(/^🎤 Áudio:?\s*/, "")}
      </>
    );
  }
  return (
    <a href={url} target="_blank" rel="noreferrer" className="underline break-all">
      {text || "📎 Abrir arquivo"}
    </a>
  );
}

interface WhatsAppContact {
  id: string;
  name: string;
  number: string;
  profilePictureUrl: string | null;
  lastMessageTime: number;
  unreadCount: number;
  status?: string;
  conversationId?: number | null;
}

interface Conversation {
  id: number;
  phone_number: string;
  contact_name: string | null;
  status: string;
  attendant_id: number | null;
  client_id: number | null;
  ticket_id: number | null;
  last_message_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

// Agenda do Chat: contato do cadastro de clientes ou número novo que mandou mensagem
// 5562984443322 -> (62) 98444-3322 (para mostrar na tela)
function formatPhoneBR(raw: string): string {
  let d = (raw || "").replace(/\D/g, "");
  if ((d.length === 12 || d.length === 13) && d.startsWith("55")) d = d.slice(2);
  if (d.length === 11) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
  if (d.length === 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return raw;
}
const looksLikeNumber = (v: string) => !/[a-zA-ZÀ-ú]/.test(v || "");

interface DirItem {
  kind: "cadastrado" | "novo";
  contactId: number | null;
  clientId: number | null;
  name: string;
  clientName: string | null;
  phone: string;
  conversationId: number | null;
  conversationStatus: string | null;
}

interface ChatMessage {
  id: string;
  remoteJid: string;
  body: string;
  fromMe: boolean;
  timestamp: number;
  contactName: string;
}

export default function WhatsAppContacts() {
  const { toast } = useToast();
  const messagesEndRef = useRef<HTMLDivElement>(null);
  // rolagem das mensagens como no WhatsApp: abre já no fim; se o atendente
  // subiu para ler, não puxa para baixo - mostra a seta (com as novas)
  const messagesBoxRef = useRef<HTMLDivElement>(null);
  const messagesContentRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);
  const lastMsgKeyRef = useRef<string | null>(null);
  const shownConvIdRef = useRef<number | null>(null);
  const [showScrollDown, setShowScrollDown] = useState(false);
  const [unseenCount, setUnseenCount] = useState(0);
  const [activeTab, setActiveTab] = useState("aguardando");
  const [status, setStatus] = useState<{ isInitialized: boolean; connectionStatus: string; hasQrCode: boolean; totalContacts?: number; totalMessages?: number }>({ 
    isInitialized: false, 
    connectionStatus: 'disconnected',
    hasQrCode: false
  });
  const [contacts, setContacts] = useState<WhatsAppContact[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [filteredConversations, setFilteredConversations] = useState<Conversation[]>([]);
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedConversation, setSelectedConversation] = useState<Conversation | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [newMessage, setNewMessage] = useState("");
  const [loading, setLoading] = useState(true);
  const [sendingMessage, setSendingMessage] = useState(false);
  // Finalizar: enviar ao cliente o link de avaliação (estrelas) deste atendimento
  const [askClientRating, setAskClientRating] = useState(true);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [qrCode, setQrCode] = useState<string | null>(null);
  const [showQrCode, setShowQrCode] = useState(false);
  const [newContactNumber, setNewContactNumber] = useState("");
  const [showNewContact, setShowNewContact] = useState(false);
  const [showFinishDialog, setShowFinishDialog] = useState(false);
  const [finishRating, setFinishRating] = useState<number>(0);
  const [finishComment, setFinishComment] = useState("");
  const [sendFarewellMessage, setSendFarewellMessage] = useState(true);
  const [finishingConversation, setFinishingConversation] = useState(false);

  // Aba do painel esquerdo: conversas ou contatos
  const [leftPanel, setLeftPanel] = useState<"conversas" | "contatos">("conversas");
  const [waContacts, setWaContacts] = useState<DirItem[]>([]);
  // busca de conversa: contatos/números para iniciar conversa
  const [convSuggestions, setConvSuggestions] = useState<DirItem[]>([]);
  // cadastrar número novo num cliente
  const [linkTarget, setLinkTarget] = useState<DirItem | null>(null);
  const [linkClients, setLinkClients] = useState<{ id: number; name: string }[]>([]);
  const [linkClientId, setLinkClientId] = useState("");
  const [linkName, setLinkName] = useState("");
  const [linkSaving, setLinkSaving] = useState(false);
  const [contactSearch, setContactSearch] = useState("");
  const [syncingContacts, setSyncingContacts] = useState(false);
  const [startingFromContact, setStartingFromContact] = useState<string | null>(null);

  useEffect(() => {
    fetchStatus();
    fetchConversations();
    fetchWaContacts();
    const interval = setInterval(() => {
      fetchStatus();
      if (status.connectionStatus === 'connected') {
        fetchConversations();
        if (selectedConversation) {
          loadConversationMessages(selectedConversation.id, false);
        }
      }
    }, 5000);
    return () => clearInterval(interval);
  }, [selectedConversation?.id, status.connectionStatus]);

  useEffect(() => {
    filterConversations();
  }, [searchTerm, conversations, activeTab]);

  const scrollToBottom = (smooth = false) => {
    const box = messagesBoxRef.current;
    if (!box) return;
    box.scrollTo({ top: box.scrollHeight, behavior: smooth ? "smooth" : "auto" });
    stickToBottomRef.current = true;
    setShowScrollDown(false);
    setUnseenCount(0);
  };

  const handleMessagesScroll = () => {
    const box = messagesBoxRef.current;
    if (!box) return;
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    stickToBottomRef.current = atBottom;
    setShowScrollDown(!atBottom);
    if (atBottom) setUnseenCount(0);
  };

  // antes de pintar: conversa aberta agora vai direto ao fim (sem animação);
  // mensagem nova só desce sozinha se o atendente já estava no fim ou foi ele
  // quem enviou - senão conta na seta
  useLayoutEffect(() => {
    const convId = selectedConversation?.id ?? null;
    const last = chatMessages[chatMessages.length - 1];
    const lastKey = last ? `${last.id}` : null;
    if (convId !== shownConvIdRef.current) {
      if (loadingMessages || !convId) return;
      shownConvIdRef.current = convId;
      lastMsgKeyRef.current = lastKey;
      scrollToBottom(false);
      return;
    }
    if (lastKey === lastMsgKeyRef.current) return;
    const prevKey = lastMsgKeyRef.current;
    lastMsgKeyRef.current = lastKey;
    if (stickToBottomRef.current || last?.fromMe) {
      scrollToBottom(true);
    } else if (prevKey !== null) {
      const prevIdx = chatMessages.findIndex((m) => `${m.id}` === prevKey);
      setUnseenCount((n) => n + (prevIdx >= 0 ? chatMessages.length - 1 - prevIdx : 1));
    }
  }, [chatMessages, selectedConversation?.id, loadingMessages]);

  // fotos carregam depois e aumentam a altura: se estava no fim, continua no fim
  useEffect(() => {
    const content = messagesContentRef.current;
    if (!content || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (stickToBottomRef.current) {
        const box = messagesBoxRef.current;
        if (box) box.scrollTop = box.scrollHeight;
      }
    });
    ro.observe(content);
    return () => ro.disconnect();
  }, [selectedConversation?.id, loadingMessages]);

  const fetchStatus = async () => {
    try {
      const response = await apiRequest("GET", "/api/whatsapp/status");
      const data = await response.json();
      setStatus(data);
      
      if (data.hasQrCode) {
        fetchQrCode();
      }
    } catch (error) {
      console.error("Erro ao obter status do WhatsApp:", error);
    }
  };

  const fetchQrCode = async () => {
    try {
      const response = await apiRequest("GET", "/api/whatsapp/qrcode");
      if (response.ok) {
        const data = await response.json();
        setQrCode(data.qrCode);
        if (data.qrCode) {
          setShowQrCode(true);
        }
      }
    } catch (error) {
      console.error("Erro ao obter QR code:", error);
    }
  };

  const initializeWhatsApp = async () => {
    setLoading(true);
    try {
      const response = await apiRequest("POST", "/api/whatsapp/initialize");
      const data = await response.json();
      
      if (data.success) {
        toast({
          title: "Sucesso",
          description: "WhatsApp inicializado. Escaneie o QR Code se solicitado.",
        });
        setTimeout(fetchQrCode, 2000);
        fetchStatus();
      } else {
        toast({
          title: "Erro",
          description: data.message || "Não foi possível inicializar o WhatsApp",
          variant: "destructive",
        });
      }
    } catch (error) {
      console.error("Erro ao inicializar WhatsApp:", error);
      toast({
        title: "Erro",
        description: "Não foi possível inicializar o WhatsApp",
        variant: "destructive",
      });
    } finally {
      setLoading(false);
    }
  };

  const fetchWaContacts = async (showSpinner = false) => {
    if (showSpinner) setSyncingContacts(true);
    try {
      const response = await apiRequest("GET", "/api/whatsapp/directory");
      if (response.ok) {
        const data = await response.json();
        setWaContacts(data.items || []);
      }
    } catch (error) {
      console.error("Erro ao buscar contatos:", error);
    } finally {
      if (showSpinner) setSyncingContacts(false);
    }
  };

  // Abre (ou cria) a conversa com o número - nada é enviado ao cliente; o
  // atendente escreve a primeira mensagem
  const openConversationFor = async (phone: string, name?: string | null) => {
    setStartingFromContact(phone);
    try {
      const response = await apiRequest("POST", "/api/whatsapp/conversations/open", { phone, name: name || null });
      const data = await response.json();
      if (!data.success) throw new Error(data.message);
      setLeftPanel("conversas");
      setActiveTab("todos");
      setSearchTerm("");
      await fetchConversations();
      await selectConversation(data.conversation);
    } catch (error: any) {
      toast({ title: "Erro", description: error?.message || "Não foi possível abrir a conversa", variant: "destructive" });
    } finally {
      setStartingFromContact(null);
    }
  };

  const startChatFromContact = async (item: DirItem) => {
    const conv = item.conversationId ? conversations.find(c => c.id === item.conversationId) : null;
    if (conv) {
      setLeftPanel("conversas");
      await selectConversation(conv);
      return;
    }
    await openConversationFor(item.phone, item.name);
  };

  // Cadastrar número novo como contato de um cliente
  const openLinkDialog = async (item: DirItem) => {
    setLinkTarget(item);
    setLinkName(item.name && !looksLikeNumber(item.name) ? item.name : "");
    setLinkClientId("");
    try {
      const r = await apiRequest("GET", "/api/clients");
      const list = await r.json();
      setLinkClients((list || []).map((c: any) => ({ id: c.id, name: c.tradeName || c.businessName })));
    } catch {
      setLinkClients([]);
    }
  };

  const saveLink = async () => {
    if (!linkTarget || !linkClientId || !linkName.trim()) return;
    setLinkSaving(true);
    try {
      const r = await apiRequest("POST", "/api/whatsapp/contacts/link", { phone: linkTarget.phone, name: linkName.trim(), clientId: Number(linkClientId) });
      const data = await r.json();
      if (!data.success) throw new Error(data.message);
      toast({ title: "Contato cadastrado", description: `${linkName.trim()} agora é contato do cliente.` });
      setLinkTarget(null);
      fetchWaContacts();
      fetchConversations();
    } catch (error: any) {
      toast({ title: "Erro", description: error?.message || "Não foi possível cadastrar", variant: "destructive" });
    } finally {
      setLinkSaving(false);
    }
  };

  // Busca de conversa: também mostra contatos/números para iniciar conversa
  useEffect(() => {
    const term = searchTerm.trim();
    if (leftPanel !== "conversas" || term.length < 2) {
      setConvSuggestions([]);
      return;
    }
    const t = setTimeout(async () => {
      try {
        const r = await apiRequest("GET", `/api/whatsapp/directory?search=${encodeURIComponent(term)}`);
        const data = await r.json();
        setConvSuggestions(data.items || []);
      } catch {
        setConvSuggestions([]);
      }
    }, 300);
    return () => clearTimeout(t);
  }, [searchTerm, leftPanel]);

  const filteredWaContacts = waContacts.filter(c => {
    if (!contactSearch) return true;
    const term = contactSearch.toLowerCase();
    const digits = term.replace(/\D/g, "");
    return (
      c.name.toLowerCase().includes(term) ||
      (c.clientName || "").toLowerCase().includes(term) ||
      (digits.length >= 3 && c.phone.replace(/\D/g, "").includes(digits))
    );
  });

  const fetchConversations = async () => {
    try {
      const response = await apiRequest("GET", "/api/whatsapp/conversations");
      if (response.ok) {
        const data = await response.json();
        setConversations(data.conversations || []);
        if (loading) setLoading(false);
      }
    } catch (error) {
      console.error("Erro ao buscar conversas:", error);
      if (loading) setLoading(false);
    }
  };

  const filterConversations = () => {
    let filtered = conversations;
    
    if (activeTab !== "todos") {
      filtered = conversations.filter(conv => conv.status === activeTab);
    }
    
    if (searchTerm) {
      const term = searchTerm.toLowerCase();
      filtered = filtered.filter(
        conv =>
          (conv.contact_name?.toLowerCase().includes(term)) ||
          conv.phone_number.includes(term)
      );
    }
    
    setFilteredConversations(filtered);
  };

  const loadConversationMessages = async (conversationId: number, showLoader = true) => {
    if (showLoader) setLoadingMessages(true);
    
    try {
      const response = await apiRequest("GET", `/api/whatsapp/conversations/${conversationId}/messages`);
      if (response.ok) {
        const data = await response.json();
        setChatMessages(data.messages || []);
      }
    } catch (error) {
      console.error("Erro ao buscar mensagens:", error);
    } finally {
      if (showLoader) setLoadingMessages(false);
    }
  };

  const selectConversation = async (conv: Conversation) => {
    setSelectedConversation(conv);
    await loadConversationMessages(conv.id);
  };

  const startNewChat = async () => {
    if (!newContactNumber.trim()) return;
    await openConversationFor(newContactNumber.trim());
    setNewContactNumber("");
    setShowNewContact(false);
  };

  const startAttending = async () => {
    if (!selectedConversation) return;
    
    try {
      const response = await apiRequest("POST", `/api/whatsapp/conversations/${selectedConversation.id}/start`);
      const data = await response.json();
      
      if (data.success) {
        toast({
          title: "Sucesso",
          description: "Atendimento iniciado",
        });
        fetchConversations();
        setSelectedConversation({ ...selectedConversation, status: 'atendendo' });
      }
    } catch (error) {
      console.error("Erro ao iniciar atendimento:", error);
      toast({
        title: "Erro",
        description: "Não foi possível iniciar o atendimento",
        variant: "destructive",
      });
    }
  };

  const openFinishDialog = () => {
    setFinishRating(0);
    setFinishComment("");
    setSendFarewellMessage(true);
    setAskClientRating(true);
    setShowFinishDialog(true);
  };

  const finishConversation = async () => {
    if (!selectedConversation) return;
    
    setFinishingConversation(true);
    
    try {
      const response = await apiRequest("POST", `/api/whatsapp/conversations/${selectedConversation.id}/finish`, {
        sendFarewellMessage,
        askRating: askClientRating,
        clientName: selectedConversation.contact_name,
        comment: finishComment || undefined
      });
      const data = await response.json();
      
      if (data.success) {
        let description = "Atendimento finalizado com sucesso.";
        if (data.ratingLinkSent) {
          description += " ⭐ Link de avaliação enviado ao cliente pelo WhatsApp.";
        } else if (data.ratingLinkWarning && askClientRating) {
          description += ` Aviso: ${data.ratingLinkWarning}`;
        }
        toast({ title: "Atendimento finalizado", description });
        fetchConversations();
        setSelectedConversation({ ...selectedConversation, status: 'finalizado' });
        setShowFinishDialog(false);
      }
    } catch (error) {
      console.error("Erro ao finalizar conversa:", error);
      toast({
        title: "Erro",
        description: "Não foi possível finalizar a conversa",
        variant: "destructive",
      });
    } finally {
      setFinishingConversation(false);
    }
  };

  // Anexo (arquivo, foto colada com Ctrl+V ou áudio gravado) a enviar
  const [pendingFile, setPendingFile] = useState<{ file: File; previewUrl: string | null } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [recording, setRecording] = useState<{ recorder: MediaRecorder; startedAt: number } | null>(null);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const recordChunks = useRef<Blob[]>([]);
  const cancelRecording = useRef(false);

  useEffect(() => {
    if (!recording) return;
    const t = setInterval(() => setRecordSeconds(Math.floor((Date.now() - recording.startedAt) / 1000)), 500);
    return () => clearInterval(t);
  }, [recording]);

  const choosePendingFile = (file: File) => {
    if (file.size > 16 * 1024 * 1024) {
      toast({ title: "Arquivo muito grande", description: "O limite é 16 MB.", variant: "destructive" });
      return;
    }
    setPendingFile({ file, previewUrl: file.type.startsWith("image/") ? URL.createObjectURL(file) : null });
  };

  const clearPendingFile = () => {
    if (pendingFile?.previewUrl) URL.revokeObjectURL(pendingFile.previewUrl);
    setPendingFile(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  // Ctrl+V com imagem (print, foto copiada): vira anexo
  const handlePaste = (e: React.ClipboardEvent) => {
    const item = Array.from(e.clipboardData.items).find((i) => i.kind === "file" && i.type.startsWith("image/"));
    const file = item?.getAsFile();
    if (!file) return;
    e.preventDefault();
    const ext = file.type.split("/")[1] || "png";
    choosePendingFile(new File([file], file.name && file.name !== "image.png" ? file.name : `imagem-colada.${ext}`, { type: file.type }));
  };

  const sendFile = async (file: File, caption: string) => {
    if (!selectedConversation) return false;
    const form = new FormData();
    form.append("to", selectedConversation.phone_number);
    form.append("caption", caption);
    form.append("file", file);
    const response = await fetch("/api/whatsapp/send-media", { method: "POST", body: form, credentials: "include" });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) {
      toast({ title: "Erro", description: data.message || "Não foi possível enviar o arquivo", variant: "destructive" });
      return false;
    }
    setSelectedConversation(prev => (prev && prev.status === "aguardando" ? { ...prev, status: "atendendo" } : prev));
    loadConversationMessages(selectedConversation.id);
    setTimeout(() => fetchConversations(), 1000);
    return true;
  };

  // Gravar áudio: clica para começar, clica de novo para enviar (X cancela)
  const toggleRecording = async () => {
    if (recording) {
      cancelRecording.current = false;
      recording.recorder.stop();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = ["audio/ogg;codecs=opus", "audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
      const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      recordChunks.current = [];
      recorder.ondataavailable = (ev) => ev.data.size && recordChunks.current.push(ev.data);
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecording(null);
        setRecordSeconds(0);
        if (cancelRecording.current || recordChunks.current.length === 0) return;
        const type = recorder.mimeType || "audio/webm";
        const ext = type.includes("ogg") ? "ogg" : type.includes("mp4") ? "m4a" : "webm";
        setSendingMessage(true);
        await sendFile(new File(recordChunks.current, `audio.${ext}`, { type: type.split(";")[0] }), "");
        setSendingMessage(false);
      };
      recorder.start();
      setRecording({ recorder, startedAt: Date.now() });
    } catch {
      toast({ title: "Microfone", description: "Não foi possível usar o microfone. Libere o acesso no navegador.", variant: "destructive" });
    }
  };

  const discardRecording = () => {
    if (!recording) return;
    cancelRecording.current = true;
    recording.recorder.stop();
  };

  const sendMessage = async () => {
    if (pendingFile && selectedConversation) {
      setSendingMessage(true);
      const ok = await sendFile(pendingFile.file, newMessage.trim());
      setSendingMessage(false);
      if (ok) {
        clearPendingFile();
        setNewMessage("");
      }
      return;
    }
    if (!selectedConversation || !newMessage.trim()) return;
    
    setSendingMessage(true);
    
    try {
      const response = await apiRequest("POST", "/api/whatsapp/message", {
        to: selectedConversation.phone_number,
        message: newMessage.trim()
      });
      
      if (response.ok) {
        const newMsg: ChatMessage = {
          id: `local-${Date.now()}`,
          remoteJid: selectedConversation.phone_number.includes('@')
            ? selectedConversation.phone_number
            : `${selectedConversation.phone_number}@s.whatsapp.net`,
          body: newMessage.trim(),
          fromMe: true,
          timestamp: Date.now(),
          contactName: 'Você'
        };
        
        setChatMessages(prev => [...prev, newMsg]);
        setNewMessage("");
        // respondeu uma conversa "aguardando": ela passa a ser sua (Em atendimento)
        setSelectedConversation(prev =>
          prev && prev.status === 'aguardando' ? { ...prev, status: 'atendendo' } : prev
        );
        
        toast({
          title: "Sucesso",
          description: "Mensagem enviada com sucesso",
        });
        
        setTimeout(() => fetchConversations(), 1000);
      } else {
        const error = await response.json();
        toast({
          title: "Erro",
          description: error.message || "Não foi possível enviar a mensagem",
          variant: "destructive",
        });
      }
    } catch (error) {
      console.error("Erro ao enviar mensagem:", error);
      toast({
        title: "Erro",
        description: "Não foi possível enviar a mensagem",
        variant: "destructive",
      });
    } finally {
      setSendingMessage(false);
    }
  };

  const formatTimestamp = (timestamp: number | string) => {
    const date = new Date(timestamp);
    const now = new Date();
    const isToday = date.toDateString() === now.toDateString();
    
    if (isToday) {
      return date.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
    }
    return date.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  };

  const formatLastSeen = (timestamp: string | null) => {
    if (!timestamp) return '';
    const date = new Date(timestamp);
    const now = new Date();
    const diff = now.getTime() - date.getTime();
    const minutes = Math.floor(diff / 60000);
    
    if (minutes < 1) return 'agora';
    if (minutes < 60) return `${minutes}min`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours}h`;
    return date.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'aguardando':
        return <Badge variant="outline" className="bg-yellow-50 text-yellow-700 border-yellow-200"><Clock className="h-3 w-3 mr-1" />Aguardando</Badge>;
      case 'atendendo':
        return <Badge variant="outline" className="bg-blue-50 text-blue-700 border-blue-200"><Headphones className="h-3 w-3 mr-1" />Atendendo</Badge>;
      case 'finalizado':
        return <Badge variant="outline" className="bg-green-50 text-green-700 border-green-200"><CheckCircle className="h-3 w-3 mr-1" />Finalizado</Badge>;
      default:
        return null;
    }
  };

  const getTabCounts = () => {
    const counts = {
      aguardando: conversations.filter(c => c.status === 'aguardando').length,
      atendendo: conversations.filter(c => c.status === 'atendendo').length,
      finalizado: conversations.filter(c => c.status === 'finalizado').length,
      todos: conversations.length
    };
    return counts;
  };

  const tabCounts = getTabCounts();

  return (
    <div className="p-0 md:p-6 md:h-[calc(100vh-80px)]">
      {/* no celular: título em cima e botões embaixo */}
      <div className="flex flex-col gap-3 sm:flex-row sm:justify-between sm:items-center mb-4">
        <div className="min-w-0">
          <h2 className="text-2xl font-semibold text-neutral-700">Chat WhatsApp</h2>
          <p className="text-sm text-muted-foreground">
            {status.connectionStatus === 'connected'
              ? `${conversations.length} conversa${conversations.length !== 1 ? 's' : ''}`
              : 'Conecte-se ao WhatsApp para começar'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => { fetchConversations(); fetchStatus(); }}
            disabled={loading}
          >
            <RefreshCw className={`h-4 w-4 mr-2 ${loading ? 'animate-spin' : ''}`} />
            Atualizar
          </Button>
          {status.connectionStatus !== 'connected' && (
            <Button
              size="sm"
              onClick={initializeWhatsApp}
              disabled={loading}
            >
              {loading ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <QrCode className="h-4 w-4 mr-2" />}
              Conectar WhatsApp
            </Button>
          )}
        </div>
      </div>

      {status.hasQrCode && showQrCode && qrCode && (
        <Card className="mb-4">
          <CardContent className="p-4">
            <div className="flex flex-col items-center">
              <p className="text-sm text-muted-foreground mb-4">
                Escaneie o QR Code com seu WhatsApp para conectar
              </p>
              <img src={qrCode} alt="QR Code WhatsApp" className="max-w-[256px]" />
              <Button variant="ghost" size="sm" className="mt-2" onClick={() => setShowQrCode(false)}>
                Ocultar
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 md:h-[calc(100%-100px)]">
        {/* celular: lista OU conversa (a conversa tem o botão "Conversas" para voltar) */}
        <Card className={`md:col-span-1 flex flex-col ${selectedConversation ? 'hidden md:flex' : ''}`}>
          <CardHeader className="pb-2 space-y-3">
            {/* Toggle Conversas / Contatos */}
            <div className="flex items-center gap-1 bg-muted rounded-lg p-1">
              <button
                onClick={() => setLeftPanel("conversas")}
                className={`flex-1 flex items-center justify-center gap-1.5 text-xs font-medium py-1.5 px-2 rounded-md transition-all ${
                  leftPanel === "conversas"
                    ? "bg-background shadow-sm text-foreground"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <MessageCircle className="h-3.5 w-3.5" />
                Conversas
                {tabCounts.todos > 0 && (
                  <span className={`text-xs font-semibold px-1.5 py-0.5 rounded-full ${leftPanel === "conversas" ? "bg-primary text-primary-foreground" : "bg-muted-foreground/20"}`}>
                    {tabCounts.todos}
                  </span>
                )}
              </button>
              <button
                onClick={() => { setLeftPanel("contatos"); fetchWaContacts(true); }}
                className={`flex-1 flex items-center justify-center gap-1.5 text-xs font-medium py-1.5 px-2 rounded-md transition-all ${
                  leftPanel === "contatos"
                    ? "bg-background shadow-sm text-foreground"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <Users className="h-3.5 w-3.5" />
                Contatos
                {waContacts.length > 0 && (
                  <span className={`text-xs font-semibold px-1.5 py-0.5 rounded-full ${leftPanel === "contatos" ? "bg-primary text-primary-foreground" : "bg-muted-foreground/20"}`}>
                    {waContacts.length}
                  </span>
                )}
              </button>
            </div>

            {/* Painel Conversas — controles */}
            {leftPanel === "conversas" && (
              <>
                <div className="flex items-center gap-2">
                  <div className="relative flex-1">
                    <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                    <Input
                      placeholder="Buscar conversa, cliente ou número..."
                      value={searchTerm}
                      onChange={(e) => setSearchTerm(e.target.value)}
                      className="pl-8 text-sm h-8"
                    />
                  </div>
                  <Button size="sm" variant="outline" className="h-8 w-8 p-0" onClick={() => setShowNewContact(!showNewContact)} title="Nova conversa">
                    <Plus className="h-4 w-4" />
                  </Button>
                </div>

                {showNewContact && (
                  <div className="flex gap-2">
                    <Input
                      placeholder="WhatsApp com DDD, ex: 62 99999-9999"
                      value={newContactNumber}
                      onChange={(e) => setNewContactNumber(e.target.value)}
                      className="text-sm h-8"
                    />
                    <Button size="sm" className="h-8 px-3" onClick={startNewChat}>
                      <Send className="h-3 w-3" />
                    </Button>
                  </div>
                )}

                <div className="flex gap-1 flex-wrap">
                  {[
                    { value: "todos", label: "Todas", count: tabCounts.todos },
                    { value: "aguardando", label: "Aguardando", count: tabCounts.aguardando },
                    { value: "atendendo", label: "Em atendimento", count: tabCounts.atendendo },
                    { value: "finalizado", label: "Finalizadas", count: tabCounts.finalizado },
                  ].map(({ value, label, count }) => (
                    <button
                      key={value}
                      onClick={() => setActiveTab(value)}
                      className={`text-xs px-2.5 py-1 rounded-full border transition-colors ${
                        activeTab === value
                          ? "bg-primary text-primary-foreground border-primary"
                          : "bg-background text-muted-foreground border-border hover:border-primary/50"
                      }`}
                    >
                      {label}
                      {count > 0 && (
                        <span className={`ml-1 font-semibold ${activeTab === value ? "text-primary-foreground" : "text-foreground"}`}>
                          {count}
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              </>
            )}

            {/* Painel Contatos — busca + sync */}
            {leftPanel === "contatos" && (
              <div className="flex items-center gap-2">
                <div className="relative flex-1">
                  <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                  <Input
                    placeholder="Buscar contato ou número..."
                    value={contactSearch}
                    onChange={(e) => setContactSearch(e.target.value)}
                    className="pl-8 text-sm h-8"
                  />
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  className="h-8 w-8 p-0"
                  onClick={() => fetchWaContacts(true)}
                  title="Atualizar contatos"
                  disabled={syncingContacts}
                >
                  <RefreshCw className={`h-4 w-4 ${syncingContacts ? 'animate-spin' : ''}`} />
                </Button>
              </div>
            )}
          </CardHeader>
          
          <CardContent className="flex-1 overflow-hidden p-0">
            <ScrollArea className="h-full">

              {/* Lista de Conversas */}
              {leftPanel === "conversas" && (
                loading && conversations.length === 0 ? (
                  <div className="flex justify-center items-center h-40">
                    <Loader2 className="h-6 w-6 animate-spin text-primary" />
                  </div>
                ) : filteredConversations.length === 0 ? (
                  <div className="text-center py-8 px-4 text-muted-foreground text-sm">
                    {conversations.length === 0
                      ? status.connectionStatus === 'connected'
                        ? "Nenhuma conversa ainda. Envie uma mensagem para começar!"
                        : "Conecte ao WhatsApp para ver suas conversas"
                      : "Nenhuma conversa encontrada nesta aba"}
                  </div>
                ) : (
                  <div className="divide-y">
                    {filteredConversations.map((conv) => (
                      <div
                        key={conv.id}
                        className={`p-3 flex items-center space-x-3 cursor-pointer hover:bg-muted transition ${
                          selectedConversation?.id === conv.id ? "bg-muted" : ""
                        }`}
                        onClick={() => selectConversation(conv)}
                      >
                        <Avatar className="h-10 w-10 flex-shrink-0">
                          <AvatarFallback className="bg-primary/10 text-primary">
                            <User className="h-5 w-5" />
                          </AvatarFallback>
                        </Avatar>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between">
                            <p className="font-medium truncate text-sm">
                              {conv.contact_name || conv.phone_number}
                            </p>
                            {conv.last_message_at && (
                              <span className="text-xs text-muted-foreground">
                                {formatLastSeen(conv.last_message_at)}
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-1 mt-0.5">
                            <p className="text-xs text-muted-foreground truncate flex-1">
                              {conv.phone_number}
                            </p>
                            {getStatusBadge(conv.status)}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )
              )}

              {/* Busca: contatos do cadastro / número digitado para iniciar conversa */}
              {leftPanel === "conversas" && searchTerm.trim().length >= 2 && (() => {
                const shownIds = new Set(filteredConversations.map((c) => c.id));
                const options = convSuggestions.filter((i) => !i.conversationId || !shownIds.has(i.conversationId)).slice(0, 8);
                const digits = searchTerm.replace(/\D/g, "");
                const typedNumber = digits.length >= 10 && !convSuggestions.some((i) => i.phone.replace(/\D/g, "").endsWith(digits.slice(-8)));
                if (!options.length && !typedNumber) return null;
                return (
                  <div className="border-t">
                    <p className="px-3 pt-3 pb-1 text-xs font-medium text-muted-foreground">Iniciar conversa com</p>
                    {typedNumber && (
                      <button
                        type="button"
                        className="w-full p-3 flex items-center gap-3 text-left hover:bg-muted"
                        onClick={() => openConversationFor(digits)}
                      >
                        <MessageSquarePlus className="h-4 w-4 text-primary" />
                        <span className="text-sm">Número {formatPhoneBR(digits)}</span>
                      </button>
                    )}
                    {options.map((item) => (
                      <button
                        key={`s-${item.kind}-${item.contactId ?? item.phone}`}
                        type="button"
                        className="w-full p-3 flex items-center gap-3 text-left hover:bg-muted"
                        onClick={() => startChatFromContact(item)}
                      >
                        <MessageSquarePlus className="h-4 w-4 shrink-0 text-primary" />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm font-medium">{looksLikeNumber(item.name) ? formatPhoneBR(item.name) : item.name}</span>
                          <span className="block truncate text-xs text-muted-foreground">
                            {item.clientName ? `${item.clientName} · ` : ""}{formatPhoneBR(item.phone)}
                          </span>
                        </span>
                      </button>
                    ))}
                  </div>
                );
              })()}

              {/* Lista de Contatos: cadastro de clientes + números novos */}
              {leftPanel === "contatos" && (
                syncingContacts && waContacts.length === 0 ? (
                  <div className="flex justify-center items-center h-40">
                    <Loader2 className="h-6 w-6 animate-spin text-primary" />
                  </div>
                ) : filteredWaContacts.length === 0 ? (
                  <div className="text-center py-10 px-4 text-muted-foreground">
                    <Users className="h-12 w-12 mx-auto mb-3 opacity-20" />
                    <p className="text-sm font-medium mb-1">
                      {contactSearch ? "Nenhum contato encontrado" : "Nenhum contato ainda"}
                    </p>
                    <p className="text-xs">
                      Aparecem aqui os contatos do cadastro de clientes com WhatsApp e os números que mandarem mensagem.
                    </p>
                  </div>
                ) : (
                  <div className="divide-y">
                    {filteredWaContacts.map((item) => (
                      <div key={`${item.kind}-${item.contactId ?? item.phone}`} className="p-3 flex items-center gap-3 hover:bg-muted transition">
                        <Avatar className="h-10 w-10 flex-shrink-0">
                          <AvatarFallback className="bg-primary/10 text-primary text-sm font-semibold">
                            {looksLikeNumber(item.name) ? "#" : item.name.charAt(0).toUpperCase()}
                          </AvatarFallback>
                        </Avatar>
                        <div className="flex-1 min-w-0">
                          <p className="font-medium text-sm truncate">{looksLikeNumber(item.name) ? formatPhoneBR(item.name) : item.name}</p>
                          <p className="text-xs text-muted-foreground truncate flex items-center gap-1">
                            <Phone className="h-3 w-3 flex-shrink-0" />
                            {formatPhoneBR(item.phone)}
                          </p>
                          {item.kind === "cadastrado" ? (
                            <Badge variant="outline" className="text-[10px] mt-0.5 py-0 h-4 px-1.5 max-w-full truncate text-blue-700 border-blue-200 bg-blue-50">
                              {item.clientName}
                            </Badge>
                          ) : (
                            <Badge variant="outline" className="text-[10px] mt-0.5 py-0 h-4 px-1.5 text-amber-700 border-amber-200 bg-amber-50">
                              Não cadastrado
                            </Badge>
                          )}
                        </div>
                        <div className="flex shrink-0 flex-col gap-1 sm:flex-row">
                          {item.kind === "novo" && (
                            <Button size="sm" variant="outline" className="h-8 px-2 text-xs" onClick={() => openLinkDialog(item)} title="Cadastrar no cliente">
                              <Plus className="h-3.5 w-3.5 mr-1" /> Cadastrar
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant={item.conversationId ? "outline" : "default"}
                            className="h-8 px-2 text-xs"
                            onClick={() => startChatFromContact(item)}
                            disabled={startingFromContact === item.phone}
                            title={item.conversationId ? "Abrir conversa" : "Iniciar conversa"}
                          >
                            {startingFromContact === item.phone ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <>
                                <MessageSquarePlus className="h-3.5 w-3.5 mr-1" /> Conversar
                              </>
                            )}
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )
              )}

            </ScrollArea>
          </CardContent>
        </Card>

        <Card className={`md:col-span-2 flex flex-col min-w-0 ${selectedConversation ? '' : 'hidden md:flex'}`}>
          {selectedConversation ? (
            <>
              <CardHeader className="pb-2 border-b flex-shrink-0 px-3 sm:px-6">
                <Button
                  size="sm"
                  variant="ghost"
                  className="md:hidden -ml-2 mb-1 h-8 w-fit px-2 text-primary"
                  onClick={() => setSelectedConversation(null)}
                >
                  <ArrowLeft className="h-4 w-4 mr-1" />
                  Conversas
                </Button>
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex min-w-0 items-center space-x-3">
                    <Avatar className="h-10 w-10 shrink-0">
                      <AvatarFallback className="bg-primary/10 text-primary">
                        <User className="h-5 w-5" />
                      </AvatarFallback>
                    </Avatar>
                    <div className="min-w-0">
                      <p className="font-medium truncate">{selectedConversation.contact_name || selectedConversation.phone_number}</p>
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <p className="text-sm text-muted-foreground truncate">{selectedConversation.phone_number}</p>
                        {getStatusBadge(selectedConversation.status)}
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {selectedConversation.status === 'aguardando' && (
                      <Button size="sm" variant="default" onClick={startAttending}>
                        <Play className="h-4 w-4 mr-1" />
                        Iniciar Atendimento
                      </Button>
                    )}
                    {/* Finalizar: em atendimento ou direto do "aguardando" (ex.: o G7Bot já resolveu) */}
                    {(selectedConversation.status === 'atendendo' || selectedConversation.status === 'aguardando') && (
                      <Button size="sm" variant="outline" onClick={openFinishDialog}>
                        <Square className="h-4 w-4 mr-1" />
                        Finalizar
                      </Button>
                    )}
                    <Button size="sm" variant="ghost" onClick={() => loadConversationMessages(selectedConversation.id)}>
                      <RefreshCw className={`h-4 w-4 ${loadingMessages ? 'animate-spin' : ''}`} />
                    </Button>
                  </div>
                </div>
                {/* quem responde esta conversa: G7Bot (IA) ou uma pessoa */}
                <div className={`mt-2 rounded-md px-3 py-1.5 text-xs ${selectedConversation.status === 'atendendo' ? 'bg-amber-50 text-amber-800' : 'bg-primary/5 text-primary'}`}>
                  {selectedConversation.status === 'atendendo'
                    ? "👤 Atendimento humano: o G7Bot não responde esta conversa até você clicar em Finalizar."
                    : "🤖 O G7Bot (IA) responde esta conversa e abre o chamado sozinho. Clique em Iniciar Atendimento (ou responda) para assumir."}
                  {(selectedConversation as any).ticket_id ? ` · Chamado #${(selectedConversation as any).ticket_id}` : ""}
                </div>
              </CardHeader>
              
              <CardContent className="flex-1 overflow-hidden p-0" style={{ minHeight: "400px", maxHeight: "calc(100vh - 320px)" }}>
                <div className="relative h-full">
                <div ref={messagesBoxRef} onScroll={handleMessagesScroll} className="h-full overflow-y-auto p-4">
                  <div ref={messagesContentRef}>
                  {loadingMessages ? (
                    <div className="flex justify-center items-center h-40">
                      <Loader2 className="h-6 w-6 animate-spin text-primary" />
                    </div>
                  ) : chatMessages.length === 0 ? (
                    <div className="text-center py-8 text-muted-foreground text-sm">
                      Nenhuma mensagem ainda. Envie uma mensagem para começar!
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {chatMessages.map((message) => (
                        <div
                          key={message.id}
                          className={`flex ${message.fromMe ? "justify-end" : "justify-start"}`}
                        >
                          <div
                            className={`max-w-[75%] p-3 rounded-lg ${
                              message.fromMe
                                ? "bg-primary text-primary-foreground rounded-br-sm"
                                : "bg-muted rounded-bl-sm"
                            }`}
                          >
                            <p className="whitespace-pre-wrap break-words text-sm">
                              {renderMessageBody(message.body)}
                            </p>
                            <p
                              className={`text-xs mt-1 text-right ${
                                message.fromMe
                                  ? "text-primary-foreground/70"
                                  : "text-muted-foreground"
                              }`}
                            >
                              {formatTimestamp(message.timestamp)}
                            </p>
                          </div>
                        </div>
                      ))}
                      <div ref={messagesEndRef} />
                    </div>
                  )}
                  </div>
                </div>
                {showScrollDown && (
                  <button
                    type="button"
                    onClick={() => scrollToBottom(true)}
                    className="absolute bottom-3 right-3 flex h-10 w-10 items-center justify-center rounded-full border bg-background text-muted-foreground shadow-md hover:bg-muted"
                    title="Ir para as mensagens mais recentes"
                    aria-label="Ir para as mensagens mais recentes"
                  >
                    <ChevronDown className="h-5 w-5" />
                    {unseenCount > 0 && (
                      <span className="absolute -top-2 -right-1 min-w-5 rounded-full bg-green-600 px-1.5 text-center text-[11px] font-semibold leading-5 text-white">
                        {unseenCount}
                      </span>
                    )}
                  </button>
                )}
                </div>
              </CardContent>
              
              <div className="p-3 border-t flex-shrink-0">
                {pendingFile && (
                  <div className="mb-2 flex items-center gap-3 rounded-md border bg-muted/40 p-2">
                    {pendingFile.previewUrl ? (
                      <img src={pendingFile.previewUrl} alt="" className="h-14 w-14 rounded object-cover" />
                    ) : (
                      <Paperclip className="h-5 w-5 shrink-0 text-muted-foreground" />
                    )}
                    <div className="min-w-0 flex-1 text-sm">
                      <p className="truncate font-medium">{pendingFile.file.name}</p>
                      <p className="text-xs text-muted-foreground">
                        {Math.max(1, Math.round(pendingFile.file.size / 1024))} KB · a mensagem digitada vai como legenda
                      </p>
                    </div>
                    <Button size="icon" variant="ghost" className="h-8 w-8 shrink-0" onClick={clearPendingFile} title="Remover anexo">
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                )}
                {recording && (
                  <div className="mb-2 flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                    <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-red-600" />
                    Gravando {Math.floor(recordSeconds / 60)}:{String(recordSeconds % 60).padStart(2, "0")} · clique no microfone para enviar
                    <Button size="sm" variant="ghost" className="ml-auto h-7 px-2 text-red-700" onClick={discardRecording}>
                      Cancelar
                    </Button>
                  </div>
                )}
                <input
                  ref={fileInputRef}
                  type="file"
                  className="hidden"
                  accept="image/*,audio/*,video/*,.pdf,.doc,.docx,.xls,.xlsx,.csv,.txt,.zip,.rar,.xml,.ofx"
                  onChange={(e) => { const f = e.target.files?.[0]; if (f) choosePendingFile(f); }}
                />
                <div className="flex space-x-2">
                  <div className="flex flex-col justify-end gap-1">
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      className="h-9 w-9"
                      title="Anexar arquivo ou foto"
                      onClick={() => fileInputRef.current?.click()}
                      disabled={!!recording || status.connectionStatus !== 'connected'}
                    >
                      <Paperclip className="h-4 w-4" />
                    </Button>
                  </div>
                  <Textarea
                    placeholder={pendingFile ? "Legenda (opcional)..." : "Digite sua mensagem... (Ctrl+V cola imagem)"}
                    value={newMessage}
                    onChange={(e) => setNewMessage(e.target.value)}
                    onPaste={handlePaste}
                    className="min-h-[44px] max-h-[120px] resize-none text-sm"
                    rows={1}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        sendMessage();
                      }
                    }}
                  />
                  <Button
                    type="button"
                    size="icon"
                    variant={recording ? "destructive" : "ghost"}
                    className="self-end h-10 w-10"
                    title={recording ? "Parar e enviar o áudio" : "Gravar áudio"}
                    onClick={toggleRecording}
                    disabled={!!pendingFile || sendingMessage || status.connectionStatus !== 'connected'}
                  >
                    <Mic className="h-4 w-4" />
                  </Button>
                  <Button
                    className="self-end"
                    onClick={sendMessage}
                    disabled={(!newMessage.trim() && !pendingFile) || !!recording || sendingMessage || status.connectionStatus !== 'connected'}
                  >
                    {sendingMessage ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Send className="h-4 w-4" />
                    )}
                  </Button>
                </div>
              </div>
            </>
          ) : (
            <div className="flex-1 flex flex-col items-center justify-center text-muted-foreground">
              <MessageCircle className="h-16 w-16 mb-4 opacity-20" />
              <p className="text-lg font-medium">Selecione uma conversa</p>
              <p className="text-sm">ou inicie uma nova conversa clicando no +</p>
            </div>
          )}
        </Card>
      </div>

      <Dialog open={!!linkTarget} onOpenChange={(open) => !open && setLinkTarget(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Cadastrar contato no cliente</DialogTitle>
            <DialogDescription>
              O número {formatPhoneBR(linkTarget?.phone || "")} passa a ser contato do cliente escolhido (o G7Bot reconhece a empresa nas próximas mensagens).
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <Label htmlFor="linkName">Nome do contato</Label>
              <Input id="linkName" value={linkName} onChange={(e) => setLinkName(e.target.value)} placeholder="Ex.: Maria da Silva" />
            </div>
            <div className="space-y-2">
              <Label>Cliente (empresa)</Label>
              <Select value={linkClientId} onValueChange={setLinkClientId}>
                <SelectTrigger><SelectValue placeholder="Selecione o cliente" /></SelectTrigger>
                <SelectContent className="max-h-72">
                  {linkClients.map((c) => (
                    <SelectItem key={c.id} value={String(c.id)}>{c.name}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter className="flex gap-2">
            <Button variant="outline" onClick={() => setLinkTarget(null)}>Cancelar</Button>
            <Button onClick={saveLink} disabled={linkSaving || !linkClientId || !linkName.trim()}>
              {linkSaving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Plus className="h-4 w-4 mr-2" />}
              Cadastrar
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={showFinishDialog} onOpenChange={setShowFinishDialog}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Finalizar Atendimento</DialogTitle>
            <DialogDescription>
              O cliente avalia o atendimento. Aqui você deixa um comentário interno e escolhe a mensagem de despedida.
            </DialogDescription>
          </DialogHeader>
          
          <div className="space-y-4 py-4">
            {/* Avaliação: feita pelo CLIENTE, num link com estrelas a cada atendimento */}
            <div className="flex items-start space-x-2 rounded-lg border border-amber-200 bg-amber-50 p-3">
              <Checkbox
                id="askClientRating"
                checked={askClientRating}
                onCheckedChange={(checked) => setAskClientRating(checked as boolean)}
              />
              <Label htmlFor="askClientRating" className="cursor-pointer text-sm font-normal text-amber-900">
                <span className="font-medium">Enviar link de avaliação ao cliente</span>
                <span className="block text-amber-700">
                  Ele recebe no WhatsApp o link para dar de 1 a 5 estrelas a este atendimento
                  {selectedConversation?.ticket_id ? <> (chamado <span className="font-semibold">#{selectedConversation.ticket_id}</span>)</> : null}.
                </span>
              </Label>
            </div>

            <div className="space-y-2">
              <Label htmlFor="finishComment">Comentário interno (opcional)</Label>
              <p className="text-xs text-muted-foreground">Fica só no sistema - não é enviado ao cliente.</p>
              <Textarea
                id="finishComment"
                placeholder="Adicione um comentário sobre o atendimento..."
                value={finishComment}
                onChange={(e) => setFinishComment(e.target.value)}
                rows={2}
              />
            </div>

            <div className="flex items-center space-x-2">
              <Checkbox
                id="sendFarewell"
                checked={sendFarewellMessage}
                onCheckedChange={(checked) => setSendFarewellMessage(checked as boolean)}
              />
              <Label htmlFor="sendFarewell" className="text-sm font-normal cursor-pointer">
                {selectedConversation?.ticket_id || askClientRating
                  ? "Enviar mensagem de despedida após a avaliação do cliente"
                  : "Enviar mensagem automática de despedida"}
              </Label>
            </div>

            {sendFarewellMessage && (
              <div className="bg-muted p-3 rounded-lg text-sm text-muted-foreground">
                <p className="font-medium mb-1 flex items-center gap-1">
                  {selectedConversation?.ticket_id || askClientRating ? "Prévia da mensagem de despedida (enviada após a avaliação):" : "Prévia da mensagem de despedida:"}
                </p>
                <p className="whitespace-pre-line">
                  {selectedConversation?.ticket_id ? (
                    <>
                      👋🏻 Obrigado pela avaliação, {selectedConversation?.contact_name || "Cliente"}! ⭐⭐⭐⭐⭐{"\n\n"}
                      Ficamos muito felizes em poder ajudá-lo. Obrigado por escolher a RedeG7 Soluções em TI 🔰🔐{"\n"}
                      Estamos sempre à disposição! 😉
                    </>
                  ) : (
                    <>
                      👋🏻 Atendimento finalizado!{"\n"}
                      {selectedConversation?.contact_name || "Cliente"}, obrigado por escolher a RedeG7 Soluções em TI 🔰🔐{"\n"}
                      Estamos sempre à disposição 😉
                    </>
                  )}
                </p>
              </div>
            )}
          </div>

          <DialogFooter className="flex gap-2">
            <Button variant="outline" onClick={() => setShowFinishDialog(false)}>
              Cancelar
            </Button>
            <Button onClick={finishConversation} disabled={finishingConversation}>
              {finishingConversation ? (
                <>
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                  Finalizando...
                </>
              ) : (
                <>
                  <CheckCircle className="h-4 w-4 mr-2" />
                  Finalizar Atendimento
                </>
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
