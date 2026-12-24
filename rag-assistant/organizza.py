import json
import re
from pathlib import Path

import requests
from docx import Document

from bozza import e_titolo
from config.settings import OLLAMA_MODEL, OLLAMA_URL
from dialogo import input, print
from verbale import vale_per

CARTELLA = Path(__file__).resolve().parent / "data" / "verbali"
MAX_DOMANDE = 5

# "alle 15 e 10 entrano i rappresentanti": da qui parte la seconda fase
INGRESSO = re.compile(
    r"(?:alle (?:ore )?[\w.:]+(?: e \w+)?,? )?"
    r"(?:entrano|si uniscono|arrivano) (?:\w+ ){0,3}rappresentanti",
    re.IGNORECASE,
)


# ── Modello ──────────────────────────────────────────────────

def chiedi_json(prompt, schema):
    """Come chiedi(), ma la risposta ha per forza la forma dello schema."""
    r = requests.post(OLLAMA_URL, timeout=300, json={
        "model": OLLAMA_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "format": schema,
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 3000},
    })
    r.raise_for_status()
    return json.loads(r.json()["message"]["content"])


# ── Bozza ────────────────────────────────────────────────────

def leggi_punti(path):
    """Punti della bozza con la loro fase. Lo 0 è intestazione e chiusura."""
    punti = [{"n": 0, "titolo": "Intestazione e chiusura: classe, data, orari, "
                                "presidente, segretario, docenti assenti", "fase": 0, "intero": ""}]
    fase = 1
    for p in Document(path).paragraphs:
        t = p.text.strip()
        if not e_titolo(t) or t.startswith("VERBALE"):
            continue
        if "FASE" in t and not t.startswith("PUNTO"):
            fase = 2 if t.startswith("SECONDA") else 1
            continue
        m = re.match(r"PUNTO (\d+)[\s–-]*(.*)", t)
        n = int(m.group(1)) if m else punti[-1]["n"] + 1
        punti.append({"n": n, "titolo": m.group(2) if m else t,
                      "fase": fase, "intero": t})
    return punti


# ── 1. Dividere ──────────────────────────────────────────────

ETICHETTA = re.compile(r"([A-ZÈ][\w'’ ]{1,25}): ")   # "PDP: ", "Uscite: "


def dividi(testo):
    """Le frasi con un'etichetta si dividono da sole e la conservano:
    "PDP: due vecchi, uno nuovo" -> "PDP: due vecchi", "PDP: uno nuovo"."""
    gruppi = []
    for frase in re.split(r"(?<=[.!?])\s+|\n+", testo.strip()):
        m = ETICHETTA.match(frase)
        if m or not gruppi or gruppi[-1][0]:
            gruppi.append([m.group(1) if m else "", frase])
        else:
            gruppi[-1][1] += " " + frase

    voci = []
    for etichetta, pezzo in gruppi:
        if not pezzo.strip():
            continue
        for voce in dividi_pezzo(pezzo):
            if etichetta and not voce.lower().startswith(etichetta.lower()):
                voce = f"{etichetta}: {voce}"
                voci.append(voce.strip().rstrip("."))
        # se una voce è solo l'inizio di un'altra, tengo la più completa
        return [v for i, v in enumerate(voci) if not any(
            a.startswith(v + " ") or (a == v and j < i)
            for j, a in enumerate(voci) if j != i)]


def dividi_pezzo(testo):
    schema = {"type": "object", "required": ["informazioni"], "properties": {
        "informazioni": {"type": "array", "items": {"type": "string"}}}}
    return chiedi_json(f"""Dividi questi appunti in informazioni singole.

Regole:
- Una sola informazione per voce, nell'ordine in cui compare.
- Copia le parole degli appunti. Non aggiungere, spiegare o riassumere.
- Non saltare nulla. Tieni sempre numeri, date, orari e nomi.
- Ogni voce deve capirsi da sola: se serve, ripeti il soggetto.
- Un evento resta in una voce sola, con data, luogo e tutte le persone.
- Non trasformare gli appunti in frasi: "male matematica" resta così.

APPUNTI:
{testo}""", schema)["informazioni"]


def parole_perse(testo, informazioni):
    """Numeri e parole lunghe degli appunti che non sono in nessuna voce."""
    def parole(t):
        return {p for p in re.findall(r"\w+", t.lower())
                if len(p) > 4 or p.isdigit()}
    return sorted(parole(testo) - parole(" ".join(informazioni)))


# ── 2. Assegnare ─────────────────────────────────────────────

def assegna(voci, punti):
    """Il modello propone un punto; se non è sicuro usa -1 o fa una domanda."""
    if not voci:
        return
    numeri = [p["n"] for p in punti]
    schema = {"type": "object", "required": ["voci"], "properties": {
        "voci": {"type": "array", "items": {
            "type": "object", "required": ["id", "punto", "domanda"],
            "properties": {
                "id": {"type": "integer"},
                "punto": {"type": "integer", "enum": numeri + [-1]},
                "domanda": {"type": "string"},
            }}}}}
    elenco_punti = "\n".join(f"{p['n']}: {p['titolo']}" for p in punti)
    elenco_voci = "\n".join(f"{v['id']}: {v['testo']}" for v in voci)
    risposta = chiedi_json(f"""Sei il segretario di un consiglio di classe.
Assegna ogni informazione al punto del verbale a cui appartiene.

PUNTI:
{elenco_punti}

INFORMAZIONI:
{elenco_voci}

Regole:
- Restituisci tutte le informazioni, ognuna una volta sola.
- Se non appartiene chiaramente a un punto, usa punto -1. Non tirare a indovinare
  e non usare "varie ed eventuali", a meno che gli appunti dicano "varie".
- "domanda": di solito vuota. Scrivi una domanda breve solo se l'informazione
  è ambigua o si contraddice con un'altra, e senza risposta il verbale
  sarebbe sbagliato.""", schema)["voci"]

    proposte = {r["id"]: r for r in risposta}
    for v in voci:
        r = proposte.get(v["id"], {})
        v["punto"] = r.get("punto", -1)
        domanda = r.get("domanda", "").strip()
        v["domanda"] = domanda if domanda.endswith("?") else ""
        # ingresso e assenze dei rappresentanti: lo so già, non serve chiedere
        if v["fase"] == 2 and re.search(r"rappresentanti|\bmanca|assent",
                                        v["testo"], re.IGNORECASE):
            for p in punti:
                if "RAPPRESENTANTI" in p["titolo"]:
                    v["punto"], v["domanda"] = p["n"], ""


# ── 3. Domande a te ──────────────────────────────────────────

def chiedi_numero(testo, validi):
    while True:
        r = input(testo).strip().lower()
        if r in validi:
            return r
        print(f"   Scrivi uno di questi: {', '.join(validi)}")


def scegli_punto(v, punti):
    """Chiede dove mettere una voce. Restituisce None se va scartata."""
    print(f"\n❓ Dove metto: \"{v['testo']}\"?")
    for p in punti:
        print(f"   {p['n']:>2}  {p['titolo'][:65]}")
    r = chiedi_numero("   Numero del punto, x per scartarla: ",
                      [str(p["n"]) for p in punti] + ["x"])
    return None if r == "x" else int(r)


def sposta(v, punti):
    v["punto"] = scegli_punto(v, punti)
    fase = next((p["fase"] for p in punti if p["n"] == v["punto"]), 0)
    if v["fase"] == 1 and fase == 2:
        print("   ⚠️ Era tra soli docenti: ora la leggeranno anche i genitori.")
        if chiedi_numero("   Confermi? (s/n): ", ["s", "n"]) == "n":
            sposta(v, punti)


def mostra(voci, punti):
    print("\n" + "=" * 60)
    for p in punti:
        sue = [v for v in voci if v["punto"] == p["n"]]
        if sue:
            print(f"\n{p['n']}. {p['titolo'][:65]}")
            for v in sue:
                print(f"   [{v['id']}] {v['testo']}")
    print("\n" + "=" * 60)


# ── Tutto insieme ────────────────────────────────────────────

def organizza(bozza, appunti):
    # classe: decide quali punti "solo classi..." valgono
    m = re.search(r"\b[1-5][A-Z]{3,5}\b", appunti)
    classe = m.group() if m else input("❓ Di quale classe è il verbale? "
                                       ).strip().upper()
    punti = [p for p in leggi_punti(bozza) if vale_per(p["titolo"], classe)]
    due_fasi = any(p["fase"] == 2 for p in punti)

    # divido le due fasi PRIMA di passare gli appunti al modello
    ingresso = INGRESSO.search(appunti)
    taglio = ingresso.start() if ingresso and due_fasi else len(appunti)
    print("Divido gli appunti...")
    voci = []
    for fase, pezzo in ((1, appunti[:taglio]), (2, appunti[taglio:])):
        voci += [{"testo": t, "fase": fase} for t in dividi(pezzo)]
    for i, v in enumerate(voci, 1):
        v["id"] = i

    if due_fasi and not ingresso:
        for v in voci:
            print(f"   [{v['id']}] {v['testo']}")
        r = chiedi_numero(
            "❓ Da quale numero iniziano genitori e alunni? (0 = mai): ",
            [str(i) for i in range(len(voci) + 1)])
        for v in voci:
            v["fase"] = 2 if 0 < int(r) <= v["id"] else 1

    perse = parole_perse(appunti, [v["testo"] for v in voci])
    if perse:
        print(f"⚠️ Parole degli appunti che non ritrovo: {', '.join(perse)}")
        extra = input("   Se manca qualcosa scrivilo qui, altrimenti Invio: ")
        if extra.strip():
            voci.append({"id": len(voci) + 1, "testo": extra.strip(), "fase": 1})

    print("Assegno ai punti...")
    for fase in (1, 2):
        assegna([v for v in voci if v["fase"] == fase],
                [p for p in punti if p["fase"] in (0, fase)])

    # domande: prima i dubbi sul contenuto, poi le voci senza un posto
    for v in [v for v in voci if v["domanda"]][:MAX_DOMANDE]:
        print(f"\n❓ \"{v['testo']}\"\n   {v['domanda']}")
        r = input("   Risposta (Invio per saltare): ").strip()
        if r:
            v["testo"] += f" (precisazione: {r})"
    for v in voci:
        if v["punto"] == -1:
            sposta(v, punti)

    # controllo finale: decidi sempre tu
    while True:
        voci = [v for v in voci if v["punto"] is not None]
        mostra(voci, punti)
        r = chiedi_numero("Numero tra [ ] da spostare, Invio se va bene: ",
                          [""] + [str(v["id"]) for v in voci])
        if not r:
            break
        sposta(next(v for v in voci if str(v["id"]) == r), punti)

    return {"classe": classe, "voci": [
        {k: v[k] for k in ("id", "fase", "punto", "testo")} for v in voci]}


if __name__ == "__main__":
    appunti = (CARTELLA / "appunti.txt").read_text(encoding="utf-8")
    risultato = organizza(CARTELLA / "bozza.docx", appunti)
    uscita = CARTELLA / "appunti_organizzati.json"
    uscita.write_text(json.dumps(risultato, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print(f"Salvato: {uscita}")