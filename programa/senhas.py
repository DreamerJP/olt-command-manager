"""Senhas das OLTs no cofre de senhas do sistema (Gerenciador de Credenciais no Windows)."""

import getpass

import keyring
from keyring.errors import PasswordDeleteError

from sessao_ssh import ErroDeSessao

SERVICO = 'olt-command-manager'


class SenhaNaoGuardada(ErroDeSessao):
    pass


def _chave(olt, tipo):
    return f'{tipo}|{olt["usuario"]}@{olt["ip"]}:{olt["porta"]}'


def obter(olt, tipo='login', perguntar=True):
    """Devolve (senha, veio_do_cofre). Sem senha guardada, pergunta no terminal se puder."""
    guardada = keyring.get_password(SERVICO, _chave(olt, tipo))
    if guardada:
        return guardada, True
    rotulo = 'Senha' if tipo == 'login' else 'Senha do modo privilegiado'
    if not perguntar:
        raise SenhaNaoGuardada(f'{rotulo.lower()} de {olt["nome"]} não está guardada; rode guardar_senhas.py')
    return getpass.getpass(f'{rotulo} de {olt["usuario"]} em {olt["nome"]} ({olt["ip"]}): '), False


def guardar(olt, senha, tipo='login'):
    keyring.set_password(SERVICO, _chave(olt, tipo), senha)


def esquecer(olt, tipo='login'):
    try:
        keyring.delete_password(SERVICO, _chave(olt, tipo))
    except PasswordDeleteError:
        pass
