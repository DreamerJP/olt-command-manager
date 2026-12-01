"""Pede a senha de cada OLT, confere entrando nela e guarda no cofre do Windows.

Senha que já está no cofre e funciona não é pedida de novo.

Uso:
    python guardar_senhas.py [--provedor "C:\\caminho\\provedor.json"] [--olt "Nome da OLT"]
"""

import argparse
from pathlib import Path

from acesso import (CAMINHO_PADRAO, ERROS_DE_CONEXAO, SenhaRecusada, carregar_provedor, escolher_olts,
                    sessao_com_senha_guardada)

TENTATIVAS = 3


def main():
    argumentos = argparse.ArgumentParser(description='Guarda no cofre do Windows a senha de cada OLT.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', help='só a OLT com este nome')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    for olt in escolher_olts(carregar_provedor(caminho), opcoes.olt):
        print(f'\n{olt["nome"]} ({olt["ip"]})')
        for _ in range(TENTATIVAS):
            try:
                with sessao_com_senha_guardada(olt, caminho.parent / 'hosts-conhecidos'):
                    print('  senha conferida e guardada')
                break
            except SenhaRecusada as erro:
                print(f'  {erro}')
            except ERROS_DE_CONEXAO as erro:
                print(f'  falhou: {erro}')
                break


if __name__ == '__main__':
    main()
