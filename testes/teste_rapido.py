"""Testes sem conexão: trava, roteiros e leitura de texto. Uso: python testes/teste_rapido.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'programa'))

import alteracoes
import leitura_por_familia as lpf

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
        except lpf.ComandoRecusado:
            conferir(f'{rotulo} recusa {args!r}', True)


def aceita(funcao, rotulo, casos):
    for args in casos:
        try:
            funcao(*args)
            conferir(f'{rotulo} aceita {args!r}', True)
        except lpf.ComandoRecusado as erro:
            conferir(f'{rotulo} aceita {args!r}', False, str(erro))


# lista fixa da coleta
recusa(lpf.conferir_linha, 'coleta', [(l, 'zte-c600') for l in [
    'configure terminal', 'no onu 5', 'write', 'show running-config', 'show pon onu uncfg; no onu 1',
    'display ont autofind all\nundo service-port 5', 'reboot', 'cd /', 'enable secret x', 'show pon onu uncfg ']])
lpf.FAMILIAS['zte-c600']['passos'] += [('comando', 'show x; delete onu 1'), ('comando', 'reboot')]
recusa(lpf.conferir_linha, 'segunda barreira', [('show x; delete onu 1', 'zte-c600'), ('reboot', 'zte-c600')])
del lpf.FAMILIAS['zte-c600']['passos'][-2:]

# consulta avulsa
recusa(lpf.conferir_consulta, 'consulta', [
    ('configure terminal', 'zte-c600'), ('show x; no onu 1', 'zte-c600'), ('no onu 1', 'zte-c300'),
    ('show running-config | no onu 1', 'zte-c300'), ('display ont autofind all', 'zte-c600'),
    ('show pon onu uncfg', 'huawei-ma5800'), ('cd gpononu', 'zte-c600'), ('show versão', 'zte-c600'),
    ('display ont info 0 1 0 1\nundo ont 1', 'huawei-ma5800'), ('show onu reboot 1', 'zte-c300'), ('dir; reboot', 'zte-c600')])
aceita(lpf.conferir_consulta, 'consulta', [
    ('show gpon onu state gpon-olt_1/2/1', 'zte-c300'), ('display ont info 0 1 0 all', 'huawei-ma5800'),
    ('show pon ?', 'zte-c600'), ('cd gpononu', 'fiberhome-an5516'), ('show onu | include ZTEG', 'zte-c600'),
    ('show running-config-interface gpon_onu-1/1/1:1', 'zte-c600'), ('show onu running config gpon-onu_1/3/16:1', 'zte-c300'),
    ('dir onuver', 'zte-c300')])

# ajuda sem Enter e navegação
recusa(lpf.conferir_ajuda_sem_enter, 'ajuda de alteração', [(p,) for p in ['no onu 1; reboot', 'reboot ?', 'show x | y', ' ', 'x\ny']])
recusa(lpf.conferir_navegacao, 'navegação', [
    ('interface gpon-olt_1/2/1; no onu 1', 'zte-c300'), ('no onu 1', 'zte-c300'), ('configure terminal', 'huawei-ma5800'),
    ('interface gpon_olt-1/1/1', 'zte-c300'), ('config', 'zte-c600'), ('interface gpon 0/1 ', 'huawei-ma5800'),
    ('pon-onu-mng gpon_onu-1/1/1:1\nreboot', 'zte-c600'), ('cd gpononu', 'fiberhome-an5516')])

# alterações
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
    'tcont 1 profile INTERNET; no onu 1', 'no onu 5', 'name x;reboot', 'reboot']])
aceita(alteracoes.conferir_alteracao, 'autorizar', [(l, 'zte-c600', 'autorizar') for l in [
    'onu 5 type F601 sn FHTT0000A001', 'name cliente1', 'sn-bind enable sn', 'tcont 1 profile INTERNET',
    'gemport 1 name INTERNET tcont 1', 'gemport 1 tcont 1', 'service-port 1 user-vlan 101 vlan 101',
    'vlan port eth_0/1 mode tag vlan 101', 'service 1 gemport 1 vlan 101',
    'wan-ip 1 ipv4 mode pppoe username u password p vlan-profile INT-109 host 1',
    'security-mgmt 1 state enable mode forward ingress-type wan protocol web']])

recusa(alteracoes.conferir_alteracao, 'autorizar C300', [(l, 'zte-c300', 'autorizar') for l in [
    'onu 4 type ZTE-F660 sn ZTEG0000B002; no onu 1', 'no onu 4', 'service-port 1 vport 1 user-vlan 2016 vlan 2016 svlan 5',
    'wan-ip 1 ipv4 mode pppoe username u password p vlan-profile INT-2016 host 1',
    'security-mgmt 1 state enable ingress-type iphost 1 protocol web', 'onu 1-9 type ZTE-F660 sn ZTEG0000B002']])
aceita(alteracoes.conferir_alteracao, 'autorizar C300', [(l, 'zte-c300', 'autorizar') for l in [
    'onu 4 type ZTE-F660 sn ZTEG0000B002', 'tcont 1 profile INTERNET', 'gemport 1 name INTERNET unicast tcont 1',
    'service-port 1 vport 1 user-vlan 2016 vlan 2016', 'service INTERNET gemport 1 cos 0 vlan 2016',
    'vlan port eth_0/1 mode tag vlan 2016', 'wan-ip 1 mode pppoe username u password p vlan-profile INT-2016 host 1',
    'security-mng 1 state enable ingress-type iphost 1 protocol web']])
conferir('remoção C300 usa a interface da C300', alteracoes.roteiro_de_remocao('zte-c300', (1, 3, 16, 4)) ==
         ['configure terminal', 'interface gpon-olt_1/3/16', 'no onu 4'])

# Huawei: remoção pelos índices da própria ONT, autorização e firmware
SERVICOS = '''   INDEX VLAN VLAN     PORT F/ S/ P VPI  VCI   FLOW  FLOW       RX   TX   STATE
    4410 4010 common   gpon 0/1 /8  69   1     vlan  4010       -    -    up
    4411 4030 common   gpon 0/1 /8  69   5     vlan  4030       -    -    up
    4412 4010 common   gpon 0/1 /8  7    1     vlan  4010       -    -    up
    4413 4010 common   gpon 0/2 /8  69   1     vlan  4010       -    -    up'''
conferir('índices de serviço só da própria ONT', alteracoes.indices_de_servico(SERVICOS, (0, 1, 8, 69)) == [4410, 4411],
         str(alteracoes.indices_de_servico(SERVICOS, (0, 1, 8, 69))))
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
FIRMWARE = '''gpon-onu_1/1/1: 41
RuVendorName : HWTC
RuType       : F10-G10-NWV1.0
Region 1
Vertag        : 1.3.1
Commited      : No
Activated     : No
Valid         : Yes
Region 2
Vertag        : 1.6.0
Commited      : Yes
Activated     : Yes
Valid         : Yes'''
conferir('firmware: versão ativa é a da região ativa', alteracoes.ler_firmware(FIRMWARE) ==
         {'fabricante': 'HWTC', 'modelo': 'F10-G10-NWV1.0', 'versao': '1.6.0'}, str(alteracoes.ler_firmware(FIRMWARE)))
aceita(alteracoes.conferir_alteracao, 'atualizar', [
    ('remote-unit update-and-reboot F601P1N34.bin gpon_olt-1/1/1 7', 'zte-c600', 'atualizar'),
    ('cpe update-and-reboot f601p1n34.bin gpon-olt_1/3/16 4', 'zte-c300', 'atualizar')])
recusa(alteracoes.conferir_alteracao, 'atualizar', [
    ('remote-unit update-and-reboot F601P1N34.bin gpon_olt-1/1/1 1-128', 'zte-c600', 'atualizar'),
    ('remote-unit update-and-reboot F601P1N34.bin gpon_olt-1/1/1', 'zte-c600', 'atualizar'),
    ('cpe update-and-reboot f601p1n34.bin gpon-olt_1/3/16 1-128', 'zte-c300', 'atualizar'),
    ('remote-unit update-and-reboot x type F601 gpon_olt-1/1/1 7', 'zte-c600', 'atualizar')])

# varredura, com saídas reais das OLTs
import varredura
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
pons = varredura.pons_da_olt('zte-c300', CARD_C300)
conferir('placas C300: portas das placas em serviço', len(pons) == 28 and pons[0] == '1/3/1' and '1/6/8' in pons and '1/19/4' in pons, str(pons))
pons = varredura.pons_da_olt('zte-c600', CARD_C600)
conferir('placas C600: placa fora do ar fica de fora', len(pons) == 32 and '1/5/16' in pons and not any(p.startswith('1/11/') for p in pons), str(pons))
onus = varredura.onus_da_pon('gpon-onu_1/3/16:1   ZTE-F660    sn      SN:ZTEG0000B001         ready\n'
                             'gpon-onu_1/3/16:2   ZTE-F660    sn      SN:ZTEG0000B003         ready')
conferir('ONUs da PON C300', onus == [('1/3/16:1', 'ZTEG0000B001'), ('1/3/16:2', 'ZTEG0000B003')], str(onus))
onus = varredura.onus_da_pon('gpon_onu-1/1/1:2    F601        sn      SN:FHTT0000A002         ready')
conferir('ONUs da PON C600', onus == [('1/1/1:2', 'FHTT0000A002')], str(onus))
estados = varredura.estados_da_pon('gpon-onu_1/3/16:1      enable       enable       operation    working\n'
                                   'gpon-onu_1/3/16:2      enable       disable      unknown      OffLine\n'
                                   '1/1/1:16      enable       disable     DyingGasp    GPON')
conferir('estados das ONUs', estados == {'1/3/16:1': 'working', '1/3/16:2': 'OffLine', '1/1/1:16': 'DyingGasp'}, str(estados))
conferir('repetidas', varredura.repetidas([('1/1/1:1', 'A'), ('1/1/2:3', 'a'), ('1/1/1:2', 'B')]) == {'A': ['1/1/1:1', '1/1/2:3']})

# roteiros
perfil = {'nome': 'PONTE', 'familia': 'zte-c600', 'linhas': ['configure terminal', 'interface gpon_olt-{pon}',
          'onu {numero} type {tipo} sn {serial}', 'exit;', 'name {nome}']}
linhas = alteracoes.roteiro_de_autorizacao(perfil, (1, 1, 1, 5), {'tipo': 'F601', 'serial': 'FHTT0000A001', 'nome': 'x'})
conferir('roteiro preenche e tira o ponto e vírgula', linhas == ['configure terminal', 'interface gpon_olt-1/1/1',
         'onu 5 type F601 sn FHTT0000A001', 'exit', 'name x'], str(linhas))
conferir('roteiro classifica navegação e alteração',
         [t for t, _ in alteracoes.classificar_roteiro(linhas, 'zte-c600', 'autorizar')] == ['navegar', 'navegar', 'alterar', 'navegar', 'alterar'])
recusa(alteracoes.roteiro_de_autorizacao, 'roteiro sem campo', [(perfil, (1, 1, 1, 5), {'tipo': 'F601'})])
recusa(alteracoes.classificar_roteiro, 'roteiro com linha proibida', [(['configure terminal', 'no onu 1'], 'zte-c600', 'autorizar')])

# leitura de texto
conferir('serial Huawei em hexadecimal bate com o texto', alteracoes.mesmo_serial('4857544300A0B0C0', 'HWTC00A0B0C0')
         and alteracoes.mesmo_serial('4857544300A0B0C0', 'HWTC-00A0B0C0') and not alteracoes.mesmo_serial('4857544300A0B0C0', 'HWTC00A0B0C1'))
estado = alteracoes.ler_estado('zte-c600', '  Type:                 F601\n  Phase state:          working\n  Serial number:        FHTT0000A001\n')
conferir('estado ZTE', estado == {'serial': 'FHTT0000A001', 'modelo': 'F601', 'estado': 'working', 'online': True}, str(estado))
estado = alteracoes.ler_estado('huawei-ma5800', '  Run state               : offline\n  SN                      : 4857544300A0B0C0 (HWTC-00A0B0C0)\n')
conferir('estado Huawei', estado['serial'] == '4857544300A0B0C0' and not estado['online'], str(estado))
conferir('busca por serial ZTE devolve a posição', alteracoes.autorizada_em('zte-c600', 'SearchResult\n-----\ngpon_onu-1/1/1:2\nZXAN#') == '1/1/1:2')
conferir('busca por serial ZTE sem resultado', alteracoes.autorizada_em('zte-c300', '%Code 32310-GPONSRV : No related information to show.') == '')
conferir('busca por serial Huawei', alteracoes.autorizada_em('huawei-ma5800', '  F/S/P                   : 0/1/8\n  ONT-ID                  : 69\n') == '0/1/8:69')
conferir('busca por serial Huawei sem resultado', alteracoes.autorizada_em('huawei-ma5800', '  Failure: The required ONT does not exist') == '')

print(f'\n{len(falhas)} falha(s)' + (': ' + ', '.join(falhas) if falhas else ''))
sys.exit(1 if falhas else 0)
