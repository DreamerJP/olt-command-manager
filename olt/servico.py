"""O que a janela pede ao programa. Cada ação confere a ONU antes de alterar,
passa toda linha pela trava e registra o que mudou.

As ações que alteram recebem executar=False para só devolver as linhas que
seriam enviadas, sem conectar, salvo se parte delas só existe na OLT; com
executar=True conferem e enviam. O acompanhamento depois do envio
(ONU voltar, firmware terminar) é uma função à parte, que pode ser encerrada.
As leituras longas recebem parar, consultado entre uma consulta e outra.
"""

import datetime
import math
import re
import socket
import string
import subprocess
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from . import leituras
from .acesso import (CAMINHO_PADRAO, ERROS_DE_CONEXAO, ErroDoProvedor, abrir_sessao, carregar_provedor,
                     senha_guardada)
from .alteracoes import (PERGUNTA_DE_ATUALIZACAO, PERGUNTA_DE_REINICIO, PERGUNTA_DE_REMOCAO, classificar_roteiro,
                         consulta_de_arquivos_de_firmware, consulta_de_atualizacao,
                         consulta_de_estado, consulta_de_firmware, consulta_de_nao_autorizadas, consulta_de_servicos,
                         consulta_por_serial, consultas_de_configuracao, indices_de_servico, ler_estado, ler_firmware,
                         linha_de_atualizacao, mesmo_serial, posicoes_do_serial, roteiro_de_autorizacao, roteiro_de_reinicio,
                         roteiro_de_remocao, separar_posicao, serial_em_hex, serial_em_texto)
from .familias import FAMILIAS

FAMILIAS_COM_ACOES = ('zte-c600', 'zte-c300', 'huawei-ma5800')
CAMPOS_AUTOMATICOS = {'pon', 'numero', 'serial', 'tipo', 'vlan', 'frame', 'placa', 'porta'}
LIMITE_DO_LOTE = 10
ONUS_PARA_VLAN = 10
LIMITE_DA_PLACA_S = 300
INTERVALO_S = 15
ESPERA_MAXIMA_S = 300
INTERVALO_FIRMWARE_S = 20
ESPERA_FIRMWARE_S = 900
POR_PAGINA = 50
FORMATO_DO_REGISTRO = '%d/%m/%Y %H:%M:%S'


class ErroDaAcao(Exception):
    pass


class Cancelado(Exception):
    pass


def _nada(_texto):
    pass


def _nunca():
    return False


def _posicao_texto(posicao):
    a, b, c, numero = posicao
    return f'{a}/{b}/{c}:{numero}'


def _sem_registro(motivo):
    return f' Também não foi anotado no registro ({motivo}).' if motivo else ''


def _pon(texto):
    achado = re.fullmatch(r'(\d{1,2})[/-](\d{1,2})[/-](\d{1,2})', texto.strip())
    if not achado:
        raise ErroDaAcao(f'PON inválida: {texto!r}')
    return tuple(int(x) for x in achado.groups())


def _dia(texto, fim=False):
    if not texto:
        return None
    dia = datetime.datetime.strptime(texto, '%Y-%m-%d')
    return dia + datetime.timedelta(days=1) if fim else dia


def campos_do_perfil(perfil):
    """Campos que a pessoa preenche: os do perfil que o programa não descobre sozinho."""
    nomes = {nome for linha in perfil['linhas'] for _, nome, _, _ in string.Formatter().parse(linha) if nome}
    return sorted(nomes - CAMPOS_AUTOMATICOS)


def regra_da_onu(regras, nome_olt, modelo, serial):
    """Primeira regra da OLT cujo modelo aparece no modelo lido ou cujo fabricante
    abre o serial; sem nenhuma, a regra "*" da OLT."""
    modelo, serial = (modelo or '').lower(), serial_em_texto(serial or '').lower()
    da_olt = [r for r in regras if r.get('olt') == nome_olt]
    for regra in da_olt:
        procurado, fabricante = regra.get('modelo', '').lower(), regra.get('fabricante', '').lower()
        if (procurado and procurado != '*' and procurado in modelo) or (fabricante and serial.startswith(fabricante)):
            return regra
    return next((r for r in da_olt if r.get('modelo') == '*'), None)


def solucao_de_repetidas(copias):
    """A cópia online é a ONU de verdade; as outras são restos e vêm marcadas para
    remover. Sem cópia online, ou com mais de uma, nada é marcado."""
    online = [c for c in copias if c['estado'].lower() in ('working', 'online')]
    if len(online) == 1:
        return 'uma online', [{**c, 'remover': c is not online[0]} for c in copias]
    situacao = 'nenhuma online' if not online else 'mais de uma online'
    return situacao, [{**c, 'remover': False} for c in copias]


class Servico:
    def __init__(self, caminho=CAMINHO_PADRAO):
        self.caminho = Path(caminho)
        self.pasta = self.caminho.parent
        self.hosts = self.pasta / 'hosts-conhecidos'

    # ---------- base ----------

    def _provedor(self):
        return carregar_provedor(self.caminho)

    def _olt(self, nome):
        olt = next((o for o in self._provedor()['olts'] if o['nome'] == nome), None)
        if not olt:
            raise ErroDoProvedor(f'a OLT "{nome}" não está no arquivo do provedor')
        if olt['familia'] not in FAMILIAS_COM_ACOES:
            raise ErroDaAcao(f'{FAMILIAS[olt["familia"]]["descricao"]}: modelo ainda não suportado')
        return olt

    def _sessao(self, olt, **senhas):
        return abrir_sessao(olt, self.hosts, **senhas)

    def _consulta(self, olt, observador=None):
        return abrir_sessao(olt, self.hosts, so_consulta=True, observador=observador)

    @staticmethod
    def _ler(sessao, linha):
        return sessao.executar(linha)

    def _registrar(self, olt, acao, texto):
        agora = datetime.datetime.now()
        pasta = self.pasta / 'registro'
        pasta.mkdir(parents=True, exist_ok=True)
        with (pasta / f'{agora:%Y-%m}.txt').open('a', encoding='utf-8') as registro:
            registro.write(f'\n===== {agora:{FORMATO_DO_REGISTRO}} | {olt["nome"]} | {acao}\n{texto.rstrip()}\n')

    def _anotar(self, olt, acao, texto):
        """Registro do que a OLT já executou: o arquivo falhar não desfaz a ação, então
        vira o motivo devolvido à tela em vez de erro."""
        try:
            self._registrar(olt, acao, texto)
            return ''
        except OSError as erro:
            return str(erro)

    def _em_todas(self, funcao, parar=_nunca):
        """Roda funcao(olt) em todas as OLTs com ações e senha guardada, ao mesmo tempo.
        Com parar, deixa de esperar as que faltam; o que já foi pedido termina sozinho."""
        olts = [o for o in self._provedor()['olts']
                if o['familia'] in FAMILIAS_COM_ACOES and senha_guardada(o) is not None]
        resultados, falhas = [], []
        grupo = ThreadPoolExecutor(max_workers=len(olts) or 1)
        pendentes = {grupo.submit(funcao, o): o for o in olts}
        try:
            while pendentes:
                prontos, _ = wait(pendentes, timeout=0.3, return_when=FIRST_COMPLETED)
                if parar():
                    raise Cancelado
                for futuro in prontos:
                    olt = pendentes.pop(futuro)
                    try:
                        resultados += futuro.result()
                    except (*ERROS_DE_CONEXAO, ErroDaAcao) as erro:
                        falhas.append({'olt': olt['nome'], 'erro': str(erro)})
        finally:
            grupo.shutdown(wait=False, cancel_futures=True)
        ordem = [o['nome'] for o in olts]
        resultados.sort(key=lambda r: ordem.index(r['olt']))
        return resultados, falhas

    def _conferir_onu(self, sessao, olt, posicao, serial):
        estado = ler_estado(olt['familia'], self._ler(sessao, consulta_de_estado(olt['familia'], posicao)))
        if not estado['serial']:
            raise ErroDaAcao(f'não há ONU em {_posicao_texto(posicao)}')
        if not mesmo_serial(estado['serial'], serial):
            raise ErroDaAcao(f'a ONU em {_posicao_texto(posicao)} é {serial_em_texto(estado["serial"])}, '
                             f'não {serial_em_texto(serial)}')
        return estado

    # ---------- OLTs e senhas ----------

    def olts(self):
        return [{'nome': o['nome'], 'familia': o['familia'], 'descricao': FAMILIAS[o['familia']]['descricao'],
                 'ip': o['ip'], 'senha_guardada': senha_guardada(o) is not None,
                 'tem_acoes': o['familia'] in FAMILIAS_COM_ACOES}
                for o in self._provedor()['olts']]

    def alcance(self):
        """Se cada OLT com ações responde, sem entrar nela. Ping primeiro: abrir a porta
        de acesso a cada minuto deixaria uma conexão incompleta no registro da OLT."""
        def testar(olt):
            ping = subprocess.run(['ping', '-n', '1', '-w', '1500', olt['ip']], capture_output=True, text=True,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            # O ping do Windows sai com 0 até em "host inacessível"; só a resposta tem TTL.
            if 'TTL=' in ping.stdout.upper():
                return True
            try:
                socket.create_connection((olt['ip'], olt['porta']), timeout=3).close()
                return True
            except OSError:
                return False
        olts = [o for o in self._provedor()['olts'] if o['familia'] in FAMILIAS_COM_ACOES]
        with ThreadPoolExecutor(max_workers=len(olts) or 1) as grupo:
            return dict(zip([o['nome'] for o in olts], grupo.map(testar, olts)))

    def guardar_senha(self, nome, senha, senha_privilegiada=None):
        olt = next((o for o in self._provedor()['olts'] if o['nome'] == nome), None)
        if not olt:
            raise ErroDoProvedor(f'a OLT "{nome}" não está no arquivo do provedor')
        with self._sessao(olt, senha=senha, senha_privilegiada=senha_privilegiada or None):
            pass

    # ---------- leitura ----------

    def esperando(self, parar=_nunca):
        """ONUs esperando autorização em todas as OLTs."""
        def ler(olt):
            with self._consulta(olt) as sessao:
                saida = self._ler(sessao, consulta_de_nao_autorizadas(olt['familia']))
            itens = leituras.onus_esperando(olt['familia'], saida)
            if olt['familia'].startswith('zte') and len(itens) != len(leituras.linhas_da_tabela(saida)):
                raise ErroDaAcao('lista de ONUs esperando em formato não reconhecido; nada desta OLT foi mostrado')
            return [{'olt': olt['nome'], 'familia': olt['familia'], **item,
                     'serial': serial_em_texto(item['serial'])}
                    for item in itens]
        onus, falhas = self._em_todas(ler, parar)
        return {'onus': onus, 'falhas': falhas}

    def buscar(self, serial, parar=_nunca):
        """Todas as posições do serial, em todas as OLTs, com estado e última queda;
        as cópias que sobram vêm marcadas para remover."""
        texto = serial_em_texto(serial)
        if len(texto) != 12:
            raise ErroDaAcao('serial deve ter 12 caracteres (ou 16 em hexadecimal)')

        def ler(olt):
            familia = olt['familia']
            procurado = serial_em_hex(texto) if familia == 'huawei-ma5800' else texto
            copias = []
            with self._consulta(olt) as sessao:
                for posicao in posicoes_do_serial(familia, self._ler(sessao, consulta_por_serial(familia, procurado))):
                    detalhes = self._ler(sessao, consulta_de_estado(familia, separar_posicao(posicao)))
                    quedas = leituras.quedas_zte(detalhes) if familia.startswith('zte') else leituras.quedas_huawei(detalhes)
                    copias.append({'olt': olt['nome'], 'posicao': posicao, 'serial': texto,
                                   'estado': ler_estado(familia, detalhes)['estado'],
                                   'ultima_queda': max((q['saiu'] for q in quedas if q['saiu']), default='')})
            return copias
        achadas, falhas = self._em_todas(ler, parar)
        return {'achadas': solucao_de_repetidas(achadas)[1], 'falhas': falhas}

    def onu(self, nome, posicao_texto):
        """Tudo o que a OLT sabe da ONU: estado, aparelho, sinal, quedas, MACs e configuração."""
        olt = self._olt(nome)
        familia = olt['familia']
        posicao = separar_posicao(posicao_texto)
        posicao_texto = _posicao_texto(posicao)
        a, b, c, numero = posicao
        with self._consulta(olt) as sessao:
            detalhes = self._ler(sessao, consulta_de_estado(familia, posicao))
            estado = ler_estado(familia, detalhes)
            if not estado['serial']:
                raise ErroDaAcao(f'não há ONU em {posicao_texto}')
            dados = {'olt': nome, 'familia': familia, 'posicao': posicao_texto, 'serial': serial_em_texto(estado['serial']),
                     'estado': estado['estado'], 'online': estado['online'], 'tipo_gravado': estado['modelo'],
                     'distancia_m': leituras.distancia(familia, detalhes)}
            configuracao = [self._ler(sessao, linha) for linha in consultas_de_configuracao(familia, posicao)]
            if familia.startswith('zte'):
                firmware = ler_firmware(self._ler(sessao, consulta_de_firmware(familia, posicao)))
                pon_onu = f'gpon_onu-{a}/{b}/{c}:{numero}' if familia == 'zte-c600' else f'gpon-onu_{a}/{b}/{c}:{numero}'
                sinal = leituras.sinal_zte(self._ler(sessao, f'show pon power attenuation {pon_onu}'))
                consulta_mac = (f'show mac interface vport-{a}/{b}/{c}.{numero}:1' if familia == 'zte-c600'
                                else f'show mac gpon onu {pon_onu}')
                dados.update(aparelho=f'{firmware["fabricante"]} {firmware["modelo"]}'.strip(), modelo=firmware['modelo'],
                             firmware=firmware['versao'], sinal=sinal, quedas=leituras.quedas_zte(detalhes),
                             macs=leituras.macs(self._ler(sessao, consulta_mac)), nome='')
            else:
                versao = self._ler(sessao, f'display ont version {a} {b} {c} {numero}')
                sessao.navegar('config')
                sessao.navegar(f'interface gpon {a}/{b}')
                sinal = leituras.sinal_huawei(self._ler(sessao, f'display ont optical-info {c} {numero}'))
                modelo = leituras.campo(versao, 'Equipment-ID')
                dados.update(aparelho=f'{leituras.campo(versao, "Vendor-ID")} {modelo}'.strip(), modelo=modelo,
                             firmware=leituras.campo(versao, 'Main Software Version'), sinal=sinal,
                             quedas=leituras.quedas_huawei(detalhes), macs=[],
                             nome=leituras.campo(detalhes, 'Description'))
        dados['configuracao'] = '\n'.join(configuracao).strip()
        dados['fora_desde'] = '' if dados['online'] else next((q['saiu'] for q in dados['quedas'] if q['saiu']), '')
        regra = self._regra_de_firmware(olt, dados['modelo'])
        dados['firmware_cadastrado'] = regra.get('versao', '') if regra else ''
        dados['pode_atualizar'] = (familia.startswith('zte') and bool(regra)
                                   and regra.get('versao', '').lower() != dados['firmware'].lower())
        return dados

    def pon(self, nome, pon_texto, avisar=_nada, parar=_nunca):
        """Porta PON: estado e potência de saída, ONUs com estado e sinal, e os alarmes ativos dela."""
        olt = self._olt(nome)
        familia = olt['familia']
        a, b, c = _pon(pon_texto)
        pon_texto = f'{a}/{b}/{c}'
        total = {'zte-c600': 8, 'zte-c300': 7}.get(familia, 4)
        etapas = iter(range(1, total + 1))

        def ler(sessao, assunto, linha):
            if parar():
                raise Cancelado
            avisar({'texto': assunto, 'atual': next(etapas), 'total': total})
            return self._ler(sessao, linha)

        with self._consulta(olt) as sessao:
            if familia.startswith('zte'):
                interface = f'gpon_olt-{pon_texto}' if familia == 'zte-c600' else f'gpon-olt_{pon_texto}'
                estados = leituras.estados_da_pon(
                    ler(sessao, 'estado das ONUs', leituras.consulta_de_estados(familia, pon_texto)))
                base = ler(sessao, 'seriais', leituras.consulta_de_onus(familia, pon_texto))
                onu_rx = leituras.potencias_por_onu(ler(sessao, 'sinal nas ONUs', f'show pon power onu-rx {interface}'))
                # A C300 não tem a potência recebida pela OLT da PON inteira.
                olt_rx = (leituras.potencias_por_onu(ler(sessao, 'sinal na OLT', f'show pon power olt-rx {interface}'))
                          if familia == 'zte-c600' else {})
                modulo = (f'show optical-module-info {interface}' if familia == 'zte-c600'
                          else f'show interface optical-module-info {interface}')
                porta = leituras.porta_zte(ler(sessao, 'estado da porta', f'show interface {interface}'),
                                           ler(sessao, 'potência da porta', modulo))
                if familia == 'zte-c600':
                    alarmes = leituras.alarmes_c600(ler(sessao, 'alarmes da OLT', 'show alarm current'), pon_texto)
                else:
                    alarmes = leituras.alarmes_c300(ler(sessao, 'alarmes da OLT', 'show alarm pool'), pon_texto)
                modelos = leituras.modelos_da_pon(base)
                onus = [{'posicao': posicao, 'numero': int(posicao.rsplit(':', 1)[1]), 'serial': serial,
                         'modelo': modelos.get(posicao, ''), 'estado': estados.get(posicao, ''),
                         'online': estados.get(posicao, '').lower() == 'working',
                         'onu_rx': onu_rx.get(posicao), 'olt_rx': olt_rx.get(posicao), 'nome': '', 'ultima_queda': ''}
                        for posicao, serial in leituras.onus_da_pon(base)]
                if parar():
                    raise Cancelado
                avisar({'texto': 'última queda das desligadas', 'atual': next(etapas), 'total': total})
                for onu in onus:
                    if not onu['online']:
                        if parar():
                            raise Cancelado
                        onu['ultima_queda'] = self._ultima_queda(sessao, familia, onu['posicao'])
            else:
                # Alarmes antes de entrar na interface: dentro dela a consulta não existe.
                alarmes = leituras.alarmes_huawei(ler(sessao, 'alarmes da OLT', 'display alarm active all'), pon_texto)
                resumo = leituras.resumo_huawei(ler(sessao, 'ONUs da porta', f'display ont info summary {pon_texto}'))
                sessao.navegar('config')
                sessao.navegar(f'interface gpon {a}/{b}')
                olt_rx = leituras.optica_huawei(ler(sessao, 'sinal na OLT', f'display ont optical-info {c} all'))
                porta = leituras.porta_huawei(ler(sessao, 'estado da porta', f'display port state {c}'))
                onus = [{'posicao': f'{pon_texto}:{numero}', 'numero': numero,
                         'serial': serial_em_texto(dados.get('serial', '')), 'modelo': dados.get('modelo', ''),
                         'estado': dados.get('estado', ''), 'online': dados.get('online', False),
                         'onu_rx': dados.get('onu_rx'), 'olt_rx': olt_rx.get(numero), 'nome': dados.get('nome', ''),
                         'ultima_queda': '' if dados.get('online') else dados.get('caiu', '')}
                        for numero, dados in resumo.items()]
        onus.sort(key=lambda o: o['numero'])
        alarmes.sort(key=lambda a: a['quando'], reverse=True)
        return {'olt': nome, 'familia': familia, 'pon': pon_texto, 'limite': 128, 'porta': porta, 'onus': onus,
                'online': sum(o['online'] for o in onus), 'alarmes': alarmes,
                'tem_olt_rx': familia != 'zte-c300'}

    # ---------- acompanhamento depois do envio ----------

    def acompanhar(self, nome, posicao_texto, esperar_queda, avisar=_nada, parar=_nunca):
        """Lê o estado até a ONU ficar online. Com esperar_queda, só conta a volta
        depois de ver a ONU fora do ar. parar encerra o acompanhamento; o comando
        já enviado continua valendo."""
        olt = self._olt(nome)
        posicao = separar_posicao(posicao_texto)
        posicao_texto = _posicao_texto(posicao)
        inicio = time.monotonic()
        caiu = not esperar_queda
        while time.monotonic() - inicio < ESPERA_MAXIMA_S:
            if self._esperar(INTERVALO_S, parar):
                return {'online': False, 'encerrado': True, 'segundos': int(time.monotonic() - inicio)}
            try:
                with self._sessao(olt) as sessao:
                    estado = ler_estado(olt['familia'], self._ler(sessao, consulta_de_estado(olt['familia'], posicao)))
            except ERROS_DE_CONEXAO as erro:
                avisar(f'leitura falhou, nova tentativa: {erro}')
                continue
            decorrido = int(time.monotonic() - inicio)
            avisar(f'{decorrido} s: {estado["estado"] or "sem estado"}')
            if not estado['online']:
                caiu = True
            elif caiu:
                return {'online': True, 'segundos': decorrido}
        return {'online': False, 'segundos': int(time.monotonic() - inicio),
                'aviso': '' if caiu else 'não foi vista fora do ar; pode ter reiniciado entre duas leituras'}

    def acompanhar_firmware(self, nome, posicao_texto, avisar=_nada, parar=_nunca):
        """Lê a situação da atualização até terminar e depois a versão ativa."""
        olt = self._olt(nome)
        familia = olt['familia']
        posicao = separar_posicao(posicao_texto)
        posicao_texto = _posicao_texto(posicao)
        inicio, viu_tarefa, status = time.monotonic(), False, ''
        while time.monotonic() - inicio < ESPERA_FIRMWARE_S:
            if self._esperar(INTERVALO_FIRMWARE_S, parar):
                return {'encerrado': True, 'status': status, 'versao_agora': ''}
            try:
                with self._sessao(olt) as sessao:
                    situacao = self._ler(sessao, consulta_de_atualizacao(familia, posicao))
            except ERROS_DE_CONEXAO as erro:
                avisar(f'leitura falhou, nova tentativa: {erro}')
                continue
            status = leituras.campo(situacao, 'Status')
            avisar(f'{status or "sem tarefa"} {leituras.campo(situacao, "Progress")}'.strip())
            if status.lower().startswith(('succ', 'fail')):
                break
            if status:
                viu_tarefa = True
            elif viu_tarefa:
                break
        with self._sessao(olt) as sessao:
            depois = ler_firmware(self._ler(sessao, consulta_de_firmware(familia, posicao)))
        return {'status': status, 'versao_agora': depois['versao']}

    @staticmethod
    def _esperar(segundos, parar):
        fim = time.monotonic() + segundos
        while time.monotonic() < fim:
            if parar():
                return True
            time.sleep(min(0.25, max(0, fim - time.monotonic())))
        return parar()

    # ---------- autorizar ----------

    def _perfil(self, olt, nome_perfil):
        perfil = next((p for p in self._provedor()['perfis'] if p.get('nome') == nome_perfil), None)
        if not perfil:
            raise ErroDoProvedor(f'o perfil "{nome_perfil}" não está no arquivo do provedor')
        if perfil.get('familia') != olt['familia']:
            raise ErroDaAcao(f'o perfil "{nome_perfil}" é de outra família de OLT')
        return perfil

    def sugerir(self, nome, pon_texto, modelo='', serial=''):
        """Próximo número livre, VLAN da PON e perfis possíveis para a ONU, o cadastrado para ela primeiro."""
        olt = self._olt(nome)
        familia = olt['familia']
        pon = _pon(pon_texto)
        pon_texto = '/'.join(map(str, pon))
        with self._consulta(olt) as sessao:
            estados = self._ler(sessao, leituras.consulta_de_estados(familia, pon_texto))
            ocupados = leituras.numeros_ocupados(familia, estados)
            if familia == 'zte-c300':
                vlans = leituras.vlans_de_servico(familia, self._ler(sessao, f'show service-port interface gpon-olt_{pon_texto}'))
            elif familia == 'huawei-ma5800':
                vlans = leituras.vlans_de_servico(familia, self._ler(sessao, f'display service-port port {pon_texto}'))
            else:
                # A C600 só lista porta de serviço por ONU: bastam algumas da PON.
                online = [p for p, fase in leituras.estados_da_pon(estados).items() if fase.lower() == 'working'][:ONUS_PARA_VLAN]
                vlans = []
                for posicao in online:
                    vlans += leituras.vlans_de_servico(familia, self._ler(
                        sessao, f'show service-port interface vport-{posicao.replace(":", ".")}:1'))
        por_vlan = leituras.onus_por_vlan(vlans)
        provedor = self._provedor()
        regra = regra_da_onu(provedor['regras'], nome, modelo, serial)
        da_familia = [p for p in provedor['perfis'] if p.get('familia') == familia]
        nomes = list(regra['perfis']) if regra else []
        nomes += [p['nome'] for p in da_familia if p['nome'] not in nomes]
        perfis = [{'nome': p['nome'], 'ligacao': p.get('ligacao', ''), 'campos': campos_do_perfil(p),
                   'usa_vlan': any('{vlan}' in linha for linha in p['linhas']),
                   'sugerido': bool(regra) and p['nome'] in regra['perfis']}
                  for p in sorted(da_familia, key=lambda p: nomes.index(p['nome']))]
        return {'numero': leituras.primeiro_livre(familia, ocupados), 'ocupadas': len(ocupados),
                'limite': 128, 'vlan': por_vlan[0][0] if por_vlan else None, 'por_vlan': por_vlan,
                'onus_lidas': len({onu for onu, _ in vlans}), 'perfis': perfis,
                'regra_do_modelo': bool(regra) and regra.get('modelo') != '*'}

    def autorizar(self, nome, pon_texto, numero, serial, nome_perfil, vlan, campos, executar=False,
                  acompanhar=True, avisar=_nada):
        olt = self._olt(nome)
        familia = olt['familia']
        a, b, c = _pon(pon_texto)
        posicao = (a, b, c, int(numero))
        perfil = self._perfil(olt, nome_perfil)
        serial_olt = serial_em_hex(serial) if familia == 'huawei-ma5800' else serial_em_texto(serial)
        valores = {'serial': serial_olt, 'tipo': perfil.get('tipo_onu', ''),
                   **{k: str(v).strip() for k, v in (campos or {}).items() if str(v or '').strip()}}
        if str(vlan or '').strip():
            valores['vlan'] = int(vlan)
        passos = classificar_roteiro(roteiro_de_autorizacao(perfil, posicao, valores), familia, 'autorizar')
        linhas = [linha for _, linha in passos]
        if not executar:
            return {'linhas': linhas}
        with self._sessao(olt) as sessao:
            ocupada = ler_estado(familia, self._ler(sessao, consulta_de_estado(familia, posicao)))
            if ocupada['serial']:
                raise ErroDaAcao(f'{_posicao_texto(posicao)} já tem a ONU {serial_em_texto(ocupada["serial"])}')
            outras = posicoes_do_serial(familia, self._ler(sessao, consulta_por_serial(familia, serial_olt)))
            if outras:
                raise ErroDaAcao(f'o serial {serial_em_texto(serial)} já está autorizado em {", ".join(outras)}')
            avisar('enviando as linhas do perfil')
            try:
                sessao.executar_roteiro(passos, 'autorizar')
            except ERROS_DE_CONEXAO as erro:
                motivo = self._anotar(olt, f'autorizar {_posicao_texto(posicao)} FALHOU', str(erro))
                raise ErroDaAcao(f'{erro}. A ONU pode ter ficado com parte da configuração.'
                                 + _sem_registro(motivo)) from None
        motivo = self._anotar(olt, f'autorizar {_posicao_texto(posicao)} {serial_em_texto(serial)} perfil {nome_perfil}',
                              '\n'.join(l for _, l in passos))
        resultado = {'linhas': linhas, 'posicao': _posicao_texto(posicao), 'sem_registro': motivo}
        if acompanhar:
            resultado.update(self.acompanhar(nome, _posicao_texto(posicao), False, avisar))
        return resultado

    # ---------- reiniciar, remover, atualizar ----------

    def reiniciar(self, nome, posicao_texto, serial, executar=False, acompanhar=True, avisar=_nada):
        olt = self._olt(nome)
        posicao = separar_posicao(posicao_texto)
        posicao_texto = _posicao_texto(posicao)
        passos = classificar_roteiro(roteiro_de_reinicio(olt['familia'], posicao), olt['familia'], 'reiniciar')
        if not executar:
            return {'linhas': [l for _, l in passos]}
        with self._sessao(olt) as sessao:
            estado = self._conferir_onu(sessao, olt, posicao, serial)
            if not estado['online']:
                raise ErroDaAcao('a ONU não está online')
            sessao.executar_roteiro(passos, 'reiniciar', PERGUNTA_DE_REINICIO)
        motivo = self._anotar(olt, f'reiniciar {posicao_texto} {serial_em_texto(serial)}', '\n'.join(l for _, l in passos))
        resultado = {'linhas': [l for _, l in passos], 'sem_registro': motivo}
        if acompanhar:
            resultado.update(self.acompanhar(nome, posicao_texto, True, avisar))
        return resultado

    def remover(self, nome, posicao_texto, serial, executar=False, avisar=_nada):
        olt = self._olt(nome)
        familia = olt['familia']
        posicao = separar_posicao(posicao_texto)
        posicao_texto = _posicao_texto(posicao)
        servicos = consulta_de_servicos(familia, posicao)

        def montar(indices=()):
            return classificar_roteiro(roteiro_de_remocao(familia, posicao, indices), familia, 'remover')

        if not executar and not servicos:
            return {'linhas': [l for _, l in montar()]}
        with self._sessao(olt) as sessao:
            self._conferir_onu(sessao, olt, posicao, serial)
            passos = montar(indices_de_servico(self._ler(sessao, servicos), posicao) if servicos else ())
            if not executar:
                return {'linhas': [l for _, l in passos]}
            configuracao = '\n'.join(self._ler(sessao, linha) for linha in consultas_de_configuracao(familia, posicao))
            try:
                self._registrar(olt, f'configuração antes de remover {posicao_texto} {serial_em_texto(serial)}', configuracao)
            except OSError as erro:
                raise ErroDaAcao(f'não removida: não foi possível guardar a configuração anterior ({erro})') from None
            try:
                sessao.executar_roteiro(passos, 'remover', PERGUNTA_DE_REMOCAO)
            except ERROS_DE_CONEXAO as erro:
                motivo = self._anotar(olt, f'remover {posicao_texto} FALHOU', str(erro))
                raise ErroDaAcao(f'{erro}{_sem_registro(motivo)}') from None
            depois = ler_estado(familia, self._ler(sessao, consulta_de_estado(familia, posicao)))
        motivo = self._anotar(olt, f'remover {posicao_texto} {serial_em_texto(serial)}', '\n'.join(l for _, l in passos))
        if depois['serial']:
            raise ErroDaAcao(f'a posição ainda mostra a ONU {serial_em_texto(depois["serial"])}; conferir na OLT'
                             + _sem_registro(motivo))
        return {'linhas': [l for _, l in passos], 'removida': True, 'sem_registro': motivo}

    def remover_lote(self, itens, executar=False, avisar=_nada):
        """Até 10 ONUs, cada uma conferida pelo serial como numa remoção avulsa."""
        if len(itens) > LIMITE_DO_LOTE:
            raise ErroDaAcao(f'no máximo {LIMITE_DO_LOTE} ONUs por vez')
        resultados = []
        for indice, item in enumerate(itens, 1):
            if executar:
                avisar({'texto': f'{item["olt"]} {item["posicao"]}', 'atual': indice, 'total': len(itens)})
            try:
                resultados.append({**item, **self.remover(item['olt'], item['posicao'], item['serial'], executar)})
            except (*ERROS_DE_CONEXAO, ErroDaAcao, ErroDoProvedor) as erro:
                resultados.append({**item, 'erro': str(erro)})
        return resultados

    def _regra_de_firmware(self, olt, modelo):
        return next((r for r in self._provedor()['firmwares']
                     if r.get('olt') == olt['nome'] and modelo and r.get('modelo', '').lower() == modelo.lower()), None)

    def atualizar(self, nome, posicao_texto, serial, executar=False, acompanhar=True, avisar=_nada):
        olt = self._olt(nome)
        familia = olt['familia']
        if not familia.startswith('zte'):
            raise ErroDaAcao('atualização de firmware não suportada nesta família de OLT')
        posicao = separar_posicao(posicao_texto)
        posicao_texto = _posicao_texto(posicao)
        with self._sessao(olt) as sessao:
            estado = self._conferir_onu(sessao, olt, posicao, serial)
            if not estado['online']:
                raise ErroDaAcao('a ONU não está online')
            firmware = ler_firmware(self._ler(sessao, consulta_de_firmware(familia, posicao)))
            regra = self._regra_de_firmware(olt, firmware['modelo'])
            if not regra:
                raise ErroDaAcao(f'nenhum firmware cadastrado para {firmware["modelo"]} nesta OLT')
            if regra.get('versao', '').lower() == firmware['versao'].lower():
                raise ErroDaAcao(f'a ONU já está na versão {firmware["versao"]}')
            arquivos = self._ler(sessao, consulta_de_arquivos_de_firmware(familia))
            # O nome no disco da OLT vale (a C300 guarda em minúsculas).
            no_disco = re.search(rf'(?<![\w.-]){re.escape(regra["arquivo"])}(?![\w.-])', arquivos, re.IGNORECASE)
            if not no_disco:
                raise ErroDaAcao(f'o arquivo {regra["arquivo"]} não está na OLT')
            passos = classificar_roteiro([linha_de_atualizacao(familia, posicao, no_disco.group(0))], familia, 'atualizar')
            resumo = {'linhas': [l for _, l in passos], 'de': firmware['versao'], 'para': regra.get('versao', '')}
            if not executar:
                return resumo
            sessao.executar_roteiro(passos, 'atualizar', PERGUNTA_DE_ATUALIZACAO)
        resumo['sem_registro'] = self._anotar(olt, f'atualizar {posicao_texto} {serial_em_texto(serial)}', passos[0][1])
        if acompanhar:
            resumo.update(self.acompanhar_firmware(nome, posicao_texto, avisar))
        return resumo

    # ---------- relatórios ----------

    def _ler_pon_zte(self, sessao, familia, pon):
        saida = self._ler(sessao, leituras.consulta_de_onus(familia, pon))
        base = leituras.onus_da_pon(saida)
        if not base:
            if leituras.pon_sem_onu_zte(saida):
                return []
            raise ErroDaAcao(f'a OLT não devolveu as ONUs da PON {pon}: {saida.strip()[-200:]}; relatório não gerado')
        saida = self._ler(sessao, leituras.consulta_de_estados(familia, pon))
        estados = leituras.estados_da_pon(saida)
        if not estados:
            raise ErroDaAcao(f'a OLT não devolveu o estado das ONUs da PON {pon}: {saida.strip()[-200:]}; relatório não gerado')
        return [(pon, [{'posicao': p, 'serial': s, 'estado': estados.get(p, '')} for p, s in base])]

    def _ler_placa_huawei(self, sessao, familia, placa):
        saida = sessao.executar(leituras.consulta_de_estados(familia, placa), limite=LIMITE_DA_PLACA_S)
        lidas = leituras.pons_da_placa_huawei(saida)
        if not lidas and not leituras.placa_sem_ont(saida):
            raise ErroDaAcao(f'a OLT não devolveu as ONTs da placa {placa}: {saida.strip()[-200:]}')
        pons = []
        for pon, total, resumo in lidas:
            if len(resumo) != total:
                raise ErroDaAcao(f'leitura incompleta da PON {pon}: {len(resumo)} de {total} ONTs; relatório não gerado')
            if resumo:
                pons.append((pon, [
                    {'posicao': f'{pon}:{numero}', 'serial': serial_em_texto(ont.get('serial', '')),
                     'estado': ont.get('estado', ''), 'ultima_queda': ont.get('caiu', '')}
                    for numero, ont in sorted(resumo.items())]))
        return pons

    def varrer(self, nome, avisar=_nada, parar=_nunca, ler_pon=None, observador=None):
        """ONUs das PONs da OLT: serial, posição e estado. Só leitura. A ZTE é lida PON
        por PON; a Huawei, placa por placa, já com a última queda. Cancelada, devolve o
        que foi lido e "parcial". ler_pon(sessao, onus, avisar) faz leituras extras na
        PON e devolve False se foi interrompida."""
        olt = self._olt(nome)
        familia = olt['familia']
        onus, ocupacao, parcial, lidas = [], [], None, 0
        with self._consulta(olt, observador) as sessao:
            placas = self._ler(sessao, leituras.consulta_de_placas(familia))
            if familia.startswith('zte'):
                partes, rotulo, assunto, ler = leituras.pons_da_olt(familia, placas), 'PON', 'PONs', self._ler_pon_zte
            else:
                partes = [p for p in leituras.placas_huawei(placas)
                          if leituras.placa_tem_pon(self._ler(sessao, leituras.consulta_da_placa_huawei(p)))]
                rotulo, assunto, ler = 'placa', 'placas', self._ler_placa_huawei
            if not partes:
                raise ErroDaAcao('a lista de placas da OLT não mostrou nenhuma placa em serviço; relatório não gerado')
            for indice, parte in enumerate(partes, 1):
                interrompida = parar()
                if not interrompida:
                    avisar({'texto': f'{rotulo} {parte}', 'atual': indice, 'total': len(partes)})
                    for pon, da_pon in ler(sessao, familia, parte):
                        onus += da_pon
                        ocupacao.append({'pon': pon, 'ocupadas': len(da_pon), 'limite': 128})
                        if ler_pon and not ler_pon(sessao, da_pon, lambda texto, pon=pon, atual=indice: avisar(
                                {'texto': f'{texto}; PON {pon}', 'atual': atual, 'total': len(partes)})):
                            interrompida = True
                            break
                if interrompida:
                    parcial = {'assunto': assunto, 'lidas': lidas, 'total': len(partes)}
                    break
                lidas = indice
        if parcial and not onus:
            raise Cancelado
        return {'onus': onus, 'ocupacao': ocupacao, 'parcial': parcial}

    def _ultima_queda(self, sessao, familia, posicao):
        quedas = leituras.quedas_zte(self._ler(sessao, consulta_de_estado(familia, separar_posicao(posicao))))
        return max((q['saiu'] for q in quedas if q['saiu']), default='')

    def repetidas(self, nome, avisar=_nada, parar=_nunca, observador=None):
        """Seriais em mais de uma posição, com a cópia a manter e as que sobram marcadas.
        Sem todas as PONs lidas nada vem marcado: falta comparar com o resto da OLT."""
        olt = self._olt(nome)
        varredura = self.varrer(nome, avisar, parar, observador=observador)
        parcial = varredura['parcial']
        estados = {o['posicao']: o['estado'] for o in varredura['onus']}
        quedas = {o['posicao']: o['ultima_queda'] for o in varredura['onus'] if 'ultima_queda' in o}
        grupos = []
        for serial, posicoes in sorted(leituras.repetidas([(o['posicao'], o['serial']) for o in varredura['onus']]).items()):
            situacao, copias = solucao_de_repetidas([{'posicao': p, 'estado': estados.get(p, '')} for p in posicoes])
            copias = [{**c, 'remover': c['remover'] and not parcial, 'ultima_queda': ''} for c in copias]
            grupos.append({'serial': serial, 'situacao': situacao, 'copias': copias})
        # Sem cópia online, a última queda de cada uma ajuda a decidir qual manter.
        sem_online = [c for g in grupos if g['situacao'] == 'nenhuma online' for c in g['copias']]
        for copia in sem_online:
            copia['ultima_queda'] = quedas.get(copia['posicao'], '')
        sem_online = [c for c in sem_online if c['posicao'] not in quedas]
        if sem_online and not parcial:
            with self._consulta(olt, observador) as sessao:
                for indice, copia in enumerate(sem_online):
                    if parar():
                        parcial = {'assunto': 'últimas quedas', 'lidas': indice, 'total': len(sem_online)}
                        break
                    avisar({'texto': f'última queda de {copia["posicao"]}', 'atual': indice + 1, 'total': len(sem_online)})
                    copia['ultima_queda'] = self._ultima_queda(sessao, olt['familia'], copia['posicao'])
        return {'grupos': grupos, 'parcial': parcial}

    def paradas(self, nome, dias, avisar=_nada, parar=_nunca, observador=None):
        """ONUs fora do ar há mais de N dias. A última queda é lida junto com a PON;
        ONU cuja queda não chegou a ser lida fica de fora."""
        familia = self._olt(nome)['familia']
        limite = datetime.datetime.now() - datetime.timedelta(days=int(dias))
        resultado = []

        def ler_quedas(sessao, da_pon, avisar_pon):
            for onu in da_pon:
                if onu['estado'].lower() in ('working', 'online'):
                    continue
                saiu = onu.get('ultima_queda')
                if saiu is None:
                    if parar():
                        return False
                    avisar_pon(f'última queda de {onu["posicao"]}')
                    saiu = self._ultima_queda(sessao, familia, onu['posicao'])
                if not saiu or datetime.datetime.strptime(saiu, '%Y-%m-%d %H:%M:%S') < limite:
                    resultado.append({**onu, 'ultima_queda': saiu})
            return True

        parcial = self.varrer(nome, avisar, parar, ler_quedas, observador)['parcial']
        if parcial and not parcial['lidas'] and not resultado:
            raise Cancelado
        return {'onus': resultado, 'parcial': parcial}

    def ocupacao(self, nome, avisar=_nada, parar=_nunca, observador=None):
        varredura = self.varrer(nome, avisar, parar, observador=observador)
        return {'pons': varredura['ocupacao'], 'parcial': varredura['parcial']}

    # ---------- registro ----------

    def _arquivos_do_registro(self, de, ate):
        arquivos = [self.pasta / 'registro-alteracoes.txt']  # registro anterior à divisão por mês
        pasta = self.pasta / 'registro'
        if pasta.exists():
            for arquivo in sorted(pasta.glob('*.txt')):
                try:
                    mes = datetime.datetime.strptime(arquivo.stem, '%Y-%m')
                except ValueError:
                    continue
                if (de is None or mes >= de.replace(day=1)) and (ate is None or mes < ate):
                    arquivos.append(arquivo)
        return [a for a in arquivos if a.exists()]

    def registro(self, de='', ate='', olt='', texto='', pagina=1):
        """Alterações do período (dias "AAAA-MM-DD", inclusive), da mais recente para a
        mais antiga, 50 por página. O período atravessa os arquivos de cada mês."""
        inicio, fim = _dia(de), _dia(ate, fim=True)
        procurado = texto.strip().lower()
        entradas = []
        for arquivo in self._arquivos_do_registro(inicio, fim):
            for bloco in arquivo.read_text(encoding='utf-8').split('\n===== ')[1:]:
                cabecalho, _, corpo = bloco.partition('\n')
                data, nome_olt, acao = (cabecalho.split(' | ', 2) + ['', ''])[:3]
                try:
                    quando = datetime.datetime.strptime(data.strip('= '), FORMATO_DO_REGISTRO)
                except ValueError:
                    continue
                if (inicio and quando < inicio) or (fim and quando >= fim) or (olt and nome_olt != olt):
                    continue
                if procurado and procurado not in acao.lower() and procurado not in corpo.lower():
                    continue
                entradas.append((quando, {'data': quando.strftime(FORMATO_DO_REGISTRO), 'olt': nome_olt,
                                          'acao': acao, 'texto': corpo.strip()}))
        entradas.sort(key=lambda e: e[0], reverse=True)
        paginas = max(1, math.ceil(len(entradas) / POR_PAGINA))
        pagina = min(max(1, int(pagina)), paginas)
        return {'entradas': [e for _, e in entradas[(pagina - 1) * POR_PAGINA:pagina * POR_PAGINA]],
                'total': len(entradas), 'pagina': pagina, 'paginas': paginas, 'por_pagina': POR_PAGINA}
