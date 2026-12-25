"""Legge le tabelle dei PDF e trasforma ogni riga in una frase completa."""
import re
from collections import Counter

import pdfplumber

SEGNO = "▪ "   # ogni riga di tabella comincia così

# parole tipiche delle intestazioni di colonna
INTESTAZIONI = re.compile(
    r"nominativo|\bnom[ei]\b|cognome|classe|docent|aula|attivit|spazio|ruolo|"
    r"protocollo|data\b|punt[io]|moduli|titoli|esp\.|disciplin|materia|\bore\b|"
    r"\banno\b|credit|total[ei]|vot[oi]|giorno|orario|referente|risultato|"
    r"unit|descrizione|sede|note", re.IGNORECASE)
NOME_CON_ORE = re.compile(r"^[A-ZÀ-Ü][^a-z]*\(\s*\d")   # ROSSI M. (2-3)


def righe_cella(cella):
    """Righe di una cella; ricuce quelle spezzate a metà parentesi."""
    righe = []
    for r in (cella or "").split("\n"):
        if righe and righe[-1].count("(") > righe[-1].count(")"):
            righe[-1] += r.strip()
        elif r.strip():
            righe.append(r.strip())
    return righe


def pulita(cella):
    return " ".join(righe_cella(cella))


def e_intestazione(riga):
    piene = [pulita(c) for c in riga if pulita(c)]
    trovate = sum(bool(INTESTAZIONI.search(c)) for c in piene)
    if len(piene) < 2:
        return False
    return trovate == 2 if len(piene) == 2 else trovate >= len(piene) / 2


def unisci_colonne(colonne, righe):
    """Le celle unite creano colonne fantasma: le fondo con quella a sinistra."""
    tenute, nomi = [], []
    for j, nome in enumerate(colonne):
        fantasma = righe and all(r[j] is None for r in righe)
        if fantasma and tenute:
            nomi[-1] = nomi[-1] or nome
        else:
            tenute.append(j)
            nomi.append(nome)
    return nomi, [[r[j] for j in tenute] for r in righe]


def frasi_tabella(tabella, contesto, precedente):
    """precedente: titolo e colonne della tabella prima, se questa continua."""
    larghezza = len(tabella[0])
    titolo, colonne, sezione = "", None, ""
    # continua la tabella di prima solo se ha le stesse colonne
    if precedente and len(precedente["colonne"]) == larghezza:
        colonne = precedente["colonne"]
        if not contesto:
            contesto, titolo = precedente["contesto"], precedente["titolo"]

    # titoli (una cella larga quanto la tabella), intestazioni e dati
    dati = []   # (sezione, riga)
    for riga in tabella:
        if not any(pulita(c) for c in riga):
            continue
        if larghezza > 1 and pulita(riga[0]) and all(c is None for c in riga[1:]):
            sezione = pulita(riga[0])
        elif not dati and e_intestazione(riga):
            colonne = [pulita(c) for c in riga]
            titolo, sezione = sezione or titolo, ""
        else:
            dati.append((sezione, riga))
    colonne = colonne or [""] * larghezza
    stato = {"contesto": contesto, "titolo": titolo, "colonne": colonne}
    if not dati:
        return [], stato

    nomi, righe = unisci_colonne(colonne, [r for _, r in dati])
    frasi = []

    def frase(sezione, celle):
        campi = [f"{n}: {v}" if n else v for n, v in celle if v]
        testa = [x for x in (contesto, titolo, sezione) if x]
        return SEGNO + " | ".join(testa + campi)

    # una cella alta quanto la tabella vale per tutte le righe
    for j in range(len(nomi) - 1, 0, -1):
        if (len(righe) > 2 and pulita(righe[0][j])
                and all(r[j] is None for r in righe[1:])):
            for v in righe_cella(righe[0][j]):
                frasi.append(frase("", [(nomi[j], v)]))
            for r in righe:
                r[j] = ""

    sopra = ""
    for (sezione, _), riga in zip(dati, righe):
        if not pulita(riga[0]) and len(riga) > 1:
            riga[0] = sopra   # prima cella unita in verticale
        sopra = riga[0]
        celle = list(zip(nomi, riga))
        elenchi = [(n, righe_cella(c)) for n, c in celle
                   if len(righe_cella(c)) > 1 and sum(
                       bool(NOME_CON_ORE.match(x)) for x in righe_cella(c))
                   >= len(righe_cella(c)) / 2]
        altre = [(n, pulita(c)) for n, c in celle
                 if (n, righe_cella(c)) not in elenchi]
        if len([v for _, v in altre if v]) > 1 or not elenchi:
            frasi.append(frase(sezione, altre))
        # elenco di docenti: una frase per ognuno, con il luogo accanto
        brevi = [(n, v) for i, (n, v) in enumerate(altre)
                 if i == 0 or len(v) < 25]
        for n, persone in elenchi:
            frasi += [frase(sezione, brevi + [(n, x)]) for x in persone]
    return frasi, stato


def accorcia(righe):
    """Titolo della tabella: le ultime righe scritte sopra, senza le note."""
    testo = " ".join(r for r in righe[-3:] if len(r) < 90)
    testo = re.sub(r"\([^)]{40,}\)", "", testo).strip(" :")
    return testo if len(testo) <= 110 else testo[-110:].split(" ", 1)[-1]


def leggi_pagine(path):
    """{indice pagina: testo}, solo per le pagine che hanno tabelle."""
    risultato, precedente = {}, None
    with pdfplumber.open(path) as pdf:
        conta = Counter()
        for p in pdf.pages:
            conta.update(set((p.extract_text() or "").splitlines()))
        ripetute = {r for r, n in conta.items()
                    if len(pdf.pages) > 2 and n >= len(pdf.pages) * 0.6}

        for i, p in enumerate(pdf.pages):
            tabelle = sorted((t for t in p.find_tables()
                              if len(t.extract()[0]) > 1),
                             key=lambda t: t.bbox[1])
            if not tabelle:
                precedente = None
                continue

            def righe_tra(alto, basso):
                if basso - alto < 5:
                    return []
                zona = p.crop((0, max(0, alto), p.width, min(p.height, basso)))
                return [r for r in (zona.extract_text() or "").splitlines()
                        if r.strip() and r not in ripetute]

            testo, frasi, fine = [], [], 0
            for t in tabelle:
                sopra = righe_tra(fine, t.bbox[1])
                testo += sopra
                nuove, precedente = frasi_tabella(
                    t.extract(), accorcia(sopra), precedente)
                frasi += nuove
                fine = max(fine, t.bbox[3])
            testo += righe_tra(fine, p.height)
            risultato[i] = "\n".join(testo + frasi)
    return risultato