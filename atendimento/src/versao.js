// Versão mostrada no rodapé do sistema. A cada atualização: suba VERSAO e
// coloque a novidade no topo de NOVIDADES (o teste confere que batem).
export const VERSAO = '1.25.1';

export const NOVIDADES = [
  {
    versao: '1.25.1',
    data: '2026-12-30',
    itens: [
      'QR Code do WhatsApp maior e com menos quadradinhos, mais fácil de ler com o celular',
      'Depois de ler o QR Code a conexão abre na hora. Antes, após várias tentativas, podia esperar até 1 minuto e o celular desistia',
      'Se o WhatsApp recusar a conexão ou pedir chave de acesso (passkey), a tela mostra o motivo',
      'Ajustes › Conexões: histórico de cada conexão, com data, hora e motivo das quedas',
    ],
  },
  {
    versao: '1.25.0',
    data: '2026-12-29',
    itens: [
      'Mensagens que chegam com o sistema fora do ar (atualização ou queda da conexão) são recuperadas quando ele volta, até 24 horas para trás. Vão para a fila, sem resposta automática ao cliente',
      'O que a equipe respondeu pelo celular nesse período também aparece na conversa',
    ],
  },
  {
    versao: '1.24.9',
    data: '2026-12-29',
    itens: [
      'Grupos: a primeira foto, vídeo ou áudio sem legenda de cada pessoa às vezes não aparecia. Agora aparecem todos',
      'Vários arquivos enviados juntos por um cliente ficam no mesmo atendimento, em vez de cada um abrir o seu',
      'Arquivo que não baixar do WhatsApp aparece com um aviso para ver no celular',
    ],
  },
  {
    versao: '1.24.8',
    data: '2026-12-28',
    itens: [
      'Celular: a barra de baixo (Atender, Chat, Painel…) não fica mais escondida atrás da barra do navegador',
      'Celular: um traço acima da barra recolhe e puxa ela de volta, com um toque ou arrastando. Recolhida, mostra um ponto vermelho quando há atendimento na fila ou mensagem no chat',
    ],
  },
  {
    versao: '1.24.7',
    data: '2026-12-24',
    itens: [
      'Assistente de IA: não manda mais o cliente "consultar fontes oficiais". Responde com a base de conhecimento ou transfere na hora para o setor do assunto',
      'Ajustes › Setores: "Testar uma pergunta" mostra a resposta da IA e o que ela encontrou na base, sem enviar nada no WhatsApp. Avisa quando "Responder dúvidas" está desligado',
    ],
  },
  {
    versao: '1.24.6',
    data: '2026-12-24',
    itens: [
      'Assistente de IA: responde pela base de conhecimento. O trecho da base que fala do assunto vai junto com a pergunta do cliente, e a base vale mais do que o que a IA já sabe',
      'Assistente de IA: valor em reais que não está na base não é enviado ao cliente. A IA corrige a resposta ou passa a dúvida para a equipe',
    ],
  },
  {
    versao: '1.24.5',
    data: '2026-12-22',
    itens: [
      'Sistema mais rápido: a aba Finalizados, a busca e a lista de atendimentos carregavam devagar e travavam o sistema para todos conforme o histórico crescia. Agora abrem na hora',
    ],
  },
  {
    versao: '1.24.4',
    data: '2026-12-22',
    itens: [
      'Tela de entrada (sem login): botão "Ir para o Hub" e o endereço hub.redeg7.com para acessar',
    ],
  },
  {
    versao: '1.24.3',
    data: '2026-12-18',
    itens: [
      'Faixa de aviso no topo da conversa ("está atendendo este cliente", fila, IA, finalizado): ganhou um × para fechar. Ela volta sozinha quando a situação muda',
      'No celular a faixa ficou compacta: o texto em cima e os botões embaixo, sem ocupar metade da tela',
    ],
  },
  {
    versao: '1.24.2',
    data: '2026-12-18',
    itens: [
      'Atendimento finalizado: a faixa mostra o atendimento aberto do cliente também em outra conexão, com quem está, em qual conexão e se está na fila ou com a IA. O botão leva até ele ou oferece Puxar',
      'Reabrir com o cliente sendo atendido por outra pessoa em outra conexão: oferece Puxar em vez de abrir uma segunda conversa',
    ],
  },
  {
    versao: '1.24.1',
    data: '2026-12-18',
    itens: [
      'Clique na foto do contato para ampliar (na lista, no topo da conversa, nos dados do contato e em Contatos). A foto em tamanho grande vem do WhatsApp; fecha com Esc ou clicando fora',
    ],
  },
  {
    versao: '1.24.0',
    data: '2026-12-18',
    itens: [
      'Foto do perfil do WhatsApp no lugar das iniciais: na lista de conversas, no topo da conversa, nos dados do contato e em Contatos. Quem esconde a foto na privacidade do WhatsApp continua com as iniciais',
      'As fotos chegam aos poucos (o sistema busca uma de cada vez para não sobrecarregar o WhatsApp) e são conferidas de novo a cada 3 dias',
    ],
  },
  {
    versao: '1.23.3',
    data: '2026-12-18',
    itens: [
      'Atendimento finalizado de um cliente que já tem outro aberto: aparece uma faixa com o protocolo aberto e com quem está, e o botão leva até ele (ou oferece Puxar, se está com outra pessoa)',
      'Reabrir ou escrever nesse atendimento antigo não dá mais só o erro "já tem o atendimento aberto": leva ao atendimento aberto, com o texto que você escreveu',
    ],
  },
  {
    versao: '1.23.2',
    data: '2026-12-17',
    itens: [
      'Conversa: o documento aparece só com o nome dele (clique no nome para abrir), sem numeração como [5] [4] na frente; foto, vídeo e figurinha aparecem sem rótulo. O texto só aparece quando alguém escreveu junto',
      'Documento enviado pela equipe com legenda: a conversa passa a mostrar o nome do arquivo e a legenda. Encaminhar figurinha não manda mais o texto [Figurinha]',
    ],
  },
  {
    versao: '1.23.1',
    data: '2026-12-16',
    itens: [
      'Permissão "Ver conversas de outros atendentes": mostra só as conversas do departamento da pessoa. As conversas sem setor que já estão com alguém de outro departamento não aparecem mais',
      'Ajustes › Equipe: aviso quando a pessoa não tem setor marcado (nesse caso ela vê todos os departamentos), e a mudança de permissão vale na hora para quem está com o sistema aberto',
    ],
  },
  {
    versao: '1.23.0',
    data: '2026-12-15',
    itens: [
      'Chat da equipe: novo menu Chat para conversar com cada colega ou com todos (sala Equipe), com arquivos, imagem colada com Ctrl+V, aviso de mensagem nova, quem está online e tique azul de lida. O cliente não vê nada',
      'Puxar atendimento: quando o cliente está com outra pessoa que não finalizou, dá para passar a conversa para você pelo botão Puxar ou ao iniciar a conversa. Fica uma nota interna e a pessoa é avisada. O gestor liga ou desliga por pessoa em Ajustes › Equipe › Permissões',
    ],
  },
  {
    versao: '1.22.0',
    data: '2026-12-10',
    itens: [
      'Grupos separados por conexão: na aba Grupos, um botão para cada conexão com os grupos dela, e o nome da conexão em cada grupo da lista',
      'Com duas conexões no mesmo grupo, a conversa fica na conexão que criou o grupo, e a resposta sai por ela. Continua uma conversa só, sem mensagem em dobro',
    ],
  },
  {
    versao: '1.21.2',
    data: '2026-12-10',
    itens: [
      'Correção: grupo com duas conexões do escritório dentro aparecia como duas conversas e a mensagem entrava em dobro. Agora cada grupo é uma conversa só, e a resposta sai por uma conexão só',
      'As conversas repetidas de grupo que já existiam foram juntadas em uma, sem perder mensagens. Se a conexão do grupo for desconectada, a outra assume',
    ],
  },
  {
    versao: '1.21.1',
    data: '2026-12-09',
    itens: [
      'Correção: nome de arquivo com acento (ç, ã, é...) enviado pela equipe chegava embaralhado ("SimulaÃ§Ã£o"). Agora vai certo para o cliente e aparece certo na conversa, inclusive nos que já tinham sido enviados',
    ],
  },
  {
    versao: '1.21.0',
    data: '2026-12-09',
    itens: [
      'Tiques como no WhatsApp nas mensagens enviadas: ✓ enviada, ✓✓ entregue e ✓✓ azul quando o cliente lê (se o cliente desligou a confirmação de leitura, fica no ✓✓ cinza)',
      'Colar imagem: copie uma imagem ou um print e aperte Ctrl+V na caixa de mensagem. Aparece a prévia com campo de legenda para enviar',
      'Conexão: nova opção "Enviar aviso de fora do horário". Desligada, o cliente não recebe o aviso de fora do expediente ou do almoço; a conversa entra na fila normalmente',
      'Citação de mensagem que o sistema não conhece não aparece mais como um quadro vazio',
    ],
  },
  {
    versao: '1.20.1',
    data: '2026-12-08',
    itens: [
      'Grupos: o grupo com mensagem mais recente sobe para o topo da lista, como no WhatsApp (antes ficava na ordem em que o grupo chegou). Na Fila continua quem chegou primeiro em cima',
      'A conversa sobe na lista na hora em que chega ou sai uma mensagem',
    ],
  },
  {
    versao: '1.20.0',
    data: '2026-12-08',
    itens: [
      'Editar mensagem: na setinha da mensagem, "Editar" corrige o texto que você enviou. O cliente vê a mensagem corrigida, marcada como Editada (o WhatsApp só deixa até 15 minutos depois do envio). Nota interna pode ser editada a qualquer hora',
      'Quando o cliente edita uma mensagem no WhatsApp, o texto novo aparece na conversa, marcado como Editada',
      'Conexão sem a assistente de IA: nova opção "Enviar mensagem automática com o protocolo". Desligada, o cliente não recebe a mensagem "Recebemos sua mensagem... Seu protocolo é..." quando chama',
      'Correção: a aba Permissões do cadastro da equipe sumia quando o escritório tinha mais de uma conexão',
    ],
  },
  {
    versao: '1.19.3',
    data: '2026-12-08',
    itens: [
      'Documento e vídeo na conversa: ao lado de "Abrir arquivo" aparece só o nome do arquivo e a legenda, sem o rótulo [Documento]',
    ],
  },
  {
    versao: '1.19.2',
    data: '2026-12-08',
    itens: [
      'Correção: PDF e outros documentos que o cliente manda com legenda agora chegam como arquivo para abrir (antes aparecia só o nome do arquivo)',
    ],
  },
  {
    versao: '1.19.1',
    data: '2026-12-08',
    itens: [
      'O menu "Lotes" passou a se chamar "Envio"',
    ],
  },
  {
    versao: '1.19.0',
    data: '2026-12-07',
    itens: [
      'Foto da equipe: cada pessoa pode ter foto no lugar das iniciais. O gestor coloca ou troca em Ajustes › Equipe › Editar; cada pessoa troca a sua clicando na própria bolinha no canto de cima. A foto aparece na equipe, no painel e nos relatórios',
    ],
  },
  {
    versao: '1.18.0',
    data: '2026-12-07',
    itens: [
      'Contatos: botão "Adicionar contato" para cadastrar um cliente antes de ele mandar mensagem (WhatsApp, nome, empresa, e-mail, identificadores e observações). Se o número já estiver cadastrado, o sistema abre o cadastro existente em vez de duplicar',
    ],
  },
  {
    versao: '1.17.1',
    data: '2026-12-07',
    itens: [
      'Responder aparece no menu da setinha em todas as mensagens (menos notas internas e mensagens apagadas). Se outra pessoa está atendendo o cliente, o sistema avisa para pedir a transferência',
    ],
  },
  {
    versao: '1.17.0',
    data: '2026-12-07',
    itens: [
      'Menu da mensagem: passe o mouse sobre qualquer mensagem (inclusive as do cliente) e clique na setinha no canto para Responder, Copiar, Encaminhar ou Apagar',
      'Responder: a mensagem escolhida aparece acima da caixa de texto e vai citada no WhatsApp do cliente, como no celular',
      'Encaminhar: envia o texto, foto ou documento para outro contato (escolha o contato ou digite o número)',
      'Quando o cliente responde citando uma mensagem, a citação aparece no balão; clique nela para ir até a mensagem original',
    ],
  },
  {
    versao: '1.16.1',
    data: '2026-12-07',
    itens: [
      'A lixeira de apagar mensagem agora é vermelha (fica cheia ao passar o mouse)',
    ],
  },
  {
    versao: '1.16.0',
    data: '2026-12-07',
    itens: [
      'Apagar mensagem: passe o mouse na mensagem e clique na lixeira. Ela é apagada para todos no WhatsApp (até 2 dias depois do envio); cada um apaga as suas e o gestor pode apagar qualquer uma da equipe. Nota interna também pode ser apagada',
      'Mensagem apagada continua visível para a equipe, riscada e marcada com quem apagou. Quando o cliente apaga uma mensagem no WhatsApp, aparece "O cliente apagou esta mensagem"',
    ],
  },
  {
    versao: '1.15.0',
    data: '2026-12-07',
    itens: [
      'Contato compartilhado no WhatsApp aparece como cartão, com nome e número, e os botões "Enviar mensagem" (abre uma nova conversa com ele) e "Adicionar contato" (salva nos Contatos)',
    ],
  },
  {
    versao: '1.14.2',
    data: '2026-12-07',
    itens: [
      'Contatos que vieram do celular só com um código (ex.: 27303945998353) passam a mostrar o número de telefone real ao importar as conversas de novo; se o número já tinha contato, os dois viram um só',
      'Contato que não está na agenda do celular recebe o nome do perfil do WhatsApp, em vez de ficar sem nome',
    ],
  },
  {
    versao: '1.14.1',
    data: '2026-12-07',
    itens: [
      'Ajustes › Conexões: os botões do cartão da conexão (Desconectar e Importar conversas) ficam dentro do cartão em telas menores',
    ],
  },
  {
    versao: '1.14.0',
    data: '2026-12-07',
    itens: [
      'Nome dos contatos igual ao da agenda do celular: ao ler o QR Code (ou "Importar conversas"), o sistema guarda os nomes como estão salvos no celular e usa esse nome no lugar do nome de perfil do WhatsApp, também para clientes novos. Contato com o nome editado no sistema não muda',
    ],
  },
  {
    versao: '1.13.0',
    data: '2026-12-07',
    itens: [
      'Finalizados: um card por contato (o atendimento mais recente), com a quantidade de atendimentos dele. Na busca, o contato também aparece uma vez só',
      'Ao abrir a conversa, o histórico do contato fica todo nela: as mensagens dos atendimentos anteriores aparecem acima, separadas por protocolo',
    ],
  },
  {
    versao: '1.12.2',
    data: '2026-12-07',
    itens: [
      'Ajustes › Identidade visual: o exemplo do Nome do escritório passa a ser RedeG7',
    ],
  },
  {
    versao: '1.12.1',
    data: '2026-12-07',
    itens: [
      'Correção: os números das abas (Fila, Meus, Em atendimento, Com a IA, Grupos) não zeram mais ao abrir Finalizados, a aba Meus ou fazer uma busca',
    ],
  },
  {
    versao: '1.12.0',
    data: '2026-12-07',
    itens: [
      'Envio em lote no histórico: os documentos enviados ficam no histórico do cliente (marcados "Envio em lote") e aparecem ao buscar pelo nome, empresa, telefone, CPF ou CNPJ, sem abrir atendimento na fila e sem contar nos relatórios. Os envios feitos antes também entram',
      'A busca da tela Atender agora procura em tudo (abertos e finalizados) e também pelos identificadores do cliente',
      'A assistente de IA finaliza o atendimento sozinha quando o cliente já teve o que precisava (ou recebeu o documento do envio em lote) e agradece ou se despede',
    ],
  },
  {
    versao: '1.11.0',
    data: '2026-12-07',
    itens: [
      'Conversas do celular dos últimos 30 dias: em Ajustes › Conexões, botão "Importar conversas (30 dias)". Depois de ler o QR Code de novo, as conversas entram como atendimentos já finalizados (marcados "Do celular"): aparecem no histórico do cliente e em Finalizados, sem ir para a fila, sem a IA responder e sem contar nos relatórios',
    ],
  },
  {
    versao: '1.10.0',
    data: '2026-12-07',
    itens: [
      'Horário de funcionamento em Ajustes › Horário: dias da semana, abertura, fechamento e horário de almoço',
      'Fora do horário e no almoço, o cliente recebe um aviso automático com o horário e o protocolo (mensagens editáveis). A assistente de IA continua atendendo e avisa que a equipe responde no próximo horário',
    ],
  },
  {
    versao: '1.9.0',
    data: '2026-12-07',
    itens: [
      'Envio em lote (menu Lotes): suba vários PDFs de uma vez; o sistema lê cada um, acha o cliente pelo CPF, CNPJ, inscrição estadual ou municipal, CEI, CAEPF e outros identificadores, e envia pelo WhatsApp. Se aparecer mais de um cliente, vai para todos; o que não achar dono fica para você escolher',
      'Cadastro do cliente com vários identificadores (CPF, CNPJ, IE, IM, CEI, CAEPF, CNO, NIT e outros)',
      'Nova mensagem em Ajustes › Mensagens: o texto que vai junto com os PDFs do lote',
      'Nova permissão na Equipe: Envio em lote (ligada para gestores)',
    ],
  },
  {
    versao: '1.8.2',
    data: '2026-12-04',
    itens: [
      'Quando alguém está atendendo um cliente, as outras pessoas não entram na conversa: não assumem, não respondem e não abrem outra conversa com ele. Para entrar, o atendimento precisa ser transferido',
    ],
  },
  {
    versao: '1.8.1',
    data: '2026-12-04',
    itens: [
      'O cliente vê no WhatsApp o nome de quem respondeu (ex.: *Priscila:* na primeira linha). Liga e desliga em Ajustes › Mensagens',
    ],
  },
  {
    versao: '1.8.0',
    data: '2026-12-04',
    itens: [
      'Equipe: conexão padrão de cada pessoa, que já vem escolhida no Nova conversa',
      'Equipe: conexões que a pessoa pode ver (todas ou só as selecionadas); atendimentos e histórico das outras conexões ficam ocultos para ela',
    ],
  },
  {
    versao: '1.7.4',
    data: '2026-12-04',
    itens: [
      'Novo som de notificação quando chega mensagem de cliente',
    ],
  },
  {
    versao: '1.7.3',
    data: '2026-12-04',
    itens: [
      'Logo do menu lateral ocupa o quadro inteiro, sem a borda branca em volta',
    ],
  },
  {
    versao: '1.7.2',
    data: '2026-12-04',
    itens: [
      'Identidade visual: o campo do nome mostra "Nome do escritório" quando está vazio',
    ],
  },
  {
    versao: '1.7.1',
    data: '2026-12-04',
    itens: [
      'Setores: o campo Descrição virou Palavras-chave e assuntos, maior (uma por linha ou separadas por vírgula), e aparece resumido na lista de setores',
      'Assistente de IA: regra mais firme para escolher o setor pelas palavras-chave, entendendo sinônimos e jeito informal; pergunta quando o assunto serve para mais de um setor',
    ],
  },
  {
    versao: '1.7.0',
    data: '2026-12-04',
    itens: [
      'Ajustes > Identidade visual: campo Nome do escritório. O nome aparece ao lado do título de cada tela (ex.: Atendimentos Real4u, Ajustes Real4u), na cor da marca, e na aba do navegador',
      'A assistente de IA se apresenta aos clientes com esse nome, quando preenchido',
    ],
  },
  {
    versao: '1.6.0',
    data: '2026-12-04',
    itens: [
      'Grupos sempre abertos: ficam só na aba 👥 Grupos, sem dono, e não são assumidos, transferidos nem finalizados. Quem tem acesso a grupos responde direto',
      'Grupos que tinham sido assumidos ou finalizados voltam a ficar abertos na aba Grupos',
      'Grupos não contam mais em Em atendimento, nos indicadores do Painel nem nos Relatórios',
      'Nova conversa: ao digitar o nome ou o número, aparecem os contatos já cadastrados para escolher (sem diferenciar acentos). Se o contato já tem conversa aberta, ela é aberta direto',
    ],
  },
  {
    versao: '1.5.0',
    data: '2026-12-04',
    itens: [
      'Painel novo: situação agora (fila, em atendimento, com a IA, grupos e equipe online) e indicadores de hoje, 7 ou 30 dias',
      'Gráficos no Painel: atendimentos por hora ou por dia, quem resolveu (equipe ou IA), pesquisa de satisfação e atendimentos por setor',
      'Tabela da equipe no Painel: atendimentos, finalizados, nota média, tempos médios e quem está online',
      'Indicadores de mensagens recebidas e enviadas, novos contatos e conversas iniciadas pelo cliente ou pela equipe',
      'A lista de atendimentos lembra a aba escolhida (ex.: Grupos) ao sair e voltar; os grupos que você assumiu também aparecem em Meus',
      'Correção: tempo de espera não mostra mais "11h 60min"',
    ],
  },
  {
    versao: '1.4.1',
    data: '2026-12-04',
    itens: [
      'Correção: quando a assistente avisa o cliente que vai transferir, a conversa agora sempre vai para a fila (antes às vezes ficava parada com a IA)',
      'A assistente não pede mais confirmação ao cliente para transferir: avisou que vai passar, já transfere',
      'Se a assistente citar o setor na mensagem (ex.: "Departamento Fiscal"), a conversa vai para a fila desse setor',
    ],
  },
  {
    versao: '1.4.0',
    data: '2026-12-04',
    itens: [
      'Conversa com mais espaço: os dados do atendimento ficam recolhidos e abrem pelo botão ⋮ ou clicando no nome do cliente',
      'Botões Editar e Gerar resumo em destaque',
      'Aba 👥 Grupos na lista de atendimentos: as conversas de grupos do WhatsApp ficam só nela, fora da Fila, de Em atendimento e de Com a IA, e não contam no número da fila',
      'Ajustes > Identidade visual: logo da empresa e cor principal do sistema, com sugestão de cores tiradas da própria logo',
      'Melhor no celular e no tablet: dados do atendimento abrem como gaveta, janelas sobem de baixo e o topo mostra a logo',
    ],
  },

  {
    versao: '1.3.0',
    data: '2026-12-04',
    itens: [
      'Assistente de IA transfere a pedido do cliente: pediu um setor, vai para a fila do setor; pediu uma pessoa pelo nome, vai para a fila dessa pessoa (e ela recebe o aviso no WhatsApp)',
      'Conversa na fila de uma pessoa aparece com "Para você" / "Para Fulano"',
      'Equipe: aba Permissões em cada pessoa - ver a fila, sem setor, outros setores, outros atendentes, grupos, finalizar da fila, transferir, iniciar conversa, ações nas conexões, Painel, Contatos e Relatórios',
      'Atendente com "Ações nas conexões" pode conectar e ler o QR Code em Ajustes > Conexões; com "Ver Relatórios", vê os relatórios',
    ],
  },
  {
    versao: '1.2.2',
    data: '2026-12-04',
    itens: [
      'Equipe: o usuário do Hub não diferencia maiúsculas e minúsculas ("Dayse" e "dayse" são a mesma pessoa) e o sistema não deixa cadastrar a mesma pessoa duas vezes',
      'Cadastro repetido aparece marcado na lista para ser excluído',
      'O papel definido na Equipe passa a valer sempre: administrador do Hub só entra como gestor no primeiro acesso',
      'Lista da Equipe mais clara: usuário do Hub, "Todos os setores", "Sem aviso" e coluna Situação',
    ],
  },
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
