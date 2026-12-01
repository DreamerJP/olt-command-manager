"""Reinicia uma ONU: confere serial e estado, reinicia e acompanha a volta.

Uso:
    python reiniciar.py --olt "Nome da OLT" --onu 1/1/1:2 --serial FHTT0000A002 --executar
    (Huawei: --onu frame/placa/PON:número, ex. 0/1/8:69)

Sem --serial, só mostra a ONU; sem --executar, só mostra o que seria feito.
"""

import argparse
import sys
from pathlib import Path

import onu
from acesso import CAMINHO_PADRAO, ERROS_DE_CONEXAO, carregar_provedor, escolher_olts, sessao_com_senha_guardada
from alteracoes import PERGUNTA_DE_REINICIO, classificar_roteiro, mesmo_serial, roteiro_de_reinicio, separar_posicao
from leitura_por_familia import ComandoRecusado


def main():
    argumentos = argparse.ArgumentParser(description='Reinicia uma ONU, conferindo o serial antes.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', required=True, help='nome da OLT no arquivo do provedor')
    argumentos.add_argument('--onu', required=True, help='posição e número, ex. 1/1/1:2')
    argumentos.add_argument('--serial', help='serial da ONU; sem ele só mostra a ONU')
    argumentos.add_argument('--executar', action='store_true', help='reinicia de verdade; sem isso só mostra')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    olt = escolher_olts(carregar_provedor(caminho), opcoes.olt)[0]
    arquivo_hosts = caminho.parent / 'hosts-conhecidos'
    try:
        posicao = separar_posicao(opcoes.onu)
        passos = classificar_roteiro(roteiro_de_reinicio(olt['familia'], posicao), olt['familia'], 'reiniciar')
        antes = onu.ler_onu(olt, arquivo_hosts, posicao)
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        sys.exit(f'falhou: {erro}')

    print(f'{olt["nome"]} {opcoes.onu}: serial {antes["serial"] or "?"}, modelo {antes["modelo"] or "?"}, '
          f'estado {antes["estado"] or "?"}')
    if not antes['serial']:
        sys.exit('não há ONU nessa posição; nada foi feito')
    if not opcoes.serial:
        print('sem --serial: nada foi feito')
        return
    if not mesmo_serial(antes['serial'], opcoes.serial):
        sys.exit(f'o serial informado ({opcoes.serial}) não é o da ONU nessa posição; nada foi feito')
    if not antes['online']:
        sys.exit('a ONU não está online; nada foi feito')
    print('Linhas que serão enviadas:')
    for _, linha in passos:
        print(f'  {linha}')
    if not opcoes.executar:
        print('sem --executar: nada foi feito')
        return

    try:
        with sessao_com_senha_guardada(olt, arquivo_hosts, perguntar=False) as sessao:
            sessao.executar_roteiro(passos, 'reiniciar', PERGUNTA_DE_REINICIO)
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        sys.exit(f'falhou ao reiniciar: {erro}')
    onu.registrar(caminho.parent, olt, f'reiniciar {opcoes.onu} {antes["serial"]}', '\n'.join(l for _, l in passos))
    print(f'comando enviado ({passos[-1][1]}); acompanhando a cada {onu.INTERVALO_S} s')
    voltou, resumo = onu.acompanhar(olt, arquivo_hosts, posicao, esperar_queda=True)
    print(f'resultado: {"voltou " if voltou else ""}{resumo}')


if __name__ == '__main__':
    main()
