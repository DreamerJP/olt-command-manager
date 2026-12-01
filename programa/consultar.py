"""Uma consulta avulsa numa OLT, com a senha guardada no cofre (não pergunta senha).

Só passam linhas de consulta da família da OLT (show ou display) sem verbo de
alteração. Senhas na resposta saem como ***.

Uso:
    python consultar.py --olt "Nome da OLT" "show pon onu uncfg"
    python consultar.py --olt "Nome da OLT" --ajuda "show pon"
    python consultar.py --olt "Nome da OLT" --pasta gpononu "show ..."   (Fiberhome)
    python consultar.py --olt "Nome da OLT" --ajuda-alteracao "remote-unit"

--ajuda-alteracao mostra as opções de um comando de alteração: digita o
prefixo e "?", lê a lista e fecha a conexão sem nunca apertar Enter.
"""

import argparse
import sys
from pathlib import Path

from acesso import CAMINHO_PADRAO, ERROS_DE_CONEXAO, carregar_provedor, escolher_olts, mascarar, sessao_com_senha_guardada
from leitura_por_familia import conferir_consulta


def main():
    argumentos = argparse.ArgumentParser(description='Uma consulta avulsa numa OLT.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', required=True, help='nome da OLT no arquivo do provedor')
    tipo_de_ajuda = argumentos.add_mutually_exclusive_group()
    tipo_de_ajuda.add_argument('--ajuda', action='store_true', help='mostra a ajuda da OLT para o prefixo de consulta dado')
    tipo_de_ajuda.add_argument('--ajuda-alteracao', action='store_true',
                               help='mostra a ajuda de um comando de alteração sem nunca apertar Enter')
    argumentos.add_argument('--pasta', help='entra nesta pasta da CLI antes da consulta (Fiberhome)')
    argumentos.add_argument('--contexto', action='append', default=[],
                            help='linha que só entra num contexto (configure terminal, interface da PON); '
                                 'pode repetir, na ordem')
    argumentos.add_argument('linha', help='a consulta, ou o prefixo com --ajuda')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    olt = escolher_olts(carregar_provedor(caminho), opcoes.olt)[0]
    try:
        with sessao_com_senha_guardada(olt, caminho.parent / 'hosts-conhecidos', perguntar=False) as sessao:
            if opcoes.pasta:
                sessao.executar('pasta', opcoes.pasta, conferir_consulta)
            for linha in opcoes.contexto:
                sessao.navegar(linha)
            if opcoes.ajuda_alteracao:
                saida = sessao.ajuda_sem_enter(opcoes.linha)
            else:
                saida = sessao.executar('ajuda' if opcoes.ajuda else 'comando', opcoes.linha, conferir_consulta)
    except ERROS_DE_CONEXAO as erro:
        sys.exit(f'falhou: {erro}')
    sys.stdout.write(mascarar(saida).strip('\n') + '\n')


if __name__ == '__main__':
    main()
