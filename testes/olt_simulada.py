"""OLT falsa por SSH para testar o programa sem tocar em OLT real.

estilo 'zte' atende os comandos da C600 (gpon_olt-) e da C300 (gpon-olt_);
'huawei' os da MA5800; 'fiberhome' só o login dentro da CLI.
"""

import re
import socket
import threading
import time

import paramiko

_CHAVES = {}

LEGADO = {  # o que a C300 do provedor aceita
    'kex': ['diffie-hellman-group1-sha1'],
    'ciphers': ['aes128-cbc'],
    'macs': ['hmac-sha1'],
}


def _desligar_tudo_menos(permitidos):
    t = paramiko.Transport
    return {
        'kex': [k for k in t._preferred_kex if k not in permitidos['kex']],
        'ciphers': [c for c in t._preferred_ciphers if c not in permitidos['ciphers']],
        'macs': [m for m in t._preferred_macs if m not in permitidos['macs']],
    }


class _Servidor(paramiko.ServerInterface):
    def __init__(self, usuario, senha):
        self.usuario, self.senha = usuario, senha
        self.evento = threading.Event()

    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL if (username, password) == (self.usuario, self.senha) else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return 'password'

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == 'session' else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_pty_request(self, *args):
        return True

    def check_channel_shell_request(self, channel):
        self.evento.set()
        return True


class OltSimulada:
    def __init__(self, estilo, usuario='op', senha='s1', senha_enable='e1', chave='rsa', legado=False):
        self.estilo = estilo
        self.usuario, self.senha, self.senha_enable = usuario, senha, senha_enable
        # Gerar chave leva segundos: a mesma é reaproveitada, menos quando o
        # teste pede uma nova (equipamento trocado no mesmo endereço).
        if chave == 'rsa-nova':
            self.chave = paramiko.RSAKey.generate(1024)
        else:
            if chave not in _CHAVES:
                _CHAVES[chave] = paramiko.DSSKey.generate(1024) if chave == 'dss' else paramiko.RSAKey.generate(1024)
            self.chave = _CHAVES[chave]
        self.legado = legado
        self.pedir_confirmacao_em = None
        self.pergunta_de_reinicio = None
        self.falhar_em = None
        self.offline = False
        self.reiniciada_em = 0
        # posição -> {'serial', 'vlan', 'nome'}; Huawei guarda o serial em hexadecimal
        if estilo == 'huawei':
            self.onus = {'0/1/8:69': {'serial': '4857544300A0B0C0', 'vlan': 4010, 'nome': 'cliente2'}}
            self.servicos = {4410: ('0/1/8:69', 4010), 4411: ('0/1/8:69', 4030), 4412: ('0/1/8:7', 4010)}
            self.uncfg = [('0/2/3', '5A5958458C8D8E8F', 'PX3321-T1')]
            self.onts_a_mais = 0
            self.placa_ocupada = False
        else:
            self.onus = {'1/2/1:5': {'serial': 'ZTEGC0000005', 'vlan': 201, 'nome': 'cliente1'},
                         '1/2/1:1': {'serial': 'ZTEGC0000001', 'vlan': 201, 'nome': 'cliente3'},
                         '1/2/2:3': {'serial': 'ZTEGC0000001', 'vlan': 202, 'nome': 'antiga', 'fora': True}}
            self.servicos = {}
            self.uncfg = [('1/2/1', 'FHTT0000A009', 'AN5506-01-A')]
            self.erros_na_pon = {}   # (pon, 'state' ou 'baseinfo') -> resposta de erro
        self.firmware = {'fabricante': 'ZTEG', 'modelo': 'F601V7.0', 'versao': 'V7.0.10P1N24'}
        self.respostas = []
        self.executadas = []      # linhas que a OLT recebeu com Enter
        self.algoritmos = None
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(5)
        self.porta = self.sock.getsockname()[1]
        threading.Thread(target=self._aceitar, daemon=True).start()

    def _aceitar(self):
        while True:
            try:
                cliente, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._atender, args=(cliente,), daemon=True).start()

    def _atender(self, cliente):
        t = paramiko.Transport(cliente, disabled_algorithms=_desligar_tudo_menos(LEGADO) if self.legado else None)
        t.add_server_key(self.chave)
        servidor = _Servidor(self.usuario, self.senha)
        try:
            t.start_server(server=servidor)
        except Exception:
            return
        canal = t.accept(20)
        if canal is None:
            return
        servidor.evento.wait(10)
        self.algoritmos = (t.remote_version, t.host_key_type, t.local_cipher, t.local_mac,
                           tuple(t.preferred_kex), tuple(t.preferred_keys))
        try:
            _Shell(self, canal).rodar()
        except Exception:
            pass
        finally:
            canal.close()
            t.close()

    def fora_do_ar(self):
        return self.offline or time.monotonic() - self.reiniciada_em < 1.5

    def fechar(self):
        self.sock.close()


class _Shell:
    def __init__(self, olt, canal):
        self.olt, self.canal = olt, canal
        self.privilegiado = False
        self.contexto = ''     # PON (ZTE: 1/2/1; Huawei: 0/1), ONU (1/2/1:5) ou vport (1/2/1:5)

    def prompt(self):
        if self.olt.estilo == 'zte':
            return 'ZXAN#' if self.privilegiado else 'ZXAN>'
        if self.olt.estilo == 'huawei':
            return 'MA5800-X15#' if self.privilegiado else 'MA5800-X15>'
        return 'Admin#' if self.privilegiado else 'User>'

    def escrever(self, texto):
        self.canal.send(texto.replace('\n', '\r\n'))

    def ler_tecla(self):
        dado = self.canal.recv(1)
        if not dado:
            raise EOFError
        return dado.decode()

    def ler_linha(self, eco=True):
        linha = ''
        while True:
            c = self.ler_tecla()
            if c in '\r\n':
                self.escrever('\n')
                return linha
            if c in '\b\x7f':
                linha = linha[:-1]
                continue
            linha += c
            if eco:
                self.canal.send(c)

    def paginar(self, paginas):
        for i, pagina in enumerate(paginas):
            self.escrever(pagina)
            if i < len(paginas) - 1:
                if self.olt.estilo == 'huawei':
                    aviso = "  ---- More ( Press 'Q' to break ) ----"
                    self.escrever(aviso)
                    self.ler_tecla()
                    self.canal.send(f'\x1b[{len(aviso)}D' + ' ' * len(aviso) + f'\x1b[{len(aviso)}D')
                else:
                    self.escrever('--More--')
                    self.ler_tecla()
                    self.canal.send('\b' * 8 + ' ' * 8 + '\b' * 8)

    def rodar(self):
        if self.olt.estilo == 'fiberhome':
            self.escrever('Login: ')
            usuario = self.ler_linha()
            self.escrever('Password: ')
            senha = self.ler_linha(eco=False)
            if (usuario, senha) != (self.olt.usuario, self.olt.senha):
                self.escrever('Login failed\n')
                return
        self.escrever('Welcome\n' + self.prompt())
        while True:
            linha = self.ler_linha().strip()
            self.olt.executadas.append(linha)
            if linha:
                if self.olt.estilo == 'huawei':
                    self.huawei(linha)
                else:
                    self.zte(linha)
            self.escrever(self.prompt())

    def fase(self, onu):
        return 'OffLine' if onu.get('fora') or self.olt.fora_do_ar() else 'working'

    def confirmar(self, pergunta):
        self.escrever(pergunta)
        resposta = self.ler_linha()
        self.olt.respostas.append(resposta)
        return resposta in ('y', 'yes')

    def comum(self, linha):
        """Login no modo privilegiado, falha forçada e confirmação inesperada."""
        if linha == 'enable':
            if self.olt.estilo == 'huawei':
                self.privilegiado = True
                return True
            self.escrever('Password: ')
            if self.ler_linha(eco=False) == self.olt.senha_enable:
                self.privilegiado = True
            else:
                self.escrever('% Bad password\n')
            return True
        if self.olt.pedir_confirmacao_em and linha.startswith(self.olt.pedir_confirmacao_em):
            self.confirmar('This operation will erase data. Continue? (y/n)[n]:')
            return True
        if self.olt.falhar_em and linha.startswith(self.olt.falhar_em):
            self.escrever('%Error 20205: The profile does not exist\n')
            return True
        return False

    # ---------- ZTE (C600 e C300) ----------

    def zte(self, linha):
        olt = self.olt
        if self.comum(linha):
            return
        if '99' in linha and linha.startswith(('interface', 'pon-onu-mng')):
            self.escrever('%Error 20203: Invalid input\n')
            return
        achado = re.fullmatch(r'interface gpon(?:_olt-|-olt_)(\S+)', linha)
        if achado:
            self.contexto = achado.group(1)
            return
        achado = re.fullmatch(r'(?:interface gpon(?:_onu-|-onu_)|pon-onu-mng gpon(?:_onu-|-onu_))(\S+)', linha)
        if achado:
            self.contexto = achado.group(1)
            return
        achado = re.fullmatch(r'interface vport-(\d+/\d+/\d+)\.(\d+):1', linha)
        if achado:
            self.contexto = f'{achado.group(1)}:{achado.group(2)}'
            return
        if linha in ('configure terminal', 'exit'):
            return
        if linha == 'reboot':
            pergunta = olt.pergunta_de_reinicio or 'Confirm to reboot the ONU? [yes/no]:'
            if self.confirmar(pergunta) and not olt.pergunta_de_reinicio:
                olt.reiniciada_em = time.monotonic()
            return
        achado = re.fullmatch(r'no onu (\d+)', linha)
        if achado:
            onu = olt.onus.pop(f'{self.contexto}:{achado.group(1)}', None)
            if onu:
                olt.uncfg.append((self.contexto, onu['serial'], 'F601'))
            return
        achado = re.fullmatch(r'onu (\d+) type \S+ sn (\S+)', linha)
        if achado:
            olt.onus[f'{self.contexto}:{achado.group(1)}'] = {'serial': achado.group(2), 'vlan': None, 'nome': ''}
            olt.uncfg = [u for u in olt.uncfg if u[1] != achado.group(2)]
            return
        achado = re.fullmatch(r'name (\S+)', linha)
        if achado and self.contexto in olt.onus:
            olt.onus[self.contexto]['nome'] = achado.group(1)
            return
        achado = re.fullmatch(r'service-port 1 (?:vport 1 )?user-vlan (\d+) vlan \d+', linha)
        if achado and self.contexto in olt.onus:
            olt.onus[self.contexto]['vlan'] = int(achado.group(1))
            return
        if re.match(r'(sn-bind|tcont|gemport|vlan port|service \S+ gemport|wan-ip|security-m)', linha):
            return
        achado = re.fullmatch(r'remote-unit update-and-reboot \S+ gpon_olt-\S+ \d+|cpe update-and-reboot \S+ gpon-olt_\S+ \d+', linha)
        if achado:
            if self.confirmar('The ONU will update and reboot. Continue? [yes/no]:'):
                olt.firmware['versao'] = 'V7.0.10P1N34'
                olt.reiniciada_em = time.monotonic()
            return
        self.zte_consulta(linha)

    def zte_consulta(self, linha):
        olt = self.olt
        if linha == 'show pon onu uncfg' and olt.legado:
            self.escrever('OltIndex            Model                SN                 PW\n' + '-' * 73 + '\n'
                          + ''.join(f'gpon-olt_{p}      {m}             {s}       N/A\n' for p, s, m in olt.uncfg))
            return
        if linha == 'show pon onu uncfg':
            self.paginar(['OltIndex            Model                SN                 PW\n' + '-' * 60 + '\n'
                          + ''.join(f'gpon_olt-1/3/{i}      F601                 ZTEGB{i:07d}       N/A\n' for i in range(1, 30)),
                          ''.join(f'gpon_olt-{p}      {m}          {s}       N/A\n' for p, s, m in olt.uncfg)])
            return
        if linha == 'show gpon onu uncfg':
            self.escrever('OnuIndex                 Sn                  State\n'
                          + ''.join(f'gpon-onu_{p}:{i}       {s}        unknown\n' for i, (p, s, _) in enumerate(olt.uncfg, 1)))
            return
        achado = re.fullmatch(r'show gpon onu by sn (\S+)', linha)
        if achado:
            chaves = [k for k, o in olt.onus.items() if o['serial'] == achado.group(1)]
            self.escrever('SearchResult\n-----\n' + ''.join(f'gpon_onu-{c}\n' for c in chaves) if chaves else '%Code 32310: No related information to show.\n')
            return
        achado = re.fullmatch(r'show gpon onu detail-info gpon(?:_onu-|-onu_)(\S+)', linha)
        if achado:
            onu = olt.onus.get(achado.group(1))
            if not onu:
                self.escrever('%Error 20201: The ONU does not exist.\n')
                return
            historico = ('  1   2026-09-01 10:00:00   2026-10-01 08:00:00   LOS\n' if onu.get('fora') else
                         '  1   2026-11-30 10:00:00   2026-11-30 12:00:00   DyingGasp\n'
                         '  2   2026-11-30 12:05:00   0000-00-00 00:00:00\n')
            self.escrever(f'  Type:                 F601\n  Phase state:          {self.fase(onu)}\n'
                          f'  Serial number:        {onu["serial"]}\n  ONU Distance:         1234m\n'
                          '  Authpass Time          OfflineTime             Cause\n' + historico)
            return
        achado = re.fullmatch(r'show gpon onu (state|baseinfo) gpon(?:_olt-|-olt_)(\S+)', linha)
        if achado:
            consulta, pon = achado.groups()
            da_pon = [(k, o) for k, o in olt.onus.items() if k.rsplit(':', 1)[0] == pon]
            if (pon, consulta) in olt.erros_na_pon:
                self.escrever(olt.erros_na_pon[(pon, consulta)] + '\n')
            elif pon.startswith('1/10/'):
                self.escrever(' ' * 20 + "^\n%Error 140303: Invalid input detected at '^' marker.\n")
            elif not da_pon:
                self.escrever('%Error 230285: No related information to show.\n')
            elif consulta == 'state':
                self.escrever('OnuIndex   Admin State  OMCC State  Phase State  Channel\n'
                              + ''.join(f'{k}   enable   enable   {self.fase(o)}   1(GPON)\n' for k, o in da_pon))
            else:
                self.escrever(''.join(f'gpon_onu-{k}    F601        sn      SN:{o["serial"]}         ready\n' for k, o in da_pon))
            return
        if linha == 'show card':
            self.escrever('Shelf Slot CfgType CardName     Port HardVer Status\n'
                          '---------------------------------------------------\n'
                          '1     2    GFGH    GFGH         3    V1.0.0  INSERVICE\n'
                          '1     10   SFUQ    SFUQ         1    V1.0.0  INSERVICE\n'
                          '1     11   SFUQ                 4            OFFLINE\n')
            return
        achado = re.fullmatch(r'show service-port interface (?:vport-(\S+)\.(\d+):1|gpon-olt_(\S+))', linha)
        if achado:
            if achado.group(3):
                onus = [(k, o) for k, o in olt.onus.items() if k.rsplit(':', 1)[0] == achado.group(3)]
            else:
                chave = f'{achado.group(1)}:{achado.group(2)}'
                onus = [(chave, olt.onus[chave])] if chave in olt.onus else []
            self.escrever('ServicePortID  VportName   UserVlan  BeginVid  EndVid  Status\n'
                          + ''.join(f'Interface gpon-onu_{k}\n1   vport   {o["vlan"]}   {o["vlan"]}   {o["vlan"]}   Active\n' for k, o in onus if o['vlan']))
            return
        if linha.startswith(('show running-config-interface', 'show running-config interface', 'show onu running config')):
            self.escrever(f'interface {linha.split()[-1]}\n  tcont 1 profile INTERNET\n  wan-ip 1 mode pppoe username fulano password segredo123\n')
            return
        if re.fullmatch(r'show (remote-unit|cpe) information gpon\S+ \d+', linha):
            f = olt.firmware
            self.escrever(f'RuVendorName : {f["fabricante"]}\nRuType       : {f["modelo"]}\nRegion 1\nVertag : {f["versao"]}\nActivated : Yes\n')
            return
        if re.fullmatch(r'show (remote-unit|cpe) update-status gpon\S+ \d+', linha):
            self.escrever('Status   : Success\nProgress : 100%\n')
            return
        if linha in ('dir /datadisk0/LR0/onuver/', 'dir onuver'):
            self.escrever('  1  -rw-  1048576  F601P1N34.bin\n')
            return
        if linha.startswith('show pon power attenuation'):
            self.escrever('           OLT                  ONU              Attenuation\n'
                          ' up      Rx :-21.5(dbm)      Tx:2.1(dbm)        23.6(dB)\n'
                          ' down    Tx :5.6(dbm)        Rx:-19.8(dbm)      25.4(dB)\n')
            return
        if linha.startswith(('show mac interface vport-', 'show mac gpon onu')):
            self.escrever('Mac address      Vlan   Type      Port\n0012.3456.789a   201    Dynamic   vport\n')
            return
        achado = re.fullmatch(r'show pon power (onu-rx|olt-rx) (gpon_olt-|gpon-olt_)(\S+)', linha)
        if achado and not (achado.group(1) == 'olt-rx' and achado.group(2) == 'gpon-olt_'):
            prefixo = 'gpon_onu-' if achado.group(2) == 'gpon_olt-' else 'gpon-onu_'
            self.escrever('Onu                  Rx power\n------------------------------------\n' + ''.join(
                f'{prefixo}{k}     {"N/A" if self.fase(o) != "working" else ("-21.500(dbm)" if achado.group(1) == "onu-rx" else "-29.100(dbm)")}\n'
                for k, o in olt.onus.items() if k.rsplit(':', 1)[0] == achado.group(3)))
            return
        achado = re.fullmatch(r'show interface (gpon_olt-|gpon-olt_)(\S+)', linha)
        if achado:
            self.escrever(f' {achado.group(1)}{achado.group(2)} is activate,line protocol is up.\n   Input rate :  3272321 Bps\n')
            return
        if re.fullmatch(r'show (optical-module-info gpon_olt-|interface optical-module-info gpon-olt_)\S+', linha):
            self.escrever('Optical Module State       : online\nLaser-Rate     : 25   (100Mb/s)      TxPower        : 5.433(dbm)\n')
            return
        if linha == 'show alarm current':
            self.escrever('An alarm 722456-(35124) ID 1 level 2 occurred at 23:39:37 11-30-2026 sent by ZXAN PFU-1/2/0\n'
                          '%GPON%   GPON alarm link olt dgi (rack 1 shelf 1 slot 2 port 2 onu 3)\n'
                          'An alarm 722468-(35136) ID 2 level 2 occurred at 22:07:55 11-29-2026 sent by ZXAN PFU-1/4/0\n'
                          '%PON%   XPON alarm Olt Rx Power Low (rack 1 shelf 1 slot 4 port 13 onu 54)\n')
            return
        if linha == 'show alarm pool':
            self.escrever('Alarm records:\n\nAlarm ID    : 17\nAlarm Level : major\nAlarm Time  : 09:17:50 11/24/2026 UTC\n'
                          'AlarmDesInfo: GPON alarm olt los: shelf 1 slot 2 olt 1 onu 0 level 0 Probable Ca\nuse: fiber cut\n\n'
                          'Alarm ID    : 18\nAlarm Time  : 10:00:00 11/25/2026 UTC\n'
                          'AlarmDesInfo: GPON alarm link olt losi: shelf 1 slot 3 olt 1 onu 4 level 1\n')
            return
        if linha == 'show onu-type gpon':
            self.escrever('ONU type: ZTE-F660  wan-ip 1 mode pppoe username fulano password segredo123\n')
            return
        self.escrever('%Error 20203: Invalid input\n')

    # ---------- Huawei ----------

    def huawei(self, linha):
        olt = self.olt
        if self.comum(linha):
            return
        if linha == 'config' or linha == 'quit':
            self.contexto = ''
            return
        achado = re.fullmatch(r'interface gpon (\d+/\d+)', linha)
        if achado:
            self.contexto = achado.group(1)
            return
        achado = re.fullmatch(r'ont reset (\d+) (\d+)', linha)
        if achado:
            pergunta = olt.pergunta_de_reinicio or 'Are you sure to reset the ONT(s)? (y/n)[n]:'
            if self.confirmar(pergunta) and not olt.pergunta_de_reinicio:
                olt.reiniciada_em = time.monotonic()
            return
        achado = re.fullmatch(r'ont delete (\d+) (\d+)', linha)
        if achado:
            chave = f'{self.contexto}/{achado.group(1)}:{achado.group(2)}'
            if any(p == chave for p, _ in olt.servicos.values()):
                self.escrever('  Failure: This configured object has some service virtual ports\n')
                return
            onu = olt.onus.pop(chave, None)
            self.escrever('  Number of ONTs that can be deleted: 1, success: 1\n' if onu else '  Failure: The ONT does not exist\n')
            return
        achado = re.fullmatch(r'undo service-port (\d+)', linha)
        if achado:
            olt.servicos.pop(int(achado.group(1)), None)
            return
        achado = re.fullmatch(r'ont add (\d+) (\d+) sn-auth (\S+) omci ont-lineprofile-id (\d+) ont-srvprofile-id \d+ desc "?([^"]*)"?', linha)
        if achado:
            olt.onus[f'{self.contexto}/{achado.group(1)}:{achado.group(2)}'] = {
                'serial': achado.group(3), 'vlan': int(achado.group(4)), 'nome': achado.group(5)}
            olt.uncfg = [u for u in olt.uncfg if u[1] != achado.group(3)]
            self.escrever('  Number of ONTs that can be added: 1, success: 1\n')
            return
        achado = re.fullmatch(r'service-port vlan (\d+) gpon (\S+) ont (\d+) gemport .*', linha)
        if achado:
            olt.servicos[max(olt.servicos, default=4409) + 1] = (f'{achado.group(2)}:{achado.group(3)}', int(achado.group(1)))
            return
        if re.match(r'ont (port native-vlan|ipconfig|internet-config|wan-config) ', linha):
            return
        self.huawei_consulta(linha)

    def huawei_consulta(self, linha):
        olt = self.olt
        if linha == 'display ont autofind all':
            self.escrever('{ <cr>|ontid<U><0,255> }:')
            self.ler_tecla()
            self.escrever('\n')
            blocos = [f'   Number              : {i}\n   F/S/P               : {p}\n   Ont SN              : {s} (x)\n'
                      f'   Ont EquipmentID     : {m}\n   ------------------------------------------------\n'
                      for i, (p, s, m) in enumerate(olt.uncfg, 1)]
            self.paginar([' Number : 0\n F/S/P : 0/1/0\n Ont SN : 48575443ABCD1234 (HWTC-ABCD1234)\n Ont EquipmentID : EG8145V5\n'
                          '   ------------------------------------------------\n', ''.join(blocos)])
            return
        achado = re.fullmatch(r'display ont info (\d+) (\d+) (\d+) (\d+)', linha)
        if achado:
            a, b, c, n = achado.groups()
            onu = olt.onus.get(f'{a}/{b}/{c}:{n}')
            if not onu:
                self.escrever('  Failure: The ONT does not exist\n')
                return
            self.escrever(f'  F/S/P                   : {a}/{b}/{c}\n  ONT-ID                  : {n}\n'
                          f'  Run state               : {"offline" if olt.fora_do_ar() else "online"}\n'
                          f'  SN                      : {onu["serial"]} (x)\n  Description             : {onu["nome"]}\n'
                          '  ONT distance(m)         : 2345\n  Last down cause         : dying-gasp\n'
                          '  Last up time            : 2026-11-30 12:05:00+08:00\n  Last down time          : 2026-11-30 12:00:00+08:00\n')
            return
        achado = re.fullmatch(r'display ont info by-sn (\S+)', linha)
        if achado:
            chaves = [k for k, o in olt.onus.items() if o['serial'] == achado.group(1)]
            if chaves:
                fsp, n = chaves[0].split(':')
                self.escrever(f'  F/S/P                   : {fsp}\n  ONT-ID                  : {n}\n')
            else:
                self.escrever('  Failure: The required ONT does not exist\n')
            return
        if linha == 'display board 0':
            self.escrever('{ <cr>||<K> }:')
            self.ler_tecla()
            self.escrever('\n  SlotID  BoardName  Status          SubType0 SubType1    Online/Offline\n  0     \n'
                          '  1       H901GPUF   Normal                           \n  2       H902GPUF   Normal                           \n'
                          '  5       H901GPUF   Auto_find                        \n  8       H901MPLA   Active_normal                    \n'
                          '  9       H901MPLA   Standby_normal  CKUB             \n  18      H901PILA   Normal                           \n')
            return
        achado = re.fullmatch(r'display board 0/(\d+)', linha)
        if achado:
            self.escrever('  Board Status        : Normal\n' + (
                '  Main Board: H901PILA\n  DC Under-voltage  Status : Normal\n' if achado.group(1) == '18' else
                '    Port   Port   min-distance   max-distance   Optical-module\n    0     GPON        0              20             Online\n'))
            return
        achado = re.fullmatch(r'display ont info summary (\d+/\d+)', linha)
        if achado:
            onts = [(*k.split(':'), o) for k, o in olt.onus.items() if k.startswith(achado.group(1) + '/')]
            if olt.placa_ocupada:
                self.escrever('  Failure: System is busy\n')
                return
            if not onts:
                self.escrever('  Failure: The ONT does not exist\n')
                return
            for pon in sorted({pon for pon, _, _ in onts}):
                da_pon = [(n, o) for p, n, o in onts if p == pon]
                self.escrever(
                    f'  In port {pon}, the total of ONTs are: {len(da_pon) + olt.onts_a_mais}, online: 0\n'
                    '  ONT  Run     Last                Last                Last\n  ID   State   UpTime  DownTime  DownCause\n'
                    + ''.join(f'  {n}    offline {o["queda"]}  {o["queda"]} dying-gasp\n' if 'queda' in o else
                              f'  {n}    online  2026-11-30 12:05:00 2026-11-30 12:00:00 dying-gasp\n' for n, o in da_pon)
                    + '  ONT        SN        Type          Distance Rx/Tx power  Description\n'
                    + ''.join(f'  {n}  {o["serial"]} EG8041X7-10  2131  -18.41/2.04  {o["nome"]}\n' for n, o in da_pon))
            return
        achado = re.fullmatch(r'display ont info summary (\S+)', linha)
        if achado:
            da_porta = [(int(k.split(':')[1]), o) for k, o in olt.onus.items() if k.split(':')[0] == achado.group(1)]
            estado = 'offline' if olt.fora_do_ar() else 'online'
            self.escrever('  ONT  Run     Last                Last                Last\n  ID   State   UpTime  DownTime  DownCause\n'
                          + ''.join(f'  {n}    offline {o["queda"]}  {o["queda"]} dying-gasp\n' if 'queda' in o else
                                    f'  {n}    {estado}  2026-11-30 12:05:00 2026-11-30 12:00:00 dying-gasp\n' for n, o in da_porta)
                          + '  ONT        SN        Type          Distance Rx/Tx power  Description\n'
                          + ''.join(f'  {n}  {o["serial"]} EG8041X7-10  2131  -18.41/2.04  {o["nome"]}\n' for n, o in da_porta))
            return
        if linha == 'display alarm active all' and not self.contexto:
            self.escrever('  ALARM 462085 FAULT MINOR 0x2e11a00b SERVICE QUALITY 2026-12-01 09:28:57+08:00\n'
                          '  ALARM NAME  : The dying-gasp of GPON ONTi (DGi) is generated\n'
                          '  PARAMETERS  : FrameID: 0, SlotID: 1, PortID: 8, ONT ID: 69, Equipment ID: PX3321-T1\n  --- END\n')
            return
        achado = re.fullmatch(r'display ont optical-info (\d+) all', linha)
        if achado and self.contexto:
            self.escrever('  ONT  Rx power    Tx power    OLT Rx ONT  Temperature\n'
                          + ''.join(f'   {k.split(":")[1]}  -19.32      2.29        -24.56      66\n' for k in olt.onus
                                    if k.split(':')[0] == f'{self.contexto}/{achado.group(1)}'))
            return
        if re.fullmatch(r'display port state \d+', linha) and self.contexto:
            self.escrever('  Port state                   Online\n  Last down cause              LOS\n'
                          '  Last down time               2026-11-09 14:51:23+08:00\n  TX power(dBm)                5.60\n')
            return
        achado = re.fullmatch(r'display service-port port (\S+?)(?: ont (\d+))?', linha)
        if achado:
            linhas = ['   INDEX VLAN VLAN     PORT F/ S/ P VPI  VCI   FLOW  FLOW       RX   TX   STATE']
            for indice, (posicao, vlan) in sorted(olt.servicos.items()):
                fsp, n = posicao.split(':')
                if fsp == achado.group(1) and (achado.group(2) is None or n == achado.group(2)):
                    a, b, c = fsp.split('/')
                    linhas.append(f'    {indice} {vlan} common   gpon {a}/{b} /{c}  {n}   1     vlan  {vlan}       -    -    up')
            self.escrever('\n'.join(linhas) + '\n')
            return
        if linha.startswith('display current-configuration ont'):
            self.escrever(' ont ipconfig 8 69 pppoe user-account username fulano password segredo123\n')
            return
        if re.fullmatch(r'display ont version \d+ \d+ \d+ \d+', linha):
            self.escrever('  Vendor-ID               : HWTC\n  Equipment-ID            : EG8041X7-10\n  Main Software Version   : V5R020C10S115\n')
            return
        if re.fullmatch(r'display ont optical-info \d+ \d+', linha) and self.contexto:
            self.escrever('  Rx optical power(dBm)                  : -20.15\n  Tx optical power(dBm)                  : 2.31\n'
                          '  OLT Rx ONT optical power(dBm)          : -22.40\n')
            return
        self.escrever('  % Unknown command, the error locates at \'^\'\n')
