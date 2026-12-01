"""Arquivo do provedor e abertura de sessão com a senha guardada no cofre."""

import json
import re
import socket
import sys
from contextlib import contextmanager
from pathlib import Path

import paramiko

import senhas
from leitura_por_familia import FAMILIAS, ComandoRecusado
from sessao_ssh import ErroDeSessao, SenhaPrivilegiadaRecusada, SessaoOlt

CAMINHO_PADRAO = Path.home() / 'OLT Manager' / 'provedor.json'
CAMPOS_OBRIGATORIOS = ('nome', 'familia', 'ip', 'usuario')
ERROS_DE_CONEXAO = (ErroDeSessao, ComandoRecusado, paramiko.SSHException, socket.error)
SEGREDO_NA_SAIDA = re.compile(
    r'\b(password|passwd|pwd|key|community|secret|cipher|senha)(\s+|=|:)("[^"]*"|\S+)', re.IGNORECASE
)


class SenhaRecusada(ErroDeSessao):
    pass


def mascarar(texto):
    return SEGREDO_NA_SAIDA.sub(r'\1\2***', texto)


def carregar_provedor(caminho):
    try:
        dados = json.loads(caminho.read_text(encoding='utf-8'))
    except FileNotFoundError:
        sys.exit(f'Arquivo do provedor não encontrado: {caminho}')
    except json.JSONDecodeError as erro:
        sys.exit(f'Arquivo do provedor com erro na linha {erro.lineno}: {erro.msg}')

    olts = dados.get('olts')
    if not isinstance(olts, list) or not olts:
        sys.exit('O arquivo do provedor precisa de uma lista "olts" com pelo menos uma OLT.')
    for posicao, olt in enumerate(olts, 1):
        faltando = [campo for campo in CAMPOS_OBRIGATORIOS if not str(olt.get(campo, '')).strip()]
        if faltando:
            sys.exit(f'OLT {posicao} do arquivo do provedor sem: {", ".join(faltando)}')
        if olt['familia'] not in FAMILIAS:
            sys.exit(f'OLT "{olt["nome"]}": família "{olt["familia"]}" desconhecida. '
                     f'Use uma destas: {", ".join(FAMILIAS)}')
        olt['porta'] = int(olt.get('porta') or 22)
    return olts


def carregar_perfil(caminho, nome, familia):
    """Perfil de autorização do arquivo do provedor: nome, família, tipo da ONU e linhas."""
    perfis = json.loads(caminho.read_text(encoding='utf-8')).get('perfis') or []
    achados = [perfil for perfil in perfis if perfil.get('nome') == nome]
    if not achados:
        sys.exit(f'Nenhum perfil chamado "{nome}" no arquivo do provedor. '
                 f'Perfis: {", ".join(p.get("nome", "?") for p in perfis) or "nenhum"}')
    perfil = achados[0]
    if perfil.get('familia') != familia:
        sys.exit(f'O perfil "{nome}" é da família {perfil.get("familia")}, e a OLT é {familia}.')
    if not isinstance(perfil.get('linhas'), list) or not perfil['linhas']:
        sys.exit(f'O perfil "{nome}" não tem linhas.')
    return perfil


def escolher_olts(olts, nome):
    if not nome:
        return olts
    escolhidas = [olt for olt in olts if olt['nome'] == nome]
    if not escolhidas:
        sys.exit(f'Nenhuma OLT chamada "{nome}" no arquivo do provedor. '
                 f'Nomes: {", ".join(olt["nome"] for olt in olts)}')
    return escolhidas


@contextmanager
def sessao_com_senha_guardada(olt, arquivo_hosts, perguntar=True):
    """Abre a sessão com a senha do cofre; senha digitada só vai ao cofre depois de aceita."""
    senha, do_cofre = senhas.obter(olt, perguntar=perguntar)
    privilegiada = {}

    def pedir_senha_privilegiada():
        privilegiada['valor'], privilegiada['do_cofre'] = senhas.obter(olt, 'privilegiado', perguntar=perguntar)
        return privilegiada['valor']

    try:
        with SessaoOlt(olt, senha, arquivo_hosts, pedir_senha_privilegiada) as sessao:
            if not do_cofre:
                senhas.guardar(olt, senha)
            if privilegiada and not privilegiada['do_cofre']:
                senhas.guardar(olt, privilegiada['valor'], 'privilegiado')
            yield sessao
    except paramiko.AuthenticationException:
        senhas.esquecer(olt)
        raise SenhaRecusada('usuário ou senha recusados; a senha guardada foi apagada')
    except SenhaPrivilegiadaRecusada as erro:
        senhas.esquecer(olt, 'privilegiado')
        raise SenhaRecusada(f'{erro}; a senha do modo privilegiado guardada foi apagada')
