"""Da un file audio al testo degli appunti. Tutto sul PC, niente online."""
import re

from config.settings import MODELLO_VOCE

_modello = None

ANNI = {"prima": 1, "seconda": 2, "terza": 3, "quarta": 4, "quinta": 5}
NUMERI = {"uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5}
ETICHETTE = "Andamento|PDP|Civica|Uscite|Sicurezza|Nelle varie"

def sistema(testo):
    """Riporta il parlato alla forma scritta che il programma conosce."""
    def classe(m):
        anno = ANNI.get(m.group(1).lower(), m.group(1))
        return f"{anno}{m.group(2).upper()}LSA"
    testo = re.sub(r"\b([1-5]|prima|seconda|terza|quarta|quinta)[ªa°]?[ ,]*"
                   r"([A-Z])[ .,]*L\.? ?S\.? ?A\b", classe, testo,
                   flags=re.IGNORECASE)
    testo = re.sub(r"\bP\.? ?D\.? ?P\b\.?", "PDP", testo, flags=re.IGNORECASE)
    testo = re.sub(r"\buda (\d+|uno|due|tre|quattro|cinque)\b",
                   lambda m: f"UDA {NUMERI.get(m.group(1).lower(), m.group(1))}",
                   testo, flags=re.IGNORECASE)
    return re.sub(rf"(^|[.!?]\s+|\n)({ETICHETTE})(?!:)(?! d(?:el|i))[, ]+",
                  lambda m: f"{m.group(1)}{m.group(2)}: ", testo)

def trascrivi(file, nomi, avanzamento):
    """nomi: parole da riconoscere bene, come i cognomi dei docenti."""
    global _modello
    if _modello is None:
        avanzamento("Carico il modello vocale (la prima volta lo scarica)...")
        from faster_whisper import WhisperModel
        _modello = WhisperModel(MODELLO_VOCE, device="cpu", compute_type="int8")

    suggerimento = ("Appunti del consiglio di classe 2CLSA. PDP, UDA 1, civica, "
                    "rappresentanti. " + ", ".join(nomi) + ".")
    pezzi, info = _modello.transcribe(
        str(file), language="it", initial_prompt=suggerimento, vad_filter=True)
    testo = []
    for p in pezzi:
        testo.append(p.text.strip())
        avanzamento(f"Trascrivo... {min(100, int(p.end / info.duration * 100))}%")
    return sistema(" ".join(testo))