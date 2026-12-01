"""Coleta de leitura nas OLTs do arquivo do provedor.

Conecta em cada OLT, roda só os passos de leitura da família dela e grava
tudo num relatório na mesma pasta do arquivo do provedor.

Uso:
    python coletar.py [--provedor "C:\\caminho\\provedor.json"] [--olt "Nome da OLT"]
"""

import argparse
import datetime
from pathlib import Path

from acesso import (CAMINHO_PADRAO, ERROS_DE_CONEXAO, carregar_provedor, escolher_olts, mascarar,
                    sessao_com_senha_guardada)
from leitura_por_familia import FAMILIAS, linha_do_passo
from sessao_ssh import ErroDeSessao


def coletar_olt(olt, arquivo_hosts, relatorio):
    with sessao_com_senha_guardada(olt, arquivo_hosts) as sessao:
        for tipo, texto in FAMILIAS[olt['familia']]['passos']:
            linha = linha_do_passo(tipo, texto)
            print(f'  {linha}')
            relatorio.write(f'\n----- {linha}\n')
            try:
                saida = sessao.executar(tipo, texto)
            except ErroDeSessao as erro:
                relatorio.write(f'[interrompido: {erro}]\n')
                raise
            relatorio.write(mascarar(saida).strip('\n') + '\n')
            relatorio.flush()


def main():
    argumentos = argparse.ArgumentParser(description='Coleta só de leitura nas OLTs do provedor.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', help='coletar só a OLT com este nome')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    olts = escolher_olts(carregar_provedor(caminho), opcoes.olt)
    pasta = caminho.parent
    agora = datetime.datetime.now()
    caminho_relatorio = pasta / f'coleta-{agora:%Y-%m-%d-%H%M}.txt'

    with caminho_relatorio.open('w', encoding='utf-8') as relatorio:
        relatorio.write(f'Coleta de leitura em {agora:%d/%m/%Y %H:%M}\n')
        for olt in olts:
            descricao = FAMILIAS[olt['familia']]['descricao']
            print(f'{olt["nome"]} ({descricao}, {olt["ip"]})')
            relatorio.write(f'\n===== {olt["nome"]} | {descricao} | {olt["ip"]}:{olt["porta"]}\n')
            try:
                coletar_olt(olt, pasta / 'hosts-conhecidos', relatorio)
            except ERROS_DE_CONEXAO as erro:
                print(f'  falhou: {erro}')
                relatorio.write(f'[falhou: {erro}]\n')

    print(f'\nRelatório: {caminho_relatorio}')


if __name__ == '__main__':
    main()
