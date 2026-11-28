# ⚠️ PROJETO DESCONTINUADO / MOVED

> **ATENÇÃO:** O desenvolvimento desta versão específica foi oficialmente encerrado.

Este projeto evoluiu significativamente e foi migrado para uma nova arquitetura Web moderna, responsiva e com muito mais funcionalidades (Auto-fill, Conversor de Lote, Interface Dark Mode aprimorada).

## Onde encontrar a nova versão?

O projeto continua ativo e recebendo atualizações no novo repositório oficial:

### 👉 [https://github.com/DreamerJP/olt-command-manager-web](https://github.com/DreamerJP/olt-command-manager-web)

---

### O que há de novo na versão web?

- **Interface Web Nativa**: Roda direto no navegador, sem Python/Tkinter.
- **Responsividade Total**: Funciona em Celulares e Tablets.
- **Ferramentas Inteligentes**: Conversor de log para script e preenchimento automático de Slots.
- **Design Moderno**: Tema escuro polido e feedback visual em tempo real.

_Esta pasta/repositório será mantida apenas para fins de histórico e arqueologia de código._

---

A última versão desktop é a [1.6.1](https://github.com/DreamerJP/olt-command-manager/releases/tag/v1.6.1), uma revisão bônus só com correções.

## Gerar o executável

Python 3.13, no Windows:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pyinstaller olt_manager.spec
```

O executável sai em `dist\olt_manager.exe`, com o `olt_commands.json` embutido.
