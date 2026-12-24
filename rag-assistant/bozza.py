import re
import sys

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.table import Table
from pathlib import Path


def e_giallo(run):
    return run.font.highlight_color == WD_COLOR_INDEX.YELLOW


def e_titolo(testo):
    """PUNTO 1 – ... oppure una riga tutta maiuscola, parentesi escluse."""
    testo = re.sub(r"\(.*?\)", "", testo).strip()
    return bool(re.match(r"PUNTO \d+", testo)) or (
        testo.isupper() and len(testo) > 8 and testo[0] not in "-•*")


def analizza(path):
    """Elenca tutto ciò che nella bozza è da compilare, in ordine."""
    doc = Document(path) if isinstance(path, (str, Path)) else path
    campi, titolo = [], "INIZIO"

    def aggiungi(tipo, contesto):
        campi.append({"id": f"C{len(campi) + 1}", "tipo": tipo,
                      "sezione": titolo, "contesto": contesto,
                      "elemento": elemento})

    for elemento in doc.iter_inner_content():
        if isinstance(elemento, Table):
            righe = [[c.text.strip() for c in r.cells] for r in elemento.rows]
            if any("" in r[1:] for r in righe):
                aggiungi("tabella", " | ".join(x for x in righe[0] if x))
            elif any(re.search(r"_{3,}", x) for r in righe for x in r):
                aggiungi("firme", " | ".join(righe[0]))
            continue

        testo = elemento.text.strip()
        if not testo:
            continue
        if e_titolo(testo):
            titolo = testo
            solo = re.search(r"\((solo .+?)\)", testo)
            if solo:
                aggiungi("solo", solo.group(1))
            if "___" in testo:
                aggiungi("spazi", re.sub(r"_{3,}", "[...]", testo))
        elif re.fullmatch(r"_+", testo):
            aggiungi("testo", "scrivere cosa si è detto")
        elif any(e_giallo(r) for r in elemento.runs):
            aggiungi("giallo", testo)
        elif re.search(r"_{3,}", testo):
            aggiungi("spazi", re.sub(r"_{3,}", "[...]", testo))
    return campi


if __name__ == "__main__":
    ultima = None
    for c in analizza(sys.argv[1]):
        if c["sezione"] != ultima:
            ultima = c["sezione"]
            print(f"\n== {ultima[:75]}")
        print(f"  {c['id']:>4} {c['tipo']:<8} {c['contesto'][:90]}")