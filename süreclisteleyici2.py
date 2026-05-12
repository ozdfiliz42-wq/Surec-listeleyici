import json
import os
import re
import subprocess
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import ttk


def _run_tasklist():
    startupinfo = None
    creationflags = 0
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        creationflags = subprocess.CREATE_NO_WINDOW
    return subprocess.check_output(
        ["tasklist", "/fo", "csv", "/nh"],
        text=True,
        errors="replace",
        startupinfo=startupinfo,
        creationflags=creationflags,
    )


def _parse_tasklist_csv(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if not (line.startswith('"') and line.endswith('"')):
            continue
        parts = re.split(r'","', line[1:-1])
        if len(parts) < 5:
            continue
        image_name, pid, session_name, session_num, mem_usage = parts[:5]
        rows.append(
            {
                "image_name": image_name,
                "pid": pid,
                "session_name": session_name,
                "session_num": session_num,
                "mem_usage": mem_usage,
            }
        )
    return rows


def get_processes():
    if os.name != "nt":
        raise RuntimeError("Bu uygulama Windows icin tasarlanmistir.")
    out = _run_tasklist()
    return _parse_tasklist_csv(out)


def _norm(s):
    return (s or "").lower()


def _parse_mem_kb(mem_usage):
    """tasklist 'Memory' alanini KB tamsayiya cevirir (or: '64.356 K', '8 K', '123,456 K')."""
    if mem_usage is None:
        return 0
    m = re.search(r"([\d\s.,]+)\s*K?\s*$", str(mem_usage).strip(), re.I)
    if not m:
        return 0
    num = re.sub(r"[^\d]", "", m.group(1))
    return int(num) if num else 0


# Sarı bant: esik KB'nin bu oranından ESİĞE kadar (esik altı "yüksek", henüz aşım yok).
# 0.80 dar aralıktı (400-500 MB); çoğu PC'de bu aralıkta süreç olmayınca sarı hiç çıkmıyordu.
YELLOW_ZONE_START_FRAC = 0.35


def _memory_tier(mem_kb, thr_kb):
    """'high' = esik ust (kirmizi), 'warning' = esige yakin alt bant (sari), 'normal'."""
    if thr_kb <= 0:
        return "normal"
    if mem_kb >= thr_kb:
        return "high"
    yellow_low = max(0, int(thr_kb * YELLOW_ZONE_START_FRAC))
    if mem_kb >= yellow_low:
        return "warning"
    return "normal"


class ProcessListerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Surec Listeleyici")
        self.root.geometry("900x600")
        self.root.minsize(760, 460)

        self.processes = []
        self.filtered = []

        top = ttk.Frame(root, padding=(10, 10, 10, 0))
        top.pack(side=tk.TOP, fill=tk.X)

        ttk.Label(top, text="Ara:").pack(side=tk.LEFT)
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(top, textvariable=self.search_var, width=32)
        self.search_entry.pack(side=tk.LEFT, padx=(6, 10))
        self.search_entry.bind("<KeyRelease>", self._on_search)

        ttk.Button(top, text="Yenile", command=self.refresh).pack(side=tk.LEFT)
        ttk.Button(top, text="JSON Disari Aktar", command=self.export_json).pack(side=tk.LEFT, padx=(8, 0))

        self.status_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.status_var).pack(side=tk.RIGHT)

        warn = ttk.LabelFrame(root, text="7. Yuksek bellek uyarisi", padding=(8, 6))
        warn.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(6, 0))
        ttk.Label(
            warn,
            text=(
                "Kirmizi: bellek esik (MB) ve uzeri. Sarı: esik altinda ama yuksek — "
                f"esik bellegin ~%{int(YELLOW_ZONE_START_FRAC * 100)}'i ile esik arasi. "
                "JSON: memoryLevel, nearThresholdWarning."
            ),
            wraplength=560,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        thr_row = ttk.Frame(warn)
        thr_row.pack(side=tk.RIGHT)
        ttk.Label(thr_row, text="Esik (MB):").pack(side=tk.LEFT, padx=(0, 4))
        self.threshold_mb = tk.IntVar(value=500)
        sp = tk.Spinbox(
            thr_row,
            from_=50,
            to=8192,
            increment=50,
            width=6,
            textvariable=self.threshold_mb,
            command=self.apply_filter,
        )
        sp.pack(side=tk.LEFT)

        mid = ttk.Frame(root, padding=(10, 6, 10, 10))
        mid.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        columns = ("image_name", "pid", "session_name", "session_num", "mem_usage")
        self.tree = ttk.Treeview(mid, columns=columns, show="headings")
        self.tree.heading("image_name", text="Process")
        self.tree.heading("pid", text="PID")
        self.tree.heading("session_name", text="Session")
        self.tree.heading("session_num", text="Session#")
        self.tree.heading("mem_usage", text="Memory")

        self.tree.column("image_name", width=300, anchor=tk.W)
        self.tree.column("pid", width=90, anchor=tk.E)
        self.tree.column("session_name", width=140, anchor=tk.W)
        self.tree.column("session_num", width=100, anchor=tk.E)
        self.tree.column("mem_usage", width=140, anchor=tk.E)

        yscroll = ttk.Scrollbar(mid, orient=tk.VERTICAL, command=self.tree.yview)
        xscroll = ttk.Scrollbar(mid, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")

        mid.rowconfigure(0, weight=1)
        mid.columnconfigure(0, weight=1)

        try:
            self.tree.tag_configure("high_mem", background="#ffd4d4")
            self.tree.tag_configure("warn_mem", background="#ffdf7a")
        except tk.TclError:
            pass

        self.threshold_mb.trace_add("write", lambda *_: self._on_threshold_trace())

        self.root.after(30, self.refresh)

    def _on_threshold_trace(self):
        try:
            v = self.threshold_mb.get()
            if v < 50:
                self.threshold_mb.set(50)
            elif v > 8192:
                self.threshold_mb.set(8192)
        except (tk.TclError, ValueError):
            return
        if self.processes:
            self.apply_filter()

    def _set_status(self, text):
        self.status_var.set(text)

    def _on_search(self, _evt=None):
        self.apply_filter()

    def apply_filter(self):
        q = _norm(self.search_var.get()).strip()
        if not q:
            self.filtered = list(self.processes)
        else:
            out = []
            for p in self.processes:
                hay = " ".join(
                    [
                        _norm(p.get("image_name")),
                        _norm(p.get("pid")),
                        _norm(p.get("session_name")),
                        _norm(p.get("session_num")),
                        _norm(p.get("mem_usage")),
                    ]
                )
                if q in hay:
                    out.append(p)
            self.filtered = out
        self._render()

    def _render(self):
        try:
            thr_mb = int(self.threshold_mb.get())
        except (tk.TclError, ValueError):
            thr_mb = 500
        thr_kb = max(0, thr_mb) * 1024
        yellow_kb_low = max(0, int(thr_kb * YELLOW_ZONE_START_FRAC))

        self.tree.delete(*self.tree.get_children())
        for p in self.filtered:
            mem_kb = _parse_mem_kb(p.get("mem_usage"))
            tier = _memory_tier(mem_kb, thr_kb)
            if tier == "high":
                tags = ("high_mem",)
            elif tier == "warning":
                tags = ("warn_mem",)
            else:
                tags = ()
            self.tree.insert(
                "",
                tk.END,
                values=(
                    p.get("image_name", ""),
                    p.get("pid", ""),
                    p.get("session_name", ""),
                    p.get("session_num", ""),
                    p.get("mem_usage", ""),
                ),
                tags=tags,
            )
        self._set_status(
            f"Toplam: {len(self.processes)} | Gosterilen: {len(self.filtered)} "
            f"| Esik: {thr_mb} MB — sari: {yellow_kb_low // 1024}-{thr_mb} MB arasi, kirmizi: >= {thr_mb} MB"
        )

    def refresh(self):
        try:
            self.processes = get_processes()
            self.apply_filter()
        except Exception as e:
            messagebox.showerror("Hata", str(e))

    def export_json(self):
        if not self.filtered:
            messagebox.showinfo("Bilgi", "Disari aktarilacak veri yok.")
            return
        path = filedialog.asksaveasfilename(
            title="JSON Kaydet",
            defaultextension=".json",
            filetypes=[("JSON", "*.json"), ("Tum Dosyalar", "*.*")],
            initialfile="processes.json",
        )
        if not path:
            return
        try:
            thr_mb = int(self.threshold_mb.get())
        except (tk.TclError, ValueError):
            thr_mb = 500
        thr_kb = max(0, thr_mb) * 1024
        yellow_kb_low = max(0, int(thr_kb * YELLOW_ZONE_START_FRAC))
        payload = []
        for p in self.filtered:
            mem_kb = _parse_mem_kb(p.get("mem_usage"))
            tier = _memory_tier(mem_kb, thr_kb)
            row = dict(p)
            row["mem_kb"] = mem_kb
            row["threshold_mb"] = thr_mb
            row["yellow_zone_start_mb"] = yellow_kb_low // 1024
            row["yellow_zone_start_frac"] = YELLOW_ZONE_START_FRAC
            row["highMemoryWarning"] = tier == "high"
            row["nearThresholdWarning"] = tier == "warning"
            row["memoryLevel"] = tier
            payload.append(row)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            messagebox.showinfo("Tamam", f"Kaydedildi:\n{path}")
        except Exception as e:
            messagebox.showerror("Hata", str(e))


def main():
    root = tk.Tk()
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    ProcessListerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()