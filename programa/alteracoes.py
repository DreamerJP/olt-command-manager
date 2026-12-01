"""Ações que alteram uma ONU: linhas permitidas por ação e família, roteiros e leitura do estado.

Cada ação mexe em uma ONU só, identificada por posição e número, e confere o
serial antes de agir.
"""

import re

from leitura_por_familia import ComandoRecusado, conferir_navegacao

POSICAO = re.compile(r'(\d{1,2})/(\d{1,2})/(\d{1,2}):(\d{1,3})')
SERIAL = r'[A-Za-z0-9]{12}|[0-9A-Fa-f]{16}'
VLAN = r'\d{1,4}'
NOME = r'[\w.@-]{1,64}'
PERFIL = r'[\w-]{1,32}'
ARQUIVO = r'[\w.-]{1,64}'

# Linhas de alteração que cada ação aceita, por família. Os padrões só aceitam
# uma ONU por linha: nada de "all", faixa ou lista.
LINHAS_DE_ALTERACAO = {
    'reiniciar': {
        'zte-c600': [r'reboot'],
        'zte-c300': [r'reboot'],
        'huawei-ma5800': [r'ont reset \d{1,2} \d{1,3}'],
    },
    'remover': {
        'zte-c600': [r'no onu \d{1,3}'],
        'zte-c300': [r'no onu \d{1,3}'],
        # Porta de serviço só pelo índice lido da própria ONU (ver indices_de_servico).
        'huawei-ma5800': [r'undo service-port \d{1,6}', r'ont delete \d{1,2} \d{1,3}'],
    },
    'atualizar': {
        'zte-c600': [rf'remote-unit update-and-reboot {ARQUIVO} gpon_olt-\d{{1,2}}/\d{{1,2}}/\d{{1,2}} \d{{1,3}}'],
        'zte-c300': [rf'cpe update-and-reboot {ARQUIVO} gpon-olt_\d{{1,2}}/\d{{1,2}}/\d{{1,2}} \d{{1,3}}'],
    },
    'autorizar': {
        'zte-c600': [
            rf'onu \d{{1,3}} type {PERFIL} sn ({SERIAL})',
            rf'name {NOME}',
            r'sn-bind enable sn',
            rf'tcont \d profile {PERFIL}',
            rf'gemport \d( name {PERFIL})? tcont \d',
            rf'service-port \d user-vlan {VLAN} vlan {VLAN}',
            rf'vlan port eth_0/\d mode tag vlan {VLAN}',
            rf'service \d gemport \d vlan {VLAN}',
            rf'wan-ip( \d)? ipv4 mode pppoe username {NOME} password \S{{1,64}} vlan-profile {PERFIL} host \d',
            r'security-mgmt \d state enable( mode forward)?( ingress-type (iphost \d|wan))? protocol web',
        ],
        'zte-c300': [
            rf'onu \d{{1,3}} type {PERFIL} sn ({SERIAL})',
            rf'name {NOME}',
            rf'description {NOME}',
            rf'tcont \d profile {PERFIL}',
            rf'gemport \d name {PERFIL} unicast tcont \d',
            rf'service-port \d vport \d user-vlan {VLAN} vlan {VLAN}',
            rf'service {PERFIL} gemport \d cos \d vlan {VLAN}',
            rf'vlan port eth_0/\d mode tag vlan {VLAN}',
            rf'wan-ip \d mode pppoe username {NOME} password \S{{1,64}} vlan-profile {PERFIL} host \d',
            r'security-mng \d state enable( mode (permit|forward))? ingress-type (iphost \d|wan) protocol web',
        ],
        'huawei-ma5800': [
            rf'ont add \d{{1,2}} \d{{1,3}} sn-auth ({SERIAL}) omci ont-lineprofile-id \d{{1,5}} '
            rf'ont-srvprofile-id \d{{1,5}} desc "?{NOME}"?',
            rf'ont port native-vlan \d{{1,2}} \d{{1,3}} eth \d vlan {VLAN} priority \d',
            rf'ont ipconfig \d{{1,2}} \d{{1,3}} ip-index \d pppoe vlan {VLAN} priority \d '
            rf'user-account username {NOME} password \S{{1,64}}',
            r'ont internet-config \d{1,2} \d{1,3} ip-index \d',
            r'ont wan-config \d{1,2} \d{1,3} ip-index \d profile-id \d{1,5}',
            rf'service-port vlan {VLAN} gpon \d{{1,2}}/\d{{1,2}}/\d{{1,2}} ont \d{{1,3}} gemport \d{{1,3}} '
            rf'multi-service user-vlan ({VLAN}|untagged) tag-transform (translate|default)',
        ],
    },
}

# Confirmações que podem ser respondidas, por ação: só a que fala do assunto dela.
PERGUNTA_DE_REINICIO = re.compile(r'reboot|reset|restart', re.IGNORECASE)
PERGUNTA_DE_REMOCAO = re.compile(r'release|delete|remove', re.IGNORECASE)
PERGUNTA_DE_ATUALIZACAO = re.compile(r'update|upgrade|reboot', re.IGNORECASE)


def separar_posicao(texto):
    achado = POSICAO.fullmatch(texto.strip())
    if not achado:
        raise ComandoRecusado(f'posição inválida: {texto!r} (use placa/porta/PON:número, ex. 1/1/1:2)')
    return tuple(int(parte) for parte in achado.groups())


def conferir_alteracao(linha, familia, acao):
    padroes = LINHAS_DE_ALTERACAO.get(acao, {}).get(familia, [])
    if not any(re.fullmatch(padrao, linha) for padrao in padroes):
        raise ComandoRecusado(f'{acao}: linha não permitida: {linha!r}')


def classificar_roteiro(linhas, familia, acao):
    """Confere o roteiro inteiro antes de conectar: cada linha é navegação ou
    alteração permitida da ação. Devolve [(tipo, linha)]."""
    passos = []
    for linha in linhas:
        try:
            conferir_navegacao(linha, familia)
            passos.append(('navegar', linha))
        except ComandoRecusado:
            conferir_alteracao(linha, familia, acao)
            passos.append(('alterar', linha))
    return passos


def roteiro_de_reinicio(familia, posicao):
    a, b, c, numero = posicao
    if familia == 'zte-c600':
        return ['configure terminal', f'pon-onu-mng gpon_onu-{a}/{b}/{c}:{numero}', 'reboot']
    if familia == 'zte-c300':
        return ['configure terminal', f'pon-onu-mng gpon-onu_{a}/{b}/{c}:{numero}', 'reboot']
    if familia == 'huawei-ma5800':
        return ['config', f'interface gpon {a}/{b}', f'ont reset {c} {numero}']
    raise ComandoRecusado(f'reiniciar ONU não existe para a família {familia}')


def roteiro_de_remocao(familia, posicao, indices_de_servico=()):
    """Na Huawei a porta de serviço sai antes da ONT, pelos índices lidos dela."""
    a, b, c, numero = posicao
    if familia == 'zte-c600':
        return ['configure terminal', f'interface gpon_olt-{a}/{b}/{c}', f'no onu {numero}']
    if familia == 'zte-c300':
        return ['configure terminal', f'interface gpon-olt_{a}/{b}/{c}', f'no onu {numero}']
    if familia == 'huawei-ma5800':
        return (['config'] + [f'undo service-port {indice}' for indice in indices_de_servico]
                + [f'interface gpon {a}/{b}', f'ont delete {c} {numero}', 'quit'])
    raise ComandoRecusado(f'remover ONU ainda não existe para a família {familia}')


def consulta_de_servicos(familia, posicao):
    a, b, c, numero = posicao
    if familia == 'huawei-ma5800':
        return f'display service-port port {a}/{b}/{c} ont {numero}'
    return None


def indices_de_servico(saida, posicao):
    """Índices das portas de serviço que a OLT lista para esta ONU; linha de
    outra ONU ou PON nunca entra."""
    a, b, c, numero = posicao
    indices = []
    for achado in re.finditer(r'^\s*(\d+)\s+\d+\s+\S+\s+gpon\s+(\d+)\s*/\s*(\d+)\s*/\s*(\d+)\s+(\d+)\s', saida, re.MULTILINE):
        if tuple(int(x) for x in achado.group(2, 3, 4, 5)) == (a, b, c, numero):
            indices.append(int(achado.group(1)))
    return indices


def roteiro_de_autorizacao(perfil, posicao, valores):
    """Preenche as linhas do perfil do arquivo do provedor."""
    a, b, c, numero = posicao
    campos = {'pon': f'{a}/{b}/{c}', 'frame': a, 'placa': b, 'porta': c, 'numero': numero, **valores}
    try:
        return [linha.format(**campos).strip().rstrip(';').strip() for linha in perfil['linhas']]
    except KeyError as erro:
        raise ComandoRecusado(f'o perfil "{perfil["nome"]}" usa o campo {erro} e ele não foi informado') from erro


def consulta_de_estado(familia, posicao):
    a, b, c, numero = posicao
    if familia == 'zte-c600':
        return f'show gpon onu detail-info gpon_onu-{a}/{b}/{c}:{numero}'
    if familia == 'zte-c300':
        return f'show gpon onu detail-info gpon-onu_{a}/{b}/{c}:{numero}'
    if familia == 'huawei-ma5800':
        return f'display ont info {a} {b} {c} {numero}'
    raise ComandoRecusado(f'consulta de estado não existe para a família {familia}')


def consultas_de_configuracao(familia, posicao):
    a, b, c, numero = posicao
    if familia == 'zte-c600':
        return [f'show running-config-interface gpon_onu-{a}/{b}/{c}:{numero}',
                f'show running-config-interface vport-{a}/{b}/{c}.{numero}:1']
    if familia == 'zte-c300':
        return [f'show running-config interface gpon-onu_{a}/{b}/{c}:{numero}',
                f'show onu running config gpon-onu_{a}/{b}/{c}:{numero}']
    if familia == 'huawei-ma5800':
        return [f'display current-configuration ont {a}/{b}/{c} {numero}',
                f'display service-port port {a}/{b}/{c} ont {numero}']
    raise ComandoRecusado(f'leitura de configuração não existe para a família {familia}')


def consulta_de_firmware(familia, posicao):
    a, b, c, numero = posicao
    if familia == 'zte-c600':
        return f'show remote-unit information gpon_olt-{a}/{b}/{c} {numero}'
    if familia == 'zte-c300':
        return f'show cpe information gpon-olt_{a}/{b}/{c} {numero}'
    raise ComandoRecusado(f'atualizar firmware não existe para a família {familia}')


def consulta_de_atualizacao(familia, posicao):
    a, b, c, numero = posicao
    if familia == 'zte-c600':
        return f'show remote-unit update-status gpon_olt-{a}/{b}/{c} {numero}'
    return f'show cpe update-status gpon-olt_{a}/{b}/{c} {numero}'


def consulta_de_arquivos_de_firmware(familia):
    return {'zte-c600': 'dir /datadisk0/LR0/onuver/', 'zte-c300': 'dir onuver'}[familia]


def linha_de_atualizacao(familia, posicao, arquivo):
    a, b, c, numero = posicao
    if familia == 'zte-c600':
        return f'remote-unit update-and-reboot {arquivo} gpon_olt-{a}/{b}/{c} {numero}'
    return f'cpe update-and-reboot {arquivo} gpon-olt_{a}/{b}/{c} {numero}'


def ler_firmware(saida):
    """Fabricante, modelo e versão ativa (da região marcada Activated: Yes)."""
    fabricante = _campo(saida, r'(?:Ru|Cpe)VendorName')
    modelo = _campo(saida, r'(?:Ru|Cpe)Type')
    ativa = ''
    for regiao in re.split(r'^\s*Region \d+\s*$', saida, flags=re.MULTILINE)[1:]:
        if _campo(regiao, 'Activated').lower() == 'yes':
            ativa = _campo(regiao, 'Vertag')
    return {'fabricante': fabricante, 'modelo': modelo, 'versao': ativa}


def consulta_de_nao_autorizadas(familia):
    return {'zte-c600': 'show pon onu uncfg', 'zte-c300': 'show gpon onu uncfg',
            'huawei-ma5800': 'display ont autofind all'}[familia]


def consulta_por_serial(familia, serial):
    if familia.startswith('zte'):
        return f'show gpon onu by sn {serial}'
    return f'display ont info by-sn {serial}'


def _campo(texto, rotulo):
    achado = re.search(rf'^\s*{rotulo}\s*:\s*(.*?)\s*$', texto, re.MULTILINE | re.IGNORECASE)
    return achado.group(1) if achado else ''


def ler_estado(familia, saida):
    """Serial, modelo, estado e se está online, a partir da consulta de estado."""
    if familia.startswith('zte'):
        estado = _campo(saida, 'Phase state')
        return {'serial': _campo(saida, 'Serial number'), 'modelo': _campo(saida, 'Type'),
                'estado': estado, 'online': estado.lower() == 'working'}
    estado = _campo(saida, 'Run state')
    serial = _campo(saida, 'SN')
    return {'serial': serial.split()[0] if serial else '', 'modelo': '',
            'estado': estado, 'online': estado.lower() == 'online'}


def autorizada_em(familia, saida):
    """Posição onde a busca por serial achou a ONU, ou vazio. A ZTE responde
    com a interface da ONU e não repete o serial."""
    if familia.startswith('zte'):
        achado = re.search(r'gpon[_-]onu[-_](\d+/\d+/\d+:\d+)', saida)
        return achado.group(1) if achado else ''
    fsp, numero = _campo(saida, 'F/S/P'), _campo(saida, 'ONT-ID')
    return f'{fsp}:{numero}' if fsp and numero else ''


def serial_aparece(saida, serial):
    alvo = re.sub(r'[^0-9A-Za-z]', '', serial).upper()
    return alvo in re.sub(r'[^0-9A-Za-z]', '', saida).upper()


def mesmo_serial(lido, informado):
    """Huawei mostra o serial em hexadecimal e com o prefixo em texto entre parênteses."""
    normalizar = lambda s: re.sub(r'[^0-9A-Za-z]', '', s).upper()
    lido_normal, informado_normal = normalizar(lido), normalizar(informado)
    if not lido_normal or not informado_normal:
        return False
    if lido_normal == informado_normal:
        return True
    if len(lido_normal) == 16 and len(informado_normal) == 12:
        try:
            return bytes.fromhex(lido_normal[:8]).decode('ascii') + lido_normal[8:] == informado_normal
        except (ValueError, UnicodeDecodeError):
            return False
    return False
