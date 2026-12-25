import re

import requests
from rank_bm25 import BM25Okapi

from config.settings import GLOSSARIO, OLLAMA_MODEL, OLLAMA_URL, TOP_K
from main import setup_vector_store
from tabelle import SEGNO

PAROLE_VUOTE = set(
    "il lo la i gli le un uno una di a da in con su per tra fra e o ma se che "
    "chi cui non del dello della dei degli delle al allo alla ai agli alle dal "
    "dalla dai nel nella nei negli nelle sul sulla sui è sono ho ha hanno devo "
    "deve fare cosa come quando dove quale quali mi si ci durante l d".split()
)

def parole(testo):
    return [
        p for p in re.findall(r"\w+", testo.lower())
        if p not in PAROLE_VUOTE
    ]

def espandi_sigle(domanda):
    """Aggiunge alla domanda il significato delle sigle."""
    note = [
        f"{sigla} = {significato}"
        for sigla, significato in GLOSSARIO.items()
        if re.search(rf"\b{sigla}\b", domanda, re.IGNORECASE)
    ]
    return f"{domanda} ({'; '.join(note)})" if note else domanda

def trova_persone(testi, domanda):
    """Cognomi della domanda presenti in elenchi come "ROSSI M. (2-3)"
    o "ROSSI (2-3)". Restituisce coppie (cognome, nome)."""
    p = [x for x in parole(domanda) if len(x) > 2 and x.isalpha()]
    tutto = "\n".join(testi)
    persone = []
    for i, x in enumerate(p):
        iniziali = re.findall(
            rf"\b{x.upper()}['’]? *([A-Z]?)\.? *\( *\d", tutto
        )
        if not iniziali:
            continue
        # il nome è la parola accanto, se l'iniziale corrisponde
        vicine = p[i + 1:i + 2] + p[max(0, i - 1):i]
        nome = next((v for v in vicine if v[0].upper() in iniziali), "")
        persone.append((x, nome))
    return persone

def contiene_persona(testo, persone):
    for x, y in persone:
        if y:
            schema = rf"\b{x}\s+({y}\b|{y[0]}\.(?!\w)|{y[0]} *\()|\b{y}\s+{x}\b"
        else:
            schema = rf"\b{x}\b"
        if re.search(schema, testo, re.IGNORECASE):
            return True
    return False

def pagina_di(id_, meta):
    """Chiave della pagina; nei file senza pagine ogni chunk fa da sé."""
    pagina = meta.get("page_label")
    return (meta["percorso"], pagina) if pagina else (meta["percorso"], id_)

def ricomponi(pezzi):
    """Riunisce i chunk di una pagina, senza ripetere le parti in comune."""
    testo = pezzi[0]["testo"]
    for c in pezzi[1:]:
        nuovo = c["testo"]
        comune = next(
            (n for n in range(min(len(testo), len(nuovo)), 0, -1)
             if testo.endswith(nuovo[:n])),
            0,
        )
        testo += ("" if comune else "\n") + nuovo[comune:]
    return {"testo": testo, "meta": pezzi[0]["meta"]}

def cerca(index, domanda, top_k=TOP_K):
    """Ricerca ibrida: per significato + per parole esatte."""
    collection, _, _ = setup_vector_store()
    dati = collection.get(include=["documents", "metadatas"])
    if not dati["ids"]:
        return []

    chunk = {
        id_: {"testo": testo, "meta": meta}
        for id_, testo, meta in zip(
            dati["ids"], dati["documents"], dati["metadatas"]
        )
    }

    # 1. per significato (embedding)
    nodi = index.as_retriever(similarity_top_k=20).retrieve(domanda)
    per_significato = [n.node.node_id for n in nodi]

    # 2. per parole esatte (BM25)
    bm25 = BM25Okapi([parole(c["testo"]) or [""] for c in chunk.values()])
    punti = bm25.get_scores(parole(domanda))
    ordinati = sorted(zip(chunk, punti), key=lambda x: x[1], reverse=True)
    per_parole = [id_ for id_, p in ordinati[:20] if p > 0]

    # 3. unione: vince chi è in alto nelle due classifiche
    totale = {}
    for classifica in (per_significato, per_parole):
        for posizione, id_ in enumerate(classifica):
            totale[id_] = totale.get(id_, 0) + 1 / (60 + posizione)
    migliori = sorted(totale, key=totale.get, reverse=True)

    # 4. persone: i chunk col nome entrano per primi, partendo dal
    #    documento che parla dell'argomento (domanda senza il nome)
    persone = trova_persone(dati["documents"], domanda)
    nomi = {parola for coppia in persone for parola in coppia}
    argomento = [p for p in parole(domanda) if p not in nomi]
    voto_file = {}
    for c, p in zip(chunk.values(), bm25.get_scores(argomento)):
        f = c["meta"]["percorso"]
        voto_file[f] = max(voto_file.get(f, 0), p)

    con_nome = sorted(
        (id_ for id_, c in chunk.items() if contiene_persona(c["testo"], persone)),
        key=lambda id_: voto_file[chunk[id_]["meta"]["percorso"]],
        reverse=True,
    )

    # se il documento sull'argomento non cita la persona, non si forza nulla
    file_top = max(voto_file, key=voto_file.get)
    if persone and not any(
            chunk[i]["meta"]["percorso"] == file_top for i in con_nome
    ):
        con_nome = []
        # prima i risultati del documento sull'argomento
        migliori.sort(key=lambda i: chunk[i]["meta"]["percorso"] != file_top)

    # 5. trovato un chunk, si passa al modello la pagina intera
    pagine = {}
    for id_, c in chunk.items():
        pagine.setdefault(pagina_di(id_, c["meta"]), []).append(c)

    ordine = [id_ for id_ in con_nome[:top_k // 2] + migliori if id_ in chunk]
    scelte = list(dict.fromkeys(
        pagina_di(id_, chunk[id_]["meta"]) for id_ in ordine
    ))[:top_k]

    # 6. un documento corto (max 5 pagine) si legge tutto
    finali = []
    for p in scelte:
        sorelle = [q for q in pagine if q[0] == p[0]]
        finali += sorelle if len(sorelle) <= 5 else [p]
    return [ricomponi(pagine[p]) for p in dict.fromkeys(finali)]

def righe_persona(chunks, persone):
    """Trova le righe col nome e il titolo scritto sopra."""
    if not persone:
        return ""

    nome_in_elenco = re.compile(r"^[^\d(]{3,30}\(\s*\d")  # es. ROSSI M. (2-3)
    studente = re.compile(r"\b\d ?[A-Z]{3,}\b")           # es. Rossi, 3ALSA
    trovate = []

    for c in chunks:
        if c["meta"]["percorso"] != chunks[0]["meta"]["percorso"]:
            continue
        for riga in c["testo"].splitlines():
            if riga.startswith(SEGNO) and contiene_persona(riga, persone):
                trovate.append(f"- {nome_fonte(c)}: {riga[len(SEGNO):]}")
        righe = [r.strip() for r in c["testo"].splitlines()
                 if r.strip() and not r.startswith(SEGNO)]
        for i, riga in enumerate(righe):
            if not contiene_persona(riga, persone):
                continue
            sopra = [
                r for r in reversed(righe[:i])
                if len(re.findall(r"[A-Za-z]", r)) > 4
                and not nome_in_elenco.match(r) and not studente.search(r)
            ]
            if not sopra:
                continue
            # un titolo tutto maiuscolo basta da solo
            titolo = sopra[:1] if sopra[0].isupper() else sopra[:3][::-1]
            voce = f"- {nome_fonte(c)}: {' / '.join(titolo)} -> {riga}"
            if voce not in trovate:
                trovate.append(voce)

    return "\n".join(trovate[:5])

def nome_fonte(c):
    pagina = c["meta"].get("page_label")
    return c["meta"]["file_name"] + (f", pag. {pagina}" if pagina else "")

def crea_contesto(chunks):
    return "\n\n---\n\n".join(
        f"[Fonte {i}: {nome_fonte(c)}]\n{c['testo']}"
        for i, c in enumerate(chunks, 1)
    )

def chiedi(prompt):
    risposta = requests.post(
        OLLAMA_URL,
        json={
            "model": OLLAMA_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,
            "keep_alive": "30m",
            "options": {
                "temperature": 0,
                "num_ctx": 16384,
                "num_predict": 800,
            },
        },
        timeout=300,
    )
    risposta.raise_for_status()
    testo = risposta.json()["message"]["content"].strip()
    if not testo:
        raise RuntimeError("Il modello ha dato una risposta vuota.")
    return testo

def genera(domanda, contesto):
    sigle = "\n".join(f"- {s}: {t}" for s, t in GLOSSARIO.items())
    return chiedi(f"""Sei l'assistente di una scuola.

FONTI:
{contesto}

SIGLE:
{sigle}

REGOLE:
- Usa solo le fonti qui sopra e cita quelle usate, per esempio [Fonte 2].
- La prima frase risponde direttamente alla domanda. Se la domanda è da sì o
  no, inizia con "Sì", "No" oppure "Le fonti non lo dicono".
- Massimo 6 frasi o punti. Niente premesse, riassunti o consigli generici.
- Se la domanda è su cosa deve fare una persona, elenca in ordine:
  1) il suo compito, copiando anche i numeri tra parentesi;
  2) gli obblighi per tutti, con gli orari (per esempio appello e
     contrappello);
  3) cosa dipende da dati che mancano nelle fonti, come il suo orario o la
     sua classe. Non dedurli.
- Ogni riga che inizia con "▪" è una riga di tabella completa: prima il titolo
  della tabella, poi i valori. Non mescolare valori di righe diverse. Per
  sapere chi è primo confronta solo le righe con lo stesso titolo.
- Se ci sono RIGHE CON IL NOME, usale. Se c'è "->", a sinistra c'è il luogo o
  l'attività (conta di più la parte vicina alla freccia), a destra la persona.
  Riporta i numeri tra parentesi come sono.
- Se la domanda riguarda più casi, rispondi per ciascuno separatamente.
- Se manca una regola sul caso specifico ma c'è una regola generale che lo
  comprende, rispondi con quella e di' che le fonti non indicano eccezioni.
- Non sciogliere sigle che non sono nell'elenco SIGLE.
- Nelle graduatorie il titolo della tabella indica il ruolo (Esperti o Tutor)
  e il modulo è il titolo SOPRA i nomi, valido fino al titolo successivo.
  Usa solo le righe sotto il modulo chiesto e copia nome e punti dalla
  stessa riga.
- Se non c'è nulla di utile, scrivi: "Non trovo questa informazione nei documenti."

DOMANDA: {domanda}

RISPOSTA IN ITALIANO:""")

def valida(domanda, contesto, risposta):
    testo = chiedi(f"""Controlla se la risposta è sostenuta dalle fonti.

Fonti:
{contesto}

Domanda: {domanda}

Risposta da controllare: {risposta}

Se ci sono RIGHE CON IL NOME e la risposta non le usa, è ERRATA.
Se la risposta non risponde davvero alla domanda, è INCOMPLETA.

La prima riga deve contenere una sola parola:
VALIDA = tutto è nelle fonti e la domanda ha una risposta, anche se ricavata da una regola generale, purché la risposta lo dica
INCOMPLETA = manca qualcosa, oppure la risposta dice che l'informazione non c'è
ERRATA = contiene affermazioni che non sono nelle fonti
Nella seconda riga scrivi un breve motivo in italiano.""")

    trovato = re.search(r"\b(VALIDA|INCOMPLETA|ERRATA)\b", testo.upper())
    if not trovato:
        return "INCOMPLETA", "controllo non riuscito"
    motivo = testo[trovato.end():].strip(" *:.-\n")
    return trovato.group(1), motivo

def solo_pertinenti(chunks, persone):
    """Tiene i chunk col nome e i primi 2 altri, tutti dello stesso documento."""
    file_top = chunks[0]["meta"]["percorso"]
    stesso_file = [c for c in chunks if c["meta"]["percorso"] == file_top]
    con_nome = [c for c in stesso_file if contiene_persona(c["testo"], persone)]
    altri = [c for c in stesso_file if c not in con_nome]
    return con_nome + altri[:1]

def rispondi(index, domanda, avanzamento=lambda passo, testo: None):
    """Tutta la pipeline, usabile da qualsiasi interfaccia."""
    domanda = espandi_sigle(domanda)

    avanzamento("retrieval", None)
    chunks = cerca(index, domanda)
    if not chunks:
        avanzamento("retrieval", "0 chunk")
        return "Non trovo questa informazione nei documenti.", [], "INCOMPLETA", ""

    persone = trova_persone([c["testo"] for c in chunks], domanda)
    file_top = chunks[0]["meta"]["percorso"]
    if not any(contiene_persona(c["testo"], persone) for c in chunks
               if c["meta"]["percorso"] == file_top):
        persone = []
    righe = righe_persona(chunks, persone)
    if righe:
        chunks = solo_pertinenti(chunks, persone)
    avanzamento("retrieval", f"{len(chunks)} chunk")

    contesto = crea_contesto(chunks)
    if righe:
        contesto += f"\n\n---\n\nRIGHE CON IL NOME:\n{righe}"

    avanzamento("generation", None)
    risposta = genera(domanda, contesto)
    avanzamento("generation", "fatto")

    esito, motivo = "", ""

    # le righe trovate dal codice si vedono sempre, qualunque cosa dica il modello
    if righe:
        risposta = f"📌 Trovato nel documento:\n{righe}\n\n{risposta}"

    return risposta, [nome_fonte(c) for c in chunks], esito, motivo