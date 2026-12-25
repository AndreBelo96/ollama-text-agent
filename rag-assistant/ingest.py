import hashlib
from pathlib import Path
from collections import Counter

from llama_index.core import SimpleDirectoryReader, VectorStoreIndex

from config.settings import DOCUMENTS_PATH
from main import setup_models, setup_vector_store
from tabelle import leggi_pagine

ESTENSIONI = {".pdf", ".docx", ".txt", ".md"}


def file_hash(path):
    """Impronta del file: cambia se cambia il contenuto."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_metadata(path):
    """Etichette salvate insieme a ogni chunk."""
    path = Path(path)
    relativo = path.relative_to(DOCUMENTS_PATH)
    return {
        "file_name": path.name,
        "percorso": relativo.as_posix(),
        "tipo": relativo.parts[0] if len(relativo.parts) > 1 else "altro",
        "hash": file_hash(path),
    }

def togli_intestazioni(docs):
    """Toglie le righe ripetute su quasi tutte le pagine."""
    if len(docs) < 3:
        return

    conta = Counter()
    for d in docs:
        conta.update({r.strip() for r in d.text.splitlines() if r.strip()})
    ripetute = {r for r, n in conta.items() if n >= len(docs) * 0.6}

    # la prima pagina resta intera
    for d in docs[1:]:
        righe = [r for r in d.text.splitlines() if r.strip() not in ripetute]
        d.set_content("\n".join(righe))

def load_file(path):
    """Legge un file e scarta le pagine senza testo."""
    docs = SimpleDirectoryReader(
        input_files=[str(path)],
        file_metadata=build_metadata,
    ).load_data()

    if Path(path).suffix.lower() == ".pdf":
        for i, testo in leggi_pagine(path).items():
            if i < len(docs):
                docs[i].set_content(testo)

    togli_intestazioni(docs)
    docs = [d for d in docs if d.text.strip()]

    for d in docs:
        d.excluded_embed_metadata_keys = ["hash", "percorso"]
        d.excluded_llm_metadata_keys = ["hash", "percorso"]

    return docs


def ingest():
    setup_models()
    collection, _, storage_context = setup_vector_store()

    # cosa c'è già nel database: percorso -> hash
    salvati = {
        m["percorso"]: m["hash"]
        for m in collection.get(include=["metadatas"])["metadatas"]
    }

    # cosa c'è adesso nella cartella
    files = {
        p.relative_to(DOCUMENTS_PATH).as_posix(): p
        for p in DOCUMENTS_PATH.rglob("*")
        if p.suffix.lower() in ESTENSIONI and not p.name.startswith("~$")
    }

    # 1. file rimossi dalla cartella
    for percorso in salvati.keys() - files.keys():
        collection.delete(where={"percorso": percorso})
        print(f"[RIMOSSO]    {percorso}")

    # 2. file nuovi o modificati
    for percorso, path in sorted(files.items()):
        if salvati.get(percorso) == file_hash(path):
            print(f"[INVARIATO]  {percorso}")
            continue

        docs = load_file(path)
        if not docs:
            print(f"[SENZA TESTO] {percorso} (scansione? serve OCR)")
            continue

        if percorso in salvati:
            collection.delete(where={"percorso": percorso})

        VectorStoreIndex.from_documents(docs, storage_context=storage_context)
        print(f"[CARICATO]   {percorso}")

    print(f"\nChunk totali: {collection.count()}")


if __name__ == "__main__":
    ingest()