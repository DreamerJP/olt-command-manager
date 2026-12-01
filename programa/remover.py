"""Remove uma ONU da OLT: confere o serial, guarda a configuração atual no registro e remove.

Uso:
    python remover.py --olt "Nome da OLT" --onu 1/1/1:5 --serial FHTT0000A001 --executar

Sem --executar, só mostra as linhas que seriam enviadas.
"""

import argparse
import sys
from pathlib import Path

import onu
from acesso import CAMINHO_PADRAO, ERROS_DE_CONEXAO, carregar_provedor, escolher_olts, sessao_com_senha_guardada
from alteracoes import (PERGUNTA_DE_REMOCAO, classificar_roteiro, consulta_de_servicos, consultas_de_configuracao,
                        indices_de_servico, mesmo_serial, roteiro_de_remocao, separar_posicao)
from leitura_por_familia import ComandoRecusado


def main():
    argumentos = argparse.ArgumentParser(description='Remove uma ONU, conferindo o serial antes.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', required=True, help='nome da OLT no arquivo do provedor')
    argumentos.add_argument('--onu', required=True, help='posição e número, ex. 1/1/1:5')
    argumentos.add_argument('--serial', required=True, help='serial da ONU que está nessa posição')
    argumentos.add_argument('--executar', action='store_true', help='remove de verdade; sem isso só mostra')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    olt = escolher_olts(carregar_provedor(caminho), opcoes.olt)[0]
    arquivo_hosts = caminho.parent / 'hosts-conhecidos'
    try:
        posicao = separar_posicao(opcoes.onu)
        passos = classificar_roteiro(roteiro_de_remocao(olt['familia'], posicao), olt['familia'], 'remover')
        antes = onu.ler_onu(olt, arquivo_hosts, posicao)
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        sys.exit(f'falhou: {erro}')

    print(f'{olt["nome"]} {opcoes.onu}: serial {antes["serial"] or "?"}, modelo {antes["modelo"] or "?"}, '
          f'estado {antes["estado"] or "?"}')
    if not antes['serial']:
        sys.exit('não há ONU nessa posição; nada foi feito')
    if not mesmo_serial(antes['serial'], opcoes.serial):
        sys.exit(f'o serial informado ({opcoes.serial}) não é o da ONU nessa posição; nada foi feito')

    try:
        configuracao = '\n'.join(onu.consultar(olt, arquivo_hosts, linha)
                                 for linha in consultas_de_configuracao(olt['familia'], posicao))
        servicos = consulta_de_servicos(olt['familia'], posicao)
        indices = indices_de_servico(onu.consultar(olt, arquivo_hosts, servicos), posicao) if servicos else []
        passos = classificar_roteiro(roteiro_de_remocao(olt['familia'], posicao, indices), olt['familia'], 'remover')
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        sys.exit(f'não consegui ler a configuração atual; nada foi feito: {erro}')

    print('Linhas que serão enviadas:')
    for _, linha in passos:
        print(f'  {linha}')
    if not opcoes.executar:
        print('sem --executar: nada foi feito')
        return
    onu.registrar(caminho.parent, olt, f'configuração antes de remover {opcoes.onu} {antes["serial"]}', configuracao)

    try:
        with sessao_com_senha_guardada(olt, arquivo_hosts, perguntar=False) as sessao:
            sessao.executar_roteiro(passos, 'remover', PERGUNTA_DE_REMOCAO)
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        onu.registrar(caminho.parent, olt, f'remover {opcoes.onu} FALHOU', str(erro))
        sys.exit(f'falhou ao remover: {erro}')
    onu.registrar(caminho.parent, olt, f'remover {opcoes.onu} {antes["serial"]}', '\n'.join(l for _, l in passos))

    depois = onu.ler_onu(olt, arquivo_hosts, posicao)
    if depois['serial']:
        sys.exit(f'a posição ainda mostra a ONU {depois["serial"]}; confira na OLT')
    print('removida: a posição ficou vazia (configuração anterior guardada em registro-alteracoes.txt)')


if __name__ == '__main__':
    main()
