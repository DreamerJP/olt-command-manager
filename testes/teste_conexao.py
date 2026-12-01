"""Testes do programa contra OLTs simuladas, sem tocar em OLT real. Uso: python testes/teste_conexao.py"""

import json
import re
import sys
import tempfile
from pathlib import Path

PASTA_PROGRAMA = Path(__file__).resolve().parent.parent / 'programa'
sys.path.insert(0, str(PASTA_PROGRAMA))
sys.path.insert(0, str(Path(__file__).parent))

import getpass
import keyring
from keyring.backend import KeyringBackend

import coletar
import consultar
import guardar_senhas
import senhas
import leitura_por_familia as lpf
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
respostas_digitadas = []
perguntas_feitas = []


def getpass_falso(pergunta=''):
    perguntas_feitas.append(pergunta)
    return respostas_digitadas.pop(0)


getpass.getpass = getpass_falso
senhas.getpass.getpass = getpass_falso

falhas = []


def conferir(nome, condicao, detalhe=''):
    print(('ok    ' if condicao else 'FALHOU') + f' {nome}' + (f' | {detalhe}' if detalhe and not condicao else ''), flush=True)
    if not condicao:
        falhas.append(nome)


def rodar(pasta, olts, nome_olt=None):
    arquivo = pasta / 'provedor.json'
    arquivo.write_text(json.dumps({'olts': olts}), encoding='utf-8')
    for velho in pasta.glob('coleta-*.txt'):
        velho.unlink()
    sys.argv = ['coletar.py', '--provedor', str(arquivo)] + (['--olt', nome_olt] if nome_olt else [])
    coletar.main()
    return next(pasta.glob('coleta-*.txt')).read_text(encoding='utf-8')


def permitida_ou_vazia(linha, familia):
    if linha == '':
        return True
    try:
        lpf.conferir_linha(linha, familia)
        return True
    except lpf.ComandoRecusado:
        return False


# A OLT simulada responde na hora; as esperas pensadas para a OLT real caem.
import sessao_ssh
sessao_ssh.SILENCIO_PARA_PROMPT, sessao_ssh.SILENCIO_DEPOIS_DA_AJUDA, sessao_ssh.SILENCIO_NO_LOGIN = 0.1, 0.2, 0.2
# Caso travado mostra onde parou em vez de prender o terminal.
import faulthandler
faulthandler.dump_traceback_later(240, exit=True)

# ---------- OLTs simuladas ----------
c300 = OltSimulada('zte', chave='dss', legado=True)
c600 = OltSimulada('zte', usuario='op6', senha='s6', senha_enable='e6')
hw = OltSimulada('huawei', usuario='hw', senha='h1')
fh = OltSimulada('fiberhome', usuario='fh', senha='f1', senha_enable='fe')
olts = [
    {'nome': 'C300 legado', 'familia': 'zte-c300', 'ip': '127.0.0.1', 'porta': c300.porta, 'usuario': 'op'},
    {'nome': 'C600', 'familia': 'zte-c600', 'ip': '127.0.0.1', 'porta': c600.porta, 'usuario': 'op6'},
    {'nome': 'Huawei', 'familia': 'huawei-ma5800', 'ip': '127.0.0.1', 'porta': hw.porta, 'usuario': 'hw'},
    {'nome': 'Fiberhome', 'familia': 'fiberhome-an5516', 'ip': '127.0.0.1', 'porta': fh.porta, 'usuario': 'fh'},
]

with tempfile.TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    respostas_digitadas[:] = ['s1', 'e1', 's6', 'e6', 'h1', 'f1', 'fe']
    relatorio = rodar(pasta, olts)

    conferir('C300 conecta só com ssh-dss, group1, aes128-cbc e hmac-sha1',
             c300.algoritmos and c300.algoritmos[1] == 'ssh-dss' and c300.algoritmos[4] == ('diffie-hellman-group1-sha1',), str(c300.algoritmos))
    for nome, olt, fam in [('C300', c300, 'zte-c300'), ('C600', c600, 'zte-c600'), ('Huawei', hw, 'huawei-ma5800'), ('Fiberhome', fh, 'fiberhome-an5516')]:
        estranhas = [l for l in olt.executadas if not permitida_ou_vazia(l, fam)]
        conferir(f'{nome}: OLT só recebeu linhas da lista', not estranhas, str(estranhas))
        conferir(f'{nome}: todos os passos rodaram', len(olt.executadas) >= len(lpf.FAMILIAS[fam]['passos']), str(olt.executadas))
    conferir('ajuda apagou o prefixo antes do Enter (nenhum "show pon" executado)', 'show pon' not in c600.executadas, str(c600.executadas))
    conferir('ajuda chegou à OLT', 'show pon ' in c600.ajudas, str(c600.ajudas))
    conferir('paginação ZTE: segunda página no relatório', 'FHTT00000009' in relatorio)
    conferir('paginação: sem resto do aviso', not re.search(r'More', relatorio))
    conferir('Huawei: pergunta de Enter respondida e segunda página lida', 'ZYXE-8C8D8E8F' in relatorio)
    conferir('Fiberhome: login dentro da CLI e modo privilegiado', 'AN5516-06 RP1000' in relatorio and 'Admin\\gpononu#' in relatorio)
    conferir('senha na saída mascarada', 'segredo123' not in relatorio and 'fulano' in relatorio and 'password ***' in relatorio)
    conferir('nenhuma senha digitada aparece no relatório', not any(s in relatorio for s in ['s1', 'e1', 's6', 'e6', 'h1', 'f1', 'fe']) or
             not re.search(r'\b(s1|e1|s6|e6|h1|f1|fe)\b', relatorio))
    conferir('senhas guardadas no cofre depois do login', len(cofre.dados) == 7, str(len(cofre.dados)))

    perguntas_feitas.clear()
    respostas_digitadas[:] = []
    rodar(pasta, olts)
    conferir('segunda execução não pergunta senha', not perguntas_feitas, str(perguntas_feitas))

    # senha errada guardada: é esquecida e pedida de novo depois
    cofre.dados[('olt-command-manager', 'login|hw@127.0.0.1:%d' % hw.porta)] = 'errada'
    relatorio = rodar(pasta, olts, 'Huawei')
    conferir('senha recusada aparece no relatório', 'senha recusados' in relatorio, relatorio[-300:])
    conferir('senha recusada sai do cofre', ('olt-command-manager', 'login|hw@127.0.0.1:%d' % hw.porta) not in cofre.dados)

    # confirmação inesperada: sessão encerrada sem responder
    hw2 = OltSimulada('huawei', usuario='hw', senha='h1', pedir_confirmacao_em='display ont-lineprofile gpon all')
    respostas_digitadas[:] = ['h1']
    relatorio = rodar(pasta, [{'nome': 'HuaweiConfirma', 'familia': 'huawei-ma5800', 'ip': '127.0.0.1', 'porta': hw2.porta, 'usuario': 'hw'}])
    conferir('confirmação: sessão encerrada', 'pediu uma confirmação' in relatorio, relatorio[-300:])
    conferir('confirmação: nenhuma resposta enviada', not any(l.startswith('RESPOSTA:') for l in hw2.executadas), str(hw2.executadas))

    import contextlib, io

    def rodar_programa(modulo, argumentos):
        sys.argv = ['x', '--provedor', str(pasta / 'provedor.json')] + argumentos
        saida = io.StringIO()
        codigo = 0
        with contextlib.redirect_stdout(saida):
            try:
                modulo.main()
            except SystemExit as fim:
                codigo = fim.code
        return saida.getvalue(), codigo

    (pasta / 'provedor.json').write_text(json.dumps({'olts': olts}), encoding='utf-8')

    # ---------- guardar_senhas ----------
    cofre.dados.clear()
    perguntas_feitas.clear()
    respostas_digitadas[:] = ['errada', 's1', 'e1']
    saida, _ = rodar_programa(guardar_senhas, ['--olt', 'C300 legado'])
    conferir('guardar_senhas: senha errada recusada e pedida de novo', 'recusados' in saida and 'conferida e guardada' in saida, saida)
    conferir('guardar_senhas: guarda login e modo privilegiado', len(cofre.dados) == 2, str(cofre.dados.keys()))
    perguntas_feitas.clear()
    saida, _ = rodar_programa(guardar_senhas, ['--olt', 'C300 legado'])
    conferir('guardar_senhas: senha guardada que funciona não é pedida', not perguntas_feitas and 'conferida' in saida, saida)

    # ---------- consultar ----------
    antes = len(c300.executadas)
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', 'show onu-type gpon'])
    conferir('consultar: devolve a resposta com senha mascarada', 'ONU type' in saida and 'segredo123' not in saida and codigo == 0, saida)
    conferir('consultar: OLT recebeu a consulta', 'show onu-type gpon' in c300.executadas[antes:], str(c300.executadas[antes:]))
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', '--ajuda', 'show gpon'])
    conferir('consultar: ajuda', 'GPON information' in saida and 'show gpon ' in c300.ajudas, saida)
    antes = len(c300.executadas)
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', 'show onu; no onu 1'])
    conferir('consultar: linha com alteração recusada antes de chegar à OLT',
             codigo and 'falhou' in str(codigo) and not any('no onu' in l for l in c300.executadas[antes:]), f'{codigo} {c300.executadas[antes:]}')
    perguntas_feitas.clear()
    saida, codigo = rodar_programa(consultar, ['--olt', 'Fiberhome', 'show version'])
    conferir('consultar: sem senha guardada avisa e não pergunta', 'não está guardada' in str(codigo) and not perguntas_feitas, str(codigo))
    respostas_digitadas[:] = ['f1', 'fe']
    rodar_programa(guardar_senhas, ['--olt', 'Fiberhome'])
    antes = len(fh.executadas)
    saida, codigo = rodar_programa(consultar, ['--olt', 'Fiberhome', '--pasta', 'gpononu', 'show version'])
    conferir('consultar: pasta da Fiberhome antes da consulta', fh.executadas[antes:][-2:] == ['cd gpononu', 'show version'], str(fh.executadas[antes:]))

    # ---------- ajuda de comando de alteração ----------
    antes = len(c300.executadas)
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', '--ajuda-alteracao', 'no onu'])
    conferir('ajuda de alteração: lista as opções', 'GPON information' in saida and 'no onu ' in c300.ajudas, saida)
    conferir('ajuda de alteração: nada executado (nenhum Enter)', [l for l in c300.executadas[antes:] if l != 'enable'] == [], str(c300.executadas[antes:]))
    hw3 = OltSimulada('huawei', usuario='hw', senha='h1')
    olts_hw3 = olts + [{'nome': 'HuaweiAjuda', 'familia': 'huawei-ma5800', 'ip': '127.0.0.1', 'porta': hw3.porta, 'usuario': 'hw'}]
    (pasta / 'provedor.json').write_text(json.dumps({'olts': olts_hw3}), encoding='utf-8')
    respostas_digitadas[:] = ['h1']
    rodar_programa(guardar_senhas, ['--olt', 'HuaweiAjuda'])
    antes = len(hw3.executadas)
    saida, codigo = rodar_programa(consultar, ['--olt', 'HuaweiAjuda', '--ajuda-alteracao', 'ont delete 1'])
    conferir('ajuda de alteração: pedido de Enter da Huawei não é respondido',
             'pediu Enter' in str(codigo) and [l for l in hw3.executadas[antes:] if l != 'enable'] == [], f'{codigo} {hw3.executadas[antes:]}')
    # ---------- contexto de configuração só para a ajuda ----------
    antes = len(c300.executadas)
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', '--contexto', 'configure terminal',
                                               '--contexto', 'interface gpon-olt_1/2/1', '--ajuda-alteracao', 'onu 1'])
    conferir('contexto: entra e mostra a ajuda sem executar o comando',
             [l for l in c300.executadas[antes:] if l != 'enable'] == ['configure terminal', 'interface gpon-olt_1/2/1']
             and 'onu 1 ' in c300.ajudas, str(c300.executadas[antes:]))
    antes = len(c300.executadas)
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', '--contexto', 'configure terminal',
                                               '--contexto', 'interface gpon-olt_1/2/99', '--ajuda-alteracao', 'no onu'])
    conferir('contexto: erro da OLT encerra sem a ajuda', 'recusou' in str(codigo) and 'no onu ' not in c300.ajudas[-1:], f'{codigo} {c300.ajudas[-1:]}')
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', '--contexto', 'configure terminal', 'show onu-type gpon'])
    conferir('consulta dentro de contexto', 'ONU type' in saida and not codigo, f'{codigo} {saida[:200]}')
    saida, codigo = rodar_programa(consultar, ['--olt', 'C300 legado', '--contexto', 'configure terminal', 'onu 1 reboot'])
    conferir('linha de alteração dentro de contexto continua recusada', 'falhou' in str(codigo), str(codigo))

    # ---------- reiniciar ONU ----------
    import reiniciar
    import onu as modulo_onu
    modulo_onu.INTERVALO_S, modulo_onu.ESPERA_MAXIMA_S = 0.5, 40

    antes = len(c300.executadas)
    saida, codigo = rodar_programa(reiniciar, ['--olt', 'C300 legado', '--onu', '1/2/1:5'])
    conferir('reiniciar sem serial só mostra', 'ZTEGC0000005' in saida and 'reboot' not in c300.executadas[antes:], saida)
    saida, codigo = rodar_programa(reiniciar, ['--olt', 'C300 legado', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005'])
    conferir('reiniciar sem --executar só mostra', 'nada foi feito' in saida and 'reboot' not in c300.executadas[antes:], saida)
    saida, codigo = rodar_programa(reiniciar, ['--olt', 'C300 legado', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000009', '--executar'])
    conferir('reiniciar com serial errado não faz nada', 'não é o da ONU' in str(codigo) and 'reboot' not in c300.executadas[antes:], str(codigo))
    c300.offline = True
    saida, codigo = rodar_programa(reiniciar, ['--olt', 'C300 legado', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--executar'])
    conferir('reiniciar ONU offline não faz nada', 'não está online' in str(codigo) and 'reboot' not in c300.executadas[antes:], str(codigo))
    c300.offline = False
    saida, codigo = rodar_programa(reiniciar, ['--olt', 'C300 legado', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--executar'])
    novas = [l for l in c300.executadas[antes:] if l != 'enable' and not l.startswith('show')]
    conferir('reiniciar ZTE: só navegação e reboot', novas[:3] == ['configure terminal', 'pon-onu-mng gpon-onu_1/2/1:5', 'reboot'], str(novas))
    conferir('reiniciar ZTE: respondeu yes à pergunta de reinício e viu voltar', c300.respostas[-1:] == ['yes'] and 'voltou online' in saida, saida)

    (pasta / 'provedor.json').write_text(json.dumps({'olts': olts_hw3}), encoding='utf-8')
    antes = len(hw3.executadas)
    saida, codigo = rodar_programa(reiniciar, ['--olt', 'HuaweiAjuda', '--onu', '0/1/8:69', '--serial', 'HWTC00A0B0C0', '--executar'])
    novas = [l for l in hw3.executadas[antes:] if l != 'enable' and not l.startswith('display')]
    conferir('reiniciar Huawei: navegação e ont reset de uma ONT', novas[:3] == ['config', 'interface gpon 0/1', 'ont reset 8 69'], str(novas))
    conferir('reiniciar Huawei: respondeu y e viu voltar', hw3.respostas[-1:] == ['y'] and 'voltou online' in saida, saida)

    hw3.pergunta_de_reinicio = 'This will erase the configuration. Continue? (y/n)[n]:'
    respostas_antes = len(hw3.respostas)
    saida, codigo = rodar_programa(reiniciar, ['--olt', 'HuaweiAjuda', '--onu', '0/1/8:69', '--serial', 'HWTC00A0B0C0', '--executar'])
    conferir('pergunta que não é de reinício: não responde', 'confirmação' in str(codigo) and len(hw3.respostas) == respostas_antes, f'{codigo} {hw3.respostas}')
    hw3.pergunta_de_reinicio = None
    (pasta / 'provedor.json').write_text(json.dumps({'olts': olts}), encoding='utf-8')

    # ---------- remover e autorizar (C600) ----------
    import remover
    import autorizar
    perfil_ponte = {'nome': 'PONTE', 'familia': 'zte-c600', 'tipo_onu': 'F601', 'linhas': [
        'configure terminal', 'interface gpon_olt-{pon}', 'onu {numero} type {tipo} sn {serial}', 'exit',
        'interface gpon_onu-{pon}:{numero}', 'name {nome}', 'sn-bind enable sn', 'tcont 1 profile INTERNET',
        'gemport 1 name INTERNET tcont 1', 'exit', 'interface vport-{pon}.{numero}:1',
        'service-port 1 user-vlan {vlan} vlan {vlan}', 'exit;', 'pon-onu-mng gpon_onu-{pon}:{numero}',
        'vlan port eth_0/1 mode tag vlan {vlan}', 'service 1 gemport 1 vlan {vlan}', 'exit']}
    perfil_perigoso = dict(perfil_ponte, nome='PERIGOSO', linhas=perfil_ponte['linhas'][:3] + ['no onu 1'])
    perfil_c300 = dict(perfil_ponte, nome='C300', familia='zte-c300')
    (pasta / 'provedor.json').write_text(json.dumps({'olts': olts, 'perfis': [perfil_ponte, perfil_perigoso, perfil_c300]}), encoding='utf-8')
    respostas_digitadas[:] = ['s6', 'e6']
    rodar_programa(guardar_senhas, ['--olt', 'C600'])
    alteracoes_feitas = lambda desde: [l for l in c600.executadas[desde:] if l not in ('', 'enable') and not l.startswith('show')]

    antes = len(c600.executadas)
    saida, codigo = rodar_programa(remover, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000009'])
    conferir('remover com serial errado não faz nada', 'não é o da ONU' in str(codigo) and not alteracoes_feitas(antes), f'{codigo} {alteracoes_feitas(antes)}')
    saida, codigo = rodar_programa(remover, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--executar'])
    conferir('remover: só configure, interface da PON e no onu', alteracoes_feitas(antes) == ['configure terminal', 'interface gpon_olt-1/2/1', 'no onu 5'], str(alteracoes_feitas(antes)))
    conferir('remover: posição vazia e ONU esperando autorização', 'removida' in saida and '1/2/1:5' not in c600.onus and 'ZTEGC0000005' in c600.uncfg, f'{codigo} {saida}')
    registro = (pasta / 'registro-alteracoes.txt').read_text(encoding='utf-8')
    conferir('remover: configuração anterior guardada no registro', 'configuração antes de remover 1/2/1:5' in registro and 'tcont 1 profile INTERNET' in registro, registro[-400:])

    antes = len(c600.executadas)
    saida, codigo = rodar_programa(autorizar, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--perfil', 'PONTE', '--vlan', '201', '--nome', 'cliente1'])
    conferir('autorizar sem --executar não altera', 'nada foi feito' in saida and not alteracoes_feitas(antes) and 'esperando autorização' in saida, f'{codigo} {saida[-300:]}')
    saida, codigo = rodar_programa(autorizar, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--perfil', 'PERIGOSO', '--vlan', '201', '--nome', 'cliente1', '--executar'])
    conferir('autorizar: perfil com linha proibida recusado antes de conectar', 'recusado pela trava' in str(codigo) and not alteracoes_feitas(antes), str(codigo))
    saida, codigo = rodar_programa(autorizar, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--perfil', 'C300', '--vlan', '201', '--nome', 'cliente1', '--executar'])
    conferir('autorizar: perfil de outra família recusado', 'é da família zte-c300' in str(codigo), str(codigo))
    saida, codigo = rodar_programa(autorizar, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--perfil', 'PONTE', '--vlan', '201', '--nome', 'cliente1', '--nome', 'x;reboot', '--executar'])
    conferir('autorizar: nome com caractere estranho recusado', 'recusado pela trava' in str(codigo) and not alteracoes_feitas(antes), str(codigo))
    c600.falhar_em = 'tcont'
    saida, codigo = rodar_programa(autorizar, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--perfil', 'PONTE', '--vlan', '201', '--nome', 'cliente1', '--executar'])
    conferir('autorizar: erro da OLT para no passo e avisa', 'parou no passo 8' in str(codigo) and 'service-port 1 user-vlan 201 vlan 201' not in c600.executadas[antes:], str(codigo))
    c600.falhar_em = None
    c600.onus.pop('1/2/1:5', None)
    c600.uncfg.append('ZTEGC0000005')
    antes = len(c600.executadas)
    saida, codigo = rodar_programa(autorizar, ['--olt', 'C600', '--onu', '1/2/1:5', '--serial', 'ZTEGC0000005', '--perfil', 'PONTE', '--vlan', '201', '--nome', 'cliente1', '--executar'])
    esperado = ['configure terminal', 'interface gpon_olt-1/2/1', 'onu 5 type F601 sn ZTEGC0000005', 'exit', 'interface gpon_onu-1/2/1:5',
                'name cliente1', 'sn-bind enable sn', 'tcont 1 profile INTERNET', 'gemport 1 name INTERNET tcont 1', 'exit',
                'interface vport-1/2/1.5:1', 'service-port 1 user-vlan 201 vlan 201', 'exit', 'pon-onu-mng gpon_onu-1/2/1:5',
                'vlan port eth_0/1 mode tag vlan 201', 'service 1 gemport 1 vlan 201', 'exit']
    conferir('autorizar: linhas exatas do perfil', alteracoes_feitas(antes) == esperado, str(alteracoes_feitas(antes)))
    conferir('autorizar: ONU gravada e online', c600.onus.get('1/2/1:5') == 'ZTEGC0000005' and 'online em' in saida, saida[-300:])
    antes = len(c600.executadas)
    saida, codigo = rodar_programa(autorizar, ['--olt', 'C600', '--onu', '1/2/1:6', '--serial', 'ZTEGC0000005', '--perfil', 'PONTE', '--vlan', '201', '--nome', 'cliente1', '--executar'])
    conferir('autorizar: serial já autorizado em outra posição é recusado', 'já está autorizado' in str(codigo) and not alteracoes_feitas(antes), str(codigo))
    (pasta / 'provedor.json').write_text(json.dumps({'olts': olts}), encoding='utf-8')

    # chave do equipamento trocada no mesmo endereço
    porta = c600.porta
    c600.fechar()
    impostora = OltSimulada('zte', usuario='op6', senha='s6', senha_enable='e6', chave='rsa-nova')
    import socket as _s
    impostora.sock.close()
    impostora.sock = _s.socket(); impostora.sock.setsockopt(_s.SOL_SOCKET, _s.SO_REUSEADDR, 1)
    impostora.sock.bind(('127.0.0.1', porta)); impostora.sock.listen(5)
    import threading; threading.Thread(target=impostora._aceitar, daemon=True).start()
    respostas_digitadas[:] = ['s6', 'e6']
    relatorio = rodar(pasta, olts, 'C600')
    conferir('chave trocada: conexão recusada', 'chave do equipamento' in relatorio and not impostora.executadas, relatorio[-300:])

print(f'\n{len(falhas)} falha(s)' + (': ' + ', '.join(falhas) if falhas else ''))
sys.exit(1 if falhas else 0)
