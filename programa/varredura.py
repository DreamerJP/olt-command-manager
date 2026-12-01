"""Leitura das PONs de uma OLT inteira: placas, ONUs de cada PON e estado de cada ONU."""

import re

from leitura_por_familia import ComandoRecusado

FASES = re.compile(r'^(working|offline|los|losi|dyinggasp|syncmib|logging|authfail\w*|emergency\w*|unknown)$',
                   re.IGNORECASE)
POSICAO_ONU = re.compile(r'(\d+/\d+/\d+:\d+)')


def consulta_de_placas(familia):
    if familia.startswith('zte'):
        return 'show card'
    raise ComandoRecusado(f'varredura ainda não existe para a família {familia}')


def pons_da_olt(familia, saida_placas):
    """Uma PON por porta de cada placa em serviço. Placa de uplink também entra;
    a consulta dela não traz ONU e ela fica de fora sozinha."""
    linhas = saida_placas.splitlines()
    cabecalho = next((l.split() for l in linhas if 'Slot' in l.split() and 'Port' in l.split()), None)
    if not cabecalho:
        return []
    i_shelf, i_slot, i_port = cabecalho.index('Shelf'), cabecalho.index('Slot'), cabecalho.index('Port')
    pons = []
    for linha in linhas:
        partes = linha.split()
        if len(partes) != len(cabecalho) or not partes[0].isdigit() or 'INSERVICE' not in partes:
            continue
        if not partes[i_port].isdigit():
            continue
        for porta in range(1, int(partes[i_port]) + 1):
            pons.append(f'{partes[i_shelf]}/{partes[i_slot]}/{porta}')
    return pons


def consulta_de_onus(familia, pon):
    if familia == 'zte-c600':
        return f'show gpon onu baseinfo gpon_olt-{pon}'
    if familia == 'zte-c300':
        return f'show gpon onu baseinfo gpon-olt_{pon}'
    raise ComandoRecusado(f'varredura ainda não existe para a família {familia}')


def consulta_de_estados(familia, pon):
    if familia == 'zte-c600':
        return f'show gpon onu state gpon_olt-{pon}'
    if familia == 'zte-c300':
        return f'show gpon onu state gpon-olt_{pon}'
    raise ComandoRecusado(f'varredura ainda não existe para a família {familia}')


def onus_da_pon(saida):
    """[(posição, serial)] da consulta de ONUs da PON."""
    return re.findall(r'gpon[_-]onu[-_](\d+/\d+/\d+:\d+)\s+\S+\s+\S+\s+SN:(\S+)', saida)


def estados_da_pon(saida):
    """{posição: fase} da consulta de estado da PON."""
    estados = {}
    for linha in saida.splitlines():
        posicao = POSICAO_ONU.search(linha)
        if not posicao:
            continue
        # Na C300 a coluna "O7 State" vem antes e também pode dizer unknown;
        # a fase é a última palavra reconhecida.
        fase = next((p for p in reversed(linha.split()[1:]) if FASES.match(p)), '')
        estados[posicao.group(1)] = fase
    return estados


def repetidas(onus):
    """{serial: [posições]} só dos seriais em mais de uma posição."""
    por_serial = {}
    for posicao, serial in onus:
        por_serial.setdefault(serial.upper(), []).append(posicao)
    return {serial: posicoes for serial, posicoes in por_serial.items() if len(posicoes) > 1}
