# OLT Command Manager

Programa para o suporte de um provedor de fibra autorizar, consultar, reiniciar, atualizar e remover ONUs direto na OLT, sem decorar comandos. Roda no Windows, numa janela própria, e conecta na OLT por SSH a partir do computador do usuário. Os comandos de cada ação podem ser vistos e copiados sem executar, em "Ver comandos".

## O que faz

- **Início**: busca uma ONU pelo serial em todas as OLTs, com todas as posições em que está gravada, ou abre uma posição, e lista as ONUs esperando autorização em todas as OLTs, com o modelo real quando a OLT informa.
- **Autorizar**: sugere o tipo de ligação pelo modelo e pela OLT, o primeiro número livre da PON e a VLAN mais usada nela. Se o serial já estiver gravado em outra posição, mostra esses registros antigos para remover; na mesma OLT, a autorização espera a remoção.
- **ONU**: estado, aparelho, firmware, sinal, distância, quedas, MACs atrás dela e a configuração gravada; reiniciar, atualizar firmware e remover. Se o serial estiver em mais de uma posição, lista todas, em todas as OLTs, para remover até 10 por vez. Depois de reiniciar, autorizar ou atualizar, a volta da ONU é acompanhada em segundo plano, na lateral.
- **Relatórios**: seriais autorizados em mais de uma posição, com as cópias fora do ar já marcadas quando há uma cópia online; ONUs fora do ar há mais de N dias, com as que a OLT não informa a data de queda num grupo à parte; ocupação das PONs. As ONUs marcadas saem até 10 por vez.
- **Registro**: o que este computador alterou, com a configuração anterior de cada ONU removida, busca por período, OLT e serial. Um arquivo por mês em `%USERPROFILE%\OLT Manager\registro`, sem limpeza automática.

## OLTs suportadas

- ZTE C600 / C610 / C650
- ZTE C300 / C320
- Huawei MA5800 / MA5600T (sem firmware; relatórios só do chassi 0)

## Segurança

- Cada ação mexe em uma ONU só. Linha com `all`, faixa ou lista de ONUs é recusada antes de chegar à OLT.
- Antes de alterar, o serial é conferido na posição da ONU.
- Toda linha enviada passa por uma lista do que cada ação pode mandar; o resto é recusado.
- Pedido de confirmação de outro assunto encerra a sessão sem responder.
- Senhas de acesso às OLTs ficam no Gerenciador de Credenciais do Windows, nunca em arquivo, e só são guardadas depois que a OLT aceita.
- Na primeira conexão o programa guarda a identidade da OLT e recusa a conexão se ela mudar depois.

## Arquivo do provedor

Os dados de cada provedor ficam num arquivo no computador do usuário, fora do repositório: `%USERPROFILE%\OLT Manager\provedor.json`. O modelo está em `provedor.exemplo.json`.

| Parte | O que guarda |
|---|---|
| `olts` | nome, família (`zte-c600`, `zte-c300`, `huawei-ma5800`), IP, porta e usuário |
| `perfis` | linhas de autorização por família, com o tipo de ligação mostrado na tela (`ligacao`) |
| `regras` | por OLT, os perfis de cada aparelho, o mais usado primeiro: pelo modelo (`modelo`, trecho do modelo informado pela OLT) ou pelo fabricante (`fabricante`, as 4 letras do serial); `"modelo": "*"` vale para o resto |
| `firmwares` | por OLT e modelo, o arquivo que está na OLT e a versão que ele instala |

Nas linhas dos perfis, os campos entre chaves são preenchidos na hora: `{pon}`, `{numero}`, `{serial}`, `{tipo}`, `{vlan}`, `{frame}`, `{placa}` e `{porta}` pelo programa; qualquer outro (`{nome}`, `{pppoe_usuario}`, `{pppoe_senha}`) vira um campo na tela de autorizar.

## Rodar e empacotar

Python 3.13, no Windows:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python abrir.py
```

Executável único, em `dist\OLT Manager.exe`:

```
.venv\Scripts\pip install pyinstaller==6.22.3
.venv\Scripts\pyinstaller --noconfirm --windowed --onefile --name "OLT Manager" --icon interface\icone.ico --add-data "interface;interface" abrir.py
```

## Testes

```
.venv\Scripts\python testes\teste_rapido.py
.venv\Scripts\python testes\teste_conexao.py
```

O rápido confere a trava, as regras e a leitura das respostas em menos de um segundo. O de conexão chama o programa do mesmo jeito que a janela, contra OLTs simuladas, sem tocar em OLT real, em cerca de um minuto.

## Histórico

Este repositório começou como programa desktop em Python, foi substituído por uma versão web ([olt-command-manager-web](https://github.com/DreamerJP/olt-command-manager-web)) que só montava comandos para colar, e voltou a ser programa local para poder executar as ações direto na OLT. A última versão desktop antiga é a [1.6.1](https://github.com/DreamerJP/olt-command-manager/releases/tag/v1.6.1).
