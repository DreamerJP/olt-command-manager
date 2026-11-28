# ⚠️ PROJETO DESCONTINUADO / MOVED

> **ATENÇÃO:** O desenvolvimento desta versão específica foi oficialmente encerrado.

Este projeto evoluiu significativamente e foi migrado para uma nova arquitetura Web moderna, responsiva e com muito mais funcionalidades (Auto-fill, Conversor de Lote, Interface Dark Mode aprimorada).

## Onde encontrar a nova versão?

O projeto continua ativo e recebendo atualizações no novo repositório oficial:

### 👉 [https://github.com/DreamerJP/olt-command-manager-web](https://github.com/DreamerJP/olt-command-manager-web)

---

### O que há de novo na versão atual (v1.6+)?

- **Interface Web Nativa**: Roda direto no navegador, sem Python/Tkinter.
- **Responsividade Total**: Funciona em Celulares e Tablets.
- **Ferramentas Inteligentes**: Conversor de log para script e preenchimento automático de Slots.
- **Design Moderno**: Tema escuro polido e feedback visual em tempo real.

_Esta pasta/repositório será mantida apenas para fins de histórico e arqueologia de código._

---

## Versão 1.6.1 (revisão bônus)

Revisão geral de manutenção da versão desktop. Não é uma retomada do desenvolvimento: nenhuma função nova, só correções e organização. Histórico, favoritos, preferências e comandos da 1.5/1.6 abrem sem alteração.

- Favoritos de várias linhas são copiados intactos (antes viravam uma linha só, quebrada a cada 80 caracteres).
- Duplo clique no Histórico ou nos Favoritos abre o comando na aba Navegação.
- O Histórico abre o comando certo mesmo com vários copiados no mesmo minuto.
- Favoritos com o mesmo nome são copiados e removidos corretamente.
- As anotações `_dica`/`_aviso` do `olt_commands.json` aparecem na área de dicas, não mais como comandos.
- O campo com valor inválido fica destacado.
- O firmware escolhido entra no comando assim que o comando é aberto.
- A aba "Problemas Comuns" da Ajuda voltou a ser preenchida.
- A janela reabre na posição salva.
- As preferências são gravadas uma vez ao parar de mover a janela, não dezenas de vezes.
- Primeira abertura sem `olt_commands.json`: o arquivo é criado a partir da lista embutida, sem mensagens de erro.
- Dados sempre na pasta do programa; arquivos gravados de forma segura.
- Roda direto pelo código-fonte (antes fechava procurando o ícone numa pasta inexistente).

Quem já tem um `olt_commands.json` continua com ele. Para receber a lista de comandos mais recente, renomeie o arquivo antigo antes de abrir a 1.6.1.

## Gerar o executável

Python 3.13, no Windows:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pyinstaller olt_manager.spec
```

O executável sai em `dist\olt_manager.exe`, com o `olt_commands.json` embutido.
