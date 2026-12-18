"""Testes do programa contra OLTs simuladas, do jeito que a janela chama. Uso: python testes/teste_conexao.py"""

import datetime
import faulthandler
import json
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

import keyring
from keyring.backend import KeyringBackend

from olt import alteracoes, servico, sessao_ssh
from olt.acesso import SenhaNaoGuardada, SenhaRecusada
from olt.familias import ComandoRecusado, conferir_consulta, conferir_navegacao
from olt.servico import ErroDaAcao, Servico
from olt_simulada import OltSimulada


class CofreNaMemoria(KeyringBackend):
    priority = 1

    def __init__(self):
        self.dados = {}

    def get_password(self, s, u):
        return self.dados.get((s, u))

    def set_password(self, s, u, p):
        self.dados[(s, u)] = p

    def delete_password(self, s, u):
        if (s, u) not in self.dados:
            raise keyring.errors.PasswordDeleteError
        del self.dados[(s, u)]


cofre = CofreNaMemoria()
keyring.set_keyring(cofre)

# A OLT simulada responde na hora; as esperas pensadas para a OLT real caem.
sessao_ssh.SILENCIO_PARA_PROMPT, sessao_ssh.SILENCIO_NO_LOGIN = 0.1, 0.2
servico.INTERVALO_S, servico.ESPERA_MAXIMA_S = 0.3, 20
servico.INTERVALO_FIRMWARE_S, servico.ESPERA_FIRMWARE_S = 0.3, 20
# Caso travado mostra onde parou em vez de prender o terminal.
faulthandler.dump_traceback_later(300, exit=True)

falhas = []


def conferir(nome, condicao, detalhe=''):
    print(('ok    ' if condicao else 'FALHOU') + f' {nome}' + (f' | {detalhe}' if detalhe and not condicao else ''), flush=True)
    if not condicao:
        falhas.append(nome)


def erro_de(funcao, *args, **kwargs):
    try:
        funcao(*args, **kwargs)
    except Exception as erro:
        return erro
    return None


def alteradas(olt, desde):
    return [linha for linha in olt.executadas[desde:]
            if linha not in ('', 'enable') and not linha.startswith(('show', 'display', 'dir'))]


def texto_do_registro(pasta):
    return ''.join(a.read_text(encoding='utf-8') for a in sorted((pasta / 'registro').glob('*.txt')))


def linha_permitida(linha, familia):
    if linha in ('', 'enable') or linha.startswith(('yes', 'y')) and len(linha) <= 3:
        return True
    for conferencia in (lambda: conferir_consulta(linha, familia), lambda: conferir_navegacao(linha, familia)):
        try:
            conferencia()
            return True
        except ComandoRecusado:
            pass
    for acao in alteracoes.LINHAS_DE_ALTERACAO:
        try:
            alteracoes.conferir_alteracao(linha, familia, acao)
            return True
        except ComandoRecusado:
            pass
    return False


PERFIL_C600 = {'nome': 'PONTE', 'familia': 'zte-c600', 'ligacao': 'ponte', 'tipo_onu': 'F601', 'linhas': [
    'configure terminal', 'interface gpon_olt-{pon}', 'onu {numero} type {tipo} sn {serial}', 'exit',
    'interface gpon_onu-{pon}:{numero}', 'name {nome}', 'sn-bind enable sn', 'tcont 1 profile INTERNET',
    'gemport 1 name INTERNET tcont 1', 'exit', 'interface vport-{pon}.{numero}:1',
    'service-port 1 user-vlan {vlan} vlan {vlan}', 'exit;', 'pon-onu-mng gpon_onu-{pon}:{numero}',
    'vlan port eth_0/1 mode tag vlan {vlan}', 'service 1 gemport 1 vlan {vlan}', 'exit']}
PERFIL_PPPOE = dict(PERFIL_C600, nome='ROTEADOR', ligacao='roteador PPPoE', linhas=PERFIL_C600['linhas'][:-3] + [
    'service 1 gemport 1 vlan {vlan}', 'wan-ip 1 ipv4 mode pppoe username {pppoe_usuario} password {pppoe_senha} '
    'vlan-profile INT-{vlan} host 1', 'exit'])
PERFIL_PERIGOSO = dict(PERFIL_C600, nome='PERIGOSO', linhas=PERFIL_C600['linhas'][:3] + ['no onu 1'])
PERFIL_C300 = dict(PERFIL_C600, nome='C300', familia='zte-c300')
PERFIL_HUAWEI = {'nome': 'PONTE HW', 'familia': 'huawei-ma5800', 'ligacao': 'ponte', 'linhas': [
    'config', 'interface gpon {frame}/{placa}',
    'ont add {porta} {numero} sn-auth {serial} omci ont-lineprofile-id {vlan} ont-srvprofile-id {vlan} desc {nome}',
    'ont port native-vlan {porta} {numero} eth 1 vlan {vlan} priority 0', 'quit',
    'service-port vlan {vlan} gpon {pon} ont {numero} gemport 1 multi-service user-vlan {vlan} tag-transform translate']}

c300 = OltSimulada('zte', chave='dss', legado=True)
c600 = OltSimulada('zte', usuario='op6', senha='s6', senha_enable='e6')
hw = OltSimulada('huawei', usuario='hw', senha='h1')
quebrada = OltSimulada('zte', usuario='q', senha='q1', senha_enable='qe')
OLTS = [
    {'nome': 'C300', 'familia': 'zte-c300', 'ip': '127.0.0.1', 'porta': c300.porta, 'usuario': 'op'},
    {'nome': 'C600', 'familia': 'zte-c600', 'ip': '127.0.0.1', 'porta': c600.porta, 'usuario': 'op6'},
    {'nome': 'Huawei', 'familia': 'huawei-ma5800', 'ip': '127.0.0.1', 'porta': hw.porta, 'usuario': 'hw'},
    {'nome': 'Quebrada', 'familia': 'zte-c600', 'ip': '127.0.0.1', 'porta': quebrada.porta, 'usuario': 'q'},
    {'nome': 'Fiberhome', 'familia': 'fiberhome-an5516', 'ip': '127.0.0.1', 'porta': 1, 'usuario': 'fh'},
]
PROVEDOR = {
    'olts': OLTS,
    'perfis': [PERFIL_C600, PERFIL_PPPOE, PERFIL_PERIGOSO, PERFIL_C300, PERFIL_HUAWEI],
    'regras': [{'olt': 'C600', 'modelo': 'AN5506', 'perfis': ['ROTEADOR', 'PONTE']},
               {'olt': 'C600', 'modelo': '*', 'perfis': ['PONTE']}],
    'firmwares': [{'olt': 'C600', 'modelo': 'F601V7.0', 'arquivo': 'F601P1N34.bin', 'versao': 'V7.0.10P1N34'}],
}

with tempfile.TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    (pasta / 'provedor.json').write_text(json.dumps(PROVEDOR), encoding='utf-8')
    s = Servico(pasta / 'provedor.json')

    # ---------- senhas ----------
    lista = {o['nome']: o for o in s.olts()}
    conferir('lista de OLTs: sem senha guardada e Fiberhome sem ações',
             not lista['C600']['senha_guardada'] and lista['C600']['tem_acoes'] and not lista['Fiberhome']['tem_acoes'])
    erro = erro_de(s.onu, 'C600', '1/2/1:5')
    conferir('sem senha guardada: avisa qual OLT e qual senha', isinstance(erro, SenhaNaoGuardada) and erro.olt == 'C600'
             and erro.tipo == 'login', repr(erro))
    erro = erro_de(s.guardar_senha, 'C600', 'errada')
    conferir('senha errada recusada e não guardada', isinstance(erro, SenhaRecusada) and not cofre.dados, repr(erro))
    erro = erro_de(s.guardar_senha, 'C600', 's6')
    conferir('sem senha do modo privilegiado: pede essa senha', isinstance(erro, SenhaNaoGuardada) and erro.tipo == 'privilegiado',
             repr(erro))
    erro = erro_de(s.guardar_senha, 'C600', 's6', 'e6')
    conferir('senhas certas guardadas no cofre', erro is None and len(cofre.dados) == 2, f'{erro!r} {list(cofre.dados)}')
    s.guardar_senha('C300', 's1', 'e1')
    s.guardar_senha('Huawei', 'h1')
    s.guardar_senha('Quebrada', 'q1', 'qe')
    conferir('C300 conecta só com ssh-dss, group1, aes128-cbc e hmac-sha1',
             c300.algoritmos[1] == 'ssh-dss' and c300.algoritmos[4] == ('diffie-hellman-group1-sha1',), str(c300.algoritmos))
    quebrada.senha = 'trocada'

    # ---------- ONUs esperando e busca ----------
    resultado = s.esperando()
    por_olt = {}
    for item in resultado['onus']:
        por_olt.setdefault(item['olt'], []).append(item)
    conferir('esperando C600: modelo real e segunda página lida',
             {'olt': 'C600', 'familia': 'zte-c600', 'pon': '1/2/1', 'modelo': 'AN5506-01-A', 'serial': 'FHTT0000A009'} in por_olt.get('C600', [])
             and len(por_olt['C600']) == 30, str(por_olt.get('C600', [])[-2:]))
    conferir('esperando C300: serial com modelo', [(i['pon'], i['serial'], i['modelo']) for i in por_olt.get('C300', [])]
             == [('1/2/1', 'FHTT0000A009', 'AN5506-01-A')], str(por_olt.get('C300')))
    conferir('esperando Huawei: Enter respondido, páginas lidas e serial em texto',
             [i['serial'] for i in por_olt.get('Huawei', [])] == ['HWTCABCD1234', 'ZYXE8C8D8E8F'], str(por_olt.get('Huawei')))
    conferir('esperando: OLT com senha recusada aparece como falha', [f['olt'] for f in resultado['falhas']] == ['Quebrada'],
             str(resultado['falhas']))
    conferir('senha recusada sai do cofre', not any(u.startswith('login|q@') for _, u in cofre.dados), str(list(cofre.dados)))

    achadas = s.buscar('ZTEGC0000005')['achadas']
    conferir('busca por serial ZTE', sorted((a['olt'], a['posicao']) for a in achadas) == [('C300', '1/2/1:5'), ('C600', '1/2/1:5')], str(achadas))
    achadas = s.buscar('HWTC-00A0B0C0')['achadas']
    conferir('busca por serial Huawei digitado em texto', [(a['olt'], a['posicao']) for a in achadas] == [('Huawei', '0/1/8:69')], str(achadas))
    achadas = s.buscar('ZTEGC0000001')['achadas']
    conferir('busca de serial repetido: todas as posições; com duas online nada vem marcado',
             [(a['olt'], a['posicao'], a['estado'], a['remover']) for a in achadas] == [
                 ('C300', '1/2/1:1', 'working', False), ('C300', '1/2/2:3', 'OffLine', False),
                 ('C600', '1/2/1:1', 'working', False), ('C600', '1/2/2:3', 'OffLine', False)], str(achadas))
    guardada = c300.onus.pop('1/2/1:1')
    achadas = s.buscar('ZTEGC0000001')['achadas']
    conferir('busca de serial repetido: com uma online, as outras vêm marcadas em qualquer OLT',
             [(a['olt'], a['posicao'], a['remover']) for a in achadas] == [
                 ('C300', '1/2/2:3', True), ('C600', '1/2/1:1', False), ('C600', '1/2/2:3', True)]
             and achadas[0]['ultima_queda'] == '2026-10-01 08:00:00', str(achadas))
    c300.onus['1/2/1:1'] = guardada
    conferir('busca com serial curto recusada', isinstance(erro_de(s.buscar, 'ZTEG1'), ErroDaAcao))

    # ---------- detalhes da ONU ----------
    d = s.onu('C600', '1/2/1:5')
    conferir('detalhes ZTE: estado, aparelho, firmware, sinal, distância, quedas e MAC',
             d['online'] and d['aparelho'] == 'ZTEG F601V7.0' and d['firmware'] == 'V7.0.10P1N24' and d['sinal']['onu_rx'] == -19.8
             and d['sinal']['olt_rx'] == -21.5 and d['distancia_m'] == 1234 and d['quedas'][1]['causa'] == 'DyingGasp'
             and d['macs'] == [{'mac': '0012.3456.789a', 'vlan': 201}], str(d))
    conferir('detalhes ZTE: configuração completa e firmware disponível',
             'segredo123' in d['configuracao'] and 'fulano' in d['configuracao'] and d['pode_atualizar'], d['configuracao'])
    d = s.onu('Huawei', '0/1/8:69')
    conferir('detalhes Huawei: nome, aparelho, sinal lido dentro da interface e queda',
             d['nome'] == 'cliente2' and d['aparelho'] == 'HWTC EG8041X7-10' and d['sinal']['onu_rx'] == -20.15
             and d['quedas'][1]['causa'] == 'dying-gasp' and not d['quedas'][0]['saiu'] and d['serial'] == 'HWTC00A0B0C0', str(d))
    conferir('detalhes de posição vazia', 'não há ONU' in str(erro_de(s.onu, 'C600', '1/2/1:77')))
    conferir('Fiberhome sem ações', isinstance(erro_de(s.onu, 'Fiberhome', '1/1/1:1'), ErroDaAcao))

    # ---------- PON ----------
    pon = s.pon('C600', '1/2/2')
    conferir('PON C600: porta, sinal recebido pela ONU e pela OLT e alarme só desta PON',
             pon['porta'] == {'ativa': True, 'tx': 5.433, 'ultima_queda': '', 'causa': ''}
             and [(o['posicao'], o['online'], o['onu_rx'], o['olt_rx']) for o in pon['onus']] == [('1/2/2:3', False, None, None)]
             and [(a['alarme'], a['numero']) for a in pon['alarmes']] == [('ONU sem energia', 3)] and pon['tem_olt_rx'], str(pon))
    conferir('PON C600: data da última queda na desligada', pon['onus'][0]['ultima_queda'] == '2026-10-01 08:00:00', str(pon['onus']))
    pon = s.pon('C600', '1-2-1')
    conferir('PON C600: online sem data de queda', all(o['ultima_queda'] == '' for o in pon['onus'] if o['online']), str(pon['onus']))
    pon = s.pon('C300', '1/2/2')
    conferir('PON C300: data da última queda na desligada', [(o['posicao'], o['ultima_queda']) for o in pon['onus']]
             == [('1/2/2:3', '2026-10-01 08:00:00')], str(pon['onus']))
    pon = s.pon('C600', '1-2-1')
    conferir('PON C600 escrita com hífen e ONUs em ordem de número', pon['pon'] == '1/2/1'
             and [o['numero'] for o in pon['onus']] == [1, 5] and pon['onus'][0]['onu_rx'] == -21.5, str(pon['onus']))
    pon = s.pon('C300', '1/2/1')
    conferir('PON C300: sem sinal recebido pela OLT e alarme de perda de sinal na porta',
             not pon['tem_olt_rx'] and all(o['olt_rx'] is None for o in pon['onus'])
             and [(a['alarme'], a['numero']) for a in pon['alarmes']] == [('perda de sinal na PON', None)], str(pon['alarmes']))
    pon = s.pon('Huawei', '0/1/8')
    conferir('PON Huawei: resumo, sinal na OLT, porta e alarme da ONT',
             [(o['posicao'], o['serial'], o['onu_rx'], o['olt_rx']) for o in pon['onus']] == [('0/1/8:69', 'HWTC00A0B0C0', -18.41, -24.56)]
             and pon['porta']['causa'] == 'LOS' and pon['porta']['tx'] == 5.6
             and [(a['alarme'], a['numero']) for a in pon['alarmes']] == [('ONU sem energia', 69)], str(pon))
    conferir('PON cancelada antes da primeira consulta', isinstance(erro_de(s.pon, 'C600', '1/2/1', parar=lambda: True), servico.Cancelado))
    conferir('posição escrita com hífen', s.onu('C600', '1-2-1-5')['posicao'] == '1/2/1:5')

    # ---------- relatórios ----------
    repetidas = s.repetidas('C600')
    conferir('repetidos: a cópia online fica e a fora do ar vem marcada para remover', repetidas == {'parcial': None, 'grupos': [
        {'serial': 'ZTEGC0000001', 'situacao': 'uma online', 'copias': [
            {'posicao': '1/2/1:1', 'estado': 'working', 'remover': False, 'ultima_queda': ''},
            {'posicao': '1/2/2:3', 'estado': 'OffLine', 'remover': True, 'ultima_queda': ''}]}]}, str(repetidas))
    paradas = s.paradas('C600', 30)
    conferir('relatório de fora do ar há mais de 30 dias', [(o['posicao'], o['ultima_queda']) for o in paradas['onus']]
             == [('1/2/2:3', '2026-10-01 08:00:00')], str(paradas['onus']))
    ocupacao = s.ocupacao('C600')
    conferir('ocupação das PONs', ocupacao == {'parcial': None, 'pons': [
        {'pon': '1/2/1', 'ocupadas': 2, 'limite': 128}, {'pon': '1/2/2', 'ocupadas': 1, 'limite': 128}]}, str(ocupacao))
    for consulta in ('baseinfo', 'state'):
        c600.erros_na_pon = {('1/2/1', consulta): '%Error 99999: System is busy, please try later.'}
        erro = erro_de(s.ocupacao, 'C600')
        conferir(f'ZTE: erro desconhecido na consulta {consulta} da PON não vira relatório incompleto',
                 isinstance(erro, ErroDaAcao) and '1/2/1' in str(erro), repr(erro))
    c600.erros_na_pon = {}

    def cancelar_ao_ver(trecho):
        """(avisar, parar) que cancelam assim que o progresso mostra o trecho."""
        vistos = []
        return vistos.append, lambda: any(trecho in v['texto'] for v in vistos)

    parcial = {'assunto': 'PONs', 'lidas': 1, 'total': 4}
    ocupacao = s.ocupacao('C600', *cancelar_ao_ver('PON 1/2/1'))
    conferir('ocupação cancelada mostra as PONs já lidas', ocupacao == {
        'parcial': parcial, 'pons': [{'pon': '1/2/1', 'ocupadas': 2, 'limite': 128}]}, str(ocupacao))
    c600.onus['1/2/1:9'] = {'serial': 'ZTEGC0000005', 'vlan': 201, 'nome': '', 'fora': True}
    repetidas = s.repetidas('C600', *cancelar_ao_ver('PON 1/2/1'))
    conferir('repetidos cancelado: mostra o que leu e não marca nada', repetidas['parcial'] == parcial
             and [g['serial'] for g in repetidas['grupos']] == ['ZTEGC0000005']
             and not any(c['remover'] for g in repetidas['grupos'] for c in g['copias']), str(repetidas))
    c600.onus['1/2/1:8'] = {'serial': 'ZTEGC0000008', 'vlan': 201, 'nome': '', 'fora': True}
    paradas = s.paradas('C600', 30, *cancelar_ao_ver('última queda de 1/2/1:9'))
    conferir('fora do ar cancelado: só as ONUs com a queda já lida', [o['posicao'] for o in paradas['onus']] == ['1/2/1:9']
             and paradas['parcial'] == {'assunto': 'PONs', 'lidas': 0, 'total': 4}, str(paradas))
    c600.onus['1/2/2:8'] = {'serial': 'ZTEGC0000008', 'vlan': 201, 'nome': '', 'fora': True}
    repetidas = s.repetidas('C600', *cancelar_ao_ver('última queda de 1/2/1:8'))
    quedas = {c['posicao']: c['ultima_queda'] for g in repetidas['grupos'] for c in g['copias']}
    conferir('repetidos cancelado nas últimas quedas: todas as PONs lidas, marcação mantida',
             repetidas['parcial'] == {'assunto': 'últimas quedas', 'lidas': 1, 'total': 2}
             and quedas['1/2/1:8'] and not quedas['1/2/2:8']
             and any(c['remover'] for g in repetidas['grupos'] for c in g['copias']), str(repetidas))
    for posicao in ('1/2/1:8', '1/2/1:9', '1/2/2:8'):
        del c600.onus[posicao]
    antes = len(hw.executadas)
    ocupacao = s.ocupacao('Huawei')
    conferir('ocupação Huawei: placa sem ONT e placa fora de serviço ficam de fora', ocupacao == {
        'parcial': None, 'pons': [{'pon': '0/1/8', 'ocupadas': 1, 'limite': 128}]}
        and [l for l in hw.executadas[antes:] if 'summary' in l] == [f'display ont info summary 0/{p}' for p in (1, 2)],
        f'{ocupacao} {hw.executadas[antes:]}')
    hw.onus.update({'0/1/8:70': {'serial': '4857544300A0B0C0', 'vlan': 4010, 'nome': '', 'queda': '2026-10-01 08:00:00'},
                    '0/2/3:1': {'serial': '5A5958458C8D8E8F', 'vlan': 4010, 'nome': '', 'queda': '2026-10-02 08:00:00'},
                    '0/2/3:2': {'serial': '5A5958458C8D8E8F', 'vlan': 4010, 'nome': '', 'queda': '-'},
                    '0/2/4:0': {'serial': '5A59584500000001', 'vlan': 4010, 'nome': '',
                                'queda': f'{datetime.datetime.now():%Y-%m-%d %H:%M:%S}'}})
    repetidas = s.repetidas('Huawei')
    conferir('repetidos Huawei: marca a cópia fora do ar e traz a queda quando nenhuma está online', repetidas == {
        'parcial': None, 'grupos': [
            {'serial': 'HWTC00A0B0C0', 'situacao': 'uma online', 'copias': [
                {'posicao': '0/1/8:69', 'estado': 'online', 'remover': False, 'ultima_queda': ''},
                {'posicao': '0/1/8:70', 'estado': 'offline', 'remover': True, 'ultima_queda': ''}]},
            {'serial': 'ZYXE8C8D8E8F', 'situacao': 'nenhuma online', 'copias': [
                {'posicao': '0/2/3:1', 'estado': 'offline', 'remover': False, 'ultima_queda': '2026-10-02 08:00:00'},
                {'posicao': '0/2/3:2', 'estado': 'offline', 'remover': False, 'ultima_queda': ''}]}]}, str(repetidas))
    paradas = s.paradas('Huawei', 30)
    conferir('fora do ar Huawei: queda recente fica de fora e sem registro entra',
             [(o['posicao'], o['ultima_queda']) for o in paradas['onus']] == [
                 ('0/1/8:70', '2026-10-01 08:00:00'), ('0/2/3:1', '2026-10-02 08:00:00'), ('0/2/3:2', '')], str(paradas))
    paradas = s.paradas('Huawei', 30, *cancelar_ao_ver('placa 0/1'))
    conferir('fora do ar Huawei cancelado: mostra a placa já lida', [o['posicao'] for o in paradas['onus']] == ['0/1/8:70']
             and paradas['parcial'] == {'assunto': 'placas', 'lidas': 1, 'total': 2}, str(paradas))
    pon = s.pon('Huawei', '0/1/8')
    conferir('PON Huawei: data de queda só na desligada', [(o['posicao'], o['online'], o['ultima_queda']) for o in pon['onus']]
             == [('0/1/8:69', True, ''), ('0/1/8:70', False, '2026-10-01 08:00:00')], str(pon['onus']))
    hw.placa_ocupada = True
    conferir('falha ao ler a placa da Huawei não vira relatório', 'não devolveu as ONTs' in str(erro_de(s.ocupacao, 'Huawei')))
    hw.placa_ocupada = False
    hw.onts_a_mais = 1
    conferir('leitura incompleta da Huawei não vira relatório', 'leitura incompleta' in str(erro_de(s.ocupacao, 'Huawei')))
    hw.onts_a_mais = 0
    for posicao in ('0/1/8:70', '0/2/3:1', '0/2/3:2', '0/2/4:0'):
        del hw.onus[posicao]
    conferir('relatório cancelado para antes da primeira PON',
             isinstance(erro_de(s.repetidas, 'C600', parar=lambda: True), servico.Cancelado))
    conferir('leitura em todas as OLTs cancelada', isinstance(erro_de(s.esperando, parar=lambda: True), servico.Cancelado))
    alcance = s.alcance()
    conferir('alcance: OLTs simuladas respondem e a desligada não', alcance['C600'] and alcance['Huawei']
             and 'Fiberhome' not in alcance, str(alcance))

    # ---------- sessão só de consulta ----------
    antes = len(c600.executadas)
    with s._consulta(s._olt('C600')) as sessao:
        sessao.navegar('configure terminal')
        erro = erro_de(sessao.alterar, 'no onu 5', 'remover')
        roteiro = erro_de(sessao.executar_roteiro, [('alterar', 'no onu 5')], 'remover')
    conferir('sessão só de consulta recusa alteração', isinstance(erro, ComandoRecusado) and isinstance(roteiro, ComandoRecusado)
             and not any('no onu' in l for l in c600.executadas[antes:]), f'{erro!r} {roteiro!r}')
    comum = sessao_ssh.SILENCIO_PARA_PROMPT
    sessao_ssh.SILENCIO_PARA_PROMPT = 4
    inicio = time.monotonic()
    rapida = [s.ocupacao('C600')['pons'], s.onu('C300', '1/2/1:5')['serial'], s.ocupacao('Huawei')['pons']]
    duracao = time.monotonic() - inicio
    sessao_ssh.SILENCIO_PARA_PROMPT = comum
    conferir('consulta termina no prompt exato, sem esperar o silêncio, com a mesma resposta', duracao < 12
             and rapida == [s.ocupacao('C600')['pons'], 'ZTEGC0000005', s.ocupacao('Huawei')['pons']], f'{duracao:.1f} s {rapida}')
    with s._sessao(s._olt('C600')) as sessao:
        sessao_ssh.SILENCIO_PARA_PROMPT = 2
        inicio = time.monotonic()
        sessao.executar('show card')
        duracao = time.monotonic() - inicio
        sessao_ssh.SILENCIO_PARA_PROMPT = comum
    conferir('sessão das ações mantém a espera pelo silêncio', duracao >= 2, f'{duracao:.1f} s')

    # ---------- reiniciar ----------
    antes = len(c300.executadas)
    previa = s.reiniciar('C300', '1/2/1:5', 'ZTEGC0000005')
    conferir('reiniciar sem executar: mostra sem conectar', previa['linhas'] == ['configure terminal', 'pon-onu-mng gpon-onu_1/2/1:5', 'reboot']
             and len(c300.executadas) == antes, str(c300.executadas[antes:]))
    erro = erro_de(s.reiniciar, 'C300', '1/2/1:5', 'ZTEGC0000009', executar=True)
    conferir('reiniciar com serial errado não faz nada', 'não ZTEGC0000009' in str(erro) and not alteradas(c300, antes), repr(erro))
    c300.offline = True
    erro = erro_de(s.reiniciar, 'C300', '1/2/1:5', 'ZTEGC0000005', executar=True)
    conferir('reiniciar ONU fora do ar não faz nada', 'não está online' in str(erro) and not alteradas(c300, antes), repr(erro))
    c300.offline = False
    avisos = []
    r = s.reiniciar('C300', '1/2/1:5', 'ZTEGC0000005', executar=True, avisar=avisos.append)
    conferir('reiniciar ZTE: só navegação e reboot', alteradas(c300, antes) == ['configure terminal', 'pon-onu-mng gpon-onu_1/2/1:5', 'reboot'],
             str(alteradas(c300, antes)))
    conferir('reiniciar ZTE: respondeu yes, viu cair e voltar', c300.respostas[-1:] == ['yes'] and r['online']
             and any('OffLine' in a for a in avisos), f'{r} {avisos}')
    antes = len(hw.executadas)
    r = s.reiniciar('Huawei', '0/1/8:69', 'HWTC00A0B0C0', executar=True)
    conferir('reiniciar Huawei: navegação e ont reset de uma ONT', alteradas(hw, antes) == ['config', 'interface gpon 0/1', 'ont reset 8 69']
             and hw.respostas[-1:] == ['y'] and r['online'], f'{alteradas(hw, antes)} {r}')
    hw.pergunta_de_reinicio = 'This will erase the configuration. Continue? (y/n)[n]:'
    respostas = len(hw.respostas)
    erro = erro_de(s.reiniciar, 'Huawei', '0/1/8:69', 'HWTC00A0B0C0', executar=True)
    conferir('pergunta que não é de reinício: não responde', 'confirmação' in str(erro) and len(hw.respostas) == respostas, repr(erro))
    hw.pergunta_de_reinicio = None

    # ---------- confirmação inesperada numa leitura ----------
    c600.pedir_confirmacao_em = 'show gpon onu detail-info'
    respostas = len(c600.respostas)
    erro = erro_de(s.onu, 'C600', '1/2/1:5')
    conferir('confirmação inesperada: sessão encerrada sem responder', 'confirmação' in str(erro) and len(c600.respostas) == respostas, repr(erro))
    c600.pedir_confirmacao_em = None

    # ---------- remover ----------
    antes = len(c600.executadas)
    previa = s.remover('C600', '1/2/1:5', 'ZTEGC0000005')
    conferir('remover ZTE sem executar: mostra sem conectar', previa['linhas'] == ['configure terminal', 'interface gpon_olt-1/2/1', 'no onu 5']
             and len(c600.executadas) == antes)
    erro = erro_de(s.remover, 'C600', '1/2/1:5', 'ZTEGC0000009', executar=True)
    conferir('remover com serial errado não faz nada', 'não ZTEGC0000009' in str(erro) and not alteradas(c600, antes), repr(erro))
    r = s.remover('C600', '1/2/1:5', 'ZTEGC0000005', executar=True)
    conferir('remover ZTE: só configure, interface da PON e no onu', alteradas(c600, antes) == previa['linhas'] and r['removida']
             and '1/2/1:5' not in c600.onus, str(alteradas(c600, antes)))
    registro = texto_do_registro(pasta)
    conferir('remover: configuração anterior guardada completa', 'configuração antes de remover 1/2/1:5' in registro
             and 'tcont 1 profile INTERNET' in registro and 'segredo123' in registro, registro[-400:])
    antes = len(hw.executadas)
    previa = s.remover('Huawei', '0/1/8:69', '4857544300A0B0C0')
    conferir('remover Huawei sem executar: lê as portas de serviço e não altera', previa['linhas'] ==
             ['config', 'undo service-port 4410', 'undo service-port 4411', 'interface gpon 0/1', 'ont delete 8 69', 'quit']
             and not alteradas(hw, antes) and '0/1/8:69' in hw.onus, f'{previa} {alteradas(hw, antes)}')
    antes = len(hw.executadas)
    r = s.remover('Huawei', '0/1/8:69', '4857544300A0B0C0', executar=True)
    conferir('remover Huawei: portas de serviço da própria ONT e depois a ONT',
             alteradas(hw, antes) == ['config', 'undo service-port 4410', 'undo service-port 4411', 'interface gpon 0/1', 'ont delete 8 69', 'quit']
             and 4412 in hw.servicos and '0/1/8:69' not in hw.onus, str(alteradas(hw, antes)))

    # ---------- autorizar ----------
    sugestao = s.sugerir('C600', '1/2/1', 'AN5506-01-A', 'FHTT0000A009')
    conferir('sugestão: número livre, VLAN da PON e perfil mais usado primeiro',
             sugestao['numero'] == 2 and sugestao['vlan'] == 201
             and sugestao['por_vlan'] == [(201, 1)] and sugestao['onus_lidas'] == 1 and [p['nome'] for p in sugestao['perfis']][:3] == ['ROTEADOR', 'PONTE', 'PERIGOSO']
             and sugestao['perfis'][0]['campos'] == ['nome', 'pppoe_senha', 'pppoe_usuario'] and sugestao['perfis'][0]['sugerido']
             and not sugestao['perfis'][2]['sugerido'] and sugestao['regra_do_modelo'], str(sugestao))
    conferir('sugestão sem regra do modelo usa a padrão da OLT',
             not s.sugerir('C600', '1/2/1', 'F670L', 'ZTEG00000001')['regra_do_modelo'])
    sugestao = s.sugerir('C600', '1/9/9')
    conferir('sugestão em PON sem ONU: sem VLAN e 0 lidas', sugestao['vlan'] is None and sugestao['onus_lidas'] == 0
             and sugestao['numero'] == 1, str(sugestao))
    sugestao = s.sugerir('Huawei', '0/1/8')
    conferir('sugestão Huawei começa no 0', sugestao['numero'] == 0 and sugestao['vlan'] == 4010, str(sugestao))

    antes = len(c600.executadas)
    previa = s.autorizar('C600', '1/2/1', 5, 'ZTEGC0000005', 'PONTE', 201, {'nome': 'cliente1'})
    conferir('autorizar sem executar: mostra sem conectar', len(previa['linhas']) == 17 and len(c600.executadas) == antes)
    antes = len(c600.executadas)
    erro = erro_de(s.autorizar, 'C600', '1/2/1', 5, 'ZTEGC0000005', 'PERIGOSO', 201, {'nome': 'cliente1'}, executar=True)
    conferir('perfil com linha proibida recusado antes de conectar', isinstance(erro, ComandoRecusado) and len(c600.executadas) == antes, repr(erro))
    erro = erro_de(s.autorizar, 'C600', '1/2/1', 5, 'ZTEGC0000005', 'C300', 201, {'nome': 'cliente1'}, executar=True)
    conferir('perfil de outra família recusado', 'outra família' in str(erro), repr(erro))
    erro = erro_de(s.autorizar, 'C600', '1/2/1', 5, 'ZTEGC0000005', 'PONTE', 201, {'nome': 'x;reboot'}, executar=True)
    conferir('nome com caractere estranho recusado', isinstance(erro, ComandoRecusado) and len(c600.executadas) == antes, repr(erro))
    erro = erro_de(s.autorizar, 'C600', '1/2/1', 5, 'ZTEGC0000005', 'ROTEADOR', 201, {'nome': 'cliente1'}, executar=True)
    conferir('campo do perfil sem valor recusado', 'pppoe' in str(erro) and len(c600.executadas) == antes, repr(erro))
    erro = erro_de(s.autorizar, 'C600', '1/2/1', 1, 'ZTEGC0000005', 'PONTE', 201, {'nome': 'cliente1'}, executar=True)
    conferir('posição ocupada recusada', 'já tem a ONU' in str(erro) and not alteradas(c600, antes), repr(erro))
    erro = erro_de(s.autorizar, 'C600', '1/2/1', 7, 'ZTEGC0000001', 'PONTE', 201, {'nome': 'cliente1'}, executar=True)
    conferir('serial já autorizado em outra posição recusado', 'já está autorizado em 1/2/1:1' in str(erro) and not alteradas(c600, antes),
             repr(erro))
    c600.falhar_em = 'tcont'
    erro = erro_de(s.autorizar, 'C600', '1/2/1', 5, 'ZTEGC0000005', 'PONTE', 201, {'nome': 'cliente1'}, executar=True)
    conferir('erro da OLT para no passo e avisa', 'parou no passo 8' in str(erro)
             and 'service-port 1 user-vlan 201 vlan 201' not in c600.executadas[antes:], repr(erro))
    c600.falhar_em = None
    c600.onus.pop('1/2/1:5', None)
    antes = len(c600.executadas)
    r = s.autorizar('C600', '1/2/1', 5, 'ZTEGC0000005', 'ROTEADOR', 201,
                    {'nome': 'cliente1', 'pppoe_usuario': 'cliente1', 'pppoe_senha': 'segredo9'}, executar=True)
    conferir('autorizar: linhas exatas do perfil e ONU online', alteradas(c600, antes) == [
                 'configure terminal', 'interface gpon_olt-1/2/1', 'onu 5 type F601 sn ZTEGC0000005', 'exit', 'interface gpon_onu-1/2/1:5',
                 'name cliente1', 'sn-bind enable sn', 'tcont 1 profile INTERNET', 'gemport 1 name INTERNET tcont 1', 'exit',
                 'interface vport-1/2/1.5:1', 'service-port 1 user-vlan 201 vlan 201', 'exit', 'pon-onu-mng gpon_onu-1/2/1:5',
                 'service 1 gemport 1 vlan 201',
                 'wan-ip 1 ipv4 mode pppoe username cliente1 password segredo9 vlan-profile INT-201 host 1', 'exit']
             and r['online'] and c600.onus['1/2/1:5']['serial'] == 'ZTEGC0000005', str(alteradas(c600, antes)))
    conferir('autorizar: comandos completos no que volta para a tela e no registro',
             'segredo9' in json.dumps(r) and 'segredo9' in texto_do_registro(pasta))
    antes = len(hw.executadas)
    r = s.autorizar('Huawei', '0/1/8', 69, 'HWTC00A0B0C0', 'PONTE HW', 4010, {'nome': 'cliente2'}, executar=True)
    conferir('autorizar Huawei: serial vai em hexadecimal e porta de serviço é criada',
             'ont add 8 69 sn-auth 4857544300A0B0C0 omci ont-lineprofile-id 4010 ont-srvprofile-id 4010 desc cliente2' in alteradas(hw, antes)
             and any(p == '0/1/8:69' for p, _ in hw.servicos.values()) and r['online'], str(alteradas(hw, antes)))

    # ---------- remoção em lote ----------
    conferir('lote com mais de 10 recusado', 'no máximo 10' in str(erro_de(s.remover_lote, [{'olt': 'C600', 'posicao': '1/2/1:1', 'serial': 'x'}] * 11)))
    antes = len(c600.executadas)
    lote = s.remover_lote([{'olt': 'C600', 'posicao': '1/2/1:1', 'serial': 'ZTEGC0000009'},
                           {'olt': 'C600', 'posicao': '1/2/1:5', 'serial': 'ZTEGC0000005'}], executar=True)
    conferir('lote: serial errado fica de fora e o certo sai', 'erro' in lote[0] and lote[1].get('removida')
             and alteradas(c600, antes) == ['configure terminal', 'interface gpon_olt-1/2/1', 'no onu 5'], f'{lote} {alteradas(c600, antes)}')
    conferir('lote: registro gravado sem aviso', lote[1].get('sem_registro') == '', str(lote[1]))

    registrar = s._registrar

    def registro_travado(prefixo):
        def falhar(olt, acao, texto):
            if acao.startswith(prefixo):
                raise PermissionError(13, 'arquivo travado')
            registrar(olt, acao, texto)
        return falhar

    def gravar_onu(posicao, serial):
        c600.onus[posicao] = {'serial': serial, 'vlan': 201, 'nome': 'teste'}

    gravar_onu('1/2/1:6', 'ZTEGC0000006')
    s._registrar = registro_travado('configuração antes')
    antes = len(c600.executadas)
    erro = erro_de(s.remover, 'C600', '1/2/1:6', 'ZTEGC0000006', executar=True)
    conferir('registro travado antes de remover: não remove e diz por quê', 'não removida' in str(erro)
             and not alteradas(c600, antes) and '1/2/1:6' in c600.onus, repr(erro))
    s._registrar = registro_travado('remover')
    r = s.remover('C600', '1/2/1:6', 'ZTEGC0000006', executar=True)
    conferir('registro travado depois de remover: dada como removida, com o motivo', r['removida']
             and 'arquivo travado' in r['sem_registro'] and '1/2/1:6' not in c600.onus, str(r))
    gravar_onu('1/2/1:6', 'ZTEGC0000006')
    lote = s.remover_lote([{'olt': 'C600', 'posicao': '1/2/1:6', 'serial': 'ZTEGC0000006'}], executar=True)
    conferir('registro travado no lote: removida, não erro', lote[0].get('removida') and 'erro' not in lote[0]
             and 'arquivo travado' in lote[0]['sem_registro'], str(lote))
    gravar_onu('1/2/1:6', 'ZTEGC0000006')
    c600.falhar_em = 'no onu'
    erro = erro_de(s.remover, 'C600', '1/2/1:6', 'ZTEGC0000006', executar=True)
    conferir('OLT recusa e registro travado: erro da OLT aparece primeiro', not str(erro).startswith('[Errno')
             and 'Também não foi anotado no registro' in str(erro), repr(erro))
    c600.falhar_em = None
    s._registrar = registrar
    r = s.remover('C600', '1/2/1:6', 'ZTEGC0000006', executar=True)
    conferir('registro de volta: remove sem aviso', r['removida'] and r['sem_registro'] == ''
             and 'remover 1/2/1:6 ZTEGC0000006' in texto_do_registro(pasta), str(r))

    # ---------- firmware ----------
    previa = s.atualizar('C600', '1/2/1:1', 'ZTEGC0000001')
    conferir('firmware: prévia mostra de e para', previa['de'] == 'V7.0.10P1N24' and previa['para'] == 'V7.0.10P1N34'
             and previa['linhas'] == ['remote-unit update-and-reboot F601P1N34.bin gpon_olt-1/2/1 1'], str(previa))
    r = s.atualizar('C600', '1/2/1:1', 'ZTEGC0000001', executar=True)
    conferir('firmware: atualizado e versão nova lida', r['status'] == 'Success' and r['versao_agora'] == 'V7.0.10P1N34', str(r))
    conferir('firmware: na versão nova não atualiza de novo', 'já está na versão' in str(erro_de(s.atualizar, 'C600', '1/2/1:1', 'ZTEGC0000001')))

    # ---------- registro ----------
    entradas = s.registro()['entradas']
    conferir('registro: mais recente primeiro, com OLT e ação', entradas[0]['olt'] == 'C600' and entradas[0]['acao'].startswith('atualizar')
             and any(e['acao'].startswith('remover 0/1/8:69') for e in entradas), str(entradas[:2]))
    # Mês anterior escrito à mão: a busca por período atravessa a virada do mês.
    (pasta / 'registro' / '2026-10.txt').write_text(
        '\n===== 31/10/2026 23:50:00 | Huawei | reiniciar 0/1/8:69 HWTC00A0B0C0\nont reset 8 69\n'
        '\n===== 15/10/2026 10:00:00 | C600 | remover 1/2/1:9 ZTEGC0000009\nno onu 9\n', encoding='utf-8')
    periodo = s.registro('2026-10-31', '2026-11-01')
    conferir('registro: período atravessa a virada do mês', [e['acao'] for e in periodo['entradas']] == ['reiniciar 0/1/8:69 HWTC00A0B0C0'],
             str(periodo))
    conferir('registro: filtro por OLT e por texto', [e['olt'] for e in s.registro(olt='C600', texto='1/2/1:9')['entradas']] == ['C600'])
    total = s.registro()['total']
    pagina2 = s.registro(pagina=2)
    conferir('registro: 50 por página', s.registro()['paginas'] == max(1, -(-total // 50)) and pagina2['pagina'] == min(2, pagina2['paginas']))

    # ---------- acompanhamento pela janela: segue depois do envio e pode ser encerrado ----------
    from interface.ponte import Ponte
    p = Ponte(pasta / 'provedor.json')

    # ---------- tempo real nos relatórios ----------
    conferir('tempo real vazio antes do primeiro relatório', p.tempo_real(0) == {'linhas': [], 'ate': 0, 'reiniciar': False})
    p.ocupacao('Huawei')
    visto = p.tempo_real(0)
    linhas = visto['linhas']
    conferir('tempo real: comandos uma vez, respostas e nada do login', linhas[0].endswith('Conectando em Huawei')
             and sum('display board 0' == l[10:] for l in linhas) == 1 and any('H901GPUF' in l for l in linhas)
             and any('4857544300A0B0C0' in l for l in linhas) and not any('MA5800-X15' in l or 'enable' in l for l in linhas), str(linhas))
    conferir('tempo real: só as linhas novas', p.tempo_real(visto['ate']) == {'linhas': [], 'ate': visto['ate'], 'reiniciar': False})
    p.ocupacao('C600')
    novo = p.tempo_real(visto['ate'])
    conferir('tempo real: relatório novo recomeça', novo['reiniciar'] and novo['linhas'][0].endswith('Conectando em C600')
             and not any('H901GPUF' in l for l in novo['linhas']) and any(l.endswith('show card') for l in novo['linhas'])
             and not any('e6' in l.split() or 'ZXAN' in l for l in novo['linhas']), str(novo['linhas'][:12]))
    p._visor.enviado('show card')
    p._visor.recebido('show ca')
    p._visor.recebido('rd\r\nlinha 1\r\n--More--' + '\b' * 8 + ' ' * 8 + '\b' * 8 + 'linha 2\r\n  ---- More ( Press \'Q\' to break ) ----'
                      + ' ' * 39 + '  linha 3\r\n' + ''.join(f'n{i}\r\n' for i in range(3000)) + 'ZXAN#')
    fim = p.tempo_real(0)['linhas']
    conferir('tempo real: guarda só as últimas 2.000 linhas', len(fim) == 2000 and fim[-1] == 'n2999')
    p._visor.iniciar('x')
    p._visor.enviado('show card')
    p._visor.recebido('show card\r\nlinha 1\r\n--More--' + '\b' * 8 + ' ' * 8 + '\b' * 8 + 'linha 2\r\n---- More ----'
                      + ' ' * 14 + '  linha 3\r\n\r\nZXAN#')
    conferir('tempo real: aviso de mais página não aparece', p.tempo_real(0)['linhas'][3:] == ['linha 1', 'linha 2', '  linha 3'],
             str(p.tempo_real(0)['linhas']))

    r = p.reiniciar('C300', '1/2/1:5', 'ZTEGC0000005', True)
    numero = r['ok']['acompanhamento']
    inicio = time.monotonic()
    while time.monotonic() - inicio < 20 and not p.acompanhamentos()['ok'][0]['fim']:
        time.sleep(0.2)
    item = p.acompanhamentos()['ok'][0]
    conferir('acompanhamento: comando enviado na hora e a volta da ONU acompanhada à parte',
             item['id'] == numero and item['fim'] == 'concluido' and 'online' in item['situacao'], str(item))
    p.dispensar_acompanhamento(numero)
    c300.offline = True
    r = p.reiniciar('C300', '1/2/1:1', 'ZTEGC0000001', True)
    conferir('acompanhamento: ONU fora do ar não é reiniciada', 'não está online' in r.get('erro', ''), str(r))
    c300.offline = False
    numero = p.reiniciar('C300', '1/2/1:1', 'ZTEGC0000001', True)['ok']['acompanhamento']
    p.encerrar_acompanhamento(numero)
    inicio = time.monotonic()
    while time.monotonic() - inicio < 10 and not p.acompanhamentos()['ok'][0]['fim']:
        time.sleep(0.2)
    conferir('acompanhamento encerrado a pedido', p.acompanhamentos()['ok'][0]['fim'] == 'encerrado', str(p.acompanhamentos()))

    conferir('erro inesperado vira mensagem', p._chamar(lambda: {}['x']) == {'erro': "erro inesperado (KeyError): 'x'"})
    conferir('chamada normal segue igual', p._chamar(lambda: 1) == {'ok': 1})
    acompanhar = p._servico.acompanhar

    def quebrar(*_args):
        raise KeyError('teste')
    p._servico.acompanhar = quebrar
    numero = p._acompanhar('reiniciar', 'C300', '1/2/1:5', 'ZTEGC0000005')
    inicio = time.monotonic()
    while time.monotonic() - inicio < 5 and not next(a for a in p.acompanhamentos()['ok'] if a['id'] == numero)['fim']:
        time.sleep(0.1)
    item = next(a for a in p.acompanhamentos()['ok'] if a['id'] == numero)
    conferir('acompanhamento com erro inesperado termina e pode ser dispensado', item['fim'] == 'erro'
             and 'erro inesperado' in item['situacao'], str(item))
    p.dispensar_acompanhamento(numero)
    conferir('acompanhamento dispensado', all(a['id'] != numero for a in p.acompanhamentos()['ok']))
    p._servico.acompanhar = acompanhar
    for conteudo, esperado in [('[]', 'começar com {'), ('{"olts": ["OLT-1"]}', 'OLT 1 do arquivo do provedor precisa estar entre')]:
        torto = pasta / 'provedor-torto.json'
        torto.write_text(conteudo, encoding='utf-8')
        resposta = Ponte(torto).inicio()
        conferir(f'arquivo do provedor torto ({conteudo}) explica o erro', esperado in resposta.get('erro', ''), str(resposta))
    conferir('arquivo do provedor certo abre', 'ok' in p.inicio() and 'erro' not in p.inicio())

    # ---------- tudo o que chegou às OLTs passou pela trava ----------
    for nome, olt, familia in [('C300', c300, 'zte-c300'), ('C600', c600, 'zte-c600'), ('Huawei', hw, 'huawei-ma5800')]:
        estranhas = [linha for linha in olt.executadas if not linha_permitida(linha, familia)]
        conferir(f'{nome}: OLT só recebeu linhas permitidas', not estranhas, str(estranhas))

    # ---------- chave do equipamento trocada no mesmo endereço ----------
    porta = c600.porta
    c600.fechar()
    impostora = OltSimulada('zte', usuario='op6', senha='s6', senha_enable='e6', chave='rsa-nova')
    impostora.sock.close()
    impostora.sock = socket.socket()
    impostora.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    impostora.sock.bind(('127.0.0.1', porta))
    impostora.sock.listen(5)
    threading.Thread(target=impostora._aceitar, daemon=True).start()
    erro = erro_de(s.onu, 'C600', '1/2/1:1')
    conferir('chave trocada: conexão recusada', 'chave do equipamento' in str(erro) and not impostora.executadas, repr(erro))

print(f'\n{len(falhas)} falha(s)' + (': ' + ', '.join(falhas) if falhas else ''))
sys.exit(1 if falhas else 0)
