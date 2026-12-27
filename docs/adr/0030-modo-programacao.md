# ADR-0030 · Modo programação com o VS Code

- **Status:** Aceito
- **Data:** 2026-12-27
- **Complementa:** [ADR-0022](0022-motor-como-servico-e-aparelhos.md), [ADR-0026](0026-escrever-por-voz.md), [ADR-0028](0028-fila-de-ias-e-aprendizado.md)

## Contexto

A SHIRO só via o código por captura de tela e só escrevia digitando no cursor. Para programar conversando, ela precisa saber o arquivo, a linha, a seleção e os erros, e mudar um trecho sem estragar o resto.

## Decisão

- **Extensão pequena** (`vscode/`), em JavaScript sem dependências nem compilação. Manda o estado do editor ao motor local e recebe recados: proposta, aceitar, rejeitar, desfazer e marcas.
- **Permissão por pasta:** a pessoa libera cada pasta com um clique; a lista fica no VS Code, fora do projeto. Só o programa deste PC usa essas rotas; celular pareado não. Arquivos de senha e chave são barrados na extensão e no motor. O estado fica só na memória.
- **Mudança é sempre proposta.** A IA devolve trechos antigos e novos; o trecho antigo precisa ser achado sem dúvida, com uma segunda tentativa. A diferença aparece lado a lado e só entra com "aceita" ou o botão, se o arquivo não mudou. Não salva; Ctrl+Z e "desfaz isso" funcionam.
- **Quem responde:** Claude Code, depois Gemini (`[editor] brains`). Pergunta sobre o projeto roda o Claude Code na pasta, só com ferramentas de leitura.
- **Tempo real, desligado até pedir:** "me avisa dos erros" fala o erro novo que ficou 5 s; "me acompanha" também comenta nas pausas, no máximo a cada 45 s, e fica quieta se não há nada importante.
- **Frases:** pedidos sobre código só são entendidos assim com o VS Code em uso. No modo programação, o que não for comando do PC vira conversa sobre o código.

## Alternativas consideradas

- **Captura de tela:** mais lenta, erra letras e só vê o que está visível.
- **Escrever direto no arquivo:** mais rápido, mas um erro da IA entraria sem ninguém ver.
- **Mandar cada tecla para a IA:** gastaria a cota em minutos.

## Consequências

- O código das pastas liberadas vai para a IA quando a pessoa pede ou liga o acompanhamento.
- "Me acompanha" gasta a cota do Gemini; sem ela, comenta o Claude Code.
