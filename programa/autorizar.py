"""Autoriza uma ONU com um perfil do arquivo do provedor e acompanha até ficar online.

Uso:
    python autorizar.py --olt "Nome da OLT" --onu 1/1/1:5 --serial FHTT0000A001 \\
        --perfil "Nome do perfil" --vlan 101 --nome login_do_cliente
        [--pppoe-usuario LOGIN --pppoe-senha SENHA]

Sem --executar, só mostra as linhas que seriam enviadas.
"""

import argparse
import sys
from pathlib import Path

import onu
from acesso import (CAMINHO_PADRAO, ERROS_DE_CONEXAO, carregar_perfil, carregar_provedor, escolher_olts, mascarar,
                    sessao_com_senha_guardada)
from alteracoes import (autorizada_em, classificar_roteiro, consulta_de_nao_autorizadas, consulta_por_serial,
                        consultas_de_configuracao, roteiro_de_autorizacao, separar_posicao, serial_aparece)
from leitura_por_familia import ComandoRecusado


def sem_eco(saida):
    """A primeira linha é o eco do comando, que já traz o serial pesquisado."""
    return saida.split('\n', 1)[1] if '\n' in saida else ''


def main():
    argumentos = argparse.ArgumentParser(description='Autoriza uma ONU com um perfil do arquivo do provedor.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', required=True, help='nome da OLT no arquivo do provedor')
    argumentos.add_argument('--onu', required=True, help='posição e número livre, ex. 1/1/1:5')
    argumentos.add_argument('--serial', required=True)
    argumentos.add_argument('--perfil', required=True, help='nome do perfil no arquivo do provedor')
    argumentos.add_argument('--vlan', required=True, type=int)
    argumentos.add_argument('--nome', help='nome gravado na ONU (normalmente o login do cliente), se o perfil usar')
    argumentos.add_argument('--pppoe-usuario')
    argumentos.add_argument('--pppoe-senha')
    argumentos.add_argument('--executar', action='store_true', help='envia de verdade; sem isso só mostra')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    olt = escolher_olts(carregar_provedor(caminho), opcoes.olt)[0]
    familia = olt['familia']
    perfil = carregar_perfil(caminho, opcoes.perfil, familia)
    arquivo_hosts = caminho.parent / 'hosts-conhecidos'
    valores = {'serial': opcoes.serial.upper(), 'nome': opcoes.nome, 'vlan': opcoes.vlan,
               'tipo': perfil.get('tipo_onu', ''), 'pppoe_usuario': opcoes.pppoe_usuario,
               'pppoe_senha': opcoes.pppoe_senha}
    try:
        posicao = separar_posicao(opcoes.onu)
        linhas = roteiro_de_autorizacao(perfil, posicao, {k: v for k, v in valores.items() if v is not None})
        passos = classificar_roteiro(linhas, familia, 'autorizar')
    except ComandoRecusado as erro:
        sys.exit(f'perfil recusado pela trava, nada foi feito: {erro}')

    print(f'Linhas que serão enviadas a {olt["nome"]}:')
    for _, linha in passos:
        print(f'  {mascarar(linha)}')

    try:
        ocupada = onu.ler_onu(olt, arquivo_hosts, posicao)
        ja_autorizada = sem_eco(onu.consultar(olt, arquivo_hosts, consulta_por_serial(familia, opcoes.serial)))
        esperando = sem_eco(onu.consultar(olt, arquivo_hosts, consulta_de_nao_autorizadas(familia)))
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        sys.exit(f'falhou ao conferir antes: {erro}')
    if ocupada['serial']:
        sys.exit(f'a posição {opcoes.onu} já tem a ONU {ocupada["serial"]}; nada foi feito')
    outra_posicao = autorizada_em(familia, ja_autorizada)
    if outra_posicao:
        sys.exit(f'o serial {opcoes.serial} já está autorizado nesta OLT em {outra_posicao}; nada foi feito')
    print('ONU aparece como esperando autorização' if serial_aparece(esperando, opcoes.serial)
          else 'aviso: a ONU não aparece como esperando autorização (desligada ou em outra PON)')
    if not opcoes.executar:
        print('sem --executar: nada foi feito')
        return

    try:
        with sessao_com_senha_guardada(olt, arquivo_hosts, perguntar=False) as sessao:
            sessao.executar_roteiro(passos, 'autorizar')
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        onu.registrar(caminho.parent, olt, f'autorizar {opcoes.onu} FALHOU', str(erro))
        sys.exit(f'falhou ao autorizar: {erro}\nA ONU pode ter ficado com parte da configuração; confira antes de repetir.')
    onu.registrar(caminho.parent, olt, f'autorizar {opcoes.onu} {opcoes.serial} perfil {perfil["nome"]}',
                  '\n'.join(l for _, l in passos))
    print(f'linhas enviadas; acompanhando a cada {onu.INTERVALO_S} s')
    ficou, resumo = onu.acompanhar(olt, arquivo_hosts, posicao, esperar_queda=False)
    print(f'resultado: {resumo}')
    for linha in consultas_de_configuracao(familia, posicao):
        print(mascarar(onu.consultar(olt, arquivo_hosts, linha)).strip())


if __name__ == '__main__':
    main()
