from dotenv import load_dotenv
from config.settings import *

import requests
import chromadb

from llama_index.core import (
    VectorStoreIndex,
    SimpleDirectoryReader,
    StorageContext,
    Settings
)

from llama_index.vector_stores.chroma import ChromaVectorStore

from llama_index.llms.ollama import Ollama
from llama_index.embeddings.ollama import OllamaEmbedding


# ─────────────────────────────────────────────────────────────
# ENV
# ─────────────────────────────────────────────────────────────

load_dotenv()

# ─────────────────────────────────────────────────────────────
# MODEL SETUP
# ─────────────────────────────────────────────────────────────

def setup_models():
    """
    Configura:
    - LLM
    - embedding model
    - chunking globale
    """

    print("Loading models...")

    Settings.llm = Ollama(
        model=OLLAMA_MODEL,
        request_timeout=120
    )

    Settings.embed_model = OllamaEmbedding(
        model_name=EMBED_MODEL
    )

    Settings.chunk_size = CHUNK_SIZE
    Settings.chunk_overlap = CHUNK_OVERLAP

# ─────────────────────────────────────────────────────────────
# VECTOR STORE SETUP
# ─────────────────────────────────────────────────────────────

def setup_vector_store():
    """ Configura ChromaDB. """

    chroma_client = chromadb.PersistentClient(
        path=str(CHROMA_PATH)
    )

    chroma_collection = chroma_client.get_or_create_collection(
        COLLECTION_NAME
    )

    vector_store = ChromaVectorStore(
        chroma_collection=chroma_collection
    )

    storage_context = StorageContext.from_defaults(
        vector_store=vector_store
    )

    return (
        chroma_collection,
        vector_store,
        storage_context
    )

# ─────────────────────────────────────────────────────────────
# INDEX BUILDING
# ─────────────────────────────────────────────────────────────

def build_index(storage_context):
    """
    Costruisce l'indice: documenti -> chunk -> embedding -> ChromaDB
    """

    print("Building index...")

    documents = load_documents()

    index = VectorStoreIndex.from_documents(
        documents,
        storage_context=storage_context,
        show_progress=True
    )

    return index

# ─────────────────────────────────────────────────────────────
# LOAD EXISTING INDEX
# ─────────────────────────────────────────────────────────────

def load_existing_index( vector_store, storage_context ):
    """ Carica indice già esistente. """

    print("Loading existing index...")

    return VectorStoreIndex.from_vector_store(
        vector_store,
        storage_context=storage_context
    )

# ─────────────────────────────────────────────────────────────
# MAIN RAG SETUP
# ─────────────────────────────────────────────────────────────

def setup_rag():
    """ Setup completo pipeline RAG. """

    print("Setting up RAG pipeline...\n")

    # setup modelli
    setup_models()

    # setup db vettoriale
    (
        chroma_collection,
        vector_store,
        storage_context
    ) = setup_vector_store()

    # se indice già presente
    if chroma_collection.count() > 0:

        print(
            f"Found existing DB with "
            f"{chroma_collection.count()} chunks\n"
        )

        index = load_existing_index(
            vector_store,
            storage_context
        )

    else:
        raise RuntimeError("Nessun documento caricato: esegui prima python ingest.py")

    return index
