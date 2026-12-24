import tkinter as tk
from tkinter import scrolledtext
import threading
from main import setup_rag
from rag import rispondi

class RAGApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Assistente scuola")
        self.root.geometry("800x700")
        self.index = None
        self.build_ui()
        self.load_rag()

    def build_ui(self):
        # Header
        tk.Label(
            self.root,
            text="Assistente scuola",
            font=("Arial", 18, "bold")
        ).pack(pady=10)

        # Chat display
        self.chat_display = scrolledtext.ScrolledText(
            self.root,
            wrap=tk.WORD,
            font=("Arial", 11),
            state=tk.DISABLED,
            height=18
        )
        self.chat_display.pack(fill=tk.BOTH, expand=True, padx=15, pady=5)

        # Tag colori per chat
        self.chat_display.tag_config("you", foreground="#2255cc", font=("Arial", 11, "bold"))
        self.chat_display.tag_config("assistant", foreground="#1a7a1a", font=("Arial", 11))
        self.chat_display.tag_config("sources", foreground="#888888", font=("Arial", 9, "italic"))
        self.chat_display.tag_config("separator", foreground="#cccccc")
        self.chat_display.tag_config("valid", foreground="#1a7a1a", font=("Arial", 10))
        self.chat_display.tag_config("warning", foreground="#cc7700", font=("Arial", 10))
        self.chat_display.tag_config("error", foreground="#cc0000", font=("Arial", 10))

        # Pipeline status frame
        status_outer = tk.LabelFrame(
            self.root,
            text="Pipeline Status",
            font=("Arial", 10)
        )
        status_outer.pack(fill=tk.X, padx=15, pady=5)

        self.pipeline_labels = {}
        steps = [
            ("retrieval", "Ricerca nei documenti"),
            ("generation", "Scrittura risposta"),
        ]

        for key, label in steps:
            row = tk.Frame(status_outer)
            row.pack(anchor="w", padx=10, pady=1)
            tk.Label(row, text=label, font=("Arial", 10), width=22, anchor="w").pack(side=tk.LEFT)
            lbl = tk.Label(row, text="⏸ Idle", font=("Arial", 10), fg="gray", width=15, anchor="w")
            lbl.pack(side=tk.LEFT)
            self.pipeline_labels[key] = lbl

        # Input area
        input_frame = tk.Frame(self.root)
        input_frame.pack(fill=tk.X, padx=15, pady=10)

        self.user_input = tk.Text(
            input_frame,
            height=2,
            font=("Arial", 11),
            wrap=tk.WORD
        )
        self.user_input.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.user_input.bind("<Return>", lambda e: (self.send(), "break")[1])
        self.user_input.bind("<Shift-Return>", lambda e: None)

        self.send_button = tk.Button(
            input_frame,
            text="Send",
            command=self.send,
            width=8,
            height=2,
            state=tk.DISABLED
        )
        self.send_button.pack(side=tk.RIGHT, padx=(5, 0))

    def set_step(self, key, status, color):
        self.root.after(0, lambda: self.pipeline_labels[key].config(text=status, fg=color))

    def reset_steps(self):
        for key in self.pipeline_labels:
            self.set_step(key, "⏸ Idle", "gray")

    def append_chat(self, text, tag):
        def update():
            self.chat_display.config(state=tk.NORMAL)
            self.chat_display.insert(tk.END, text, tag)
            self.chat_display.config(state=tk.DISABLED)
            self.chat_display.see(tk.END)
        self.root.after(0, update)

    def load_rag(self):
        self.append_chat("Setting up RAG pipeline...\n", "sources")

        def run():
            try:
                self.index = setup_rag()
                self.root.after(0, self.on_rag_ready)
            except Exception as e:
                self.append_chat(f"Errore: {e}\n", "error")

        threading.Thread(target=run, daemon=True).start()

    def on_rag_ready(self):
        self.append_chat("RAG Assistant pronto! Chiedimi qualsiasi cosa riguardo la scuola.\n\n", "sources")
        self.append_chat("─" * 60 + "\n\n", "separator")
        self.send_button.config(state=tk.NORMAL)
        self.user_input.focus()

    def send(self):
        question = self.user_input.get("1.0", tk.END).strip()
        if not question or self.index is None:
            return

        self.user_input.delete("1.0", tk.END)
        self.send_button.config(state=tk.DISABLED)
        self.reset_steps()

        self.append_chat(f"You: {question}\n\n", "you")

        threading.Thread(
            target=self.run_pipeline,
            args=(question,),
            daemon=True
        ).start()

    def run_pipeline(self, question):
        def avanzamento(passo, testo):
            if testo is None:
                self.set_step(passo, "⏳ In corso...", "orange")
            else:
                self.set_step(passo, f"✅ {testo}", "green")

        try:
            risultato = rispondi(self.index, question, avanzamento)
            self.root.after(0, lambda: self.show_answer(*risultato))
        except Exception as e:
            messaggio = str(e)
            self.root.after(0, lambda: self.show_error(messaggio))

    def show_answer(self, risposta, fonti, esito, motivo):
        self.append_chat(f"Assistente:\n{risposta}\n\n", "assistant")

        self.append_chat("Controlla sempre la fonte.\n", "warning")

        elenco = "\n".join(f"  [{i}] {f}" for i, f in enumerate(fonti, 1))
        self.append_chat(f"Fonti:\n{elenco}\n", "sources")
        self.append_chat("\n" + "─" * 60 + "\n\n", "separator")

        self.send_button.config(state=tk.NORMAL)
        self.reset_steps()

    def show_error(self, error):
        self.append_chat(f"Error: {error}\n\n", "sources")
        self.send_button.config(state=tk.NORMAL)
        self.reset_steps()

if __name__ == "__main__":
    root = tk.Tk()
    app = RAGApp(root)
    root.mainloop()