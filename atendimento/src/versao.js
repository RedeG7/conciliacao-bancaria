// Versão mostrada no rodapé do sistema. A cada atualização: suba VERSAO e
// coloque a novidade no topo de NOVIDADES (o teste confere que batem).
export const VERSAO = '1.2.1';

export const NOVIDADES = [
  {
    versao: '1.2.1',
    data: '2026-12-03',
    itens: [
      'Mensagens novas aparecem sem precisar atualizar a página: a tela percebe quando a ligação em tempo real cai, reconecta sozinha e busca o que chegou nesse meio tempo',
      'A tela também confere a fila e a conversa aberta a cada 30 segundos e ao voltar para a aba',
    ],
  },
  {
    versao: '1.2.0',
    data: '2026-12-03',
    itens: [
      'Setores da equipe: quem tem setores marcados no cadastro só vê os atendimentos desses setores, na fila, na conversa, no histórico do cliente, nos avisos e nos relatórios. Vale também para gestores',
      'Atendimento transferido para um setor que a pessoa não atende some da tela dela na hora',
      'Conversas sem setor ficam só com quem atende todos os setores',
    ],
  },
  {
    versao: '1.1.0',
    data: '2026-12-03',
    itens: [
      'Grupos do WhatsApp: opção "Receber mensagens de grupos" em cada conexão. As conversas do grupo entram na fila e podem ser respondidas pela tela, mostrando quem escreveu cada mensagem',
      'Nos grupos a assistente de IA não participa: sem resposta automática, sem transcrição, sem resumo e sem mensagens automáticas de apresentação, encerramento ou avaliação',
      'Equipe: botão "Nova pessoa" para cadastrar colaboradores antes do primeiro acesso, com usuário do Hub, nome, papel, setores e WhatsApp',
    ],
  },
  {
    versao: '1.0.0',
    data: '2026-12-03',
    itens: [
      'Primeira versão do Sistema de Atendimento',
      'Várias conexões de WhatsApp por escritório, cada uma com QR Code e setor padrão',
      'Assistente de IA (Claude ou ChatGPT) com persona e comportamentos escolhidos em Configurações: triagem e setor, responder dúvidas, abrir protocolo e resumo para o atendente',
      'Atendimentos com fila por setor, assumir, transferir, notas internas, respostas rápidas e avaliação do cliente',
      'Relatórios: volume, tempo de espera, tempo de atendimento, resolvidos pela IA, satisfação, horários de pico e exportação',
    ],
  },
];
