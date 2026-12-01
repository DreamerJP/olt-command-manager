"""Leituras de uma ONU usadas pelas ações, acompanhamento e registro do que foi alterado."""

import datetime
import time

from acesso import ERROS_DE_CONEXAO, mascarar, sessao_com_senha_guardada
from alteracoes import consulta_de_estado, ler_estado
from leitura_por_familia import conferir_consulta

INTERVALO_S = 15
ESPERA_MAXIMA_S = 300


def consultar(olt, arquivo_hosts, linha):
    with sessao_com_senha_guardada(olt, arquivo_hosts, perguntar=False) as sessao:
        return sessao.executar('comando', linha, conferir_consulta)


def ler_onu(olt, arquivo_hosts, posicao):
    return ler_estado(olt['familia'], consultar(olt, arquivo_hosts, consulta_de_estado(olt['familia'], posicao)))


def acompanhar(olt, arquivo_hosts, posicao, esperar_queda):
    """Lê o estado até a ONU voltar online. Com esperar_queda, só conta a volta
    depois de ver a ONU fora do ar."""
    inicio = time.monotonic()
    caiu = not esperar_queda
    while time.monotonic() - inicio < ESPERA_MAXIMA_S:
        time.sleep(INTERVALO_S)
        try:
            estado = ler_onu(olt, arquivo_hosts, posicao)
        except ERROS_DE_CONEXAO as erro:
            print(f'  leitura falhou, tentando de novo: {erro}')
            continue
        decorrido = int(time.monotonic() - inicio)
        print(f'  {decorrido:>3} s: {estado["estado"] or "(sem estado)"}')
        if not estado['online']:
            caiu = True
        elif caiu:
            return True, f'online em {decorrido} s'
    if not caiu:
        return False, f'não foi vista fora do ar em {ESPERA_MAXIMA_S} s (pode ter reiniciado entre duas leituras)'
    return False, f'não ficou online em {ESPERA_MAXIMA_S} s'


def registrar(pasta, olt, acao, texto):
    """Acrescenta ao registro de alterações, na pasta do arquivo do provedor."""
    agora = datetime.datetime.now()
    with (pasta / 'registro-alteracoes.txt').open('a', encoding='utf-8') as registro:
        registro.write(f'\n===== {agora:%d/%m/%Y %H:%M:%S} | {olt["nome"]} | {acao}\n{mascarar(texto).rstrip()}\n')
