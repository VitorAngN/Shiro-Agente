# Changelog

Todas as mudanças relevantes do SHIRO são registradas aqui.
Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e versionamento [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado (conversa aberta, ADR-0031)
- No modo programação, com o VS Code em uso, não precisa mais chamar "Shiro" a cada frase. O que você fala enquanto ela pensa ou responde é atendido em seguida.
- Ela ignora a própria voz, barulho e conversa com outra pessoa. "Para" interrompe a fala; "sai do modo programação" encerra.
- A conversa sobre o código continua ao trocar de arquivo.

### Adicionado (modo programação no VS Code, ADR-0030)
- Extensão em `vscode/`: ela vê o arquivo aberto, a linha, a seleção e os erros das pastas que você liberar.
- "Troca isso por um for", "corrige esse erro": a mudança aparece lado a lado; "aceita", "rejeita", "desfaz isso".
- "Explica essa função", "o que você acha?": responde em voz alta e marca as linhas no editor.
- "Me avisa dos erros" e "me acompanha": avisos e comentários em tempo real, desligados até pedir.

### Adicionado (aprender com a prática, equipe e Telegram, ADR-0029)
- "Guarda isso como X": depois de um pedido com vários passos, ela oferece guardar como habilidade.
- Habilidade que falha: ela pede o conserto a outra IA e mostra os passos novos para aprovar.
- "Monta uma equipe para X": agentes em paralelo para pesquisa e código. Código sai num ramo do git, a partir de uma cópia do projeto. "Como está a equipe" e "para a equipe".
- Telegram: `shiro secrets set telegram` e "pareia o Telegram". Só o dono é atendido.

### Corrigido
- Avisos em segundo plano que chegavam enquanto ela falava ou ouvia não eram ditos; agora esperam a vez.

### Adicionado (fila de IAs e aprendizado, ADR-0028)
- Fila da nuvem com troca por cota: Gemini, depois Claude Code (com o login da assinatura, sem chave) e, se incluído, Grok Build. Quem fica sem cota descansa e volta sozinho.
- Habilidades como notas do Obsidian (`[skills] vault`): dá para ler e editar; a mudança vale no pedido seguinte.
- "Aprende a X": outra IA monta a receita em segundo plano; "aprova a habilidade X" mostra os passos e liga.
- Quando falta uma ação, a IA escreve o código com testes. Roda num processo separado, sem arquivos, programas nem chaves. `[skills] auto_activate` liga sozinho o que passar.

### Corrigido (leitura em voz alta)
- A tradução continua valendo nas próximas leituras, até "no original" ou "para de traduzir".
- "Lê a página" não fica mais presa em um parágrafo depois de usar o modo parágrafo.
- "Continua" retoma da frase interrompida; antes, sozinho, virava "dar play" na música.
- "Lê a partir do parágrafo 3", "continua do terceiro parágrafo", "lê o parágrafo 5".
- A própria voz dela não a interrompe mais; "Shiro, para" interrompe, e outro pedido interrompe e é atendido.

### Adicionado (celular pelo navegador)
- Página do celular servida pelo motor em `/m`: conversa, microfone (reconhecimento de voz do Chrome), resposta falada, confirmações com Sim/Não ou pela voz e "Atender pelo nome" com a tela ligada.
- `[devices] public_url` (o endereço HTTPS do Tailscale, `tailscale serve`): o QR do programa leva direto à página e já pareia.
- A escuta tolera transcrição lenta (processador ocupado) antes de desistir.

### Adicionado (ler a tela)
- `read_aloud`: "lê essa página pra mim", "lê a próxima página", "lê em inglês/traduzido pra português". Lê o texto da tela (livro, PDF, artigo) pela visão e fala; pode traduzir antes. Sem passar pelo modelo.
- Falar "Shiro" (ou "Shiro, para") enquanto ela fala interrompe a fala.

### Adicionado (visão e esperas, ADR-0027)
- `click_on` olha a tela quando o item não tem nome (linha de texto, ícone, jogo); `look_at_screen`, `scroll` e `hold_keys`; teclas com código físico para jogos.
- `wait_then` ("daqui a 3 minutos pausa") e `when_visible` ("quando aparecer Aceitar, clica"), em segundo plano, com aviso em voz e na conversa; `list_waits` e `cancel_waits`.
- Microfone travado é reaberto sozinho; limite padrão da nuvem: 15 pedidos por minuto.

### Adicionado (escrever por voz, ADR-0026)
- `write_text`: a SHIRO redige e cola o texto ou o código pronto no programa pedido ("anota no Obsidian...", "escreve uma função que...").
- Modo ditado: "modo ditado" liga, cada frase falada é escrita na janela em uso, com pontuação falada; "parar ditado" encerra.
- A escuta tem prazo de relógio: microfone que para de responder não deixa mais a SHIRO presa em "Ouvindo".

### Adicionado (habilidades, ADR-0025)
- "Quero que você saiba fazer X": a SHIRO monta os passos com as ações que já tem, mostra para você aprovar e guarda com um nome. Depois é só falar o nome; `{x}` no fim do nome pega o resto da frase.
- `list_skills` e `forget_skill`; migração 0006.

### Adicionado (programa e controle)
- Barra de progresso: ouvindo, pensando (local ou nuvem), fazendo qual ação, esperando você, respondendo, com os segundos.
- `open_program` abre qualquer programa do menu Iniciar (inclusive da Store); `switch_window` traz uma janela aberta para a frente; `list_windows`.
- Pedidos de controlar o PC e de criar habilidades vão direto para a nuvem (`[router] cloud_groups`).

### Adicionado (controle do PC, ADR-0024)
- "Toca X no YouTube" e "pesquisa X e coloca no YouTube" abrem direto o primeiro vídeo da busca (`open_url` com `play`).
- Pedido feito por voz que precisa de confirmação: a SHIRO pergunta em voz alta e aceita "sim" ou "não"; o botão na tela continua valendo. Ação crítica (R3) só no botão.
- `open_url`, `type_text`, `press_keys`, `read_screen` e `click_on`: abrir sites e buscas no navegador, digitar, apertar atalhos, listar e clicar nos botões da janela em uso pelo nome (UI Automation). `[policy] pc_control` liga e desliga.
- "Abre o YouTube" e "pesquisa X no YouTube" vão direto para o navegador, sem passar pelo modelo, inclusive com nomes mal transcritos ("iutubi").
- Nomes em inglês (sites e `[voice.stt] extra_words`) entram nas hotwords, no prompt e no catálogo de comandos do Whisper.

### Adicionado (aprendizado, ADR-0023)
- "Quando eu disser X, faça Y" e "aprende que X é Y" ensinam uma expressão; "desaprende X" e "o que você aprendeu?" completam. As lições ficam no banco (migração 0005).
- A expressão ensinada é trocada pelo significado antes do roteador e também no texto que vai para o modelo.
- Comandos em sequência no Tier 0: "feche o Discord e abra a Steam" quando cada parte é um comando conhecido.

### Adicionado (aparelhos, ADR-0022)
- Pareamento por código de uso único (2 min) e chave própria por aparelho; o banco guarda só o hash (migração 0004).
- API dos aparelhos: `POST /v1/pair`, `GET /v1/me`, `GET /v1/devices`, `DELETE /v1/me`, `POST /v1/chat`, sempre com a chave do aparelho.
- `[devices]`: só aceita escutar no loopback ou no endereço do Tailscale. Ainda não é ligada pela bandeja.

### Adicionado (reconhecimento de comandos, ADR-0021)
- Comando curto mal transcrito ("Ausa música.", "Abra, Einstein.") é comparado com os comandos que o roteador conhece. O próprio Whisper mede quanto cada um explica o áudio (`align` do CTranslate2, codificador uma vez só), e o texto é trocado quando um comando ganha com folga. Liga em `[voice.stt] commands`.
- `[voice] capture`: `mme` (padrão), `wasapi`, `raw` (sem os efeitos de áudio do Windows) ou `exclusive`. Se o modo não abrir, a SHIRO volta para o MME.
- `shiro voice mic-test`: grava a mesma frase em cada modo, diz qual não corta o começo da fala e guarda as gravações para o bench.
- `shiro voice bench --commands on|off|both`, com as notas de cada correção para calibrar os limiares; `listen` e `record` aceitam `--capture`.

### Mudado (arquitetura em camadas, ADR-0020)
- Código reorganizado em `domain/`, `application/`, `config/`, `infrastructure/`, `bootstrap/`, `interfaces/` e `structures/`, com a regra de dependência, a ausência de I/O no domínio e a independência dos adaptadores verificadas pelo `import-linter`.
- Arquivos que misturavam regra e I/O foram divididos (VAD, embeddings, montagem do app).
- Testes espelham o código em `tests/unit/`; os que montam o app real ficam em `tests/integration/`, e os dublês compartilhados em `tests/fakes/`.
- Documento 09: árvore do projeto, conceitos de POO, padrões de projeto e estruturas de dados.

### Adicionado (estruturas de dados)
- `structures/`: fila de prioridade, buffer circular, janela deslizante, cache LRU, trie de palavras-chave, cadeia de hashes e índice de vetores, cada uma com a complexidade documentada e testes.
- Agendador sobre a fila de prioridade: o lembrete dispara no segundo certo, e não até 15 s depois.
- Memória busca num índice em memória em vez de reler o SQLite a cada turno, relê quando outro processo muda o banco e guarda em cache os vetores de frases repetidas.
- Ferramentas por assunto com palavras-chave numa trie; "imagem" (singular) agora também traz as ferramentas de arquivos.

### Adicionado (Fase 4 · painel)
- Painel local em `127.0.0.1` (ADR-0019), aberto pela bandeja ("Abrir painel") ou por `shiro dashboard`:
  - turnos com camada, tempo, ferramentas e a decisão da política, p50/p95 por camada e ações barradas;
  - atividades pendentes, memórias (com "Esquecer"), rotinas, auditoria com verificação da cadeia e custos da nuvem;
  - eventos ao vivo por WebSocket quando roda junto da bandeja.
- Segurança do serviço local: link de entrada de uso único, cookie `HttpOnly`/`SameSite=Strict`, `Host` e `Origin` conferidos, `X-Shiro` para apagar, CSP sem nada inline nem externo, porta exclusiva no Windows.
- Fontes da identidade (Chakra Petch, JetBrains Mono, Noto Sans JP só para 白シロ) embutidas em subconjuntos, com a licença OFL.

### Adicionado (Fase 3 · rotinas, arquivos e web)
- Rotinas nomeadas ("modo estudo") no `shiro.toml`, validadas na partida, executadas no Tier 0 com cada passo pela política (ADR-0018).
- Arquivos nas pastas permitidas (padrão: Downloads): listar, procurar, mover, renomear, mandar para a lixeira da SHIRO, restaurar e organizar por tipo, com o plano na confirmação.
- Pesquisa na web com fontes pelo Gemini (grounding), nos limites e orçamento do Tier 2.
- Ferramentas por assunto: memória, arquivos e web só aparecem para o modelo quando o pedido é do assunto ou o grupo foi usado há pouco.
- Política: `confirm` (sempre confirma) e `external` (manda dados para fora; pede confirmação em turno com dados pessoais).

### Adicionado (Fase 3 · memória)
- Memória de longo prazo (ADR-0017):
  - "lembra que…", "esquece…", "esquece tudo", "o que você sabe sobre mim?";
  - busca por semelhança com `paraphrase-multilingual-MiniLM-L12-v2` em ONNX na CPU (10/10 no fato certo na calibração), com reserva por radicais sem download;
  - recusa senhas, documentos e dados bancários;
  - as memórias relevantes entram no contexto só do modelo local, e o turno não sobe para a nuvem.
- `shiro setup`: baixa e prepara ouvido, voz e memória de uma vez.

### Adicionado (Fase 2 · sempre ligado)
- Bandeja do Windows (`shiro tray` / `shiro-tray` sem console):
  - ícone por estado na paleta da SHIRO;
  - menu para falar, parar, "Ei, Shiro", liberar a GPU, iniciar com o Windows, registros e sair;
  - lembretes e resumo do dia como notificação (ADR-0016).
- "Ei, Shiro":
  - motor `whisper`: VAD e um Whisper rápido conferem o nome, sem treino; entende "Ei Shiro, abre o Spotify" de uma vez;
  - motor `openwakeword`: em ONNX puro, com modelos fixados por SHA-256 e guia de treino.
- Janela de continuação: depois de responder, ela ouve por mais 5 s sem precisar chamar de novo.
- Instância única (mutex `Local\SHIRO-Agente`) para voz e bandeja.
- `shiro autostart on|off|status`: tarefa no Agendador (logon + 30 s, sem admin, reinício em falha), com reserva na chave `Run`.
- Confirmação física na bandeja por janela "Sim/Não" (padrão "Não").
- `shiro voice bench --wake`: mede a palavra de ativação sem tocar áudio.

### Adicionado (marco 1b · voz)
- `shiro voice`: conversa por voz com atalho global (`ctrl+alt+space`) ou Enter, atalho de parar (`ctrl+alt+shift+s`) e texto digitado no mesmo terminal (ADR-0015).
- Detecção de fala com o Silero VAD v6 do faster-whisper, quadro a quadro, com histerese e pré-escuta. Um segundo toque no atalho encerra a frase.
- Transcrição com faster-whisper na CPU (int8), com prompt de vocabulário ("Shiro", apps) e descarte de alucinações conhecidas.
- Voz Kokoro `pf_dora` num processo separado, sintetizada frase a frase enquanto a anterior toca. Reserva: voz Maria do Windows (SAPI). Antes da síntese o texto é ajustado ("23h59" → "23 e 59").
- Confirmação por voz ("sim"/"não"; sem resposta = não). A confirmação física continua no teclado.
- Lembretes e avisos de prazo falados.
- `shiro voice setup | devices | say | listen | bench`. O `bench` mede voz e transcrição sem tocar áudio.

### Adicionado (marco 1c · atividades)
- Resolução determinística de prazos em pt-BR (`shiro.activities.dates`): dias da semana, "que vem", "dia 12 às 19h", "12/11", "daqui a 3 dias", "às oito da noite", meio-dia e meia-noite. Expressões vagas viram pergunta, nunca chute.
- Atividades: criar, listar por período, concluir, adiar (mantendo o horário), renomear e excluir; a SHIRO repete a data absoluta entendida. Lembretes com horário.
- Migração 0002 com `activity` e `scheduled_job`; agendador que dispara avisos antes do prazo (padrão: 1 dia e 2 horas) e lembretes, inclusive os que venceram com o PC desligado.
- Tier 0: "terminei X", "marca X como feita", "o que eu tenho essa semana/amanhã/hoje?", "o que tá atrasado?".
- Avisos no terminal do `shiro chat`.
- Prazos ancorados na fala do usuário (ADR-0014): se o modelo corta ou parafraseia o prazo ("às 8h" para "amanhã às 8h"), vale o que o usuário disse.
- Tier 0 para criar atividades e lembretes nas frases comuns: "tenho prova de física dia 12 às 19h", "tenho que entregar o relatório sexta", "anota que eu preciso comprar café", "me lembra de X às seis". Também "já dei conta de X", "já fiz X", "X já era / tá pronto", "risca X" e "dá baixa em X" para concluir.
- Dia e hora separados na frase ("amanhã tenho prova às 10") contam como um prazo só.
- Prazos: "às seis" vira o próximo seis do relógio (6h ou 18h); "daqui a 40 minutos", "em 2 horas"; "de manhã", "à tarde", "à noite".
- Avaliação: relógio fixo, prazos comparados pelo momento que produzem e tokens do pedido por caso.

### Corrigido (marco 1c)
- A checagem de ação alegada deixava passar "Chamei a ferramenta para marcar…" e promessas como "Vou marcar como concluída" sem ferramenta chamada.
- O schema compacto das ferramentas apagava o campo `title` (confundido com o metadado `title` do JSON Schema); o modelo recebia o campo como obrigatório sem definição e omitia o título.
- "estudar 2 horas" não é mais lido como horário.
- `evals/run_agent.py` não quebra mais com saída redirecionada no Windows (cp1252).

### Adicionado (marco 1a concluído)
- Tier 2 com Gemini pelo SDK oficial (`google-genai`): conversão de mensagens e ferramentas, assinaturas de pensamento preservadas entre passos, chamada automática de funções desligada.
- Proteções da nuvem: limite por minuto, limite diário de pedidos, orçamento diário estimado (`provider_usage`) e cadeia de fallback. Se a nuvem falha ou passa do limite, a SHIRO volta para o modelo local.
- `shiro secrets set|status|delete`: chaves de API no Gerenciador de Credenciais do Windows (`keyring`); a chave nunca aparece na tela nem em logs.
- `evals/run_agent.py`: avaliação do agente completo (Tier 0, modelo, política e ferramentas) com o PC simulado.
- `AgentLoop.reset()` para começar uma conversa nova.

### Adicionado (identidade e localização)
- Identidade da SHIRO (ADR-0012): persona feminina de tom neutro com gíria de netrunner rara, voz feminina pt-BR (Kokoro `pf_dora` como candidata), paleta e esboço conceitual em `docs/assets/shiro-conceito.svg`. Documento `docs/08-identidade.md`.
- Visual cyberpunk no `shiro chat`: banner, prompts `você ▸` / `shiro ▸`, cores da paleta e checagens de inicialização (modelo, auditoria, modo somente leitura). Respeita `NO_COLOR`.
- Detecção automática da cidade para o clima pelo IP, com cache local de 24 h e opção `general.location = "off"` (ADR-0013).
- Perguntas de clima no Tier 0 ("como tá o tempo?", "vai chover hoje?").

### Alterado (identidade e localização)
- A ferramenta de clima passa a ser `local_only`, porque revela a localização.
- `voice.tts` passa a ter `engine = "kokoro"`, `voice = "pf_dora"` e `speed`, no lugar de `length_scale`.

### Adicionado (marco 1a · agente por texto)
- `shiro chat`: conversa por texto com o agente, confirmação pelo teclado e modo verboso (`-v`).
- Núcleo do agente: `AgentLoop` com limites de passos e tempo, escalonamento para a nuvem respeitando `local_only`, `IntentRouter` com gramática Tier 0 em pt-BR (inclui números por extenso), `EventBus` e verificação de ação alegada.
- `PolicyEngine` com níveis R0–R4, taint por conteúdo externo, confirmação em lote e modo somente leitura.
- Adaptador Ollama com o cliente oficial, aquecimento do prefixo e `num_gpu`.
- Persistência em SQLite: migrações versionadas, histórico de conversas e auditoria append-only com hash encadeado.
- Ferramentas: hora, clima (Open-Meteo), uso do sistema, volume, mídia, abrir e fechar apps da lista permitida. Adaptadores do Windows via Core Audio, teclas de mídia e ShellExecute.
- Configuração: `general.city`, `agent.max_history_messages` e apps com `launch`, `process`, `name` e `aliases`.

### Alterado
- Modelo local carregado inteiro na GPU (`num_gpu = 99`): geração de 13 para 45 tokens/s e latência p50 de 2,1 s para 0,63 s no benchmark (ADR-0011).
- `keep_alive` do modelo local passa para 30 minutos, com aquecimento do prefixo do prompt ao iniciar (ADR-0011).
- Arquitetura ajustada para o hardware real, uma GTX 1650 com 4 GB de VRAM (ADR-0010): modelo local de 3–4B (provisório `qwen3:4b-instruct`), contexto de 4096 tokens e transcrição de voz na CPU.
- Orçamento de VRAM e estimativas de latência atualizados em `docs/03-arquitetura.md`.

### Adicionado
- Benchmark do modelo local no hardware real (`docs/benchmarks/2026-10-31-modelo-local.md`).
- ADR-0011, requisito RF-16 e ameaça A-12: o SHIRO nunca confirma uma ação que nenhuma ferramenta executou.
- Script `evals/bench_ollama.py`: mede velocidade e acerto de ferramentas de um modelo do Ollama com o formato de pedido do SHIRO.
- Documentação inicial: visão e escopo, requisitos, arquitetura, modelo de dados, segurança, roadmap e guia de desenvolvimento.
- ADRs 0001 a 0009, incluindo a decisão de levar voz e atividades para o MVP (ADR-0009).
- Requisitos de atividades com prazo por voz (RF-34 a RF-40) e meta de precisão de datas (RNF-16).
- Projeto Python com `uv`, layout `src/` e pacotes de cada módulo da arquitetura.
- Configuração validada (`shiro.toml` + variáveis `SHIRO_*`), com padrões seguros e rejeição de chaves desconhecidas.
- Logging estruturado em JSON com rotação e mascaramento de segredos.
- CLI: `shiro --version`, `shiro config path`, `shiro config check`.
- Qualidade: ruff, pyright, import-linter, pytest com cobertura mínima de 80%, pre-commit com gitleaks.
- CI no GitHub Actions (Ubuntu e Windows), verificação de segredos e de vulnerabilidades em dependências, Dependabot.
- `SECURITY.md` e regras para manter dados pessoais fora do repositório público.
- Conjunto inicial de avaliação do agente com 16 casos em pt-BR.
