"""Arquivo do provedor, senhas no cofre do Windows e abertura de sessão com a OLT."""

import json
import socket
from contextlib import contextmanager
from pathlib import Path

import keyring
import paramiko
from keyring.errors import PasswordDeleteError

from .familias import FAMILIAS, ComandoRecusado
from .sessao_ssh import ErroDeSessao, SenhaPrivilegiadaRecusada, SessaoOlt

CAMINHO_PADRAO = Path.home() / 'OLT Manager' / 'provedor.json'
CAMPOS_OBRIGATORIOS = ('nome', 'familia', 'ip', 'usuario')
ERROS_DE_CONEXAO = (ErroDeSessao, ComandoRecusado, paramiko.SSHException, socket.error)
SERVICO_DO_COFRE = 'olt-command-manager'


class ErroDoProvedor(Exception):
    pass


class SenhaRecusada(ErroDeSessao):
    pass


class SenhaNaoGuardada(ErroDeSessao):
    def __init__(self, olt, tipo):
        rotulo = 'senha' if tipo == 'login' else 'senha do modo privilegiado'
        super().__init__(f'{rotulo} de {olt["nome"]} não está guardada')
        self.olt, self.tipo = olt['nome'], tipo


def carregar_provedor(caminho):
    """OLTs, perfis, regras de modelo e firmwares, com as OLTs conferidas."""
    try:
        dados = json.loads(caminho.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise ErroDoProvedor(f'arquivo do provedor não encontrado: {caminho}') from None
    except json.JSONDecodeError as erro:
        raise ErroDoProvedor(f'arquivo do provedor com erro na linha {erro.lineno}: {erro.msg}') from None

    if not isinstance(dados, dict):
        raise ErroDoProvedor('o arquivo do provedor precisa começar com { e ter a lista "olts" dentro')
    olts = dados.get('olts')
    if not isinstance(olts, list) or not olts:
        raise ErroDoProvedor('o arquivo do provedor precisa de uma lista "olts" com pelo menos uma OLT')
    for posicao, olt in enumerate(olts, 1):
        if not isinstance(olt, dict):
            raise ErroDoProvedor(f'OLT {posicao} do arquivo do provedor precisa estar entre {{ }}, com nome, família, IP e usuário')
        faltando = [campo for campo in CAMPOS_OBRIGATORIOS if not str(olt.get(campo, '')).strip()]
        if faltando:
            raise ErroDoProvedor(f'OLT {posicao} do arquivo do provedor sem: {", ".join(faltando)}')
        if olt['familia'] not in FAMILIAS:
            raise ErroDoProvedor(f'OLT "{olt["nome"]}": família "{olt["familia"]}" desconhecida; '
                                 f'use uma destas: {", ".join(FAMILIAS)}')
        olt['porta'] = int(olt.get('porta') or 22)
    return {'olts': olts, 'perfis': dados.get('perfis') or [], 'regras': dados.get('regras') or [],
            'firmwares': dados.get('firmwares') or []}


def _chave(olt, tipo):
    return f'{tipo}|{olt["usuario"]}@{olt["ip"]}:{olt["porta"]}'


def senha_guardada(olt, tipo='login'):
    return keyring.get_password(SERVICO_DO_COFRE, _chave(olt, tipo))


def guardar_senha(olt, senha, tipo='login'):
    keyring.set_password(SERVICO_DO_COFRE, _chave(olt, tipo), senha)


def esquecer_senha(olt, tipo='login'):
    try:
        keyring.delete_password(SERVICO_DO_COFRE, _chave(olt, tipo))
    except PasswordDeleteError:
        pass


@contextmanager
def abrir_sessao(olt, arquivo_hosts, senha=None, senha_privilegiada=None, so_consulta=False, observador=None):
    """Sessão com a senha informada ou a do cofre. Senha informada só vai ao
    cofre depois que a OLT aceita."""
    informada = senha is not None
    senha = senha if informada else senha_guardada(olt)
    if senha is None:
        raise SenhaNaoGuardada(olt, 'login')
    privilegiada = {}

    def pedir_senha_privilegiada():
        valor = senha_privilegiada if senha_privilegiada is not None else senha_guardada(olt, 'privilegiado')
        if valor is None:
            raise SenhaNaoGuardada(olt, 'privilegiado')
        privilegiada['valor'] = valor
        return valor

    try:
        with SessaoOlt(olt, senha, arquivo_hosts, pedir_senha_privilegiada, so_consulta, observador) as sessao:
            if informada:
                guardar_senha(olt, senha)
            if privilegiada and senha_privilegiada is not None:
                guardar_senha(olt, privilegiada['valor'], 'privilegiado')
            yield sessao
    except paramiko.AuthenticationException:
        esquecer_senha(olt)
        raise SenhaRecusada('usuário ou senha recusados') from None
    except SenhaPrivilegiadaRecusada as erro:
        esquecer_senha(olt, 'privilegiado')
        raise SenhaRecusada(str(erro)) from None
