"""Testes sem conexão: trava, roteiros, regras e leitura de texto. Uso: python testes/teste_rapido.py"""

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from olt import alteracoes, leituras, servico
from olt.familias import ComandoRecusado, conferir_consulta, conferir_navegacao

falhas = []


def conferir(nome, condicao, detalhe=''):
    print(('ok    ' if condicao else 'FALHOU') + f' {nome}' + (f' | {detalhe}' if detalhe and not condicao else ''))
    if not condicao:
        falhas.append(nome)


def recusa(funcao, rotulo, casos):
    for args in casos:
        try:
            funcao(*args)
            conferir(f'{rotulo} recusa {args!r}', False)
        except ComandoRecusado:
            conferir(f'{rotulo} recusa {args!r}', True)


def aceita(funcao, rotulo, casos):
    for args in casos:
        try:
            funcao(*args)
            conferir(f'{rotulo} aceita {args!r}', True)
        except ComandoRecusado as erro:
            conferir(f'{rotulo} aceita {args!r}', False, str(erro))


# ---------- consulta ----------
recusa(conferir_consulta, 'consulta', [
    ('configure terminal', 'zte-c600'), ('show x; no onu 1', 'zte-c600'), ('no onu 1', 'zte-c300'),
    ('show running-config | no onu 1', 'zte-c300'), ('display ont autofind all', 'zte-c600'),
    ('show pon onu uncfg', 'huawei-ma5800'), ('cd gpononu', 'fiberhome-an5516'), ('show versão', 'zte-c600'),
    ('display ont info 0 1 0 1\nundo ont 1', 'huawei-ma5800'), ('show onu reboot 1', 'zte-c300'), ('dir; reboot', 'zte-c600'),
    ('show pon ?', 'zte-c600'), ('reboot', 'zte-c600'), ('write', 'zte-c600'), ('show x', 'familia-inventada')])
aceita(conferir_consulta, 'consulta', [
    ('show gpon onu state gpon-olt_1/2/1', 'zte-c300'), ('display ont info 0 1 0 all', 'huawei-ma5800'),
    ('show onu | include ZTEG', 'zte-c600'), ('show running-config-interface gpon_onu-1/1/1:1', 'zte-c600'),
    ('show onu running config gpon-onu_1/3/16:1', 'zte-c300'), ('dir onuver', 'zte-c300'),
    ('display service-port port 0/1/8 ont 69', 'huawei-ma5800')])

# ---------- navegação ----------
recusa(conferir_navegacao, 'navegação', [
    ('interface gpon-olt_1/2/1; no onu 1', 'zte-c300'), ('no onu 1', 'zte-c300'), ('configure terminal', 'huawei-ma5800'),
    ('interface gpon_olt-1/1/1', 'zte-c300'), ('config', 'zte-c600'), ('interface gpon 0/1 ', 'huawei-ma5800'),
    ('pon-onu-mng gpon_onu-1/1/1:1\nreboot', 'zte-c600'), ('cd gpononu', 'fiberhome-an5516')])

# ---------- alterações ----------
recusa(alteracoes.conferir_alteracao, 'reiniciar', [
    ('ont reset 8 all', 'huawei-ma5800', 'reiniciar'), ('reboot all', 'zte-c600', 'reiniciar'),
    ('ont delete 8 69', 'huawei-ma5800', 'reiniciar'), ('no onu 1', 'zte-c300', 'reiniciar'),
    ('reboot', 'huawei-ma5800', 'reiniciar'), ('ont reset 8 69\nsave', 'huawei-ma5800', 'reiniciar'),
    ('no onu 5', 'zte-c600', 'reiniciar')])
recusa(alteracoes.conferir_alteracao, 'remover', [
    ('no onu 1-128', 'zte-c600', 'remover'), ('no onu', 'zte-c600', 'remover'), ('reboot', 'zte-c600', 'remover'),
    ('no onu 5', 'huawei-ma5800', 'remover')])
recusa(alteracoes.conferir_alteracao, 'autorizar', [(l, 'zte-c600', 'autorizar') for l in [
    'onu 5 type F601 sn ZTEGC0000005 vport-mode x', 'no onu 1-128', 'onu 1-5 type F601 sn ZTEGC0000005',
    'tcont 1 profile INTERNET; no onu 1', 'no onu 5', 'name x;reboot', 'name cliente um', 'reboot']])
aceita(alteracoes.conferir_alteracao, 'autorizar', [(l, 'zte-c600', 'autorizar') for l in [
    'onu 5 type F601 sn FHTT0000A001', 'onu 5 type ZYXEL_AX3000 sn ZYXE00000001', 'name cliente1', 'sn-bind enable sn',
    'tcont 1 profile INTERNET', 'gemport 1 name INTERNET tcont 1', 'gemport 1 tcont 1',
    'service-port 1 user-vlan 101 vlan 101', 'vlan port eth_0/1 mode tag vlan 101', 'service 1 gemport 1 vlan 101',
    'wan-ip 1 ipv4 mode pppoe username u password p vlan-profile INT-109 host 1',
    'security-mgmt 1 state enable mode forward ingress-type wan protocol web']])
recusa(alteracoes.conferir_alteracao, 'autorizar C300', [(l, 'zte-c300', 'autorizar') for l in [
    'onu 4 type ZTE-F660 sn ZTEG0000B002; no onu 1', 'no onu 4', 'service-port 1 vport 1 user-vlan 2016 vlan 2016 svlan 5',
    'wan-ip 1 ipv4 mode pppoe username u password p vlan-profile INT-2016 host 1',
    'security-mgmt 1 state enable ingress-type iphost 1 protocol web', 'onu 1-9 type ZTE-F660 sn ZTEG0000B002']])
aceita(alteracoes.conferir_alteracao, 'autorizar C300', [(l, 'zte-c300', 'autorizar') for l in [
    'onu 4 type ZTE-F660 sn ZTEG0000B002', 'tcont 1 profile INTERNET', 'gemport 1 name INTERNET unicast tcont 1',
    'service-port 1 vport 1 user-vlan 2016 vlan 2016', 'service INTERNET gemport 1 cos 0 vlan 2016',
    'service 1 gemport 1 vlan 2016', 'vlan port eth_0/1 mode tag vlan 2016',
    'wan-ip 1 mode pppoe username u password p vlan-profile INT-2016 host 1',
    'security-mng 1 state enable ingress-type iphost 1 protocol web']])
conferir('remoção C300 usa a interface da C300', alteracoes.roteiro_de_remocao('zte-c300', (1, 3, 16, 4)) ==
         ['configure terminal', 'interface gpon-olt_1/3/16', 'no onu 4'])

SERVICOS = '''   INDEX VLAN VLAN     PORT F/ S/ P VPI  VCI   FLOW  FLOW       RX   TX   STATE
    4410 4010 common   gpon 0/1 /8  69   1     vlan  4010       -    -    up
    4411 4030 common   gpon 0/1 /8  69   5     vlan  4030       -    -    up
    4412 4010 common   gpon 0/1 /8  7    1     vlan  4010       -    -    up
    4413 4010 common   gpon 0/2 /8  69   1     vlan  4010       -    -    up'''
conferir('índices de serviço só da própria ONT', alteracoes.indices_de_servico(SERVICOS, (0, 1, 8, 69)) == [4410, 4411])
roteiro = alteracoes.roteiro_de_remocao('huawei-ma5800', (0, 1, 8, 69), [4410, 4411])
conferir('remoção Huawei', roteiro == ['config', 'undo service-port 4410', 'undo service-port 4411', 'interface gpon 0/1',
                                      'ont delete 8 69', 'quit'], str(roteiro))
conferir('remoção Huawei passa na trava', len(alteracoes.classificar_roteiro(roteiro, 'huawei-ma5800', 'remover')) == 6)
recusa(alteracoes.conferir_alteracao, 'remover Huawei', [(l, 'huawei-ma5800', 'remover') for l in [
    'undo service-port all', 'undo service-port port 0/1/8', 'undo service-port port 0/1/8 ont 69', 'ont delete 8 all',
    'undo service-port vlan 4010', 'ont delete 8 69 ; undo service-port all']])
aceita(alteracoes.conferir_alteracao, 'autorizar Huawei', [(l, 'huawei-ma5800', 'autorizar') for l in [
    'ont add 8 69 sn-auth 4857544300A0B0C0 omci ont-lineprofile-id 4010 ont-srvprofile-id 4010 desc cliente2',
    'ont port native-vlan 8 69 eth 1 vlan 4010 priority 0',
    'service-port vlan 4010 gpon 0/1/8 ont 69 gemport 1 multi-service user-vlan 4010 tag-transform translate',
    'service-port vlan 4010 gpon 0/1/8 ont 69 gemport 1 multi-service user-vlan untagged tag-transform default',
    'ont ipconfig 8 69 ip-index 0 pppoe vlan 4010 priority 0 user-account username u password p',
    'ont internet-config 8 69 ip-index 0', 'ont wan-config 8 69 ip-index 0 profile-id 10']])
recusa(alteracoes.conferir_alteracao, 'autorizar Huawei', [(l, 'huawei-ma5800', 'autorizar') for l in [
    'ont add 8 sn-auth 4857544300A0B0C0 omci ont-lineprofile-id 4010 ont-srvprofile-id 4010 desc x',
    'ont delete 8 69', 'ont add 8 69 sn-auth 4857544300A0B0C0 omci ont-lineprofile-id 4010 ont-srvprofile-id 4010 desc x; save']])
aceita(alteracoes.conferir_alteracao, 'atualizar', [
    ('remote-unit update-and-reboot F601P1N34.bin gpon_olt-1/1/1 7', 'zte-c600', 'atualizar'),
    ('cpe update-and-reboot f601p1n34.bin gpon-olt_1/3/16 4', 'zte-c300', 'atualizar')])
recusa(alteracoes.conferir_alteracao, 'atualizar', [
    ('remote-unit update-and-reboot F601P1N34.bin gpon_olt-1/1/1 1-128', 'zte-c600', 'atualizar'),
    ('remote-unit update-and-reboot F601P1N34.bin gpon_olt-1/1/1', 'zte-c600', 'atualizar'),
    ('cpe update-and-reboot f601p1n34.bin gpon-olt_1/3/16 1-128', 'zte-c300', 'atualizar'),
    ('remote-unit update-and-reboot x type F601 gpon_olt-1/1/1 7', 'zte-c600', 'atualizar')])

FIRMWARE = '''gpon-onu_1/1/1: 41
RuVendorName : HWTC
RuType       : F10-G10-NWV1.0
Region 1
Vertag        : 1.3.1
Activated     : No
Region 2
Vertag        : 1.6.0
Activated     : Yes'''
conferir('firmware: versão ativa é a da região ativa', alteracoes.ler_firmware(FIRMWARE) ==
         {'fabricante': 'HWTC', 'modelo': 'F10-G10-NWV1.0', 'versao': '1.6.0'})

conferir('firmware: campo vazio não puxa a linha de baixo', alteracoes.ler_firmware(
    'RuVendorName :\nRuType       : F601\n') == {'fabricante': '', 'modelo': 'F601', 'versao': ''})
porta = leituras.porta_huawei('  Port state                   Online\n  Last down cause              \n  Last up time                 -\n')
conferir('porta Huawei: campo vazio não puxa a linha de baixo', porta['ativa'] and porta['causa'] == '', str(porta))

LINHA_PPPOE = 'wan-ip 1 ipv4 mode pppoe username u password {} vlan-profile INT-109 host 1'
aceita(alteracoes.conferir_alteracao, 'senha PPPoE', [(LINHA_PPPOE.format(s), 'zte-c600', 'autorizar') for s in ['Ab#9$', 'a!b<c>=:~']])
recusa(alteracoes.conferir_alteracao, 'senha PPPoE', [(LINHA_PPPOE.format(s), 'zte-c600', 'autorizar') for s in ['a?b', 'a b', 'çã', '', 'a;', '"a"b']])

# ---------- roteiros ----------
perfil = {'nome': 'PONTE', 'familia': 'zte-c600', 'linhas': ['configure terminal', 'interface gpon_olt-{pon}',
          'onu {numero} type {tipo} sn {serial}', 'exit;', 'name {nome}']}
linhas = alteracoes.roteiro_de_autorizacao(perfil, (1, 1, 1, 5), {'tipo': 'F601', 'serial': 'FHTT0000A001', 'nome': 'x'})
conferir('roteiro preenche e tira o ponto e vírgula', linhas == ['configure terminal', 'interface gpon_olt-1/1/1',
         'onu 5 type F601 sn FHTT0000A001', 'exit', 'name x'], str(linhas))
conferir('roteiro classifica navegação e alteração',
         [t for t, _ in alteracoes.classificar_roteiro(linhas, 'zte-c600', 'autorizar')] == ['navegar', 'navegar', 'alterar', 'navegar', 'alterar'])
recusa(alteracoes.roteiro_de_autorizacao, 'roteiro sem campo', [(perfil, (1, 1, 1, 5), {'tipo': 'F601'})])
recusa(alteracoes.classificar_roteiro, 'roteiro com linha proibida', [(['configure terminal', 'no onu 1'], 'zte-c600', 'autorizar')])
conferir('campos que a pessoa preenche', servico.campos_do_perfil(
    {'linhas': ['onu {numero} type {tipo} sn {serial}', 'name {nome}', 'wan-ip username {pppoe_usuario} password {pppoe_senha} vlan {vlan}']})
    == ['nome', 'pppoe_senha', 'pppoe_usuario'])

exemplo = json.loads((RAIZ / 'provedor.exemplo.json').read_text(encoding='utf-8'))
for p in exemplo['perfis']:
    posicao = (0, 1, 8, 69) if p['familia'].startswith('huawei') else (1, 2, 3, 4)
    valores = {'serial': 'ZTEG12345678', 'tipo': p.get('tipo_onu', ''), 'vlan': 101, 'nome': 'cliente1',
               'pppoe_usuario': 'u1', 'pppoe_senha': 'p1'}
    try:
        alteracoes.classificar_roteiro(alteracoes.roteiro_de_autorizacao(p, posicao, valores), p['familia'], 'autorizar')
        conferir(f'perfil do exemplo passa na trava: {p["nome"]}', True)
    except ComandoRecusado as erro:
        conferir(f'perfil do exemplo passa na trava: {p["nome"]}', False, str(erro))

# ---------- regras de modelo ----------
REGRAS = [{'olt': 'A', 'modelo': 'F6201B', 'perfis': ['roteador', 'ponte']},
          {'olt': 'A', 'fabricante': 'DACM', 'perfis': ['neutra']},
          {'olt': 'A', 'modelo': '*', 'perfis': ['ponte']},
          {'olt': 'B', 'modelo': 'F6201B', 'perfis': ['outra']}]
conferir('regra pelo modelo', servico.regra_da_onu(REGRAS, 'A', 'F6201BV9.3.12', 'ZTEG12345678')['perfis'] == ['roteador', 'ponte'])
conferir('regra pelo fabricante do serial em hexadecimal',
         servico.regra_da_onu(REGRAS, 'A', '', '4441434D12345678')['perfis'] == ['neutra'])
conferir('sem regra do modelo, a regra padrão da OLT', servico.regra_da_onu(REGRAS, 'A', 'AN5506-01-A', 'FHTT1')['perfis'] == ['ponte'])
conferir('regra de outra OLT não vale', servico.regra_da_onu(REGRAS, 'C', 'F6201B', '') is None)

# ---------- solução para seriais repetidos ----------
situacao, copias = servico.solucao_de_repetidas([{'posicao': 'a', 'estado': 'OffLine'}, {'posicao': 'b', 'estado': 'working'},
                                                 {'posicao': 'c', 'estado': 'LOS'}])
conferir('repetidos: só a online fica', situacao == 'uma online' and [c['remover'] for c in copias] == [True, False, True])
situacao, copias = servico.solucao_de_repetidas([{'posicao': 'a', 'estado': 'OffLine'}, {'posicao': 'b', 'estado': 'LOS'}])
conferir('repetidos: nenhuma online, nada marcado', situacao == 'nenhuma online' and not any(c['remover'] for c in copias))
situacao, copias = servico.solucao_de_repetidas([{'posicao': 'a', 'estado': 'working'}, {'posicao': 'b', 'estado': 'working'}])
conferir('repetidos: mais de uma online, nada marcado', situacao == 'mais de uma online' and not any(c['remover'] for c in copias))

# ---------- serial ----------
conferir('serial Huawei em hexadecimal vira texto', alteracoes.serial_em_texto('4857544300A0B0C0') == 'HWTC00A0B0C0')
conferir('serial texto vira hexadecimal', alteracoes.serial_em_hex('hwtc-00a0b0c0') == '4857544300A0B0C0')
conferir('serial que não é de fabricante fica como está', alteracoes.serial_em_texto('0000000012345678') == '0000000012345678')
conferir('mesmo serial nas duas formas', alteracoes.mesmo_serial('4857544300A0B0C0', 'HWTC00A0B0C0')
         and alteracoes.mesmo_serial('4857544300A0B0C0', 'HWTC-00A0B0C0') and not alteracoes.mesmo_serial('4857544300A0B0C0', 'HWTC00A0B0C1')
         and not alteracoes.mesmo_serial('', ''))

# ---------- leitura de texto ----------
estado = alteracoes.ler_estado('zte-c600', '  Type:                 F601\n  Phase state:          working\n  Serial number:        FHTT0000A001\n')
conferir('estado ZTE', estado == {'serial': 'FHTT0000A001', 'modelo': 'F601', 'estado': 'working', 'online': True}, str(estado))
estado = alteracoes.ler_estado('huawei-ma5800', '  Run state               : offline\n  SN                      : 4857544300A0B0C0 (HWTC-00A0B0C0)\n')
conferir('estado Huawei', estado['serial'] == '4857544300A0B0C0' and not estado['online'], str(estado))
conferir('busca por serial ZTE devolve todas as posições', alteracoes.posicoes_do_serial(
    'zte-c600', 'SearchResult\n-----\ngpon_onu-1/1/9:14\ngpon_onu-1/3/1:32\nZXAN#') == ['1/1/9:14', '1/3/1:32'])
conferir('busca por serial ZTE sem resultado', alteracoes.posicoes_do_serial('zte-c300', '%Code 32310-GPONSRV : No related information to show.') == [])
conferir('busca por serial Huawei', alteracoes.posicoes_do_serial(
    'huawei-ma5800', '  F/S/P                   : 0/1/8\n  ONT-ID                  : 69\n') == ['0/1/8:69'])
conferir('busca por serial Huawei sem resultado', alteracoes.posicoes_do_serial('huawei-ma5800', '  Failure: The required ONT does not exist') == [])

CARD_C300 = '''Rack Shelf Slot CfgType RealType Port    HardVer SoftVer         Status
-------------------------------------------------------------------------------
1    1     0    PRWG    PRWG     N/A     090301                  INSERVICE
1    1     3    GTGH    GTGHK    16      151202  V1.2.5P3        INSERVICE
1    1     6    GTGO    GTGOG    8       140600  V1.2.5P3        INSERVICE
1    1     10   SCXM    SCXM     N/A     090700  V1.2.5P3        STANDBY
1    1     19   HUVQ    HUVQ     4       120300  V1.2.5P3        INSERVICE'''
CARD_C600 = '''Shelf Slot CfgType CardName     Port HardVer Status
---------------------------------------------------
1     1    GFGH    GFGH         16   V1.0.0  INSERVICE
1     5    HFTH    HFTH         16   V1.0.0  INSERVICE
1     11   SFUQ                 4            OFFLINE'''
pons = leituras.pons_da_olt('zte-c300', CARD_C300)
conferir('placas C300: portas das placas em serviço', len(pons) == 28 and pons[0] == '1/3/1' and '1/6/8' in pons and '1/19/4' in pons, str(pons))
pons = leituras.pons_da_olt('zte-c600', CARD_C600)
conferir('placas C600: placa fora do ar fica de fora', len(pons) == 32 and '1/5/16' in pons and not any(p.startswith('1/11/') for p in pons))
onus = leituras.onus_da_pon('gpon-onu_1/3/16:1   ZTE-F660    sn      SN:ZTEG0000B001         ready\n'
                            'gpon-onu_1/3/16:2   ZTE-F660    sn      SN:ZTEG0000B003         ready')
conferir('ONUs da PON C300', onus == [('1/3/16:1', 'ZTEG0000B001'), ('1/3/16:2', 'ZTEG0000B003')], str(onus))
onus = leituras.onus_da_pon('gpon_onu-1/1/1:2    F601        sn      SN:FHTT0000A002         ready')
conferir('ONUs da PON C600', onus == [('1/1/1:2', 'FHTT0000A002')], str(onus))
estados = leituras.estados_da_pon('gpon-onu_1/3/16:1      enable       enable       operation    working\n'
                                  'gpon-onu_1/3/16:2      enable       disable      unknown      OffLine\n'
                                  '1/1/1:16      enable       disable     DyingGasp    GPON')
conferir('estados das ONUs', estados == {'1/3/16:1': 'working', '1/3/16:2': 'OffLine', '1/1/1:16': 'DyingGasp'}, str(estados))
quedas = leituras.quedas_zte('  1   2026-11-30 10:00:00   2026-11-30 12:00:00   DyingGasp\n'
                             '  2   2026-11-30 12:05:00   0000-00-00 00:00:00\nZXAN#')
conferir('quedas: mais recente primeiro e prompt não vira causa',
         quedas == [{'entrou': '2026-11-30 12:05:00', 'saiu': '', 'causa': ''},
                    {'entrou': '2026-11-30 10:00:00', 'saiu': '2026-11-30 12:00:00', 'causa': 'DyingGasp'}], str(quedas))
quedas = leituras.quedas_huawei('  Last down cause         : dying-gasp\n  Last up time            : 2026-12-01 05:15:31+08:00\n'
                                '  Last down time          : 2026-12-01 05:13:42+08:00\n')
conferir('quedas Huawei: voltou depois da queda vira duas linhas',
         quedas == [{'entrou': '2026-12-01 05:15:31+08:00', 'saiu': '', 'causa': ''},
                    {'entrou': '', 'saiu': '2026-12-01 05:13:42+08:00', 'causa': 'dying-gasp'}], str(quedas))
quedas = leituras.quedas_huawei('  Last down cause         : LOS\n  Last up time            : 2026-11-01 08:00:00+08:00\n'
                                '  Last down time          : 2026-11-20 09:00:00+08:00\n')
conferir('quedas Huawei: fora do ar fica numa linha', quedas == [
    {'entrou': '2026-11-01 08:00:00+08:00', 'saiu': '2026-11-20 09:00:00+08:00', 'causa': 'LOS'}], str(quedas))
conferir('estados Huawei pelo número', leituras.numeros_ocupados('huawei-ma5800', '  0    online   2026-11-30\n  2    offline  -\n') == {0, 2})
conferir('primeiro número livre ZTE começa em 1', leituras.primeiro_livre('zte-c600', {1, 2, 4}) == 3)
conferir('primeiro número livre Huawei começa em 0', leituras.primeiro_livre('huawei-ma5800', {1}) == 0)
conferir('PON cheia não tem número livre', leituras.primeiro_livre('zte-c300', set(range(1, 129))) is None)
conferir('repetidas', leituras.repetidas([('1/1/1:1', 'A'), ('1/1/2:3', 'a'), ('1/1/1:2', 'B')]) == {'A': ['1/1/1:1', '1/1/2:3']})

esperando = leituras.onus_esperando('zte-c600', 'OltIndex            Model                SN                 PW\n'
                                    '-----------------------------------------------------------------------------\n'
                                    'gpon_olt-1/1/1      AN5506-01-A          FHTT0000A009       N/A\n')
conferir('esperando C600 com modelo', esperando == [{'pon': '1/1/1', 'modelo': 'AN5506-01-A', 'serial': 'FHTT0000A009'}], str(esperando))
RESPOSTA_C300 = ('show pon onu uncfg\nOltIndex            Model                SN                 PW         \n'
                 '-------------------------------------------------------------------------\n'
                 'gpon-olt_1/3/2      F601V7.0             ZTEGCED29DCC       GCED29DCC  \nOLT_ULLYSES#')
esperando = leituras.onus_esperando('zte-c300', RESPOSTA_C300)
conferir('esperando C300 com modelo', esperando == [{'pon': '1/3/2', 'modelo': 'F601V7.0', 'serial': 'ZTEGCED29DCC'}], str(esperando))
conferir('esperando C300: uma linha de dados', len(leituras.linhas_da_tabela(RESPOSTA_C300)) == 1)
conferir('esperando sem ONU: nenhuma linha de dados',
         leituras.linhas_da_tabela('show pon onu uncfg\n%Code 40285 : No related information to show.\nOLT_ULLYSES#') == [])
ESTRANHA = RESPOSTA_C300.replace('ZTEGCED29DCC', 'ZTEG-CED29')
conferir('esperando em formato estranho: linha não lida continua contada',
         len(leituras.linhas_da_tabela(ESTRANHA)) == 1 and leituras.onus_esperando('zte-c300', ESTRANHA) == [])
esperando = leituras.onus_esperando('huawei-ma5800', '   Number              : 1\n   F/S/P               : 0/2/2\n'
                                    '   Ont SN              : 4857544300A0B0C0 (HWTC-00A0B0C0)\n   Ont EquipmentID     : 010H\n'
                                    '   ----------------------------------------------------------------------------\n'
                                    '   Number              : 2\n   F/S/P               : 0/3/1\n'
                                    '   Ont SN              : 5A5958458C8D8E8F (ZYXE-8C8D8E8F)\n   Ont EquipmentID     : PX3321-T1\n')
conferir('esperando Huawei', [(e['pon'], e['serial'], e['modelo']) for e in esperando] ==
         [('0/2/2', '4857544300A0B0C0', '010H'), ('0/3/1', '5A5958458C8D8E8F', 'PX3321-T1')], str(esperando))

PORTAS_C600 = '''ServicePortID  VportName              UserVlan  BeginVid  EndVid  SvlanID  Status
-----------------------------------------------------------------------------------
1              vport-1/1/1.2:1        101       101       101     N/A      Active'''
conferir('VLAN da porta de serviço ZTE', leituras.vlans_de_servico('zte-c600', 'Interface vport-1/1/1.2:1\n' + PORTAS_C600)
         == [('vport-1/1/1.2:1', 101)])
conferir('VLAN da porta de serviço Huawei', leituras.vlans_de_servico('huawei-ma5800', SERVICOS)
         == [('69', 4010), ('69', 4030), ('7', 4010), ('69', 4010)])
conferir('VLANs da PON: conta ONUs, a mais usada primeiro, sem voz nem rede neutra', leituras.onus_por_vlan(
    [('1', 4010), ('1', 4010), ('1', 4030), ('2', 4010), ('3', 4011), ('4', 770)]) == [(4010, 2), (4011, 1)])
conferir('VLANs da PON sem ONU', leituras.onus_por_vlan([]) == [])

print(f'\n{len(falhas)} falha(s)' + (': ' + ', '.join(falhas) if falhas else ''))
sys.exit(1 if falhas else 0)
