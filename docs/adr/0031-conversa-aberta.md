# ADR-0031 · Conversa aberta no modo programação

- **Status:** Aceito
- **Data:** 2026-12-27
- **Complementa:** [ADR-0016](0016-sempre-ligado.md), [ADR-0030](0030-modo-programacao.md)

## Contexto

No modo programação ela entendia o assunto, mas só ouvia depois de "Shiro". Programar em dupla é conversar: chamar pelo nome a cada frase atrapalha.

## Decisão

- Com o modo programação ligado e o VS Code usado nos últimos 5 minutos, cada frase ouvida vale como pedido. Fora disso, volta a precisar do nome.
- O fim da frase espera 1 s de silêncio, porque a pessoa pensa no meio.
- O que é dito enquanto ela pensa ou fala fica guardado e é respondido em seguida. "Para" interrompe a fala.
- **Para não conversar sozinha:** frase com muitas palavras do que ela acabou de dizer é tratada como eco; palavra solta só vale se for um comando ("aceita"); e a IA pode responder que a frase não era com ela, e nada é dito.

## Alternativas consideradas

- **Janela de alguns segundos depois da resposta:** fecha justamente quando a pessoa para para pensar.
- **Interromper com qualquer frase:** sem cancelamento de eco, ela se interromperia com a própria voz.

## Consequências

- Uma conversa com outra pessoa perto do microfone gasta pedidos da IA, mesmo quando ela decide não responder.
- Com fone de ouvido o eco some e a conversa fica mais natural.
