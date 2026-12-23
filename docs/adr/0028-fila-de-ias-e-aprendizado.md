# ADR-0028 · Fila de IAs, habilidades no Obsidian e ações aprendidas

- **Status:** Aceito
- **Data:** 2026-12-23
- **Complementa:** [ADR-0003](0003-roteamento-hibrido-de-llm.md), [ADR-0025](0025-habilidades.md)

## Contexto

A cota do Gemini acaba no meio do dia e aí só sobra o modelo local. Quem já assina o Claude não quer pagar também por chave de API. A SHIRO também precisa aprender coisas novas pedindo ajuda a outra IA, com as habilidades num lugar que a pessoa consiga ler e editar: o Obsidian.

## Decisão

### Fila de IAs
- O Tier 2 é uma fila: `provider` e depois `fallback`. Entram só os que têm chave ou estão instalados.
- `claude_code` roda `claude -p` e `grok_build` roda `grok`, com o login da própria pessoa. As variáveis de chave de API saem do ambiente do programa, para a cobrança não ir para a API. O Claude Code roda sem ferramentas próprias, numa pasta vazia: só responde. As ferramentas da SHIRO vão descritas no texto e quem executa é o agente, com a política de sempre.
- O Grok Build não tem uma opção única que desligue todas as ferramentas dele; por isso fica fora da fila até a pessoa incluir.
- `LLMQuotaError` tira o provedor da fila até a hora de voltar (a que a API disser, uma hora para cota diária, 15 minutos sem informação).

### Habilidades no Obsidian
- Com `[skills] vault`, cada habilidade é uma nota em `Shiro/Skills`, com os passos num bloco `json`. A nota é a fonte da verdade: mudou, vale no pedido seguinte. As que estavam no banco são levadas para lá uma vez.
- Status `ativa`, `aguardando` ou `pausada`. Esquecer move a nota para `Esquecidas`.

### Aprender com outra IA
- "Aprende a X" roda em segundo plano. A receita é validada contra as ferramentas reais e o erro volta para a IA corrigir, até três tentativas. Cada pedido vira uma nota em `Shiro/Pedidos`.
- Receita com teclado, mouse e programas espera "aprova a habilidade X", que lê os passos e pede confirmação.

### Ações aprendidas (código)
Muda a regra do ADR-0025 de nunca escrever código, com estes limites:

1. **Conferência estática:** só um subconjunto do Python (contas, texto, datas) e a internet pelo `http` entregue pela SHIRO.
2. **Processo separado:** ambiente sem chaves e um gancho de auditoria que bloqueia arquivos, programas, registro e serviços deste PC. Vale para testar e para usar. Prazo de 30 s.
3. **Testes:** a IA escreve pelo menos dois; rodam sem internet.
4. `auto_activate` (desligado por padrão) liga sozinha uma ação que passou nisso tudo, se a habilidade só usa ações aprendidas.
5. O código fica em `<dados>/acoes`, com histórico git local. Mudado à mão, é testado de novo antes de valer.

## Alternativas consideradas

- **Abrir o aplicativo do Claude e digitar nele:** quebra a cada mudança de tela.
- **Gemini CLI com login do Google:** o acesso de contas pessoais acabou em junho de 2026; a chave gratuita da API continua.
- **Rodar o código dentro do processo da SHIRO:** teria acesso às chaves, aos arquivos e ao teclado.

## Consequências

- Uma resposta pelo Claude Code demora mais, porque o programa abre a cada pedido. O prazo do turno cresce de acordo.
- O gancho de auditoria do Python reduz o risco, mas não é um isolamento do sistema operacional.
- Quem consegue escrever no cofre consegue mudar uma habilidade. A política de risco e as confirmações continuam valendo em cada passo.
- Ações que precisam de senha ou token (Home Assistant, por exemplo) ainda não podem ser aprendidas.
