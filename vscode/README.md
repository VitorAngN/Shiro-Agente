# SHIRO no VS Code

Liga o VS Code ao motor da SHIRO neste PC. Ela vê o arquivo aberto, a linha, a seleção e os erros, conversa sobre o código e propõe mudanças que você aceita ou rejeita.

## Instalar

```
uv run python vscode/pack.py
code --install-extension dist/shiro-vscode.vsix
```

Depois, clique em **Shiro** na barra de baixo e libere a pasta do projeto.

## Falar com ela

| Você diz | O que acontece |
| --- | --- |
| "modo programação" | conversa aberta sobre o código: não precisa chamar "Shiro" a cada frase |
| "me acompanha" | avisa dos erros novos e comenta nas pausas |
| "me avisa dos erros" | só avisa dos erros novos |
| "troca isso por um for", "corrige esse erro" | mostra a mudança lado a lado |
| "aceita", "rejeita", "desfaz isso" | aplica, descarta ou desfaz |
| "explica essa função", "o que você acha disso?" | responde em voz alta e marca as linhas |
| "onde essa função é usada no projeto?" | lê os outros arquivos (mais lento) |
| "limpa as marcas" | tira as marcas do editor |
| "para de acompanhar", "sai do modo programação" | volta ao normal |

Também dá para usar Ctrl+Alt+Enter (aceitar) e Ctrl+Alt+Backspace (rejeitar).

## Privacidade

- Só pastas liberadas por você são vistas, e só com o motor local.
- O código vai para a IA quando você pede algo ou liga "me avisa dos erros" / "me acompanha".
- Arquivos de senha e chave (`.env`, `*.pem`, `*.key`...) nunca são enviados.
