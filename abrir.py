"""Abre a janela do OLT Manager."""

import sys
from pathlib import Path

import webview

from interface.ponte import Ponte

# Empacotado, os arquivos da janela ficam na pasta temporária do executável.
PASTA = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'interface'


def main():
    ponte = Ponte()
    janela = webview.create_window('OLT Manager', str(PASTA / 'janela.html'), js_api=ponte, width=1220, height=800,
                                   min_size=(960, 640), background_color='#EEF1F4')
    ponte._janela = janela
    webview.start(icon=str(PASTA / 'icone.ico'))


if __name__ == '__main__':
    main()
