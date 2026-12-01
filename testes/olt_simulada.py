"""OLT falsa por SSH para testar o programa local sem tocar em OLT real."""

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
    """estilo: 'zte', 'huawei' ou 'fiberhome'."""

    def __init__(self, estilo, usuario='op', senha='s1', senha_enable='e1', chave='rsa', legado=False,
                 pedir_confirmacao_em=None):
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
        self.pedir_confirmacao_em = pedir_confirmacao_em
        self.pergunta_de_reinicio = None
        self.onus = {'1/2/1:5': 'ZTEGC0000005'}
        self.uncfg = []
        self.falhar_em = None
        self.respostas = []
        self.reiniciada_em = 0
        self.offline = False
        self.executadas = []      # linhas que a OLT recebeu com Enter
        self.ajudas = []          # linhas em que a OLT recebeu "?"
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

    def fechar(self):
        self.sock.close()


class _Shell:
    def __init__(self, olt, canal):
        self.olt, self.canal = olt, canal
        self.privilegiado = False
        self.pasta = ''
        self.ctx_pon = ''

    def prompt(self):
        if self.olt.estilo == 'zte':
            return 'ZXAN#' if self.privilegiado else 'ZXAN>'
        if self.olt.estilo == 'huawei':
            return 'MA5800-X15#' if self.privilegiado else 'MA5800-X15>'
        base = 'Admin' if self.privilegiado else 'User'
        return f'{base}\\{self.pasta}#' if self.pasta else (base + ('#' if self.privilegiado else '>'))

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
                if linha:
                    linha = linha[:-1]
                    if eco:
                        self.canal.send('\b \b')
                else:
                    self.canal.send('\x07')
                continue
            if c == '?' and eco:
                self.olt.ajudas.append(linha)
                if linha.startswith('ont'):
                    self.escrever(f'?\n  ontid  ONT ID\n{{ <cr>|ontid<U><0,255> }}:')
                    continue
                self.escrever(f'?\n  pon    PON information\n  gpon   GPON information\n  version  Version\n{self.prompt()}{linha}')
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
            self.executar(linha)
            self.escrever(self.prompt())

    def executar(self, linha):
        if not linha:
            return
        if linha == 'enable':
            if self.olt.estilo == 'huawei':
                self.privilegiado = True
                return
            self.escrever('Password: ')
            if self.ler_linha(eco=False) == self.olt.senha_enable:
                self.privilegiado = True
            else:
                self.escrever('% Bad password\n')
            return
        if linha == self.olt.pedir_confirmacao_em:
            self.escrever('This operation will take a long time. Continue? (y/n)[n]:')
            resposta = self.ler_tecla()
            self.olt.executadas.append(f'RESPOSTA:{resposta}')
            return
        if linha == 'reboot' or re.fullmatch(r'ont reset \d+ \d+', linha):
            pergunta = self.olt.pergunta_de_reinicio or (
                'Confirm to reboot the ONU? [yes/no]:' if self.olt.estilo == 'zte' else 'Are you sure to reset the ONT(s)? (y/n)[n]:')
            self.escrever(pergunta)
            resposta = self.ler_linha()
            self.olt.respostas.append(resposta)
            if resposta in ('yes', 'y') and not self.olt.pergunta_de_reinicio:
                self.olt.reiniciada_em = time.monotonic()
            return
        if self.olt.falhar_em and linha.startswith(self.olt.falhar_em):
            self.escrever('%Error 20205: The profile does not exist\n')
            return
        achado = re.fullmatch(r'interface gpon[_-]olt[-_](\S+)', linha)
        if achado:
            if '99' in linha:
                self.escrever('%Error 20203: Invalid input\n')
                return
            self.ctx_pon = achado.group(1)
            return
        achado = re.fullmatch(r'no onu (\d+)', linha)
        if achado:
            serial = self.olt.onus.pop(f'{self.ctx_pon}:{achado.group(1)}', None)
            if serial:
                self.olt.uncfg.append(serial)
            return
        achado = re.fullmatch(r'onu (\d+) type \S+ sn (\S+)', linha)
        if achado:
            self.olt.onus[f'{self.ctx_pon}:{achado.group(1)}'] = achado.group(2)
            if achado.group(2) in self.olt.uncfg:
                self.olt.uncfg.remove(achado.group(2))
            return
        if re.match(r'(name|sn-bind|tcont|gemport|service-port|vlan port|service \d|exit$)', linha):
            return
        achado = re.fullmatch(r'show gpon onu by sn (\S+)', linha)
        if achado:
            chaves = [k for k, s in self.olt.onus.items() if s == achado.group(1)]
            self.escrever(f'SearchResult\n-----\ngpon_onu-{chaves[0]}\n' if chaves else '%Code 32310: No related information to show.\n')
            return
        if linha.startswith('show running-config-interface'):
            self.escrever(f'interface {linha.split()[-1]}\n  tcont 1 profile INTERNET\n')
            return
        if linha.startswith('show gpon onu detail-info') and self.olt.estilo == 'zte':
            chave = re.search(r'(\d+/\d+/\d+:\d+)', linha).group(1)
            if chave not in self.olt.onus:
                self.escrever('%Error 20201: The ONU does not exist.\n')
                return
            fora = (time.monotonic() - self.olt.reiniciada_em < 8) or self.olt.offline
            self.escrever(f'  Type:                 F601\n  Phase state:          {"OffLine" if fora else "working"}\n'
                          f'  Serial number:        {self.olt.onus[chave]}\n')
            return
        if linha.startswith('display ont info 0 1 8 '):
            fora = (time.monotonic() - self.olt.reiniciada_em < 8) or self.olt.offline
            if False:
                pass
            else:
                self.escrever(f'  Run state               : {"offline" if fora else "online"}\n'
                              f'  SN                      : 4857544300A0B0C0 (HWTC-00A0B0C0)\n')
            return
        if linha in ('configure terminal', 'config') or linha.startswith(('interface gpon', 'interface vport', 'pon-onu-mng ')):
            if '99' in linha:
                self.escrever('%Error 20203: Invalid input\n')
            return
        if linha.startswith('cd '):
            destino = linha[3:]
            self.pasta = '' if destino == '..' else destino
            return
        if linha in ('show pon onu uncfg', 'show gpon onu uncfg'):
            self.paginar(['OnuIndex   Sn   State\n' + ''.join(f'gpon-onu_1/2/1:{i}  ZTEGC{i:07d}  unknown\n' for i in range(1, 30)),
                          ''.join(f'gpon-onu_1/3/1:{i}  FHTT{i:08d}  unknown\n' for i in range(1, 10))
                          + ''.join(f'gpon_olt-1/2/1   {s}   unknown\n' for s in self.olt.uncfg)])
            return
        if linha == 'display ont autofind all':
            self.escrever('{ <cr>|ontid<U><0,255> }:')
            self.ler_tecla()
            self.escrever('\n')
            self.paginar([' Number : 1\n F/S/P : 0/1/0\n Ont SN : 48575443ABCD1234 (HWTC-ABCD1234)\n Ont EquipmentID : EG8145V5\n',
                          ' Number : 2\n F/S/P : 0/2/3\n Ont SN : 5A5958458C8D8E8F (ZYXE-8C8D8E8F)\n Ont EquipmentID : PX3321-T1\n'])
            return
        if linha == 'show onu-type gpon':
            self.escrever('ONU type: ZTE-F660  wan-ip 1 mode pppoe username fulano password segredo123\n')
            return
        if linha == 'show version':
            self.escrever('AN5516-06 RP1000 version\n')
            return
        self.escrever('%Error 20203: Invalid input\n')
