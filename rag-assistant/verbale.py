import copy
import json
import re
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.text.paragraph import Paragraph

CARTELLA = Path(__file__).resolve().parent / "data" / "verbali"
MESI = ("gennaio febbraio marzo aprile maggio giugno luglio agosto "
        "settembre ottobre novembre dicembre").split()
ANNI = {"prime": 1, "seconde": 2, "terze": 3, "quarte": 4, "quinte": 5}


# ── Piccoli attrezzi per Word ────────────────────────────────

def scrivi(p, testo, giallo=False):
    """Cambia il testo di un paragrafo tenendo carattere e dimensione."""
    primo, *altri = p.runs
    for r in altri:
        r._r.getparent().remove(r._r)
    primo.text = testo
    primo.font.highlight_color = WD_COLOR_INDEX.YELLOW if giallo else None


def elimina(p):
    p._p.getparent().remove(p._p)


def scrivi_cella(cella, testo):
    p = cella.paragraphs[0]
    if p.runs:
        scrivi(p, testo)
    else:
        p.add_run(testo)


def riempi(p, *valori):
    """Sostituisce, in ordine, ogni serie di ____ con un valore."""
    valori = iter(valori)
    scrivi(p, re.sub(r"_{3,}", lambda m: str(next(valori, m.group())), p.text))


def e_gialla(p):
    return any(r.font.highlight_color == WD_COLOR_INDEX.YELLOW for r in p.runs)


# ── Verbale precedente: da qui prendo ciò che non cambia ─────

def leggi_precedente(path):
    doc = Document(path)
    testo = "\n".join(p.text for p in doc.paragraphs)

    def cerca(schema):
        m = re.search(schema, testo)
        if not m:
            raise ValueError(f"Nel verbale precedente non trovo: {schema}")
        return m.group(1).strip()

    docenti = [
        (r.cells[1].text.strip(), r.cells[2].text.strip())
        for r in doc.tables[0].rows[1:] if r.cells[2].text.strip()
    ]
    rappresentanti = next(
        t for t in doc.tables if "rappresentanti" in t.cell(0, 1).text
    )
    return {
        "numero": int(cerca(r"VERBALE N\. *(\d+)")),
        "data": cerca(r"Il giorno (\d+ \w+) \d{4}"),
        "classe": cerca(r"Classe (\d\w+)"),
        "coordinatore": cerca(r"Coordinatore di classe, prof\. (.+?) *;"),
        "segretario": cerca(r"Segretario, prof\. (.+?) *\."),
        "docenti": docenti,
        "rappresentanti": [r.cells[1].text.strip() for r in rappresentanti.rows],
    }


# ── Regole ───────────────────────────────────────────────────

def vale_per(titolo, classe):
    """Legge "(solo classi ...)" nel titolo e dice se riguarda la classe."""
    m = re.search(r"\(solo classi (.+?)\)", titolo)
    if not m:
        return True
    regola = m.group(1)
    if classe in re.findall(r"\b\d[A-Z]+\b", regola):
        return True
    indirizzo = "LSA" if classe.endswith("LSA") else "ITI"
    if "quinqu" in regola and classe[1] == "Q":
        return False
    anni = [n for parola, n in ANNI.items() if parola in regola]
    return int(classe[0]) in anni and indirizzo in regola


def esito(voti):
    """Trasforma i voti nella formula finale."""
    if voti["contrari"]:
        nomi = ", ".join(voti.get("nomi_contrari", [])) or "____________"
        return f"a maggioranza, con il voto contrario di {nomi}"
    if voti["astenuti"]:
        n = voti["astenuti"]
        return f"all’unanimità dei votanti, con {n} " + (
            "astenuto" if n == 1 else "astenuti")
    return "all’unanimità"


def scrivi_voti(blocco, voti):
    for p in blocco:
        if p.text.startswith("Favorevoli:"):
            scrivi(p, f"Favorevoli: {voti['favorevoli']}; "
                      f"contrari: {voti['contrari']}; "
                      f"astenuti: {voti['astenuti']}.")
        elif "unanimità/maggioranza" in p.text:
            scrivi(p, re.sub(r"all’unanimità/maggioranza.*",
                             esito(voti) + ".", p.text))


# ── Pezzi del verbale ────────────────────────────────────────

def compila_presenze(tabella, persone, assenti):
    """Scrive i docenti e mette la X su presente o assente."""
    righe = tabella.rows[1:]
    while len(tabella.rows) - 1 < len(persone):
        tabella._tbl.append(copy.deepcopy(righe[-1]._tr))
    for r in tabella.rows[len(persone) + 1:]:
        tabella._tbl.remove(r._tr)

    for n, (riga, persona) in enumerate(zip(tabella.rows[1:], persone), 1):
        manca = any(a.lower() in persona[-1].lower() for a in assenti)
        valori = [f"{n}.", *persona, "" if manca else "X", "X" if manca else ""]
        for cella, valore in zip(riga.cells, valori):
            scrivi_cella(cella, valore)


def dividi_in_punti(doc):
    """Restituisce {numero: (titolo, [paragrafi sotto])}."""
    punti, attuale = {}, None
    for p in doc.paragraphs:
        m = re.match(r"PUNTO (\d+)", p.text)
        if m:
            attuale = int(m.group(1))
            punti[attuale] = (p, [])
        elif p.text.startswith("SECONDA FASE") or "la seduta è tolta" in p.text:
            attuale = None
        elif attuale:
            punti[attuale][1].append(p)
    return punti


def compila_punto(n, titolo, blocco, dati, avvisi):
    pieni = [p for p in blocco if p.text.strip()]

    if not vale_per(titolo.text, dati["classe"]):
        scrivi(pieni[0], "Punto non trattato.")
        for p in pieni[1:]:
            elimina(p)
        return

    righe = [p for p in pieni if re.fullmatch(r"_+", p.text.strip())]
    if not righe:
        return
    testo = dati["punti"].get(str(n), "").strip()
    if not testo:
        scrivi(righe[0], "[DA COMPLETARE]", giallo=True)
        avvisi.append(f"Punto {n}: mancano gli appunti")
        return
    paragrafi = [t.strip() for t in testo.split("\n") if t.strip()]
    ultimo = righe[0]
    for t in paragrafi[1:]:
        nuovo = copy.deepcopy(righe[0]._p)
        ultimo._p.addnext(nuovo)
        ultimo = Paragraph(nuovo, righe[0]._parent)
        scrivi(ultimo, t)
    scrivi(righe[0], paragrafi[0])


def compila_delibere(blocco, dati, avvisi):
    """Punto 15: viaggio e uscite. Ciò che non serve viene tolto."""
    inizio = next((i for i, p in enumerate(blocco)
                   if "delibera del viaggio" in p.text), None)
    if inizio is None:
        return
    meta = next(i for i, p in enumerate(blocco)
                if "uscite didattiche della" in p.text)
    viaggio, uscite = blocco[inizio:meta], blocco[meta:]

    if dati.get("viaggio"):
        scrivi_voti(viaggio, dati["viaggio"])
        avvisi.append("Punto 15: completa a mano i dati del viaggio (in giallo)")
    else:
        for p in viaggio:
            elimina(p)

    if dati.get("uscite"):
        for p in uscite:
            if "(indicare il numero)" in p.text:
                scrivi(p, p.text.replace("(indicare il numero)",
                                         str(dati["uscite"]["numero"])))
        scrivi_voti(uscite, dati["uscite"])
    else:
        for p in uscite[:-1]:
            elimina(p)


# ── Tutto insieme ────────────────────────────────────────────

def compila(bozza, precedente, dati, uscita):
    doc = Document(bozza)
    prec = leggi_precedente(precedente)
    dati = {"classe": prec["classe"], "punti": {}, "assenti": [],
            "rappresentanti_assenti": [], **dati}
    avvisi = []

    data = datetime.strptime(dati["data"], "%d/%m/%Y")
    mese = MESI[data.month - 1]
    numero = dati.get("numero", prec["numero"] + 1)

    # 1. punti all'ordine del giorno
    punti = dividi_in_punti(doc)
    for n, (titolo, blocco) in punti.items():
        if n == 1:
            scrivi_voti(blocco, dati["voti_verbale"])
        if vale_per(titolo.text, dati["classe"]):
            compila_delibere(blocco, dati, avvisi)
        blocco = [p for p in blocco if p._p.getparent() is not None]
        compila_punto(n, titolo, blocco, dati, avvisi)

    # 2. frasi fisse
    for p in doc.paragraphs:
        t = p.text
        if t.startswith("VERBALE N."):
            riempi(p, numero)
        elif t.startswith("Il giorno"):
            if f" {mese} {data.year}" not in t:
                avvisi.append("La data non corrisponde al mese della bozza")
            riempi(p, data.day, dati["ora_inizio"], dati["classe"])
        elif t.startswith("Presiede la seduta"):
            riempi(p, prec["coordinatore"])
        elif t.startswith("verbalizza il Segretario"):
            riempi(p, prec["segretario"])
        elif "dichiara aperta la seduta" in t:
            riempi(p, dati["ora_inizio"])
        elif "si uniscono ai docenti" in t:
            riempi(p, dati["ora_seconda_fase"])
        elif "la seduta è tolta" in t:
            riempi(p, dati["ora_fine"])
        elif "della seduta del" in t:
            t = re.sub(r"verbale n\. _+", f"verbale n. {prec['numero']}", t)
            scrivi(p, re.sub(r"seduta del .*? u\.s\.",
                             f"seduta del {prec['data']} u.s.", t))
        elif t.startswith("(RIPETERE QUESTO FORMAT"):
            elimina(p)
        elif not dati.get("tirocinante") and e_gialla(p) and re.search(
                r"osservatore/|TFA Sostegno|percorsi abilitanti|il cui/la cui", t):
            elimina(p)

    # 3. tabelle
    for tab in doc.tables:
        prima = " ".join(c.text for c in tab.rows[0].cells)
        if "docente" in prima:
            compila_presenze(tab, prec["docenti"], dati["assenti"])
        elif "rappresentanti" in prima:
            for riga, nome in zip(tab.rows, prec["rappresentanti"]):
                if "rappresentanti" in nome or not nome:
                    continue
                manca = any(a.lower() in nome.lower()
                            for a in dati["rappresentanti_assenti"])
                scrivi_cella(riga.cells[1], nome)
                scrivi_cella(riga.cells[3 if manca else 2], "X")
        elif "il Segretario" in prima:
            scrivi_cella(tab.cell(1, 0), prec["segretario"])
            scrivi_cella(tab.cell(1, 1), prec["coordinatore"])

    # 4. controlli
    nomi = [nome for _, nome in prec["docenti"]]
    for a in dati["assenti"]:
        if sum(a.lower() in nome.lower() for nome in nomi) != 1:
            avvisi.append(f"Assente \"{a}\": non trovo un solo docente così")
    presenti = sum(not any(a.lower() in nome.lower() for a in dati["assenti"])
                   for nome in nomi)
    v = dati["voti_verbale"]
    votanti = v["favorevoli"] + v["contrari"] + v["astenuti"]
    if votanti != presenti:
        avvisi.append(f"Punto 1: {votanti} voti ma {presenti} docenti presenti")
    for p in doc.paragraphs:
        if e_gialla(p) and "DA COMPLETARE" not in p.text:
            avvisi.append(f"In giallo, da sistemare: {p.text[:60]}...")

    doc.save(uscita)
    return avvisi


if __name__ == "__main__":
    dati = json.loads((CARTELLA / "dati.json").read_text(encoding="utf-8"))
    uscita = CARTELLA / "verbale_compilato.docx"
    avvisi = compila(CARTELLA / "bozza.docx", CARTELLA / "precedente.docx",
                     dati, uscita)
    print(f"Creato: {uscita}")
    for a in avvisi:
        print(f"[ATTENZIONE] {a}")