import os
import queue
import re
import shutil
import threading
import tkinter as tk
import json
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from voce import trascrivi

import dialogo
from bozza import analizza
from compila import CLASSI, compila
from config.settings import BOZZE, CREATI
from main import setup_rag
from organizza import leggi_punti, organizza
from rag import rispondi



FONT = ("Arial", 11)

# I thread non possono toccare la finestra: mettono qui le modifiche
# e la finestra le esegue da sola, 20 volte al secondo.
DA_FARE = queue.Queue()


def esegui(modifica):
    DA_FARE.put(modifica)


def controlla_coda(finestra):
    while not DA_FARE.empty():
        DA_FARE.get()()
    finestra.after(50, controlla_coda, finestra)


class Chat(scrolledtext.ScrolledText):
    """Riquadro dei messaggi, usato da tutte e due le schede."""

    def __init__(self, padre):
        super().__init__(padre, wrap=tk.WORD, font=FONT, state=tk.DISABLED,
                         height=10)
        self.tag_config("tu", foreground="#2255cc", font=(*FONT, "bold"))
        self.tag_config("risposta", foreground="#1a7a1a")
        self.tag_config("domanda", foreground="#222222", font=(*FONT, "bold"))
        self.tag_config("info", foreground="#666666")
        self.tag_config("avviso", foreground="#cc7700")
        self.tag_config("errore", foreground="#cc0000")

    def scrivi(self, testo, stile="info"):
        """Si può chiamare anche da un thread."""
        def aggiorna():
            self.config(state=tk.NORMAL)
            self.insert(tk.END, testo + "\n", stile)
            self.config(state=tk.DISABLED)
            self.see(tk.END)
        esegui(aggiorna)

    def svuota(self):
        self.config(state=tk.NORMAL)
        self.delete("1.0", tk.END)
        self.config(state=tk.DISABLED)


class Casella(tk.Text):
    """Dove scrivi: Invio manda, Maiusc+Invio va a capo."""

    def __init__(self, padre, invia):
        super().__init__(padre, height=4, wrap=tk.WORD, font=FONT,
                         relief=tk.SOLID, borderwidth=1, padx=6, pady=6)

        def premuto(evento):
            invia()
            return "break"   # non aggiunge anche la riga vuota
        self.bind("<Return>", premuto)
        self.bind("<Shift-Return>", lambda e: None)

    def leggi(self):
        return self.get("1.0", tk.END).strip()

    def vuota(self):
        self.delete("1.0", tk.END)

# ── Scheda 1: domande sui documenti ──────────────────────────

class SchedaChiedi(ttk.Frame):
    def __init__(self, padre):
        super().__init__(padre, padding=10)
        self.index = None

        basso = ttk.Frame(self)
        basso.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        self.testo = Casella(basso, self.invia)
        self.testo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.bottone = ttk.Button(basso, text="Invia", command=self.invia,
                                  state=tk.DISABLED)
        self.bottone.pack(side=tk.RIGHT, padx=(8, 0))
        self.stato = ttk.Label(self, text="Carico i documenti...")
        self.stato.pack(side=tk.BOTTOM, anchor="w", pady=(6, 0))
        self.chat = Chat(self)
        self.chat.pack(fill=tk.BOTH, expand=True)

        threading.Thread(target=self.carica, daemon=True).start()

    def imposta_stato(self, testo):
        esegui(lambda: self.stato.config(text=testo))

    def carica(self):
        try:
            self.index = setup_rag()
            self.imposta_stato("Pronto")
            esegui(lambda: self.bottone.config(state=tk.NORMAL))
        except Exception as e:
            self.imposta_stato("Non disponibile")
            self.chat.scrivi(f"Errore: {e}", "errore")

    def invia(self):
        domanda = self.testo.leggi()
        if not domanda or str(self.bottone["state"]) == tk.DISABLED:
            return
        self.testo.vuota()
        self.bottone.config(state=tk.DISABLED)
        self.chat.scrivi(f"Tu: {domanda}\n", "tu")
        threading.Thread(target=self.rispondi, args=(domanda,),
                         daemon=True).start()

    def rispondi(self, domanda):
        passi = {"retrieval": "Cerco nei documenti...",
                 "generation": "Scrivo la risposta..."}
        try:
            risposta, fonti, _, _ = rispondi(
                self.index, domanda,
                lambda passo, testo: self.imposta_stato(passi.get(passo, "")))
            self.chat.scrivi(f"{risposta}\n", "risposta")
            elenco = "\n".join(f"  [{i}] {f}" for i, f in enumerate(fonti, 1))
            self.chat.scrivi("Controlla sempre la fonte.", "avviso")
            self.chat.scrivi(f"Fonti:\n{elenco}\n" + "─" * 50, "info")
        except Exception as e:
            self.chat.scrivi(f"Errore: {e}\n", "errore")
        self.imposta_stato("Pronto")
        esegui(lambda: self.bottone.config(state=tk.NORMAL))


# ── Scheda 2: creare un file da una bozza ────────────────────

class SchedaCrea(ttk.Frame):
    def __init__(self, padre):
        super().__init__(padre, padding=10)
        self.risposte = queue.Queue()
        self.in_attesa = False
        self.fermato = False
        self.creato = None
        BOZZE.mkdir(parents=True, exist_ok=True)
        CREATI.mkdir(parents=True, exist_ok=True)

        # riga in alto: scelta della bozza
        alto = ttk.Frame(self)
        alto.pack(fill=tk.X)
        ttk.Label(alto, text="Bozza:").pack(side=tk.LEFT)
        self.scelta = ttk.Combobox(alto, state="readonly", font=FONT)
        self.scelta.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.aggiungi = ttk.Button(alto, text="Aggiungi bozza...",
                                   command=self.aggiungi_bozza)
        self.aggiungi.pack(side=tk.LEFT)

        # in basso: risposta scritta e pulsanti rapidi
        basso = ttk.Frame(self)
        basso.pack(side=tk.BOTTOM, fill=tk.X)
        self.testo = Casella(basso, self.rispondi)
        self.testo.config(state=tk.DISABLED)
        self.testo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.invia = ttk.Button(basso, text="Rispondi", state=tk.DISABLED,
                                command=self.rispondi)
        self.invia.pack(side=tk.RIGHT, padx=(8, 0))
        self.rapidi = ttk.Frame(self, height=30)
        self.rapidi.pack(side=tk.BOTTOM, fill=tk.X, pady=6)

        # al centro: appunti sopra e chat sotto, con il bordo trascinabile
        centro = tk.PanedWindow(self, orient=tk.VERTICAL, sashwidth=8,
                                sashrelief=tk.RAISED)
        centro.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        sopra, sotto = ttk.Frame(centro), ttk.Frame(centro)
        centro.add(sopra, height=260, minsize=100)
        centro.add(sotto, minsize=150)

        ttk.Label(sopra, text="Appunti:").pack(anchor="w", pady=(0, 2))
        self.appunti = scrolledtext.ScrolledText(sopra, wrap=tk.WORD,
                                                 font=FONT, height=5)
        comandi = ttk.Frame(sopra)
        comandi.pack(side=tk.BOTTOM, fill=tk.X, pady=8)
        self.avvia = ttk.Button(comandi, text="Crea file", command=self.inizia)
        self.avvia.pack(side=tk.LEFT)
        self.vocale = ttk.Button(comandi, text="Carica vocale...",
                                 command=self.carica_vocale)
        self.vocale.pack(side=tk.LEFT, padx=(8, 0))
        self.stato = ttk.Label(comandi)
        self.annulla = ttk.Button(comandi, text="Annulla", state=tk.DISABLED,
                                  command=self.ferma)
        self.annulla.pack(side=tk.LEFT, padx=8)
        self.stato.pack(side=tk.LEFT)
        self.apri = ttk.Button(comandi, text="Apri il file", state=tk.DISABLED,
                               command=lambda: os.startfile(self.creato))
        self.apri.pack(side=tk.RIGHT)
        self.appunti.pack(fill=tk.BOTH, expand=True)

        self.chat = Chat(sotto)
        self.chat.pack(fill=tk.BOTH, expand=True)
        self.aggiorna_bozze()

    # -- bozze --

    def aggiorna_bozze(self, scegli=None):
        nomi = sorted(p.stem for p in BOZZE.glob("*.docx")
                      if not p.name.startswith("~$"))
        self.scelta["values"] = nomi
        if nomi:
            self.scelta.set(scegli or nomi[0])
        else:
            self.chat.scrivi("Non ci sono ancora bozze: premi "
                             "\"Aggiungi bozza\" e scegli un file Word.")

    def aggiungi_bozza(self):
        file = filedialog.askopenfilename(filetypes=[("Word", "*.docx")])
        if not file:
            return
        origine = Path(file)
        try:
            punti, campi = leggi_punti(file), analizza(file)
        except Exception as e:
            messagebox.showerror("Bozza", f"Non riesco a leggere il file: {e}")
            return
        destinazione = BOZZE / origine.name
        if destinazione.exists() and not messagebox.askyesno(
                "Bozza", f"\"{origine.stem}\" c'è già. La sostituisco?"):
            return
        if origine.resolve() != destinazione.resolve():
            shutil.copy(origine, destinazione)
        self.aggiorna_bozze(origine.stem)

        def quanti(tipo):
            return sum(c["tipo"] == tipo for c in campi)
        self.chat.scrivi(
            f"Aggiunta \"{origine.stem}\": {len(punti) - 1} punti, "
            f"{quanti('testo')} testi da scrivere, {quanti('spazi')} righe con "
            f"spazi, {quanti('tabella')} tabelle, {quanti('giallo')} righe in "
            "giallo.")
        for c in campi:
            if c["tipo"] == "tabella" and not re.search(
                    r"docente|rappresentanti", c["contesto"]):
                self.chat.scrivi("Tabella che non conosco, per ora da compilare "
                                 f"a mano: {c['contesto']}", "avviso")
        if len(campi) < 3:
            self.chat.scrivi("Ho trovato pochissimo da compilare: forse questa "
                             "bozza è fatta in un modo che non conosco.", "avviso")

    # -- domande: il lavoro gira in un thread e aspetta la risposta --

    def chiedi(self, domanda):
        """Prende il posto di input(). Viene chiamata dal thread."""
        esegui(lambda: self.mostra_domanda(domanda))
        risposta = self.risposte.get()
        if risposta is None:
            raise dialogo.Annullato
        return risposta

    def mostra_domanda(self, domanda):
        self.chat.scrivi(domanda.strip(), "domanda")
        self.in_attesa = True
        self.testo.config(state=tk.NORMAL)
        self.invia.config(state=tk.NORMAL)
        self.testo.focus()

        proposta = re.search(r"\[Invio = (.+?)\]", domanda)
        if "(s/n)" in domanda:
            pulsanti = [("Sì", "s"), ("No", "n")]
        elif proposta:
            pulsanti = [(f"Usa: {proposta.group(1)}", "")]
        elif "Punto non trattato" in domanda:
            pulsanti = [("Punto non trattato", "")]
        elif re.search(r"va bene|completo", domanda):
            pulsanti = [("Va bene", "")]
        elif "Invio per aggiungere" in domanda:
            pulsanti = [("Aggiungi", "")]
        elif "Invio" in domanda:
            pulsanti = [("Salta", "")]
        else:
            pulsanti = []
        for nome, valore in pulsanti:
            ttk.Button(self.rapidi, text=nome,
                       command=lambda v=valore, n=nome: self.rispondi(v, n)
                       ).pack(side=tk.LEFT, padx=(0, 8))
        if "Percorso" in domanda:
            ttk.Button(self.rapidi, text="Scegli file...",
                       command=self.scegli_file).pack(side=tk.LEFT)

    def scegli_file(self):
        file = filedialog.askopenfilename(filetypes=[("Word", "*.docx")])
        if file:
            self.rispondi(file)

    def rispondi(self, valore=None, etichetta=None):
        if not self.in_attesa:
            return
        if valore is None:
            valore = self.testo.leggi()
        self.chiudi_domanda()
        self.chat.scrivi(f"Tu: {etichetta or valore or '(Invio)'}\n", "tu")
        self.risposte.put(valore)

    def chiudi_domanda(self):
        self.in_attesa = False
        self.testo.vuota()
        self.testo.config(state=tk.DISABLED)
        self.invia.config(state=tk.DISABLED)
        for w in self.rapidi.winfo_children():
            w.destroy()

    # -- vocale --

    def carica_vocale(self):
        file = filedialog.askopenfilename(filetypes=[
            ("Audio", "*.m4a *.mp3 *.wav *.ogg *.opus *.aac *.mp4 *.3gp"),
            ("Tutti i file", "*.*")])
        if file:
            self.occupato(True)
            threading.Thread(target=self.ascolta, args=(file,),
                             daemon=True).start()

    def ascolta(self, file):
        def avanzamento(testo):
            if self.fermato:
                raise dialogo.Annullato
            esegui(lambda: self.stato.config(text=testo))
        try:
            nomi = set()
            if CLASSI.exists():
                for c in json.loads(CLASSI.read_text("utf-8")).values():
                    nomi |= {nome for _, nome in c["docenti"]}
            testo = trascrivi(file, sorted(nomi), avanzamento)
            if testo:
                esegui(lambda: self.appunti.insert(tk.END, testo + "\n"))
                self.chat.scrivi("Vocale trascritto. Rileggi gli appunti, "
                                 "soprattutto nomi, date e numeri, poi premi "
                                 "\"Crea file\".", "avviso")
            else:
                self.chat.scrivi("Non ho sentito parole in questo file.",
                                 "avviso")
        except dialogo.Annullato:
            self.chat.scrivi("Trascrizione annullata.", "avviso")
        except Exception as e:
            self.chat.scrivi(f"Errore: {e}", "errore")
        esegui(lambda: self.occupato(False))

    # -- creazione --

    def inizia(self):
        appunti = self.appunti.get("1.0", tk.END).strip()
        if not self.scelta.get() or not appunti:
            messagebox.showinfo("Crea file", "Scegli una bozza e scrivi gli "
                                             "appunti.")
            return
        self.risposte = queue.Queue()
        self.chat.svuota()
        self.occupato(True)
        dialogo.collega(self.chat.scrivi, self.chiedi)
        threading.Thread(target=self.lavora, daemon=True,
                         args=(self.scelta.get(), appunti)).start()

    def lavora(self, nome, appunti):
        try:
            bozza = BOZZE / f"{nome}.docx"
            dati = organizza(bozza, appunti)
            uscita = CREATI / f"{nome} {dati['classe']}.docx"
            n = 2
            while uscita.exists():   # non sovrascrive mai un file già creato
                uscita = CREATI / f"{nome} {dati['classe']} ({n}).docx"
                n += 1
            avvisi = compila(bozza, dati, uscita)
            for a in avvisi:
                self.chat.scrivi(f"⚠️ {a}", "avviso")
            self.chat.scrivi(f"\nCreato: {uscita.name}\n"
                             "Rileggilo tutto prima di consegnarlo.", "risposta")
            self.creato = uscita
            esegui(lambda: self.apri.config(state=tk.NORMAL))
        except dialogo.Annullato:
            self.chat.scrivi("Annullato: non ho creato nessun file.", "avviso")
        except Exception as e:
            self.chat.scrivi(f"Errore: {e}", "errore")
        esegui(lambda: self.occupato(False))

    def ferma(self):
        self.fermato = True
        self.annulla.config(state=tk.DISABLED)
        self.chat.scrivi("Mi fermo appena possibile...", "avviso")
        self.chiudi_domanda()
        self.risposte.put(None)

    def occupato(self, si):
        for w in (self.avvia, self.aggiungi, self.vocale):
            w.config(state=tk.DISABLED if si else tk.NORMAL)
        self.scelta.config(state=tk.DISABLED if si else "readonly")
        self.annulla.config(state=tk.NORMAL if si else tk.DISABLED)
        if si:
            self.fermato = False
            self.apri.config(state=tk.DISABLED)
        else:
            self.stato.config(text="")
            self.chiudi_domanda()


if __name__ == "__main__":
    finestra = tk.Tk()
    finestra.title("Assistente scuola")
    finestra.geometry("1000x900")
    schede = ttk.Notebook(finestra)
    schede.add(SchedaChiedi(schede), text="  Chiedi  ")
    schede.add(SchedaCrea(schede), text="  Crea file  ")
    schede.pack(fill=tk.BOTH, expand=True)
    controlla_coda(finestra)
    finestra.mainloop()