"""Leitura das respostas da OLT: ONUs da PON, ONUs esperando, sinal, quedas, porta, alarmes e VLAN."""

import collections
import re

from .familias import ComandoRecusado

FASES = re.compile(r'^(working|offline|los|losi|dyinggasp|syncmib|logging|authfail\w*|emergency\w*|unknown)$',
                   re.IGNORECASE)
POSICAO_ONU = re.compile(r'(\d+/\d+/\d+:\d+)')
DATA_HORA = r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d'
VLANS_DE_SERVICO_FIXO = {770, 4030}


def campo(texto, rotulo):
    """Valor de uma linha "rótulo : valor" da resposta da OLT."""
    achado = re.search(rf'^[ \t]*{rotulo}[ \t]*:[ \t]*(.*?)[ \t]*$', texto, re.MULTILINE | re.IGNORECASE)
    return achado.group(1) if achado else ''


def _numero(texto):
    achado = re.search(r'-?\d+(?:\.\d+)?', texto or '')
    return float(achado.group(0)) if achado else None


# ---------- PONs e ONUs da OLT ----------

def consulta_de_placas(familia):
    if familia.startswith('zte'):
        return 'show card'
    if familia == 'huawei-ma5800':
        return 'display board 0'
    raise ComandoRecusado(f'varredura ainda não existe para a família {familia}')


def pons_da_olt(familia, saida_placas):
    """Uma PON por porta de cada placa em serviço. Placa de uplink também entra;
    a consulta dela não traz ONU e ela fica de fora sozinha."""
    linhas = saida_placas.splitlines()
    cabecalho = next((linha.split() for linha in linhas if {'Slot', 'Port'} <= set(linha.split())), None)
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


def placas_huawei(saida_placas):
    """Placas em serviço do chassi 0, com ou sem PON."""
    return [f'0/{placa}' for placa in re.findall(r'^\s*(\d{1,2})\s+[A-Z]\w+\s+Normal\b', saida_placas, re.MULTILINE)]


def consulta_da_placa_huawei(placa):
    return f'display board {placa}'


def placa_tem_pon(saida):
    return bool(re.search(r'^\s*\d{1,2}\s+\S*PON\S*\s', saida, re.MULTILINE))


def placa_sem_ont(saida):
    return 'The ONT does not exist' in saida


def pons_da_placa_huawei(saida):
    """[(pon, total informado pela OLT, {número: ONT})] do resumo da placa inteira."""
    pons = []
    for bloco in re.split(r'(?=In port \d+/)', saida)[1:]:
        cabecalho = re.match(r'In port (\d+)/\s*(\d+)/\s*(\d+), the total of ONTs are:\s*(\d+)', bloco)
        if cabecalho:
            pons.append(('/'.join(cabecalho.group(1, 2, 3)), int(cabecalho.group(4)), resumo_huawei(bloco)))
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
    if familia == 'huawei-ma5800':
        return f'display ont info summary {pon}'
    raise ComandoRecusado(f'leitura da PON não existe para a família {familia}')


def pon_sem_onu_zte(saida):
    """PON vazia ou porta que não é PON (uplink), pelas duas respostas que a ZTE dá a elas.
    Qualquer outro erro não prova que a PON está vazia."""
    return bool(re.search(r'No related information to show|Invalid input detected', saida))


def onus_da_pon(saida):
    """[(posição, serial)] da consulta de ONUs da PON (ZTE)."""
    return re.findall(r'gpon[_-]onu[-_](\d+/\d+/\d+:\d+)\s+\S+\s+\S+\s+SN:(\S+)', saida)


def estados_da_pon(saida):
    """{posição ou número: fase} da consulta de estado da PON."""
    estados = {}
    for linha in saida.splitlines():
        posicao = POSICAO_ONU.search(linha)
        if posicao:
            # Na C300 a coluna "O7 State" vem antes e também pode dizer unknown;
            # a fase é a última palavra reconhecida.
            estados[posicao.group(1)] = next((p for p in reversed(linha.split()[1:]) if FASES.match(p)), '')
            continue
        huawei = re.match(r'^\s*(\d{1,3})\s+(online|offline)\b', linha)
        if huawei:
            estados[huawei.group(1)] = huawei.group(2)
    return estados


def numeros_ocupados(familia, saida_estados):
    if familia.startswith('zte'):
        return {int(p.rsplit(':', 1)[1]) for p in estados_da_pon(saida_estados)}
    return {int(n) for n in estados_da_pon(saida_estados)}


def primeiro_livre(familia, ocupados):
    """Menor número livre: 1 a 128 nas ZTE, 0 a 127 na Huawei; None com a PON cheia."""
    faixa = range(1, 129) if familia.startswith('zte') else range(0, 128)
    return next((n for n in faixa if n not in ocupados), None)


def repetidas(onus):
    """{serial: [posições]} só dos seriais em mais de uma posição."""
    por_serial = {}
    for posicao, serial in onus:
        if not serial:
            continue
        por_serial.setdefault(serial.upper(), []).append(posicao)
    return {serial: posicoes for serial, posicoes in por_serial.items() if len(posicoes) > 1}


# ---------- ONUs esperando autorização ----------

def linhas_da_tabela(saida):
    """Linhas de dados depois do tracejado do cabeçalho, sem o prompt."""
    partes = re.split(r'^\s*-{10,}\s*$', saida, maxsplit=1, flags=re.MULTILINE)
    if len(partes) < 2:
        return []
    return [l for l in partes[1].splitlines() if l.strip() and not re.fullmatch(r'\S+[#>]\s*', l.strip())]


def onus_esperando(familia, saida):
    """[{pon, serial, modelo}]. A C600 escreve gpon_olt-, a C300 gpon-olt_."""
    if familia.startswith('zte'):
        return [{'pon': pon, 'modelo': modelo, 'serial': serial}
                for pon, modelo, serial in re.findall(r'gpon[_-]olt[_-](\d+/\d+/\d+)\s+(\S+)\s+([A-Za-z0-9]{12})\b', saida)]
    if familia == 'huawei-ma5800':
        itens = []
        for bloco in re.split(r'^\s*-{5,}\s*$|(?=^\s*Number\s*:)', saida, flags=re.MULTILINE):
            pon, serial = campo(bloco, r'F/S/P'), campo(bloco, r'Ont SN')
            if pon and serial:
                itens.append({'pon': pon.replace(' ', ''), 'serial': serial.split()[0],
                              'modelo': campo(bloco, r'Ont EquipmentID')})
        return itens
    return []


# ---------- detalhes de uma ONU ----------

def sinal_zte(saida_atenuacao):
    """Potências em dBm da consulta de atenuação; None onde a OLT diz que não há sinal."""
    subida = re.search(r'up\s+Rx\s*:\s*(\S+)\s+Tx\s*:\s*(\S+)', saida_atenuacao)
    descida = re.search(r'down\s+Tx\s*:\s*(\S+)\s+Rx\s*:\s*(\S+)', saida_atenuacao)
    return {'onu_rx': _numero(descida.group(2)) if descida else None,
            'onu_tx': _numero(subida.group(2)) if subida else None,
            'olt_rx': _numero(subida.group(1)) if subida else None}


def sinal_huawei(saida_optica):
    return {'onu_rx': _numero(campo(saida_optica, r'Rx optical power\(dBm\)')),
            'onu_tx': _numero(campo(saida_optica, r'Tx optical power\(dBm\)')),
            'olt_rx': _numero(campo(saida_optica, r'OLT Rx ONT optical power\(dBm\)'))}


def quedas_zte(saida_detalhes):
    """Últimas entradas e quedas, da mais recente para a mais antiga."""
    quedas = []
    for entrada, saida, causa in re.findall(rf'^[ \t]*\d+[ \t]+({DATA_HORA})[ \t]+({DATA_HORA})[ \t]*(\S*)', saida_detalhes,
                                            re.MULTILINE):
        if not entrada.startswith('0000'):
            quedas.append({'entrou': entrada, 'saiu': '' if saida.startswith('0000') else saida, 'causa': causa})
    return sorted(quedas, key=lambda q: q['entrou'], reverse=True)


def quedas_huawei(saida_detalhes):
    """A Huawei guarda só a última entrada e a última queda; viram as mesmas linhas
    da ZTE (entrou e, se caiu depois, quando saiu)."""
    entrou, saiu = campo(saida_detalhes, 'Last up time'), campo(saida_detalhes, 'Last down time')
    causa = campo(saida_detalhes, 'Last down cause')
    entrou, saiu = ('' if v in ('-', '') else v for v in (entrou, saiu))
    if entrou and (not saiu or saiu < entrou):
        return [{'entrou': entrou, 'saiu': '', 'causa': ''}] + ([{'entrou': '', 'saiu': saiu, 'causa': causa}] if saiu else [])
    return [{'entrou': entrou, 'saiu': saiu, 'causa': causa}] if saiu else []


def distancia(familia, saida):
    texto = campo(saida, 'ONU Distance') if familia.startswith('zte') else campo(saida, r'ONT distance\(m\)')
    return _numero(texto)


def macs(saida):
    return [{'mac': mac, 'vlan': int(vlan)} for mac, vlan in
            re.findall(r'([0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4})\s+(\d+)', saida, re.IGNORECASE)]


# ---------- PON: porta, sinal de cada ONU e alarmes ----------

# Nome curto de cada alarme que o suporte vê; o texto da OLT segue junto.
ALARMES_CONHECIDOS = [
    (r'olt los\b|port.*los\b|loss of signal.*port', 'perda de sinal na PON'),
    (r'losi|loss of signal', 'perda de sinal da ONU'),
    (r'\bdgi\b|dying-gasp|dying gasp', 'ONU sem energia'),
    (r'\bsdi\b|signal degrad', 'sinal degradado'),
    (r'rx power low', 'sinal baixo na OLT'),
    (r'rx power high', 'sinal alto na OLT'),
]


def descrever_alarme(texto):
    return next((nome for padrao, nome in ALARMES_CONHECIDOS if re.search(padrao, texto, re.IGNORECASE)), texto)


def _alarme(quando, texto, numero):
    return {'quando': quando, 'alarme': descrever_alarme(texto), 'texto': texto.strip(), 'numero': numero}


def potencias_por_onu(saida):
    """{posição: dBm} das consultas de potência da PON (ZTE); None onde não há sinal."""
    return {posicao: (_numero(valor) if 'dbm' in valor.lower() else None)
            for posicao, valor in re.findall(r'gpon[_-]onu[-_](\d+/\d+/\d+:\d+)\s+(\S+)', saida)}


def modelos_da_pon(saida):
    """{posição: tipo gravado} da consulta de ONUs da PON (ZTE)."""
    return dict(re.findall(r'gpon[_-]onu[-_](\d+/\d+/\d+:\d+)\s+(\S+)\s+\S+\s+SN:', saida))


def porta_zte(saida_interface, saida_modulo):
    protocolo = re.search(r'line protocol is (\w+)', saida_interface)
    potencia = re.search(r'TxPower\s*:\s*(-?[\d.]+)\s*\(dbm\)', saida_modulo, re.IGNORECASE)
    return {'ativa': protocolo.group(1).lower() == 'up' if protocolo else None,
            'tx': float(potencia.group(1)) if potencia else None, 'ultima_queda': '', 'causa': ''}


def alarmes_c600(saida, pon):
    """Alarmes da PON: cada um ocupa duas linhas, a hora e a descrição com a posição."""
    a, b, c = (int(x) for x in pon.split('/'))
    alarmes = []
    linhas = saida.splitlines()
    for atual, seguinte in zip(linhas, linhas[1:]):
        hora = re.search(r'occurred at (\d\d:\d\d:\d\d) (\d\d)-(\d\d)-(\d{4})', atual)
        lugar = re.search(r'%\S+%\s+(.*?)\s*\(rack \d+ shelf (\d+) slot (\d+) port (\d+)(?: onu (\d+))?\)', seguinte)
        if hora and lugar and tuple(int(x) for x in lugar.group(2, 3, 4)) == (a, b, c):
            quando = f'{hora.group(4)}-{hora.group(2)}-{hora.group(3)} {hora.group(1)}'
            alarmes.append(_alarme(quando, lugar.group(1), int(lugar.group(5)) if lugar.group(5) else None))
    return alarmes


def alarmes_c300(saida, pon):
    """Alarmes da PON na lista da C300; a descrição longa quebra no meio da palavra."""
    a, b, c = (int(x) for x in pon.split('/'))
    alarmes = []
    for bloco in re.split(r'\n\s*\n', saida):
        hora = re.search(r'Alarm Time\s*:\s*(\d\d:\d\d:\d\d) (\d\d)/(\d\d)/(\d{4})', bloco)
        descricao = re.search(r'AlarmDesInfo\s*:\s*(.*)', bloco, re.DOTALL)
        if not (hora and descricao):
            continue
        texto = ''.join(linha.strip('\r') for linha in descricao.group(1).splitlines())
        lugar = re.search(r'shelf (\d+) slot (\d+) olt (\d+) onu (\d+)', texto)
        if lugar and tuple(int(x) for x in lugar.group(1, 2, 3)) == (a, b, c):
            numero = int(lugar.group(4))
            quando = f'{hora.group(4)}-{hora.group(2)}-{hora.group(3)} {hora.group(1)}'
            alarmes.append(_alarme(quando, texto.split(':')[0], numero or None))
    return alarmes


def alarmes_huawei(saida, pon):
    a, b, c = (int(x) for x in pon.split('/'))
    alarmes = []
    for bloco in saida.split('--- END'):
        hora = re.search(r'ALARM \d+ .*?(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)', bloco)
        nome = re.search(r'ALARM NAME\s*:\s*(.*)', bloco)
        lugar = re.search(r'FrameID:\s*(\d+),\s*SlotID:\s*(\d+),\s*PortID:\s*(\d+)(?:,\s*ONT ID:\s*(\d+))?', bloco)
        if hora and nome and lugar and tuple(int(x) for x in lugar.group(1, 2, 3)) == (a, b, c):
            alarmes.append(_alarme(hora.group(1), nome.group(1), int(lugar.group(4)) if lugar.group(4) else None))
    return alarmes


def resumo_huawei(saida):
    """ONTs da porta no resumo da Huawei: estado e última queda na primeira tabela,
    serial, modelo, distância, sinal e descrição na segunda."""
    data = r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d|-)'
    onus = {}
    for numero, estado, _, caiu, causa in re.findall(
            rf'^\s*(\d{{1,3}})\s+(online|offline)\s+{data}\s+{data}[ \t]*(\S*)', saida, re.MULTILINE):
        onus[int(numero)] = {'estado': estado, 'online': estado == 'online', 'caiu': '' if caiu == '-' else caiu,
                             'causa': causa if causa != '-' else ''}
    for numero, serial, modelo, metros, rx, tx, descricao in re.findall(
            r'^\s*(\d{1,3})\s+([0-9A-F]{16})\s+(\S+)\s+(\S+)\s+(\S+)/(\S+)[ \t]*(.*?)[ \t\r]*$', saida, re.MULTILINE):
        onus.setdefault(int(numero), {}).update(
            serial=serial, modelo=modelo, distancia_m=_numero(metros), onu_rx=_numero(rx), onu_tx=_numero(tx), nome=descricao)
    return onus


def optica_huawei(saida):
    """{número: dBm que a OLT recebe} da leitura óptica de todas as ONTs da porta."""
    return {int(numero): float(olt_rx) for numero, olt_rx in re.findall(
        r'^\s*(\d{1,3})\s+-?[\d.]+\s+-?[\d.]+\s+(-?[\d.]+)\s', saida, re.MULTILINE)}


def porta_huawei(saida):
    def valor(rotulo):
        achado = re.search(rf'^[ \t]*{rotulo}[ \t]+(\S.*?)[ \t]*$', saida, re.MULTILINE | re.IGNORECASE)
        return achado.group(1) if achado else ''
    estado = valor('Port state')
    return {'ativa': estado.lower() == 'online' if estado else None, 'tx': _numero(valor(r'TX power\(dBm\)')),
            'ultima_queda': valor('Last down time'), 'causa': valor('Last down cause')}


# ---------- VLAN da PON ----------

def vlans_de_servico(familia, saida):
    """[(ONU, VLAN)] das portas de serviço listadas, na ordem em que aparecem."""
    if familia == 'huawei-ma5800':
        return [(onu, int(vlan)) for vlan, onu in re.findall(
            r'^\s*\d+\s+(\d+)\s+\S+\s+gpon\s+\d+\s*/\s*\d+\s*/\s*\d+\s+(\d+)\s', saida, re.MULTILINE)]
    linhas = saida.splitlines()
    cabecalho = next((linha.split() for linha in linhas if 'BeginVid' in linha.split()), None)
    if not cabecalho:
        return []
    coluna = cabecalho.index('BeginVid')
    vlans, onu = [], ''
    for linha in linhas:
        partes = linha.split()
        if partes[:1] == ['Interface']:
            onu = partes[-1]
        elif len(partes) > coluna and partes[0].isdigit() and partes[coluna].isdigit():
            vlans.append((onu, int(partes[coluna])))
    return vlans


def onus_por_vlan(vlans):
    """[(VLAN, quantas ONUs)], a mais usada primeiro; rede neutra e voz ficam de fora."""
    return collections.Counter(vlan for _, vlan in set(vlans) if vlan not in VLANS_DE_SERVICO_FIXO).most_common()
