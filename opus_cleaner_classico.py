"""
Opus Cleaner — organizador inteligente de arquivos soltos para Windows.

O que ele faz:
  1. Lê os arquivos soltos (apenas o nível superior) de uma pasta de origem,
     como Downloads ou Área de Trabalho.
  2. Detecta duplicados exatos pelo conteúdo (SHA-256), independentemente do
     nome. Duplicados NÃO são apagados: vão para Documentos\\_Duplicados.
  3. Move os arquivos únicos para Documentos\\<Categoria> (Imagens, Videos...).
  4. Renomeia no padrão  AAAA-MM-DD_Nome_Limpo.ext  sem sobrescrever nada.
  5. Oferece Simulação (Dry Run), histórico em JSON e "Desfazer última limpeza".

Requisitos: Python 3.9+ e apenas a biblioteca padrão (tkinter/ttk incluso).
Execução:   python opus_cleaner.py
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import queue
import re
import shutil
import sys
import threading
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_NAME = "Opus Cleaner"
APP_VERSION = "1.0.0"

# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #

# Categoria -> extensões (sempre em minúsculas, com ponto).
CATEGORIES: dict[str, set[str]] = {
    "Imagens": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif",
                ".tiff", ".svg", ".ico", ".heic", ".heif", ".raw", ".cr2",
                ".nef", ".psd"},
    "Documentos_PDF": {".pdf"},
    "Documentos_Texto": {".doc", ".docx", ".odt", ".rtf", ".txt", ".md",
                         ".epub"},
    "Planilhas": {".xls", ".xlsx", ".xlsm", ".xlsb", ".ods", ".csv"},
    "Apresentacoes": {".ppt", ".pptx", ".pps", ".ppsx", ".odp", ".key"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm",
               ".m4v", ".mpeg", ".mpg", ".3gp"},
    "Audios": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma",
               ".opus", ".mid", ".midi"},
    "Instaladores": {".exe", ".msi", ".msix", ".msixbundle", ".appx",
                     ".appxbundle", ".iso", ".img"},
    "Compactados": {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2",
                    ".xz", ".cab"},
}
OTHERS_CATEGORY = "Outros"
DUPLICATES_FOLDER = "_Duplicados"

# Arquivos que nunca devem ser movidos (atalhos, arquivos de sistema e
# downloads ainda em andamento).
IGNORED_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
IGNORED_EXTENSIONS = {".lnk", ".url", ".crdownload", ".part", ".partial",
                      ".tmp", ".download", ".opdownload"}

HASH_CHUNK = 1024 * 1024          # lê arquivos em blocos de 1 MB
MAX_HISTORY = 20                  # quantas limpezas guardar no histórico
DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_")

# Pastas conhecidas do Windows (resolvem redirecionamento do OneDrive).
FOLDERID_DOCUMENTS = "FDD39AD0-238F-46AF-ADB4-6C85480369C7"
FOLDERID_DOWNLOADS = "374DE290-123F-4565-9164-39C4925E467B"
FOLDERID_DESKTOP = "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"


def known_folder(guid: str, fallback: str) -> Path:
    """Retorna o caminho real de uma pasta especial do Windows.

    Usa SHGetKnownFolderPath, que respeita pastas movidas pelo usuário ou
    pelo OneDrive. Em outros sistemas (ou em caso de erro) usa ~/fallback.
    """
    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD),
                            ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD),
                            ("Data4", ctypes.c_ubyte * 8)]

            folder_id = GUID()
            ctypes.memmove(ctypes.byref(folder_id),
                           uuid.UUID(guid).bytes_le, ctypes.sizeof(folder_id))
            out = ctypes.c_wchar_p()
            result = ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(folder_id), 0, None, ctypes.byref(out))
            if result == 0 and out.value:
                path = Path(out.value)
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:
            pass
    return Path.home() / fallback


def history_file() -> Path:
    """Arquivo JSON do histórico (em %APPDATA%\\OpusCleaner no Windows)."""
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "OpusCleaner" / "historico.json"


# --------------------------------------------------------------------------- #
# Utilidades de arquivo
# --------------------------------------------------------------------------- #

def category_for(path: Path) -> str:
    ext = path.suffix.lower()
    for name, extensions in CATEGORIES.items():
        if ext in extensions:
            return name
    return OTHERS_CATEGORY


def file_hash(path: Path) -> str:
    """SHA-256 do conteúdo, lido em blocos para não estourar a memória."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_hidden_or_system(path: Path) -> bool:
    """True para arquivos ocultos/de sistema (Windows) ou iniciados por '.'."""
    if path.name.startswith("."):
        return True
    if sys.platform == "win32":
        try:
            attrs = os.stat(path).st_file_attributes  # type: ignore[attr-defined]
            return bool(attrs & (0x2 | 0x4))  # HIDDEN | SYSTEM
        except (OSError, AttributeError):
            return False
    return False


def list_loose_files(folder: Path) -> list[Path]:
    """Somente arquivos do nível superior da pasta, ignorando os protegidos."""
    files = []
    for entry in folder.iterdir():
        try:
            if not entry.is_file() or entry.is_symlink():
                continue
        except OSError:
            continue
        if entry.name.lower() in IGNORED_NAMES:
            continue
        if entry.suffix.lower() in IGNORED_EXTENSIONS:
            continue
        if entry.name.startswith("~$"):          # arquivos temporários do Office
            continue
        if is_hidden_or_system(entry):
            continue
        files.append(entry)
    return sorted(files, key=lambda p: p.name.lower())


def standardize_name(path: Path, mtime: float) -> str:
    """Gera 'AAAA-MM-DD_Nome_Limpo.ext'.

    - remove acentos (ç -> c, ã -> a);
    - troca espaços e caracteres especiais por '_' e junta '_' repetidos;
    - não duplica a data se o nome já começar com AAAA-MM-DD_ (ex.: uma
      segunda limpeza ou um arquivo restaurado).
    """
    stem, ext = path.stem, path.suffix.lower()
    match = DATE_PREFIX_RE.match(stem)
    if match:
        date_part, stem = match.group(1), stem[match.end():]
    else:
        date_part = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")

    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9\-]+", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_-") or "arquivo"
    stem = stem[:120]                             # evita caminhos longos demais
    ext = re.sub(r"[^a-z0-9.]", "", ext)
    return f"{date_part}_{stem}{ext}"


def unique_destination(folder: Path, name: str, reserved: set[str]) -> Path:
    """Devolve um caminho livre em `folder`, adicionando _1, _2... se preciso.

    `reserved` guarda (em minúsculas, pois o Windows não diferencia
    maiúsculas) os destinos já planejados nesta execução.
    """
    base = Path(name)
    candidate = folder / name
    counter = 1
    while candidate.exists() or str(candidate).lower() in reserved:
        candidate = folder / f"{base.stem}_{counter}{base.suffix}"
        counter += 1
    reserved.add(str(candidate).lower())
    return candidate


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024:
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} PB"


# --------------------------------------------------------------------------- #
# Planejamento (não altera nada no disco)
# --------------------------------------------------------------------------- #

@dataclass
class FileAction:
    source: Path
    destination: Path
    kind: str            # "organizar" ou "duplicado"
    category: str
    size: int
    duplicate_of: str = ""


ProgressCB = Callable[[int, int, str], None]


def _noop_progress(_cur: int, _total: int, _msg: str) -> None:
    pass


def build_plan(source_dir: Path, docs_dir: Path,
               compare_with_organized: bool = True,
               progress: ProgressCB = _noop_progress) -> list[FileAction]:
    """Monta a lista de ações sem mover nenhum arquivo.

    Estratégia de duplicados (rápida):
      1. Agrupa por tamanho — arquivos de tamanhos diferentes nunca são iguais.
      2. Só calcula o SHA-256 dos grupos com 2+ arquivos.
      3. Opcionalmente compara também com o que já está organizado em
         Documentos\\<Categoria>, para não reorganizar a mesma coisa duas vezes.
    """
    files = list_loose_files(source_dir)
    if not files:
        return []

    stats = {f: f.stat() for f in files}

    # Arquivos já organizados em execuções anteriores (somente tamanhos que
    # coincidem com algum arquivo da origem, para economizar tempo).
    source_sizes = {st.st_size for st in stats.values()}
    existing_by_size: dict[int, list[Path]] = {}
    if compare_with_organized:
        for cat in list(CATEGORIES) + [OTHERS_CATEGORY]:
            cat_dir = docs_dir / cat
            if not cat_dir.is_dir():
                continue
            for entry in cat_dir.iterdir():
                try:
                    if entry.is_file():
                        size = entry.stat().st_size
                        if size in source_sizes:
                            existing_by_size.setdefault(size, []).append(entry)
                except OSError:
                    continue

    by_size: dict[int, list[Path]] = {}
    for f in files:
        by_size.setdefault(stats[f].st_size, []).append(f)

    to_hash = [f for size, group in by_size.items()
               if len(group) > 1 or size in existing_by_size for f in group]
    to_hash += [e for size, group in existing_by_size.items()
                if size in by_size for e in group]

    hashes: dict[Path, str] = {}
    for i, path in enumerate(to_hash, 1):
        progress(i, len(to_hash), f"Calculando hash: {path.name}")
        try:
            hashes[path] = file_hash(path)
        except OSError:
            pass  # arquivo bloqueado: tratado como único

    # Descobre, para cada arquivo da origem, se ele é cópia de outro.
    duplicate_of: dict[Path, Path] = {}
    for size, group in by_size.items():
        buckets: dict[str, list[Path]] = {}
        for f in group:
            if f in hashes:
                buckets.setdefault(hashes[f], []).append(f)
        existing = {hashes[e]: e for e in existing_by_size.get(size, [])
                    if e in hashes}
        for digest, same in buckets.items():
            if digest in existing:
                # Já existe uma cópia organizada: todos os da origem são extras.
                for f in same:
                    duplicate_of[f] = existing[digest]
            elif len(same) > 1:
                # Mantém o mais antigo como original; os demais são duplicados.
                same.sort(key=lambda p: (stats[p].st_mtime, p.name.lower()))
                for f in same[1:]:
                    duplicate_of[f] = same[0]

    reserved: set[str] = set()
    plan: list[FileAction] = []
    for f in files:
        st = stats[f]
        new_name = standardize_name(f, st.st_mtime)
        category = category_for(f)
        if f in duplicate_of:
            dest = unique_destination(docs_dir / DUPLICATES_FOLDER, new_name, reserved)
            plan.append(FileAction(f, dest, "duplicado", category, st.st_size,
                                   duplicate_of[f].name))
        else:
            dest = unique_destination(docs_dir / category, new_name, reserved)
            plan.append(FileAction(f, dest, "organizar", category, st.st_size))
    return plan


def summarize(plan: list[FileAction]) -> dict:
    per_category: dict[str, int] = {}
    for a in plan:
        if a.kind == "organizar":
            per_category[a.category] = per_category.get(a.category, 0) + 1
    duplicates = [a for a in plan if a.kind == "duplicado"]
    return {
        "total": len(plan),
        "organizar": len(plan) - len(duplicates),
        "duplicados": len(duplicates),
        "bytes_duplicados": sum(a.size for a in duplicates),
        "por_categoria": dict(sorted(per_category.items())),
    }


# --------------------------------------------------------------------------- #
# Execução, histórico e desfazer
# --------------------------------------------------------------------------- #

def load_history(path: Optional[Path] = None) -> list[dict]:
    path = path or history_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_history(history: list[dict], path: Optional[Path] = None) -> None:
    path = path or history_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")                # grava de forma atômica
    tmp.write_text(json.dumps(history[-MAX_HISTORY:], ensure_ascii=False,
                              indent=2), encoding="utf-8")
    os.replace(tmp, path)


def execute_plan(plan: list[FileAction], source_dir: Path,
                 progress: ProgressCB = _noop_progress,
                 history_path: Optional[Path] = None) -> dict:
    """Move os arquivos conforme o plano e registra tudo no histórico."""
    moves, errors, created_dirs = [], [], []
    for i, action in enumerate(plan, 1):
        progress(i, len(plan), f"Movendo: {action.source.name}")
        try:
            folder = action.destination.parent
            if not folder.exists():
                folder.mkdir(parents=True)
                created_dirs.append(str(folder))
            dest = action.destination
            if dest.exists():                     # algo apareceu desde o plano
                dest = unique_destination(folder, dest.name, set())
            shutil.move(str(action.source), str(dest))
            moves.append({"origem": str(action.source), "destino": str(dest),
                          "tipo": action.kind})
        except OSError as exc:
            errors.append(f"{action.source.name}: {exc}")

    record = {
        "id": uuid.uuid4().hex,
        "data": datetime.now().isoformat(timespec="seconds"),
        "pasta_origem": str(source_dir),
        "moves": moves,
        "pastas_criadas": created_dirs,
    }
    if moves:
        history = load_history(history_path)
        history.append(record)
        save_history(history, history_path)

    return {
        "organizados": sum(1 for m in moves if m["tipo"] == "organizar"),
        "duplicados": sum(1 for m in moves if m["tipo"] == "duplicado"),
        "erros": errors,
    }


def undo_last(progress: ProgressCB = _noop_progress,
              history_path: Optional[Path] = None) -> Optional[dict]:
    """Devolve à origem os arquivos da última limpeza. None se não houver."""
    history = load_history(history_path)
    if not history:
        return None
    record = history[-1]
    moves = record.get("moves", [])
    restored, errors, pending = 0, [], []

    for i, move in enumerate(reversed(moves), 1):
        current, original = Path(move["destino"]), Path(move["origem"])
        progress(i, len(moves), f"Restaurando: {original.name}")
        if not current.exists():
            errors.append(f"{current.name}: não encontrado (foi movido ou apagado?)")
            continue
        try:
            original.parent.mkdir(parents=True, exist_ok=True)
            target = original
            if target.exists():                   # nunca sobrescreve
                target = unique_destination(original.parent, original.name, set())
            shutil.move(str(current), str(target))
            restored += 1
        except OSError as exc:
            errors.append(f"{current.name}: {exc}")
            pending.append(move)

    # Remove as pastas criadas pela limpeza, se tiverem ficado vazias.
    for folder in sorted(record.get("pastas_criadas", []), key=len, reverse=True):
        try:
            Path(folder).rmdir()
        except OSError:
            pass

    if pending:                                   # mantém o que falhou
        record["moves"] = list(reversed(pending))
    else:
        history.pop()
    save_history(history, history_path)
    return {"restaurados": restored, "erros": errors, "data": record.get("data", "")}


# --------------------------------------------------------------------------- #
# Interface gráfica
# --------------------------------------------------------------------------- #

COLORS = {
    "bg": "#F5F7FB", "card": "#FFFFFF", "header": "#1E2A44",
    "accent": "#2F6FED", "accent_dark": "#2457C5", "text": "#1F2937",
    "muted": "#6B7280", "dup": "#B45309", "ok": "#047857",
}


class OpusCleanerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME} {APP_VERSION}")
        self.geometry("1000x700")
        self.minsize(820, 580)
        self.configure(bg=COLORS["bg"])

        self.docs_dir = known_folder(FOLDERID_DOCUMENTS, "Documents")
        self.downloads_dir = known_folder(FOLDERID_DOWNLOADS, "Downloads")
        self.desktop_dir = known_folder(FOLDERID_DESKTOP, "Desktop")

        self.source_var = tk.StringVar(value=str(self.downloads_dir))
        self.dry_run_var = tk.BooleanVar(value=True)   # seguro por padrão
        self.compare_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Pronto. Escolha uma pasta e clique em Analisar.")
        self.summary_var = tk.StringVar(value="Nenhuma análise feita ainda.")

        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.busy = False

        self._setup_style()
        self._build_ui()
        self.after(100, self._poll_events)

    # ----- aparência -------------------------------------------------------
    def _setup_style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        base_font = ("Segoe UI", 10)
        style.configure(".", font=base_font, background=COLORS["bg"],
                        foreground=COLORS["text"])
        style.configure("Card.TFrame", background=COLORS["card"])
        style.configure("Card.TLabel", background=COLORS["card"])
        style.configure("Muted.TLabel", background=COLORS["card"],
                        foreground=COLORS["muted"])
        style.configure("Summary.TLabel", background=COLORS["card"],
                        font=("Segoe UI", 10, "bold"))
        style.configure("Card.TCheckbutton", background=COLORS["card"])
        style.map("Card.TCheckbutton", background=[("active", COLORS["card"])])
        style.configure("TButton", padding=(12, 6))
        style.configure("Accent.TButton", padding=(18, 8),
                        font=("Segoe UI", 10, "bold"),
                        background=COLORS["accent"], foreground="white",
                        bordercolor=COLORS["accent"])
        style.map("Accent.TButton",
                  background=[("disabled", "#9DB6EA"),
                              ("active", COLORS["accent_dark"])])
        style.configure("Treeview", rowheight=26, fieldbackground="white")
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.configure("TProgressbar", troughcolor="#E5E7EB",
                        background=COLORS["accent"], thickness=8)

    def _card(self, parent: tk.Widget) -> ttk.Frame:
        return ttk.Frame(parent, style="Card.TFrame", padding=14)

    # ----- layout ----------------------------------------------------------
    def _build_ui(self) -> None:
        header = tk.Frame(self, bg=COLORS["header"], height=64)
        header.pack(fill="x")
        tk.Label(header, text="🧹  Opus Cleaner", bg=COLORS["header"], fg="white",
                 font=("Segoe UI Semibold", 18)).pack(side="left", padx=20, pady=12)
        tk.Label(header, text="Organizador inteligente de arquivos soltos",
                 bg=COLORS["header"], fg="#AFC2E8",
                 font=("Segoe UI", 10)).pack(side="left", pady=(18, 12))

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        # Origem e opções
        top = self._card(body)
        top.pack(fill="x")
        ttk.Label(top, text="Pasta de origem", style="Card.TLabel",
                  font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(top, textvariable=self.source_var)
        entry.grid(row=1, column=0, sticky="ew", pady=(4, 0), ipady=3)
        ttk.Button(top, text="Procurar…", command=self._choose_folder).grid(
            row=1, column=1, padx=(8, 0), pady=(4, 0))
        ttk.Button(top, text="Downloads",
                   command=lambda: self.source_var.set(str(self.downloads_dir))).grid(
            row=1, column=2, padx=(8, 0), pady=(4, 0))
        ttk.Button(top, text="Área de Trabalho",
                   command=lambda: self.source_var.set(str(self.desktop_dir))).grid(
            row=1, column=3, padx=(8, 0), pady=(4, 0))
        top.columnconfigure(0, weight=1)

        ttk.Label(top, text=f"Destino: {self.docs_dir}  (duplicados em "
                            f"{DUPLICATES_FOLDER})", style="Muted.TLabel").grid(
            row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))

        opts = ttk.Frame(top, style="Card.TFrame")
        opts.grid(row=3, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Checkbutton(opts, text="Simulação (Dry Run) — não move nada",
                        variable=self.dry_run_var, style="Card.TCheckbutton").pack(
            side="left")
        ttk.Checkbutton(opts, text="Comparar também com arquivos já organizados",
                        variable=self.compare_var, style="Card.TCheckbutton").pack(
            side="left", padx=(20, 0))

        # Ações
        actions = ttk.Frame(body, padding=(0, 12))
        actions.pack(fill="x")
        self.btn_analyze = ttk.Button(actions, text="🔍  Analisar",
                                      command=self._analyze)
        self.btn_analyze.pack(side="left")
        self.btn_clean = ttk.Button(actions, text="✨  Limpar e Organizar",
                                    style="Accent.TButton", command=self._clean)
        self.btn_clean.pack(side="left", padx=(8, 0))
        self.btn_undo = ttk.Button(actions, text="↩  Desfazer última limpeza",
                                   command=self._undo)
        self.btn_undo.pack(side="right")

        # Prévia
        preview = self._card(body)
        preview.pack(fill="both", expand=True)
        ttk.Label(preview, textvariable=self.summary_var, style="Summary.TLabel",
                  wraplength=900, justify="left").pack(fill="x", pady=(0, 8))

        tree_frame = ttk.Frame(preview, style="Card.TFrame")
        tree_frame.pack(fill="both", expand=True)
        columns = ("arquivo", "acao", "categoria", "novo_nome", "tamanho")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings")
        headings = {"arquivo": ("Arquivo atual", 250), "acao": ("Ação", 110),
                    "categoria": ("Destino", 140),
                    "novo_nome": ("Novo nome", 300), "tamanho": ("Tamanho", 80)}
        for col, (label, width) in headings.items():
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, anchor="e" if col == "tamanho" else "w")
        self.tree.tag_configure("duplicado", foreground=COLORS["dup"])
        self.tree.tag_configure("organizar", foreground=COLORS["text"])
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        # Rodapé: progresso e status
        footer = ttk.Frame(body, padding=(0, 10, 0, 0))
        footer.pack(fill="x")
        self.progress = ttk.Progressbar(footer, mode="determinate")
        self.progress.pack(fill="x")
        ttk.Label(footer, textvariable=self.status_var,
                  foreground=COLORS["muted"]).pack(anchor="w", pady=(4, 0))

    # ----- helpers de estado ---------------------------------------------
    def _choose_folder(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.source_var.get() or str(Path.home()),
                                         title="Escolha a pasta a organizar")
        if folder:
            self.source_var.set(str(Path(folder)))

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for btn in (self.btn_analyze, self.btn_clean, self.btn_undo):
            btn.configure(state=state)
        self.configure(cursor="watch" if busy else "")

    def _validate_source(self) -> Optional[Path]:
        source = Path(self.source_var.get().strip().strip('"'))
        if not source.is_dir():
            messagebox.showerror(APP_NAME, "A pasta de origem não existe.")
            return None
        try:
            # Impede organizar a própria pasta de destino (ou uma subpasta dela).
            source.resolve().relative_to(self.docs_dir.resolve())
            messagebox.showerror(APP_NAME, "A origem não pode ser a pasta "
                                           "Documentos nem uma subpasta dela.")
            return None
        except ValueError:
            return source

    def _progress_cb(self, cur: int, total: int, msg: str) -> None:
        # Chamado na thread de trabalho: só enfileira, a GUI atualiza depois.
        self.events.put(("progress", cur, total, msg))

    def _run_in_thread(self, target: Callable[[], None]) -> None:
        self._set_busy(True)

        def wrapper() -> None:
            try:
                target()
            except Exception as exc:              # nunca deixa a GUI travada
                self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        threading.Thread(target=wrapper, daemon=True).start()

    def _poll_events(self) -> None:
        """Processa as mensagens vindas da thread de trabalho (thread-safe)."""
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "progress":
                    _, cur, total, msg = event
                    self.progress.configure(maximum=max(total, 1), value=cur)
                    self.status_var.set(msg)
                elif kind == "plan":
                    self._on_plan(event[1], event[2])
                elif kind == "executed":
                    self._on_executed(event[1], event[2])
                elif kind == "undone":
                    self._on_undone(event[1])
                elif kind == "error":
                    self._set_busy(False)
                    self.status_var.set("Erro.")
                    messagebox.showerror(APP_NAME, event[1])
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    # ----- ações ---------------------------------------------------------
    def _analyze(self, then_execute: bool = False) -> None:
        source = self._validate_source()
        if not source:
            return
        compare = self.compare_var.get()
        self.status_var.set("Lendo arquivos…")

        def work() -> None:
            plan = build_plan(source, self.docs_dir, compare, self._progress_cb)
            self.events.put(("plan", plan, then_execute))
        self._run_in_thread(work)

    def _clean(self) -> None:
        self._analyze(then_execute=True)

    def _fill_tree(self, plan: list[FileAction]) -> None:
        self.tree.delete(*self.tree.get_children())
        for a in plan:
            if a.kind == "duplicado":
                action = "Duplicado"
                target = DUPLICATES_FOLDER
            else:
                action = "Organizar"
                target = a.category
            self.tree.insert("", "end", tags=(a.kind,), values=(
                a.source.name, action, target, a.destination.name, human_size(a.size)))

    def _summary_text(self, stats: dict, prefix: str) -> str:
        if not stats["total"]:
            return f"{prefix}Nenhum arquivo solto encontrado nesta pasta."
        cats = ", ".join(f"{k}: {v}" for k, v in stats["por_categoria"].items()) or "—"
        return (f"{prefix}{stats['total']} arquivo(s) • {stats['organizar']} para "
                f"organizar • {stats['duplicados']} duplicado(s) "
                f"({human_size(stats['bytes_duplicados'])} recuperáveis)\n"
                f"Por categoria → {cats}")

    def _on_plan(self, plan: list[FileAction], then_execute: bool) -> None:
        self._fill_tree(plan)
        stats = summarize(plan)
        self.progress.configure(value=0)

        if not then_execute or not plan:
            self.summary_var.set(self._summary_text(stats, "Prévia: "))
            self.status_var.set("Análise concluída.")
            self._set_busy(False)
            return

        if self.dry_run_var.get():
            self.summary_var.set(self._summary_text(stats, "SIMULAÇÃO: "))
            self.status_var.set("Simulação concluída — nenhum arquivo foi movido.")
            self._set_busy(False)
            messagebox.showinfo(APP_NAME, (
                "Simulação (Dry Run) concluída. Nada foi movido.\n\n"
                f"Seriam organizados: {stats['organizar']}\n"
                f"Duplicados a isolar: {stats['duplicados']}\n\n"
                "Desmarque 'Simulação' para executar de verdade."))
            return

        if not messagebox.askyesno(APP_NAME, (
                f"Mover {stats['total']} arquivo(s) para {self.docs_dir}?\n\n"
                f"• {stats['organizar']} serão organizados\n"
                f"• {stats['duplicados']} duplicado(s) irão para {DUPLICATES_FOLDER}\n\n"
                "Você poderá desfazer depois.")):
            self.summary_var.set(self._summary_text(stats, "Prévia: "))
            self.status_var.set("Operação cancelada.")
            self._set_busy(False)
            return

        source = Path(self.source_var.get().strip().strip('"'))

        def work() -> None:
            result = execute_plan(plan, source, self._progress_cb)
            self.events.put(("executed", result, stats))
        self.status_var.set("Organizando…")
        threading.Thread(target=self._safe(work), daemon=True).start()

    def _safe(self, fn: Callable[[], None]) -> Callable[[], None]:
        def wrapper() -> None:
            try:
                fn()
            except Exception as exc:
                self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        return wrapper

    def _on_executed(self, result: dict, _stats: dict) -> None:
        self._set_busy(False)
        self.tree.delete(*self.tree.get_children())
        self.progress.configure(value=0)
        report = (f"Limpeza concluída em {datetime.now():%d/%m/%Y %H:%M}\n"
                  f"✔ Arquivos organizados: {result['organizados']}\n"
                  f"⧉ Duplicados isolados: {result['duplicados']}")
        if result["erros"]:
            report += f"\n⚠ Não foi possível mover {len(result['erros'])} arquivo(s)."
        self.summary_var.set(report.replace("\n", "   "))
        self.status_var.set("Pronto.")
        details = ""
        if result["erros"]:
            details = "\n\nErros:\n" + "\n".join(result["erros"][:15])
            if len(result["erros"]) > 15:
                details += f"\n… e mais {len(result['erros']) - 15}."
        messagebox.showinfo(APP_NAME, report + details)

    def _undo(self) -> None:
        history = load_history()
        if not history:
            messagebox.showinfo(APP_NAME, "Não há limpezas para desfazer.")
            return
        last = history[-1]
        if not messagebox.askyesno(APP_NAME, (
                f"Desfazer a limpeza de {last.get('data', '?').replace('T', ' ')}?\n\n"
                f"{len(last.get('moves', []))} arquivo(s) voltarão para:\n"
                f"{last.get('pasta_origem', '?')}\n\n"
                "Os nomes originais serão restaurados.")):
            return

        def work() -> None:
            self.events.put(("undone", undo_last(self._progress_cb)))
        self.status_var.set("Desfazendo…")
        self._run_in_thread(work)

    def _on_undone(self, result: Optional[dict]) -> None:
        self._set_busy(False)
        self.progress.configure(value=0)
        if result is None:
            messagebox.showinfo(APP_NAME, "Não há limpezas para desfazer.")
            return
        msg = f"↩ {result['restaurados']} arquivo(s) restaurado(s) à pasta original."
        self.summary_var.set(msg)
        self.status_var.set("Desfazer concluído.")
        if result["erros"]:
            msg += "\n\nProblemas:\n" + "\n".join(result["erros"][:15])
        messagebox.showinfo(APP_NAME, msg)


def enable_high_dpi() -> None:
    """Deixa o texto nítido em telas com escala (125%, 150%...)."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def main() -> None:
    enable_high_dpi()
    app = OpusCleanerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
