"""Dove finiscono messaggi e domande: nel terminale o nella finestra."""
import builtins

_scrivi = builtins.print
_chiedi = builtins.input


class Annullato(Exception):
    """L'utente ha premuto Annulla."""


def collega(scrivi, chiedi):
    global _scrivi, _chiedi
    _scrivi, _chiedi = scrivi, chiedi


def print(*parti):
    _scrivi(" ".join(str(p) for p in parti))


def input(testo=""):
    return _chiedi(testo)