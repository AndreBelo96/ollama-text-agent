import json
import re

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from bozza import analizza, e_giallo
from config.settings import BOZZE
from dialogo import input, print
from organizza import CARTELLA, chiedi_json, leggi_punti
from verbale import (compila_presenze, compila_punto, elimina,
                     leggi_precedente, scrivi, scrivi_cella, scrivi_voti,
                     vale_per)

CLASSI = BOZZE / "classi.json"

# ── Domande ──────────────────────────────────────────────────

def domanda(testo):
    return input(f"❓ {testo} ").strip()

def scegli_assenti(nomi, trovati, chi):
    """Mostra l'elenco e fa confermare gli assenti."""
    print(f"\n{chi}:")
    for i, nome in enumerate(nomi, 1):
        print(f"   {i:>2}  {nome}{'   <- assente' if nome in trovati else ''}")
    while True:
        r = domanda("Invio se va bene, oppure i numeri degli assenti "
                    "(es. 1,4; 0 = nessuno):")
        if not r:
            return trovati
        numeri = [int(x) for x in re.findall(r"\d+", r)]
        if all(0 <= n <= len(nomi) for n in numeri):
            return [nomi[n - 1] for n in numeri if n]
        print("   Numero non in elenco.")

def chiedi_voti(cosa, presenti=None):
    """presenti: se indicato, controlla che i voti tornino."""
    while True:
        r = domanda(f"{cosa}: favorevoli, contrari, astenuti (es. 8,0,0):")
        n = [int(x) for x in re.findall(r"\d+", r)]
        if len(n) != 3:
            print("   Servono tre numeri.")
        elif presenti is not None and sum(n) != presenti:
            print(f"   Fanno {sum(n)} voti, ma i presenti sono {presenti}.")
        else:
            voti = dict(zip(("favorevoli", "contrari", "astenuti"), n))
            if n[1]:
                voti["nomi_contrari"] = [domanda("Chi ha votato contro?")]
            return voti

# ── Dati della classe: si chiedono una volta sola ────────────

def estrai_docenti(testo):
    """Da "informatica Belotti, matematica Rinaldi" a [[materia, nome], ...]."""
    schema = {"type": "object", "required": ["docenti"], "properties": {
        "docenti": {"type": "array", "items": {
            "type": "object", "required": ["materia", "nome"],
            "properties": {"materia": {"type": "string"},
                           "nome": {"type": "string"}}}}}}
    trovati = chiedi_json(f"""Estrai i docenti e la loro materia dal testo.
Copia nomi e materie come sono scritti, senza aggiungere nulla.
Se un docente ha più materie, uniscile con "/".

TESTO: {testo}""", schema)["docenti"]
    return [[d["materia"].strip().capitalize(), d["nome"].strip()]
            for d in trovati if d["nome"].strip().lower() in testo.lower()]

def chiedi_docenti():
    docenti = []
    print("\nDimmi materie e docenti, anche tutti insieme e a parole tue.")
    while True:
        r = domanda("Docenti:")
        if r:
            docenti += [d for d in estrai_docenti(r) if d not in docenti]
        for i, (materia, nome) in enumerate(docenti, 1):
            print(f"   {i:>2}  {materia}: {nome}")
        r = domanda("Invio se è completo, + per aggiungerne, "
                    "un numero per toglierlo:")
        if r.isdigit() and 0 < int(r) <= len(docenti):
            docenti.pop(int(r) - 1)
        elif not r and docenti:
            return docenti

def salva_classi(tutte):
    CLASSI.write_text(json.dumps(tutte, ensure_ascii=False, indent=2),
                      encoding="utf-8")

def dati_classe(classe):
    tutte = {}
    if CLASSI.exists():
        tutte = json.loads(CLASSI.read_text(encoding="utf-8"))
    if classe not in tutte:
        print(f"\nNon conosco ancora la {classe}: te lo chiedo solo stavolta.")
        vecchio = domanda("Hai un suo vecchio verbale? Percorso, o Invio:")
        if vecchio:
            p = leggi_precedente(vecchio.strip('"'))
            nuova = {k: p[k] for k in ("coordinatore", "segretario", "docenti")}
            rapp = p["rappresentanti"]
            meta = next(i for i, x in enumerate(rapp) if "genitori" in x)
            nuova["alunni"] = [x for x in rapp[1:meta] if x]
            nuova["genitori"] = [x for x in rapp[meta + 1:] if x]
        else:
            nuova = {"coordinatore": domanda("Coordinatore:"),
                     "segretario": domanda("Segretario:"),
                     "docenti": chiedi_docenti()}
            for chi in ("alunni", "genitori"):
                r = domanda(f"Rappresentanti {chi}, separati da virgola:")
                nuova[chi] = [x.strip() for x in re.split(
                    r"[,;]|\.\s|\se\s", r) if x.strip()]
        nuova["uda"] = {}
        tutte[classe] = nuova
        salva_classi(tutte)
    return tutte

def trova_assenti(frasi, docenti):
    """Cerca i cognomi nelle frasi con "assente"; chiede quelli sconosciuti."""
    testo = " ".join(r for r in frasi.splitlines()
                     if re.search(r"assent|\bmanca", r, re.IGNORECASE))
    trovati = []

    def uguale(t):
        return t.lower().replace("’", "'")

    for nome in re.findall(r"\b[A-Z][\w'’]+", testo):
        if re.match(r"Assent|Manca", nome):
            continue
        chi = [d for d in docenti if uguale(nome) in uguale(d[1])]
        if not chi:
            materia = domanda(f"{nome} è assente ma non è in elenco. "
                              "Che materia insegna? (Invio = ignora)")
            if materia:
                docenti.append([materia.capitalize(), nome])
                chi = [docenti[-1]]
        trovati += [d[1] for d in chi if d[1] not in trovati]
    return trovati

# ── Modello, con controlli ───────────────────────────────────

PAROLE_NUMERO = {p: n for n, p in enumerate(
    "due tre quattro cinque sei sette otto nove dieci".split(), 2)}

def numeri(testo):
    """Numeri del testo, anche scritti a parole: "sei" vale 6."""
    trovati = {int(n) for n in re.findall(r"\d+", testo)}
    return trovati | {PAROLE_NUMERO[p] for p in re.findall(r"\w+", testo.lower())
                      if p in PAROLE_NUMERO}

def valori_spazi(frase, fatti):
    """Un valore per ogni [...]; vuoto se negli appunti non c'è."""
    quanti = frase.count("[...]")
    schema = {"type": "object", "required": ["valori"], "properties": {
        "valori": {"type": "array", "items": {"type": "string"},
                   "minItems": quanti, "maxItems": quanti}}}
    valori = chiedi_json(f"""Completa gli spazi [...] di questa frase.

FRASE: {frase}

APPUNTI:
{fatti}

Regole:
- Un valore per ogni [...], nell'ordine: sono {quanti}.
- Usa solo gli appunti. Se il dato non c'è, scrivi una stringa vuota.
- Non ripetere parole già scritte nella frase accanto allo spazio.
- Scrivi gli orari così: 14.10""", schema)["valori"]
    # un numero che non è negli appunti è inventato: meglio chiederlo
    return [v.strip() if numeri(v) <= numeri(fatti) else "" for v in valori]

def pulisci(testo):
    """Toglie elenchi numerati e segnaposto come [inserire data]."""
    testo = re.sub(r"\s*\b(?:(?:in data|del|il|di|alle) )?\[[^\]]*\]", "", testo)
    testo = re.sub(r"(^|\n|(?<!\bn)[.;:]\s+)\d{1,2}[.)]\s+(?=[A-ZÈ])", r"\1",
                   testo)
    return re.sub(r"\s+", " ", testo).strip()

def scrivi_testo(fatti):
    schema = {"type": "object", "required": ["testo"],
              "properties": {"testo": {"type": "string"}}}
    testo = chiedi_json(f"""Scrivi un paragrafo del verbale di un consiglio di classe.

APPUNTI:
{fatti}

Regole:
- Un unico testo continuo: niente elenchi, numerazione o parti da completare.
- Italiano formale, terza persona, tempo presente.
- Al massimo una o due frasi per ogni appunto, unendo quelli simili.
- Usa SOLO gli appunti: niente cause, giudizi, proposte o dettagli in più.
- Riporta tutti gli appunti, con numeri, date e nomi identici.
- Non scrivere che qualcosa è stato esaminato, verificato o deliberato
  se gli appunti non lo dicono.""", schema)["testo"]
    return pulisci(testo)

def rivedi(n, titolo, appunti, avvisi):
    """Mostra il paragrafo e te lo fa approvare o riscrivere."""
    testo = scrivi_testo(appunti)
    detti = numeri(appunti)
    while True:
        print(f"\n── Punto {n} ──\n{testo}")
        in_piu = numeri(testo) - detti
        persi = numeri(appunti) - numeri(testo)
        if in_piu:
            print(f"   ⚠️ Numeri che non hai detto: {sorted(in_piu)}")
        if persi:
            print(f"   ⚠️ Numeri degli appunti che mancano: {sorted(persi)}")
        r = domanda("Invio = va bene, oppure dimmi cosa cambiare:")
        if not r:
            if in_piu or persi:
                avvisi.append(f"Punto {n}: ricontrolla i numeri")
            return testo
        detti |= numeri(r)
        testo = correggi(testo, r)

def correggi(testo, richiesta):
    schema = {"type": "object", "required": ["testo"],
              "properties": {"testo": {"type": "string"}}}
    return chiedi_json(f"""Correggi questo paragrafo di un verbale.

PARAGRAFO: {testo}

CORREZIONE RICHIESTA: {richiesta}

Regole:
- Cambia solo ciò che è richiesto e lascia identico il resto.
- Non aggiungere altre informazioni.""", schema)["testo"].strip()

def leggi_uda(fatti):
    # forma "UDA 1 lettere 7 ore": la legge il codice, senza modello
    ore = [{"uda": int(u), "disciplina": d.strip(), "ore": int(h)}
           for u, d, h in re.findall(
               r"UDA (\d+)[ :,]+([^\d\n]+?)[ :,]+(\d+)", fatti, re.IGNORECASE)]
    if len(ore) == len(fatti.splitlines()):
        return ore
    schema = {"type": "object", "required": ["ore"], "properties": {
        "ore": {"type": "array", "items": {
            "type": "object", "required": ["disciplina", "uda", "ore"],
            "properties": {"disciplina": {"type": "string"},
                           "uda": {"type": "integer"},
                           "ore": {"type": "integer"}}}}}}
    return chiedi_json(f"""Estrai le ore di educazione civica dagli appunti:
disciplina, numero dell'UDA e ore. "Civica" è l'argomento, non una disciplina. Non sommare e non aggiungere nulla.

APPUNTI:
{fatti}""", schema)["ore"]

# ── Pezzi del Word ───────────────────────────────────────────

def tabella_uda(doc, dopo, ore, docenti):
    """Costruisce la tabella delle ore. I totali li fa Python."""
    uda = sorted({o["uda"] for o in ore})
    discipline = list(dict.fromkeys(
        [d for d, _ in docenti] + [o["disciplina"] for o in ore]))
    tab = doc.add_table(rows=0, cols=len(uda) + 1)

    bordi = OxmlElement("w:tblBorders")
    for lato in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{lato}")
        for k, v in (("val", "single"), ("sz", "4"), ("color", "000000")):
            b.set(qn(f"w:{k}"), v)
        bordi.append(b)
    tab._tbl.tblPr.append(bordi)

    def riga(*valori):
        for cella, valore in zip(tab.add_row().cells, valori):
            cella.text = str(valore)

    def somma(u, disciplina=None):
        return sum(o["ore"] for o in ore if o["uda"] == u
                   and disciplina in (None, o["disciplina"]))

    riga("disciplina", *(f"UDA {u}" for u in uda))
    for d in discipline:
        riga(d, *(f"{somma(u, d)}h" if somma(u, d) else "" for u in uda))
    riga("Totale", *(f"{somma(u)}h" for u in uda))
    dopo._p.addnext(tab._tbl)

def abbina_disciplina(nome, docenti):
    """"scienze" -> "Scienze naturali"; se è ambiguo lo chiede."""
    trovate = [d for d, _ in docenti if d.lower() == nome.lower()] or \
              [d for d, _ in docenti if nome.lower() in d.lower()]
    if len(trovate) == 1:
        return trovate[0]
    scelte = trovate or [d for d, _ in docenti]
    print(f"\nNegli appunti c'è \"{nome}\":")
    for i, d in enumerate(scelte, 1):
        print(f"   {i:>2}  {d}")
    while True:
        r = domanda(f"Quale materia è? Numero, o Invio per aggiungere "
                    f"\"{nome}\" alla tabella:")
        if not r:
            return nome.capitalize()
        if r.isdigit() and 0 < int(r) <= len(scelte):
            return scelte[int(r) - 1]
        print("   Numero non in elenco.")

def riempi_giallo(p, risposte, appunti, avvisi):
    """Per ogni (istruzione) propone il valore trovato negli appunti."""
    testo = p.text
    while m := re.search(r"(?:XX )?(\([^)]+\))", testo):
        chiave = m.group(1)
        prima, dopo = testo[:m.start()], testo[m.end():]
        if chiave == "(specificare)" or chiave not in risposte:
            frase = f"{prima}[...]{dopo}"
            trovato = valori_spazi(frase, appunti)[0]
            trovato = str(PAROLE_NUMERO.get(trovato.lower(), trovato))
            if len(trovato) > 60:  # troppo lungo: non è il dato cercato
                trovato = ""
            aiuto = f" [Invio = {trovato}]" if trovato else ""
            risposte[chiave] = (domanda(f"...{prima[-45:]}{chiave}{aiuto}:")
                                or trovato or "_____")
            if trovato and risposte[chiave] != trovato:
                avvisi.append(f"Hai scritto \"{risposte[chiave]}\" ma negli "
                              f"appunti c'è \"{trovato}\": {chiave}")
            if prima.rstrip().endswith("meta"):
                risposte["(specificare la meta)"] = risposte[chiave]
        testo = prima + risposte[chiave] + dopo
    scrivi(p, testo)

def compila_civica(doc, campo, fatti, info, avvisi):
    ore = leggi_uda(fatti)
    if not ore or not {o["ore"] for o in ore} <= numeri(fatti):
        return False
    for o in ore:
        o["disciplina"] = abbina_disciplina(o["disciplina"], info["docenti"])
    righe = []
    for u in sorted({o["uda"] for o in ore}):
        if str(u) not in info["uda"]:
            info["uda"][str(u)] = domanda(f"Titolo dell'UDA {u}:")
        righe.append(f"UDA {u}: {info['uda'][str(u)]}")
    p = campo["elemento"]
    tabella_uda(doc, p, ore, info["docenti"])
    scrivi(p, "; ".join(righe) + ".")
    if len(ore) != len(fatti.splitlines()):
        avvisi.append("Educazione civica: controlla che la tabella abbia "
                      "tutti gli appunti")
    return True

# ── Tutto insieme ────────────────────────────────────────────

def compila(bozza, dati, uscita):
    doc = Document(bozza)
    classe, avvisi = dati["classe"], []
    tutte = dati_classe(classe)
    info = tutte[classe]
    numero_di = {p["intero"]: p for p in leggi_punti(bozza)}

    def fatti(n, fase=None):
        return "\n".join(v["testo"] for v in dati["voci"] if v["punto"] == n
                         and fase in (None, v["fase"]))

    tutti_appunti = "\n".join(v["testo"] for v in dati["voci"])

    # 1. presenti: servono subito per controllare i voti
    trovati = trova_assenti(fatti(0), info["docenti"])
    docenti = [nome for _, nome in info["docenti"]]
    assenti = scegli_assenti(docenti, trovati, "Docenti")
    presenti = len(docenti) - len(assenti)

    campi = analizza(doc)
    for c in campi:
        punto = numero_di.get(c["sezione"], numero_di[""])
        c["n"], c["fase"] = punto["n"], punto["fase"]
        c["titolo"] = punto["titolo"]
        if "seduta è tolta" in c["contesto"]:
            c["n"] = 0

    # 2. punti che non riguardano la classe
    esclusi = {c["n"] for c in campi
               if c["tipo"] == "solo" and not vale_per(c["sezione"], classe)}
    paragrafi, attuale = {}, None
    for p in doc.paragraphs:
        t = p.text.strip()
        if t in numero_di and t:
            attuale = numero_di[t]["n"]
            paragrafi[attuale] = (p, [])
        elif "FASE" in t and t.isupper() or "seduta è tolta" in t:
            attuale = None
        elif attuale is not None:
            paragrafi[attuale][1].append(p)
    for n in esclusi:
        titolo, blocco = paragrafi[n]
        compila_punto(n, titolo, blocco, {"classe": classe}, avvisi)
    campi = [c for c in campi if c["n"] not in esclusi]

    # 3. parti in giallo: si tengono solo se servono
    i = 0
    while i < len(campi):
        if campi[i]["tipo"] != "giallo":
            i += 1
            continue
        gruppo = [campi[i]]
        while (i + len(gruppo) < len(campi)
               and campi[i + len(gruppo)]["n"] == gruppo[0]["n"]
               and gruppo[-1]["elemento"]._p.getnext()
               is campi[i + len(gruppo)]["elemento"]._element):
            gruppo.append(campi[i + len(gruppo)])
        del campi[i:i + len(gruppo)]
        # tutto tra parentesi = istruzione per chi compila, non testo
        if re.fullmatch(r"\(.*\)", gruppo[0]["contesto"], re.DOTALL):
            for c in gruppo:
                elimina(c["elemento"])
            avvisi.append("Tolta un'istruzione della bozza, controlla se ti "
                          f"riguarda: {gruppo[0]['contesto'][:70]}...")
            continue

        print(f"\nPunto {gruppo[0]['n']}, parte facoltativa:")
        print(f"   {gruppo[0]['contesto'][:150]}...")
        if gruppo[0]["n"] and fatti(gruppo[0]["n"]):
            print(f"   Appunti: {fatti(gruppo[0]['n'])}")
        if domanda("Serve? (s/n):").lower() != "s":
            for c in gruppo:
                elimina(c["elemento"])
            continue
        risposte, voti = {}, None
        for c in gruppo:
            p = c["elemento"]
            if p.text.startswith("Favorevoli"):
                voti = chiedi_voti("Votazione")
            elif (re.search(r"\([^)]+\)", p.text) and "cognome e nome"
                  not in re.sub(r"\([^)]+\)", "", p.text)):
                riempi_giallo(p, risposte, tutti_appunti, avvisi)
            elif any(e_giallo(r) for r in p.runs):
                avvisi.append(f"In giallo, da finire a mano: {p.text[:50]}...")
        if voti:
            scrivi_voti([c["elemento"] for c in gruppo], voti)

    # 4. spazi, testi, tabelle
    voti_punto = {}
    for c in campi:
        p, n = c["elemento"], c["n"]

        if c["tipo"] == "spazi" and p.text.startswith("Favorevoli"):
            tutti = re.search(r"da tutti|unanim", fatti(n), re.IGNORECASE)
            if tutti and c["fase"] < 2:
                voti = {"favorevoli": presenti, "contrari": 0, "astenuti": 0}
            else:
                voti = chiedi_voti(f"Punto {n}",
                                   presenti if c["fase"] < 2 else None)
            voti_punto[n] = voti
            scrivi_voti([p], voti)
        elif c["tipo"] == "spazi" and p.text.startswith("VERBALE N"):
            prec = re.search(r"(?:numero|n\.) ?(\d+)", fatti(1))
            numero = str(int(prec.group(1)) + 1) if prec else ""
            aiuto = f" [Invio = {numero}]" if numero else ""
            numero = domanda(f"Numero di questo verbale{aiuto}:") or numero
            scrivi(p, re.sub(r"_{3,}", numero or "_____", p.text))
        elif c["tipo"] == "spazi":
            if n in voti_punto:
                scrivi_voti([p], voti_punto[n])
            frase = re.sub(r"_{3,}", "[...]", p.text)
            # "del [...] ottobre u.s.": il mese della bozza può essere sbagliato
            frase = re.sub(r"seduta del .*? u\.s\.", "seduta del [...] u.s.",
                           frase)
            if "[...]" in frase:
                noti = (f"{fatti(n)}\nClasse: {classe}\n"
                        f"Coordinatore e presidente: {info['coordinatore']}\n"
                        f"Segretario: {info['segretario']}")
                for valore in valori_spazi(frase, noti):
                    if not valore:
                        mostra = frase.replace("[...]", "[?]", 1)
                        valore = domanda(f"{mostra[:160]}\n   [?] =") or "_____"
                    frase = frase.replace("[...]", valore, 1)
                scrivi(p, frase)

        elif c["tipo"] == "testo":
            appunti = fatti(n)
            if not appunti:
                print(f"\nPunto {n}: {c['titolo'][:70]}")
                appunti = domanda("Nessun appunto. Scrivilo qui, oppure "
                                  "Invio = \"Punto non trattato.\":")
            if not appunti:
                scrivi(p, "Punto non trattato.")
                continue
            if ("CIVICA" in c["titolo"] and re.search(r"\bUDA \d", appunti)
                    and compila_civica(doc, c, appunti, info, avvisi)):
                continue
            scrivi(p, rivedi(n, c["titolo"], appunti, avvisi))

        elif c["tipo"] == "tabella":
            if "docente" in c["contesto"]:
                compila_presenze(p, [tuple(d) for d in info["docenti"]], assenti)
            elif "rappresentanti" in c["contesto"]:
                nomi = info["alunni"] + info["genitori"]
                if re.search(r"\bmanca|assent", fatti(n), re.IGNORECASE):
                    print("\nDagli appunti risulta che manca qualcuno.")
                via = scegli_assenti(nomi, [], "Rappresentanti")
                if not via and re.search(r"\bmanca|assent", fatti(n),
                                         re.IGNORECASE):
                    avvisi.append("Gli appunti dicono che manca un "
                                  "rappresentante, ma non ne hai segnato nessuno")
                elenco = []
                for r in p.rows:
                    titolo = r.cells[1].text
                    if "rappresentanti" in titolo:
                        elenco = list(info["genitori" if "genitori" in titolo
                                           else "alunni"])
                    elif elenco:
                        nome = elenco.pop(0)
                        scrivi_cella(r.cells[1], nome)
                        scrivi_cella(r.cells[3 if nome in via else 2], "X")
            else:
                avvisi.append(f"Tabella da compilare a mano: {c['contesto']}")

        elif c["tipo"] == "firme":
            for i, cella in enumerate(p.rows[0].cells):
                chi = "segretario" if "egretario" in cella.text else "coordinatore"
                scrivi_cella(p.cell(1, i), info[chi])
    for p in doc.paragraphs:
        if "_____" in p.text:
            avvisi.append(f"Spazi ancora vuoti: {p.text[:60]}...")
    salva_classi(tutte)
    doc.save(uscita)
    return avvisi

if __name__ == "__main__":
    dati = json.loads((CARTELLA / "appunti_organizzati.json")
                      .read_text(encoding="utf-8"))
    uscita = CARTELLA / f"verbale_{dati['classe']}.docx"
    avvisi = compila(CARTELLA / "bozza.docx", dati, uscita)
    print(f"\nCreato: {uscita}")
    for a in avvisi:
        print(f"[ATTENZIONE] {a}")
    print("Rileggilo tutto prima di consegnarlo.")