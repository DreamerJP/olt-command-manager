"""Atualiza o firmware de uma ONU com o arquivo que o arquivo do provedor liga ao modelo dela.

Uso:
    python atualizar.py --olt "Nome da OLT" --onu 1/1/1:7 --serial ZTEG0000B004 --executar

Sem --executar, só mostra o que seria feito. Modelo sem arquivo no arquivo do
provedor não é atualizado: arquivo errado falha na ONU (erro de CRC).
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import onu
from acesso import CAMINHO_PADRAO, ERROS_DE_CONEXAO, carregar_provedor, escolher_olts, sessao_com_senha_guardada
from alteracoes import (PERGUNTA_DE_ATUALIZACAO, classificar_roteiro, consulta_de_arquivos_de_firmware,
                        consulta_de_atualizacao, consulta_de_firmware, ler_firmware, linha_de_atualizacao,
                        mesmo_serial, separar_posicao)
from leitura_por_familia import ComandoRecusado

INTERVALO_S = 20
ESPERA_MAXIMA_S = 900


def firmware_do_modelo(caminho, olt, modelo):
    regras = json.loads(caminho.read_text(encoding='utf-8')).get('firmwares') or []
    return next((r for r in regras if r.get('olt') == olt['nome'] and r.get('modelo', '').lower() == modelo.lower()), None)


def main():
    argumentos = argparse.ArgumentParser(description='Atualiza o firmware de uma ONU.')
    argumentos.add_argument('--provedor', type=Path, default=CAMINHO_PADRAO,
                            help=f'arquivo do provedor (padrão: {CAMINHO_PADRAO})')
    argumentos.add_argument('--olt', required=True, help='nome da OLT no arquivo do provedor')
    argumentos.add_argument('--onu', required=True, help='posição e número, ex. 1/1/1:7')
    argumentos.add_argument('--serial', required=True)
    argumentos.add_argument('--executar', action='store_true', help='atualiza de verdade; sem isso só mostra')
    opcoes = argumentos.parse_args()

    caminho = opcoes.provedor.expanduser().resolve()
    olt = escolher_olts(carregar_provedor(caminho), opcoes.olt)[0]
    familia = olt['familia']
    arquivo_hosts = caminho.parent / 'hosts-conhecidos'
    try:
        posicao = separar_posicao(opcoes.onu)
        estado = onu.ler_onu(olt, arquivo_hosts, posicao)
        firmware = ler_firmware(onu.consultar(olt, arquivo_hosts, consulta_de_firmware(familia, posicao)))
        arquivos = onu.consultar(olt, arquivo_hosts, consulta_de_arquivos_de_firmware(familia))
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        sys.exit(f'falhou: {erro}')

    print(f'{olt["nome"]} {opcoes.onu}: serial {estado["serial"] or "?"}, {estado["estado"] or "?"}; '
          f'aparelho {firmware["fabricante"]} {firmware["modelo"]}, versão {firmware["versao"] or "?"}')
    if not mesmo_serial(estado['serial'], opcoes.serial):
        sys.exit(f'o serial informado ({opcoes.serial}) não é o da ONU nessa posição; nada foi feito')
    if not estado['online']:
        sys.exit('a ONU não está online; nada foi feito')
    regra = firmware_do_modelo(caminho, olt, firmware['modelo'])
    if not regra:
        sys.exit(f'não há firmware para o modelo {firmware["modelo"]} nesta OLT no arquivo do provedor; nada foi feito')
    if regra.get('versao') and regra['versao'].lower() == firmware['versao'].lower():
        sys.exit(f'a ONU já está na versão {firmware["versao"]}; nada foi feito')
    # O nome no disco da OLT vale (a C300 guarda em minúsculas).
    no_disco = re.search(rf'(?<![\w.-]){re.escape(regra["arquivo"])}(?![\w.-])', arquivos, re.IGNORECASE)
    if not no_disco:
        sys.exit(f'o arquivo {regra["arquivo"]} não está na OLT; nada foi feito')

    try:
        passos = classificar_roteiro([linha_de_atualizacao(familia, posicao, no_disco.group(0))], familia, 'atualizar')
    except ComandoRecusado as erro:
        sys.exit(f'recusado pela trava, nada foi feito: {erro}')
    print(f'linha: {passos[0][1]} (de {firmware["versao"]} para {regra.get("versao") or "?"})')
    if not opcoes.executar:
        print('sem --executar: nada foi feito')
        return

    try:
        with sessao_com_senha_guardada(olt, arquivo_hosts, perguntar=False) as sessao:
            sessao.executar_roteiro(passos, 'atualizar', PERGUNTA_DE_ATUALIZACAO)
    except (ComandoRecusado, *ERROS_DE_CONEXAO) as erro:
        onu.registrar(caminho.parent, olt, f'atualizar {opcoes.onu} FALHOU', str(erro))
        sys.exit(f'falhou ao atualizar: {erro}')
    onu.registrar(caminho.parent, olt, f'atualizar {opcoes.onu} {opcoes.serial}', passos[0][1])

    inicio = time.monotonic()
    viu_tarefa = False
    while time.monotonic() - inicio < ESPERA_MAXIMA_S:
        time.sleep(INTERVALO_S)
        try:
            situacao = onu.consultar(olt, arquivo_hosts, consulta_de_atualizacao(familia, posicao))
        except ERROS_DE_CONEXAO as erro:
            print(f'  leitura falhou, tentando de novo: {erro}')
            continue
        status = re.search(r'Status\s*:\s*(\S+)', situacao)
        progresso = re.search(r'Progress\s*:\s*(\S+)', situacao)
        motivo = re.search(r'Failreason\s*:\s*(.+)', situacao)
        print(f'  {int(time.monotonic() - inicio):>3} s: {status.group(1) if status else "(sem tarefa)"} '
              f'{progresso.group(1) if progresso else ""} {motivo.group(1).strip() if motivo else ""}')
        if status and status.group(1).lower().startswith(('succ', 'fail')):
            break
        if status:
            viu_tarefa = True
        elif viu_tarefa:
            break
    depois = ler_firmware(onu.consultar(olt, arquivo_hosts, consulta_de_firmware(familia, posicao)))
    print(f'versão ativa agora: {depois["versao"] or "?"}')


if __name__ == '__main__':
    main()
