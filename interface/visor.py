"""Comandos enviados e respostas da OLT, linha a linha, para acompanhar na janela."""

import collections
import datetime
import threading

from olt.sessao_ssh import limpar_tela

LINHAS_GUARDADAS = 2000


class Visor:
    def __init__(self):
        self._trava = threading.Lock()
        self._linhas = collections.deque(maxlen=LINHAS_GUARDADAS)
        self._total = 0
        self._pendente = ''
        self._eco = None

    def _acrescentar(self, texto):
        self._linhas.append(texto)
        self._total += 1

    def iniciar(self, texto):
        # O total segue subindo e pula um, para a janela perceber a troca de relatório.
        with self._trava:
            self._linhas.clear()
            self._pendente, self._eco = '', None
            self._total += 1
            self._acrescentar(f'{datetime.datetime.now():%H:%M:%S}  {texto}')

    def enviado(self, linha):
        with self._trava:
            # O que sobrou sem quebra de linha é o prompt da OLT.
            self._pendente, self._eco = '', linha
            self._acrescentar('')
            self._acrescentar(f'{datetime.datetime.now():%H:%M:%S}  {linha}')

    def recebido(self, texto):
        with self._trava:
            *completas, self._pendente = (self._pendente + texto).split('\n')
            for linha in completas:
                linha = limpar_tela(linha).rstrip()
                if self._eco and linha.strip() == self._eco:
                    self._eco = None
                elif linha:
                    self._acrescentar(linha)

    def ler(self, desde):
        """Linhas depois de "desde"; "reiniciar" quando a janela tem linhas de antes."""
        with self._trava:
            primeira = self._total - len(self._linhas)
            reiniciar = desde < primeira
            novas = list(self._linhas)[max(0, desde - primeira):]
            return {'linhas': novas, 'ate': self._total, 'reiniciar': reiniciar}
