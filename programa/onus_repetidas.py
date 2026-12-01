"""Acha seriais autorizados em mais de uma posição da OLT. Só leitura.

Uso:
    python onus_repetidas.py --olt "Nome da OLT"
"""

import argparse
import sys
import time
from pathlib import Path

from acesso import CAMINHO_PADRAO, ERROS_DE_CONEXAO, carregar_provedor, escolher_olts, sessao_com_senha_guardada
from leitura_por_familia import ComandoRecusado, conferir_consulta
from varredura import (consulta_de_estados, consulta_de_onus, consulta_de_placas, estados_da_pon, onus_da_pon,
                       pons_da_olt, repetidas)


def main():
    argumentos = argparse.ArgumentParser(description='Acha seriais autorizados em mais de uma posição da OLT.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', required=True, help='nome da OLT no arquivo do provedor')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    olt = escolher_olts(carregar_provedor(caminho), opcoes.olt)[0]
    familia = olt['familia']
    inicio = time.monotonic()
    try:
        with sessao_com_senha_guardada(olt, caminho.parent / 'hosts-conhecidos', perguntar=False) as sessao:
            ler = lambda linha: sessao.executar('comando', linha, conferir_consulta)
            pons = pons_da_olt(familia, ler(consulta_de_placas(familia)))
            onus = []
            for pon in pons:
                onus += onus_da_pon(ler(consulta_de_onus(familia, pon)))
            achadas = repetidas(onus)
            estados = {}
            for pon in sorted({p.rsplit(':', 1)[0] for posicoes in achadas.values() for p in posicoes}):
                estados.update(estados_da_pon(ler(consulta_de_estados(familia, pon))))
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        sys.exit(f'falhou: {erro}')

    print(f'{olt["nome"]}: {len(pons)} portas lidas, {len(onus)} ONUs, '
          f'{len(achadas)} seriais em mais de uma posição ({int(time.monotonic() - inicio)} s)')
    for serial, posicoes in sorted(achadas.items()):
        online = [p for p in posicoes if estados.get(p, '').lower() == 'working']
        print(f'\n{serial}')
        for posicao in posicoes:
            sugestao = ''
            if len(online) == 1:
                sugestao = '  manter' if posicao in online else '  remover'
            print(f'  {posicao:<12} {estados.get(posicao) or "?":<10}{sugestao}')
        if len(online) != 1:
            print('  sem sugestão: ' + ('nenhuma cópia online' if not online else 'mais de uma cópia online'))


if __name__ == '__main__':
    main()
