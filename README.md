# OLT Command Manager

Programa para o suporte de um provedor de fibra autorizar, consultar, reiniciar, atualizar e remover ONUs direto na OLT, sem decorar comandos. Conecta na OLT por SSH a partir do computador do usuário.

Em desenvolvimento: a interface ainda não existe. Hoje o programa roda por linha de comando, com as ações já testadas em OLTs reais.

## OLTs suportadas

- ZTE C600 / C610 / C650
- ZTE C300 / C320
- Huawei MA5800 / MA5600T

## Segurança

- Cada ação mexe em uma ONU só. Linha com `all`, faixa ou lista de ONUs é recusada antes de chegar à OLT.
- Antes de alterar, o serial é conferido na posição da ONU.
- Toda linha enviada passa por uma lista do que cada ação pode mandar; o resto é recusado.
- Pedido de confirmação de outro assunto encerra a sessão sem responder.
- Senhas ficam no Gerenciador de Credenciais do Windows, nunca em arquivo.
- Na primeira conexão o programa guarda a identidade da OLT e recusa a conexão se ela mudar depois.
- Tudo o que altera fica registrado, com a configuração anterior da ONU.

## Arquivo do provedor

Os dados de cada provedor (OLTs, perfis de autorização e firmwares) ficam num arquivo no computador do usuário, fora do repositório: por padrão `%USERPROFILE%\OLT Manager\provedor.json`. O modelo está em `provedor.exemplo.json`.

Nas linhas dos perfis, os campos entre chaves são preenchidos na hora: `{pon}`, `{numero}`, `{serial}`, `{tipo}`, `{nome}`, `{vlan}`, `{frame}`, `{placa}`, `{porta}`, `{pppoe_usuario}` e `{pppoe_senha}`.

## Rodar

Python 3.13, no Windows:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python programa\guardar_senhas.py
```

`guardar_senhas.py` pede a senha de cada OLT uma vez, confere entrando nela e guarda no cofre do Windows. Depois disso:

| Arquivo | Faz |
|---|---|
| `consultar.py` | uma consulta avulsa, ou a ajuda da OLT para um comando |
| `reiniciar.py` | reinicia uma ONU e acompanha a volta |
| `remover.py` | remove uma ONU, guardando antes a configuração dela |
| `autorizar.py` | autoriza uma ONU com um perfil do arquivo do provedor |
| `atualizar.py` | atualiza o firmware de uma ONU com o arquivo do modelo dela |
| `onus_repetidas.py` | acha seriais autorizados em mais de uma posição |
| `coletar.py` | lê o básico de cada OLT e grava um relatório |

As ações que alteram só mostram o que seria feito; mandam de verdade com `--executar`.

## Testes

```
.venv\Scripts\python testes\teste_rapido.py
.venv\Scripts\python testes\teste_conexao.py
```

O rápido confere a trava e a leitura das respostas em menos de um segundo. O de conexão roda o programa contra OLTs simuladas, sem tocar em OLT real, em cerca de um minuto e meio.

## Histórico

Este repositório começou como programa desktop em Python, foi substituído por uma versão web ([olt-command-manager-web](https://github.com/DreamerJP/olt-command-manager-web)) que só montava comandos para colar, e voltou a ser programa local para poder executar as ações direto na OLT. A última versão desktop antiga é a [1.6.1](https://github.com/DreamerJP/olt-command-manager/releases/tag/v1.6.1).
