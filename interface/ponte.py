"""O que a janela chama. Cada chamada devolve {"ok": resultado}, {"erro": texto} ou
{"cancelado": true}; quando falta senha, {"erro", "senha": {"olt", "tipo"}} para a
janela pedir."""

import itertools
import json
import os
import socket
import threading
import winreg

import paramiko

from olt.acesso import CAMINHO_PADRAO, ErroDoProvedor, SenhaNaoGuardada
from olt.familias import ComandoRecusado
from olt.servico import Cancelado, ErroDaAcao, Servico
from olt.sessao_ssh import ErroDeSessao

from .visor import Visor

ERROS_ESPERADOS = (ErroDoProvedor, ErroDaAcao, ComandoRecusado, ErroDeSessao, paramiko.SSHException, socket.error,
                   ValueError)
DESTAQUE_PADRAO = '#005FB8'


def cor_de_destaque():
    """Cor de destaque escolhida no Windows (guardada como 0xAABBGGRR)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\DWM') as chave:
            valor, _ = winreg.QueryValueEx(chave, 'AccentColor')
        return f'#{valor & 0xFF:02X}{(valor >> 8) & 0xFF:02X}{(valor >> 16) & 0xFF:02X}'
    except OSError:
        return DESTAQUE_PADRAO


class Ponte:
    def __init__(self, caminho=CAMINHO_PADRAO):
        self._servico = Servico(caminho)
        self._janela = None
        self._visor = Visor()
        self._cancelar = threading.Event()
        self._acompanhamentos = {}
        self._numeros = itertools.count(1)
        self._trava = threading.Lock()

    def _chamar(self, funcao, *args, **kwargs):
        try:
            return {'ok': funcao(*args, **kwargs)}
        except Cancelado:
            return {'cancelado': True}
        except SenhaNaoGuardada as erro:
            return {'erro': str(erro), 'senha': {'olt': erro.olt, 'tipo': erro.tipo}}
        except ERROS_ESPERADOS as erro:
            return {'erro': str(erro) or erro.__class__.__name__}
        except Exception as erro:
            return {'erro': f'erro inesperado ({erro.__class__.__name__}): {erro}'}

    def _longa(self, funcao, *args, **kwargs):
        """Leitura que pode ser cancelada pela janela."""
        self._cancelar.clear()
        return self._chamar(funcao, *args, avisar=self._avisar, parar=self._cancelar.is_set, **kwargs)

    def _avisar(self, progresso):
        if self._janela:
            self._janela.evaluate_js(f'mostrarProgresso({json.dumps(progresso)})')

    # ---------- arquivo do provedor, OLTs e senhas ----------

    def inicio(self):
        caminho = self._servico.caminho
        resposta = self._chamar(self._servico.olts)
        return {**resposta, 'arquivo': str(caminho), 'existe': caminho.exists(), 'destaque': cor_de_destaque()}

    def alcance(self):
        return self._chamar(self._servico.alcance)

    def abrir_pasta(self):
        pasta = self._servico.pasta
        pasta.mkdir(parents=True, exist_ok=True)
        os.startfile(pasta)

    def guardar_senha(self, olt, senha, senha_privilegiada=None):
        return self._chamar(self._servico.guardar_senha, olt, senha, senha_privilegiada)

    def cancelar(self):
        self._cancelar.set()

    # ---------- leitura ----------

    def esperando(self):
        self._cancelar.clear()
        return self._chamar(self._servico.esperando, parar=self._cancelar.is_set)

    def buscar(self, serial):
        self._cancelar.clear()
        return self._chamar(self._servico.buscar, serial, parar=self._cancelar.is_set)

    def posicoes(self, serial):
        return self._chamar(self._servico.buscar, serial)

    def onu(self, olt, posicao):
        return self._chamar(self._servico.onu, olt, posicao)

    def pon(self, olt, pon):
        return self._longa(self._servico.pon, olt, pon)

    def sugerir(self, olt, pon, modelo='', serial=''):
        return self._chamar(self._servico.sugerir, olt, pon, modelo, serial)

    # ---------- ações ----------

    def autorizar(self, olt, pon, numero, serial, perfil, vlan, campos, executar=False):
        resposta = self._chamar(self._servico.autorizar, olt, pon, numero, serial, perfil, vlan, campos,
                                executar=executar, acompanhar=False)
        if executar and 'ok' in resposta:
            resposta['ok']['acompanhamento'] = self._acompanhar('autorizar', olt, resposta['ok']['posicao'], serial)
        return resposta

    def reiniciar(self, olt, posicao, serial, executar=False):
        resposta = self._chamar(self._servico.reiniciar, olt, posicao, serial, executar=executar, acompanhar=False)
        if executar and 'ok' in resposta:
            resposta['ok']['acompanhamento'] = self._acompanhar('reiniciar', olt, posicao, serial)
        return resposta

    def atualizar(self, olt, posicao, serial, executar=False):
        resposta = self._chamar(self._servico.atualizar, olt, posicao, serial, executar=executar, acompanhar=False)
        if executar and 'ok' in resposta:
            resposta['ok']['acompanhamento'] = self._acompanhar('atualizar', olt, posicao, serial)
        return resposta

    def remover(self, olt, posicao, serial, executar=False):
        return self._chamar(self._servico.remover, olt, posicao, serial, executar=executar)

    def remover_lote(self, itens, executar=False):
        return self._chamar(self._servico.remover_lote, itens, executar=executar, avisar=self._avisar)

    # ---------- acompanhamento depois do envio ----------

    def _acompanhar(self, acao, olt, posicao, serial):
        numero = next(self._numeros)
        parar = threading.Event()
        item = {'id': numero, 'acao': acao, 'olt': olt, 'posicao': posicao, 'serial': serial,
                'situacao': 'comando enviado', 'fim': '', 'resultado': {}}
        with self._trava:
            self._acompanhamentos[numero] = (item, parar)

        def avisar(texto):
            item['situacao'] = texto

        def rodar():
            if acao == 'atualizar':
                resposta = self._chamar(self._servico.acompanhar_firmware, olt, posicao, avisar, parar.is_set)
            else:
                resposta = self._chamar(self._servico.acompanhar, olt, posicao, acao == 'reiniciar', avisar, parar.is_set)
            resultado = resposta.get('ok', {})
            item['resultado'] = resultado
            if 'erro' in resposta:
                item['fim'], item['situacao'] = 'erro', resposta['erro']
            elif resultado.get('encerrado'):
                item['fim'], item['situacao'] = 'encerrado', 'acompanhamento encerrado'
            elif acao == 'atualizar':
                item['fim'] = 'concluido' if resultado.get('status', '').lower().startswith('succ') else 'falhou'
                versao = resultado.get('versao_agora') or 'não lida'
                item['situacao'] = f'{resultado.get("status") or "sem situação"}, versão {versao}'
            else:
                item['fim'] = 'concluido' if resultado.get('online') else 'falhou'
                item['situacao'] = (f'online em {resultado["segundos"]} s' if resultado.get('online')
                                    else f'não ficou online em {resultado.get("segundos", 0)} s')

        threading.Thread(target=rodar, daemon=True).start()
        return numero

    def acompanhamentos(self):
        with self._trava:
            return {'ok': [dict(item) for item, _ in self._acompanhamentos.values()]}

    def encerrar_acompanhamento(self, numero):
        with self._trava:
            par = self._acompanhamentos.get(int(numero))
        if par:
            par[1].set()

    def dispensar_acompanhamento(self, numero):
        with self._trava:
            item, _ = self._acompanhamentos.get(int(numero), ({}, None))
            if item.get('fim'):
                del self._acompanhamentos[int(numero)]

    # ---------- relatórios e registro ----------

    def repetidas(self, olt):
        return self._relatorio(self._servico.repetidas, olt)

    def paradas(self, olt, dias):
        return self._relatorio(self._servico.paradas, olt, dias)

    def ocupacao(self, olt):
        return self._relatorio(self._servico.ocupacao, olt)

    def _relatorio(self, funcao, olt, *args):
        self._visor.iniciar(f'Conectando em {olt}')
        return self._longa(funcao, olt, *args, observador=self._visor)

    def tempo_real(self, desde):
        return self._visor.ler(int(desde))

    def registro(self, de='', ate='', olt='', texto='', pagina=1):
        return self._chamar(self._servico.registro, de, ate, olt, texto, pagina)
