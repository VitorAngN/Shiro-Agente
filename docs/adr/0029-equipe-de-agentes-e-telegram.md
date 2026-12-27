# ADR-0029 · Aprender com a prática, equipe de agentes e Telegram

- **Status:** Aceito
- **Data:** 2026-12-27
- **Complementa:** [ADR-0022](0022-motor-como-servico-e-aparelhos.md), [ADR-0028](0028-fila-de-ias-e-aprendizado.md)

## Contexto

Assistentes pessoais abertos como o Hermes Agent transformam tarefas concluídas em habilidades, e ferramentas de programação rodam vários agentes, cada um na sua cópia do projeto. A SHIRO só aprendia quando pediam e usava uma IA por vez.

## Decisão

### Aprender com a prática
- Um pedido novo resolvido com dois ou mais passos vira uma oferta: "guarda isso como X" cria a habilidade, com a confirmação de sempre. No máximo uma oferta a cada 10 minutos, e nunca para o mesmo conjunto de passos.
- Habilidade que falha por causa da receita vai para a IA professora. O conserto espera "aprova a habilidade X"; até lá vale a versão antiga. Recusa da pessoa e queda da internet não contam, e cada falha gera um pedido só.

### Equipe de agentes
- "Monta uma equipe para X" divide o pedido em até quatro tarefas independentes, duas por vez.
- **Pesquisa:** Claude Code só com busca na web; sem cota, o Gemini.
- **Código:** Claude Code numa cópia do projeto (`git worktree`), sem terminal: só lê e muda arquivos da cópia. A SHIRO roda o comando `check` do `shiro.toml`, dá uma chance de correção e faz o commit num ramo `shiro/...`, com a autoria da pessoa. Nada é juntado nem enviado.
- Só projetos listados em `[team.projects]`. O resultado vai para `Shiro/Equipe` no Obsidian.

### Telegram
- Bot da própria pessoa, com a chave no cofre do Windows. O dono é quem manda o código de 8 números que a SHIRO mostra no PC (10 minutos, 5 tentativas). Outras pessoas e grupos são ignorados.
- "Sim" e "não" respondem às confirmações do pedido feito por lá. Ação crítica só no PC. Mensagem com mais de 5 minutos não é executada.
- A chave faz parte do endereço da API: é trocada por `***` no log e nos erros.

## Alternativas consideradas

- **Dar terminal ao agente de código:** resolveria mais sozinho, mas rodaria comandos no PC sem ninguém olhar.
- **Juntar o ramo automaticamente:** a revisão é o que protege o projeto.
- **WhatsApp:** não há API para conta pessoal; as pontes não oficiais arriscam a conta.

## Consequências

- Cada agente gasta a cota da assinatura.
- O comando `check` executa código que um agente escreveu. Por isso é a pessoa que escolhe os projetos e o comando.
- O que passa pelo Telegram fica nos servidores do Telegram.
