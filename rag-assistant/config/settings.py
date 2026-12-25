from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DOCUMENTS_PATH = BASE_DIR / "data" / "documents"
CHROMA_PATH = BASE_DIR / "data" / "chroma_db"

OLLAMA_MODEL = "gemma4:12b-it-qat"
EMBED_MODEL = "bge-m3"
COLLECTION_NAME = "scuola_docs_v2"
MODELLO_VOCE = "large-v3-turbo"
COLLECTION_NAME = "scuola_docs_v3"
TOP_K = 6

GLOSSARIO = {
    "NAI": "Neo Arrivati in Italia, alunni stranieri non italofoni",
    "PDP": "Piano Didattico Personalizzato",
    "PEI": "Piano Educativo Individualizzato",
    "BES": "Bisogni Educativi Speciali",
    "DSA": "Disturbi Specifici dell'Apprendimento",
}

CHUNK_SIZE = 512
CHUNK_OVERLAP = 50

OLLAMA_URL = "http://localhost:11434/api/chat"

# Creazione file: una cartella di bozze per ogni scuola
SCUOLA = "natta"
BOZZE = BASE_DIR / "data" / "bozze" / SCUOLA
CREATI = BASE_DIR / "data" / "creati"