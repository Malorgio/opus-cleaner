"""
Opus Cleaner 2 — organizador de arquivos com visual minimalista inspirado na Apple.

Stack: Python 3.9+ e PySide6 (Qt 6, licença LGPL, livre para distribuir).
Por que Qt? Arrastar e soltar nativo, animações (QPropertyAnimation), modo
claro/escuro do sistema, texto nítido em telas com escala e controles
desenhados à mão — o que dá o acabamento "Apple-like" no Windows.

Instalação:   pip install PySide6
Execução:     python opus_cleaner.py

Fluxo:
  1. Arraste uma pasta (ou clique) → análise silenciosa em segundo plano.
  2. Prévia com métricas: arquivos, duplicados e pastas que serão criadas.
  3. "Organizar Agora" → arquivos únicos vão para Documentos\\<Categoria>,
     cópias exatas (SHA-256) vão para Documentos\\_Duplicados. Nada é apagado.
  4. Nomes ficam AAAA-MM-DD_NomeLimpo.ext, sem conflitos.
  5. "Desfazer" devolve tudo usando o registro JSON da última operação.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sys
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from string import Template
from typing import Callable, Optional

from PySide6.QtCore import (Property, QEasingCurve, QPointF, QPropertyAnimation,
                            QRectF, QSize, Qt, QThread, Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication,
                           QIcon, QPainter, QPainterPath, QPalette, QPen)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QFileDialog,
                               QFrame, QGraphicsOpacityEffect, QHBoxLayout,
                               QLabel, QMessageBox, QProgressBar, QPushButton,
                               QSizePolicy, QStackedWidget, QVBoxLayout,
                               QWidget)

APP_NAME = "Opus Cleaner"
APP_VERSION = "2.0.0"

# =========================================================================== #
# 1. NÚCLEO — regras de organização (sem nenhuma dependência de interface)
# =========================================================================== #

CATEGORIES: dict[str, set[str]] = {
    "Imagens": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif",
                ".tiff", ".svg", ".ico", ".heic", ".heif", ".raw", ".cr2",
                ".nef", ".psd"},
    "PDFs": {".pdf"},
    "Planilhas": {".xls", ".xlsx", ".xlsm", ".xlsb", ".ods", ".csv",
                  ".numbers"},
    "Documentos": {".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".epub",
                   ".pages", ".ppt", ".pptx", ".pps", ".ppsx", ".odp", ".key"},
    "Vídeos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm",
               ".m4v", ".mpeg", ".mpg", ".3gp"},
    "Áudios": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma",
               ".opus", ".mid", ".midi"},
    "Compactados": {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2",
                    ".xz", ".cab"},
    "Instaladores": {".exe", ".msi", ".msix", ".msixbundle", ".appx",
                     ".appxbundle", ".iso", ".img", ".dmg", ".pkg"},
}
OTHERS_CATEGORY = "Outros"
DUPLICATES_FOLDER = "_Duplicados"

# Nunca mover: atalhos, arquivos de sistema e downloads ainda em andamento.
IGNORED_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
IGNORED_EXTENSIONS = {".lnk", ".url", ".crdownload", ".part", ".partial",
                      ".tmp", ".download", ".opdownload"}

HASH_CHUNK = 1024 * 1024
MAX_HISTORY = 10
DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_")

FOLDERID_DOCUMENTS = "FDD39AD0-238F-46AF-ADB4-6C85480369C7"
FOLDERID_DOWNLOADS = "374DE290-123F-4565-9164-39C4925E467B"
FOLDERID_DESKTOP = "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"

ProgressCB = Callable[[int, int, str], None]


def _noop(_c: int, _t: int, _m: str) -> None:
    pass


def known_folder(guid: str, fallback: str) -> Path:
    """Caminho real de uma pasta especial do Windows (respeita OneDrive)."""
    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD),
                            ("Data4", ctypes.c_ubyte * 8)]

            fid = GUID()
            ctypes.memmove(ctypes.byref(fid), uuid.UUID(guid).bytes_le,
                           ctypes.sizeof(fid))
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(
                    ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0 and out.value:
                path = Path(out.value)
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:
            pass
    return Path.home() / fallback


def history_file() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "OpusCleaner" / "historico.json"


def category_for(path: Path) -> str:
    ext = path.suffix.lower()
    for name, exts in CATEGORIES.items():
        if ext in exts:
            return name
    return OTHERS_CATEGORY


def file_hash(path: Path) -> str:
    """SHA-256 do conteúdo, lido em blocos de 1 MB."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_hidden_or_system(path: Path) -> bool:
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
    """Só os arquivos do nível superior; subpastas não são tocadas."""
    files = []
    for entry in folder.iterdir():
        try:
            if not entry.is_file() or entry.is_symlink():
                continue
        except OSError:
            continue
        name = entry.name.lower()
        if (name in IGNORED_NAMES or entry.suffix.lower() in IGNORED_EXTENSIONS
                or name.startswith("~$") or is_hidden_or_system(entry)):
            continue
        files.append(entry)
    return sorted(files, key=lambda p: p.name.lower())


def standardize_name(path: Path, mtime: float) -> str:
    """'Relatório #final (2).pdf' -> '2026-12-03_Relatorio_final_2.pdf'."""
    stem, ext = path.stem, path.suffix.lower()
    match = DATE_PREFIX_RE.match(stem)
    if match:                                    # não repete a data
        date_part, stem = match.group(1), stem[match.end():]
    else:
        date_part = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9\-]+", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_-")[:120] or "arquivo"
    ext = re.sub(r"[^a-z0-9.]", "", ext)
    return f"{date_part}_{stem}{ext}"


def unique_destination(folder: Path, name: str, reserved: set[str]) -> Path:
    """Caminho livre em `folder` (acrescenta _1, _2…). Nunca sobrescreve."""
    base = Path(name)
    candidate, n = folder / name, 1
    while candidate.exists() or str(candidate).lower() in reserved:
        candidate = folder / f"{base.stem}_{n}{base.suffix}"
        n += 1
    reserved.add(str(candidate).lower())
    return candidate


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024:
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}".replace(".", ",")
        num /= 1024
    return f"{num:.1f} PB"


@dataclass
class FileAction:
    source: Path
    destination: Path
    kind: str          # "organizar" | "duplicado"
    category: str
    size: int


def build_plan(source_dir: Path, docs_dir: Path,
               progress: ProgressCB = _noop) -> list[FileAction]:
    """Monta o plano sem tocar em nada.

    Duplicados: agrupa por tamanho e só calcula SHA-256 quando há empate.
    Também compara com o que já está em Documentos\\<Categoria>, para que um
    arquivo baixado de novo vire duplicado em vez de ser organizado 2 vezes.
    """
    files = list_loose_files(source_dir)
    if not files:
        return []
    stats = {f: f.stat() for f in files}
    sizes = {s.st_size for s in stats.values()}

    existing: dict[int, list[Path]] = {}
    for cat in list(CATEGORIES) + [OTHERS_CATEGORY]:
        cat_dir = docs_dir / cat
        if cat_dir.is_dir():
            for entry in cat_dir.iterdir():
                try:
                    if entry.is_file() and entry.stat().st_size in sizes:
                        existing.setdefault(entry.stat().st_size, []).append(entry)
                except OSError:
                    continue

    by_size: dict[int, list[Path]] = {}
    for f in files:
        by_size.setdefault(stats[f].st_size, []).append(f)

    to_hash = [f for size, grp in by_size.items()
               if len(grp) > 1 or size in existing for f in grp]
    to_hash += [e for size, grp in existing.items() for e in grp]

    hashes: dict[Path, str] = {}
    for i, path in enumerate(to_hash, 1):
        progress(i, len(to_hash), path.name)
        try:
            hashes[path] = file_hash(path)
        except OSError:
            pass                                  # bloqueado: tratado como único

    duplicates: set[Path] = set()
    for size, grp in by_size.items():
        buckets: dict[str, list[Path]] = {}
        for f in grp:
            if f in hashes:
                buckets.setdefault(hashes[f], []).append(f)
        known = {hashes[e] for e in existing.get(size, []) if e in hashes}
        for digest, same in buckets.items():
            if digest in known:
                duplicates.update(same)
            elif len(same) > 1:                   # o mais antigo é o original
                same.sort(key=lambda p: (stats[p].st_mtime, p.name.lower()))
                duplicates.update(same[1:])

    reserved: set[str] = set()
    plan = []
    for f in files:
        name = standardize_name(f, stats[f].st_mtime)
        cat = category_for(f)
        if f in duplicates:
            dest = unique_destination(docs_dir / DUPLICATES_FOLDER, name, reserved)
            plan.append(FileAction(f, dest, "duplicado", cat, stats[f].st_size))
        else:
            dest = unique_destination(docs_dir / cat, name, reserved)
            plan.append(FileAction(f, dest, "organizar", cat, stats[f].st_size))
    return plan


def summarize(plan: list[FileAction]) -> dict:
    per_cat: dict[str, int] = {}
    for a in plan:
        if a.kind == "organizar":
            per_cat[a.category] = per_cat.get(a.category, 0) + 1
    dups = [a for a in plan if a.kind == "duplicado"]
    return {
        "total": len(plan),
        "organizar": len(plan) - len(dups),
        "duplicados": len(dups),
        "bytes_duplicados": sum(a.size for a in dups),
        "novas_pastas": len({a.destination.parent for a in plan
                             if not a.destination.parent.exists()}),
        "por_categoria": dict(sorted(per_cat.items(), key=lambda kv: -kv[1])),
    }


def load_history(path: Optional[Path] = None) -> list[dict]:
    try:
        data = json.loads((path or history_file()).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_history(history: list[dict], path: Optional[Path] = None) -> None:
    path = path or history_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")               # gravação atômica
    tmp.write_text(json.dumps(history[-MAX_HISTORY:], ensure_ascii=False,
                              indent=2), encoding="utf-8")
    os.replace(tmp, path)


def execute_plan(plan: list[FileAction], source_dir: Path,
                 progress: ProgressCB = _noop,
                 history_path: Optional[Path] = None) -> dict:
    moves, errors, created = [], [], []
    for i, a in enumerate(plan, 1):
        progress(i, len(plan), a.source.name)
        try:
            folder = a.destination.parent
            if not folder.exists():
                folder.mkdir(parents=True)
                created.append(str(folder))
            dest = a.destination
            if dest.exists():
                dest = unique_destination(folder, dest.name, set())
            shutil.move(str(a.source), str(dest))
            moves.append({"origem": str(a.source), "destino": str(dest),
                          "tipo": a.kind})
        except OSError as exc:
            errors.append(f"{a.source.name}: {exc}")
    if moves:
        history = load_history(history_path)
        history.append({"id": uuid.uuid4().hex,
                        "data": datetime.now().isoformat(timespec="seconds"),
                        "pasta_origem": str(source_dir), "moves": moves,
                        "pastas_criadas": created})
        save_history(history, history_path)
    return {"organizados": sum(m["tipo"] == "organizar" for m in moves),
            "duplicados": sum(m["tipo"] == "duplicado" for m in moves),
            "pastas": len(created), "erros": errors}


def undo_last(progress: ProgressCB = _noop,
              history_path: Optional[Path] = None) -> Optional[dict]:
    history = load_history(history_path)
    if not history:
        return None
    record = history[-1]
    moves = record.get("moves", [])
    restored, errors, pending = 0, [], []
    for i, m in enumerate(reversed(moves), 1):
        current, original = Path(m["destino"]), Path(m["origem"])
        progress(i, len(moves), original.name)
        if not current.exists():
            errors.append(f"{current.name}: não encontrado")
            continue
        try:
            original.parent.mkdir(parents=True, exist_ok=True)
            target = original if not original.exists() else \
                unique_destination(original.parent, original.name, set())
            shutil.move(str(current), str(target))
            restored += 1
        except OSError as exc:
            errors.append(f"{current.name}: {exc}")
            pending.append(m)
    for folder in sorted(record.get("pastas_criadas", []), key=len, reverse=True):
        try:
            Path(folder).rmdir()                 # só remove se ficou vazia
        except OSError:
            pass
    if pending:
        record["moves"] = list(reversed(pending))
    else:
        history.pop()
    save_history(history, history_path)
    return {"restaurados": restored, "erros": errors,
            "pasta_origem": record.get("pasta_origem", "")}


# =========================================================================== #
# 2. DESIGN SYSTEM — cores, tipografia e folha de estilo
# =========================================================================== #

THEMES = {
    "light": {
        "bg": "#F5F5F7", "card": "#FFFFFF", "border": "#E5E5EA",
        "text": "#1D1D1F", "secondary": "#6E6E73", "tertiary": "#AEAEB2",
        "dash": "#D1D1D6", "hover": "#EFEFF2", "drop": "#F2F2F7",
        "track": "#E5E5EA", "accent": "#007AFF", "accent_hover": "#1A88FF",
        "accent_pressed": "#0062CC", "disabled": "#E5E5EA",
        "switch_off": "#E9E9EB", "success": "#34C759", "knob": "#FFFFFF",
    },
    "dark": {
        "bg": "#1C1C1E", "card": "#2C2C2E", "border": "#3A3A3C",
        "text": "#F5F5F7", "secondary": "#98989D", "tertiary": "#636366",
        "dash": "#48484A", "hover": "#3A3A3C", "drop": "#323234",
        "track": "#3A3A3C", "accent": "#007AFF", "accent_hover": "#1A88FF",
        "accent_pressed": "#0062CC", "disabled": "#3A3A3C",
        "switch_off": "#39393D", "success": "#30D158", "knob": "#FFFFFF",
    },
}

QSS = Template("""
QWidget#root { background: $bg; }
QWidget { color: $text; }
QStackedWidget, QWidget#page { background: transparent; }
QLabel { background: transparent; }

QLabel#brand      { font-size: 14px; font-weight: 600; }
QLabel#title      { font-size: 24px; font-weight: 600; }
QLabel#subtitle   { font-size: 14px; color: $secondary; }
QLabel#caption    { font-size: 12px; color: $secondary; }
QLabel#hint       { font-size: 12px; color: $tertiary; }
QLabel#metricValue{ font-size: 30px; font-weight: 600; }
QLabel#metricLabel{ font-size: 12px; color: $secondary; }
QLabel#rowTitle   { font-size: 14px; font-weight: 500; }
QLabel#dropTitle  { font-size: 16px; font-weight: 600; }

QFrame#card {
    background: $card; border: 1px solid $border; border-radius: 14px;
}
QFrame#dropZone {
    background: $card; border: 2px dashed $dash; border-radius: 14px;
}
QFrame#dropZone:hover        { border-color: $tertiary; }
QFrame#dropZone[active="true"] { background: $drop; border-color: $secondary; }

QPushButton { outline: none; }
QPushButton#primary {
    background: $accent; color: #FFFFFF; border: none; border-radius: 10px;
    padding: 10px 26px; font-size: 14px; font-weight: 600;
}
QPushButton#primary:hover    { background: $accent_hover; }
QPushButton#primary:pressed  { background: $accent_pressed; }
QPushButton#primary:disabled { background: $disabled; color: $tertiary; }

QPushButton#ghost {
    background: transparent; color: $secondary; border: none;
    border-radius: 8px; padding: 6px 10px; font-size: 13px;
}
QPushButton#ghost:hover   { background: $hover; color: $text; }
QPushButton#ghost:pressed { background: $border; }

QPushButton#pill {
    background: $card; color: $text; border: 1px solid $border;
    border-radius: 15px; padding: 6px 16px; font-size: 13px;
}
QPushButton#pill:hover { background: $hover; }

QProgressBar#thin {
    background: $track; border: none; border-radius: 2px;
    min-height: 4px; max-height: 4px;
}
QProgressBar#thin::chunk { background: $text; border-radius: 2px; }

QToolTip {
    background: $card; color: $text; border: 1px solid $border;
    padding: 4px 8px;
}
""")


def ui_font() -> QFont:
    """Segoe UI Variable no Windows 11; cai para Inter / fonte do sistema."""
    font = QFont()
    font.setFamilies(["Segoe UI Variable Text", "Segoe UI Variable",
                      "Segoe UI", "Inter", ".AppleSystemUIFont",
                      "Helvetica Neue", "Arial"])
    font.setPointSizeF(10)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


def set_windows_titlebar_dark(widget: QWidget, dark: bool) -> None:
    """Barra de título escura no Windows 10/11 (DWMWA_USE_IMMERSIVE_DARK_MODE)."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def resource(relative: str) -> Path:
    """Caminho de um recurso, tanto rodando o .py quanto dentro do .exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative


def app_icon() -> QIcon:
    """Ícone em assets/ (opcional: sem ele o app roda normalmente)."""
    for name in ("assets/icon.ico", "assets/icon.png"):
        path = resource(name)
        if path.exists():
            return QIcon(str(path))
    return QIcon()


def blend(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


# =========================================================================== #
# 3. COMPONENTES — controles desenhados à mão
# =========================================================================== #

class ToggleSwitch(QAbstractButton):
    """Interruptor estilo iOS com animação da bolinha."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(46, 28)
        self._pos = 0.0
        self.colors = THEMES["light"]
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def sizeHint(self) -> QSize:
        return QSize(46, 28)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        track = blend(QColor(self.colors["switch_off"]),
                      QColor(self.colors["success"]), self._pos)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        d = h - 4
        x = 2 + self._pos * (w - d - 4)
        p.setBrush(QColor(0, 0, 0, 35))           # sombra suave da bolinha
        p.drawEllipse(QRectF(x, 3, d, d))
        p.setBrush(QColor(self.colors["knob"]))
        p.drawEllipse(QRectF(x, 2, d, d))


class FolderGlyph(QWidget):
    """Ícone de pasta em traço fino, para a área de arrastar e soltar."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(64, 52)
        self.color = QColor("#AEAEB2")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(self.color, 2.2)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        path = QPainterPath()
        path.moveTo(6, 14)
        path.quadTo(6, 8, 12, 8)
        path.lineTo(24, 8)
        path.lineTo(29, 13)
        path.lineTo(52, 13)
        path.quadTo(58, 13, 58, 19)
        path.lineTo(58, 40)
        path.quadTo(58, 46, 52, 46)
        path.lineTo(12, 46)
        path.quadTo(6, 46, 6, 40)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(25, 30), QPointF(39, 30))   # pequeno "+"
        p.drawLine(QPointF(32, 23), QPointF(32, 37))


class StatusGlyph(QWidget):
    """Círculo com ✓ (sucesso) ou ↺ (desfeito) para a tela final."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(64, 64)
        self.kind = "check"
        self.colors = THEMES["light"]

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        fill = self.colors["success"] if self.kind == "check" else self.colors["secondary"]
        p.setBrush(QColor(fill))
        p.drawEllipse(QRectF(2, 2, 60, 60))
        pen = QPen(QColor("#FFFFFF"), 4.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if self.kind == "check":
            path = QPainterPath(QPointF(20, 33))
            path.lineTo(28.5, 41.5)
            path.lineTo(44, 24)
            p.drawPath(path)
        else:                                      # seta circular
            p.drawArc(QRectF(19, 19, 26, 26), 100 * 16, 280 * 16)
            head = QPainterPath(QPointF(26, 15))
            head.lineTo(31, 19.5)
            head.lineTo(26, 24)
            p.drawPath(head)


class DropZone(QFrame):
    """Área de arrastar e soltar; um clique abre o seletor de pastas."""

    folderChosen = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("active", False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 32, 32, 32)
        lay.setSpacing(10)
        lay.addStretch()
        self.glyph = FolderGlyph()
        lay.addWidget(self.glyph, 0, Qt.AlignHCenter)
        lay.addSpacing(6)
        title = QLabel("Solte uma pasta aqui")
        title.setObjectName("dropTitle")
        sub = QLabel("ou clique para escolher")
        sub.setObjectName("caption")
        for lbl in (title, sub):
            lbl.setAlignment(Qt.AlignCenter)
            lay.addWidget(lbl)
        lay.addStretch()
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def _set_active(self, active: bool) -> None:
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)

    @staticmethod
    def _folder_from(event) -> Optional[str]:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if urls and urls[0].isLocalFile():
            path = Path(urls[0].toLocalFile())
            if path.is_dir():
                return str(path)
        return None

    def dragEnterEvent(self, event) -> None:
        if self._folder_from(event):
            event.acceptProposedAction()
            self._set_active(True)

    def dragLeaveEvent(self, _event) -> None:
        self._set_active(False)

    def dropEvent(self, event) -> None:
        self._set_active(False)
        folder = self._folder_from(event)
        if folder:
            event.acceptProposedAction()
            self.folderChosen.emit(folder)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            folder = QFileDialog.getExistingDirectory(
                self, "Escolha a pasta a organizar", str(Path.home()))
            if folder:
                self.folderChosen.emit(folder)


class Worker(QThread):
    """Executa uma função pesada fora da thread da interface."""

    progressed = Signal(int, int, str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[ProgressCB], object]) -> None:
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        try:
            self.succeeded.emit(self.fn(self.progressed.emit))
        except Exception as exc:                  # nunca derruba a interface
            self.failed.emit(f"{type(exc).__name__}: {exc}")


def card() -> QFrame:
    frame = QFrame()
    frame.setObjectName("card")
    return frame


def label(text: str, name: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName(name)
    return lbl


def button(text: str, name: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName(name)
    btn.setCursor(Qt.PointingHandCursor)
    return btn


# =========================================================================== #
# 4. JANELA PRINCIPAL — quatro telas com transição suave
# =========================================================================== #

class MainWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle(APP_NAME)
        self.resize(720, 520)
        self.setMinimumSize(660, 500)

        self.docs_dir = known_folder(FOLDERID_DOCUMENTS, "Documents")
        self.downloads_dir = known_folder(FOLDERID_DOWNLOADS, "Downloads")
        self.desktop_dir = known_folder(FOLDERID_DESKTOP, "Desktop")
        self.source: Optional[Path] = None
        self.plan: list[FileAction] = []
        self.worker: Optional[Worker] = None
        self.theme_mode = "auto"                 # auto | light | dark
        self.colors = THEMES["light"]

        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 22, 32, 24)
        outer.setSpacing(18)

        header = QHBoxLayout()
        header.setSpacing(10)
        icon = app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
            logo = QLabel()
            logo.setPixmap(icon.pixmap(QSize(22, 22), self.devicePixelRatioF()))
            header.addWidget(logo)
        header.addWidget(label(APP_NAME, "brand"))
        header.addStretch()
        self.theme_btn = button("◐", "ghost")
        self.theme_btn.setToolTip("Aparência: automática")
        self.theme_btn.clicked.connect(self._cycle_theme)
        header.addWidget(self.theme_btn)
        outer.addLayout(header)

        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.page_home = self._build_home()
        self.page_busy = self._build_busy()
        self.page_preview = self._build_preview()
        self.page_done = self._build_done()
        for page in (self.page_home, self.page_busy, self.page_preview, self.page_done):
            self.stack.addWidget(page)

        # barra de progresso: valor animado para ficar fluido
        self.progress_anim = QPropertyAnimation(self.progress, b"value", self)
        self.progress_anim.setDuration(160)
        self.progress_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fade: Optional[QPropertyAnimation] = None

        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(lambda *_: self.apply_theme())
        self.apply_theme()
        self._refresh_home()

    # ---------------------------------------------------------------- telas
    def _page(self) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setObjectName("page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        return page, lay

    def _build_home(self) -> QWidget:
        page, lay = self._page()
        lay.addWidget(label("Organize uma pasta", "title"))
        lay.addWidget(label("Arquivos soltos vão para Documentos, separados por "
                            "tipo. Nada é apagado.", "subtitle"))
        lay.addSpacing(4)
        self.drop = DropZone()
        self.drop.folderChosen.connect(lambda p: self.analyze(Path(p)))
        lay.addWidget(self.drop, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label("Atalhos", "hint"))
        for text, path in (("Downloads", self.downloads_dir),
                           ("Área de Trabalho", self.desktop_dir)):
            b = button(text, "pill")
            b.clicked.connect(lambda _=False, p=path: self.analyze(p))
            row.addWidget(b)
        row.addStretch()
        self.home_undo = button("Desfazer última organização", "ghost")
        self.home_undo.clicked.connect(self.undo)
        row.addWidget(self.home_undo)
        lay.addLayout(row)
        return page

    def _build_busy(self) -> QWidget:
        page, lay = self._page()
        lay.addStretch(2)
        self.busy_title = label("Analisando…", "title")
        self.busy_title.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.busy_title)
        self.busy_detail = label("", "caption")
        self.busy_detail.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.busy_detail)
        lay.addSpacing(10)
        self.progress = QProgressBar()
        self.progress.setObjectName("thin")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setFixedWidth(340)
        lay.addWidget(self.progress, 0, Qt.AlignHCenter)
        lay.addStretch(3)
        return page

    def _build_preview(self) -> QWidget:
        page, lay = self._page()

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.pv_title = label("", "title")
        self.pv_path = label("", "caption")
        titles.addWidget(self.pv_title)
        titles.addWidget(self.pv_path)
        head.addLayout(titles, 1)
        change = button("Trocar pasta", "ghost")
        change.clicked.connect(lambda: self.go(self.page_home))
        head.addWidget(change, 0, Qt.AlignTop)
        lay.addLayout(head)

        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        self.metric_values = []
        for caption in ("arquivos encontrados", "duplicados detectados",
                        "pastas serão criadas"):
            c = card()
            cl = QVBoxLayout(c)
            cl.setContentsMargins(20, 18, 20, 18)
            cl.setSpacing(2)
            value = label("0", "metricValue")
            cl.addWidget(value)
            cl.addWidget(label(caption, "metricLabel"))
            metrics.addWidget(c, 1)
            self.metric_values.append(value)
        lay.addLayout(metrics)

        self.pv_breakdown = label("", "caption")
        self.pv_breakdown.setWordWrap(True)
        lay.addWidget(self.pv_breakdown)

        sim = card()
        sl = QHBoxLayout(sim)
        sl.setContentsMargins(20, 14, 16, 14)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(label("Modo Simulação", "rowTitle"))
        texts.addWidget(label("Mostra o resultado sem mover nenhum arquivo.", "caption"))
        sl.addLayout(texts, 1)
        self.sim_switch = ToggleSwitch()
        self.sim_switch.toggled.connect(self._update_primary_text)
        sl.addWidget(self.sim_switch, 0, Qt.AlignVCenter)
        lay.addWidget(sim)

        lay.addStretch()
        bottom = QHBoxLayout()
        self.pv_dest = label("", "hint")
        bottom.addWidget(self.pv_dest, 1)
        self.primary = button("Organizar Agora", "primary")
        self.primary.clicked.connect(self.organize)
        bottom.addWidget(self.primary)
        lay.addLayout(bottom)
        return page

    def _build_done(self) -> QWidget:
        page, lay = self._page()
        lay.addStretch(2)
        self.done_glyph = StatusGlyph()
        lay.addWidget(self.done_glyph, 0, Qt.AlignHCenter)
        lay.addSpacing(6)
        self.done_title = label("", "title")
        self.done_title.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.done_title)
        self.done_summary = label("", "subtitle")
        self.done_summary.setAlignment(Qt.AlignCenter)
        self.done_summary.setWordWrap(True)
        lay.addWidget(self.done_summary)
        self.done_errors = label("", "caption")
        self.done_errors.setAlignment(Qt.AlignCenter)
        self.done_errors.setWordWrap(True)
        lay.addWidget(self.done_errors)
        lay.addStretch(3)

        bottom = QHBoxLayout()
        self.done_undo = button("Desfazer", "ghost")
        self.done_undo.clicked.connect(self.undo)
        bottom.addWidget(self.done_undo)
        bottom.addStretch()
        self.done_real = button("Organizar de verdade", "primary")
        self.done_real.clicked.connect(self._run_for_real)
        bottom.addWidget(self.done_real)
        self.done_finish = button("Concluir", "pill")
        self.done_finish.clicked.connect(lambda: self.go(self.page_home))
        bottom.addWidget(self.done_finish)
        lay.addLayout(bottom)
        return page

    # ------------------------------------------------------------- navegação
    def go(self, page: QWidget) -> None:
        """Troca de tela com um fade-in curto."""
        if page is self.page_home:
            self._refresh_home()
        if self.stack.currentWidget() is page:
            return
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        self.stack.setCurrentWidget(page)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(240)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(lambda: page.setGraphicsEffect(None))
        anim.start()
        self._fade = anim

    def _refresh_home(self) -> None:
        self.home_undo.setVisible(bool(load_history()))

    def _set_progress(self, cur: int, total: int, detail: str) -> None:
        target = int(cur / max(total, 1) * 1000)
        self.progress_anim.stop()
        self.progress_anim.setStartValue(self.progress.value())
        self.progress_anim.setEndValue(target)
        self.progress_anim.start()
        fm = QFontMetrics(self.busy_detail.font())
        self.busy_detail.setText(fm.elidedText(detail, Qt.ElideMiddle, 420))

    def _start(self, title: str, fn: Callable[[ProgressCB], object],
               on_done: Callable[[object], None]) -> None:
        self.busy_title.setText(title)
        self.busy_detail.setText("")
        self.progress_anim.stop()
        self.progress.setValue(0)
        self.go(self.page_busy)
        self.worker = Worker(fn)
        self.worker.progressed.connect(self._set_progress)
        self.worker.succeeded.connect(on_done)
        self.worker.failed.connect(self._on_error)
        self.worker.start()

    def _on_error(self, message: str) -> None:
        QMessageBox.critical(self, APP_NAME, message)
        self.go(self.page_home)

    # ----------------------------------------------------------------- ações
    def analyze(self, folder: Path) -> None:
        if not folder.is_dir():
            QMessageBox.warning(self, APP_NAME, "Essa pasta não existe.")
            return
        try:
            folder.resolve().relative_to(self.docs_dir.resolve())
            QMessageBox.warning(self, APP_NAME, "Escolha uma pasta fora de "
                                "Documentos — é para lá que os arquivos vão.")
            return
        except ValueError:
            pass
        self.source = folder
        self._start("Analisando…",
                    lambda cb: build_plan(folder, self.docs_dir, cb),
                    self._on_plan)

    def _on_plan(self, plan: list) -> None:
        self.plan = plan
        stats = summarize(plan)
        assert self.source is not None
        self.pv_title.setText(self.source.name or str(self.source))
        fm = QFontMetrics(self.pv_path.font())
        self.pv_path.setText(fm.elidedText(str(self.source), Qt.ElideMiddle, 480))
        for widget, value in zip(self.metric_values, (
                stats["total"], stats["duplicados"], stats["novas_pastas"])):
            widget.setText(str(value))

        if stats["total"]:
            parts = [f"{k} {v}" for k, v in stats["por_categoria"].items()]
            if stats["duplicados"]:
                parts.append(f"{human_size(stats['bytes_duplicados'])} em cópias")
            self.pv_breakdown.setText("   ·   ".join(parts))
        else:
            self.pv_breakdown.setText("Nenhum arquivo solto aqui. Tudo em ordem.")
        self.primary.setEnabled(bool(stats["total"]))
        fm_dest = QFontMetrics(self.pv_dest.font())
        self.pv_dest.setText(fm_dest.elidedText(f"Destino: {self.docs_dir}",
                                                Qt.ElideMiddle, 360))
        self.pv_dest.setToolTip(str(self.docs_dir))
        self._update_primary_text()
        self.go(self.page_preview)

    def _update_primary_text(self, *_args) -> None:
        self.primary.setText("Simular Agora" if self.sim_switch.isChecked()
                             else "Organizar Agora")

    def organize(self) -> None:
        if not self.plan or self.source is None:
            return
        if self.sim_switch.isChecked():
            s = summarize(self.plan)
            self._show_done("check", "Simulação concluída",
                            f"{s['organizar']} arquivos seriam organizados · "
                            f"{s['duplicados']} duplicados isolados · "
                            f"{s['novas_pastas']} pastas novas",
                            "Nenhum arquivo foi movido.", simulation=True)
            return
        plan, source = self.plan, self.source
        self._start("Organizando…",
                    lambda cb: execute_plan(plan, source, cb),
                    self._on_executed)

    def _run_for_real(self) -> None:
        self.sim_switch.setChecked(False)
        self.organize()

    def _on_executed(self, result: dict) -> None:
        self.plan = []
        errors = result["erros"]
        self._show_done("check", "Tudo organizado",
                        f"{result['organizados']} arquivos organizados · "
                        f"{result['duplicados']} duplicados isolados · "
                        f"{result['pastas']} pastas criadas",
                        self._errors_text(errors), simulation=False,
                        can_undo=result["organizados"] + result["duplicados"] > 0)

    def undo(self) -> None:
        history = load_history()
        if not history:
            return
        last = history[-1]
        n = len(last.get("moves", []))
        answer = QMessageBox.question(
            self, APP_NAME,
            f"Devolver {n} arquivo(s) para {last.get('pasta_origem', '')}?")
        if answer != QMessageBox.Yes:
            return
        self._start("Desfazendo…", lambda cb: undo_last(cb), self._on_undone)

    def _on_undone(self, result: Optional[dict]) -> None:
        if result is None:
            self.go(self.page_home)
            return
        folder = Path(result["pasta_origem"]).name or result["pasta_origem"]
        self._show_done("undo", "Organização desfeita",
                        f"{result['restaurados']} arquivos voltaram para {folder}, "
                        "com os nomes originais.",
                        self._errors_text(result["erros"]), simulation=False,
                        can_undo=False)

    @staticmethod
    def _errors_text(errors: list[str]) -> str:
        if not errors:
            return ""
        first = "; ".join(errors[:2])
        more = f" e mais {len(errors) - 2}" if len(errors) > 2 else ""
        return f"{len(errors)} arquivo(s) não puderam ser movidos: {first}{more}."

    def _show_done(self, kind: str, title: str, summary: str, extra: str,
                   simulation: bool, can_undo: bool = False) -> None:
        self.done_glyph.kind = kind
        self.done_glyph.update()
        self.done_title.setText(title)
        self.done_summary.setText(summary)
        self.done_errors.setText(extra)
        self.done_errors.setVisible(bool(extra))
        self.done_undo.setVisible(can_undo)
        self.done_real.setVisible(simulation)
        self.done_finish.setText("Voltar" if simulation else "Concluir")
        self.done_finish.clicked.disconnect()
        self.done_finish.clicked.connect(
            (lambda: self.go(self.page_preview)) if simulation
            else (lambda: self.go(self.page_home)))
        self.go(self.page_done)

    # ------------------------------------------------------------------ tema
    def _system_is_dark(self) -> bool:
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorScheme"):
            return hints.colorScheme() == Qt.ColorScheme.Dark
        return self.palette().color(QPalette.Window).lightness() < 128

    def _cycle_theme(self) -> None:
        order = ["auto", "light", "dark"]
        self.theme_mode = order[(order.index(self.theme_mode) + 1) % 3]
        names = {"auto": "automática", "light": "clara", "dark": "escura"}
        self.theme_btn.setToolTip(f"Aparência: {names[self.theme_mode]}")
        self.apply_theme()

    def apply_theme(self) -> None:
        dark = (self._system_is_dark() if self.theme_mode == "auto"
                else self.theme_mode == "dark")
        self.colors = THEMES["dark" if dark else "light"]
        c = self.colors

        pal = QPalette()                         # diálogos nativos coerentes
        pal.setColor(QPalette.Window, QColor(c["bg"]))
        pal.setColor(QPalette.WindowText, QColor(c["text"]))
        pal.setColor(QPalette.Base, QColor(c["card"]))
        pal.setColor(QPalette.AlternateBase, QColor(c["bg"]))
        pal.setColor(QPalette.Text, QColor(c["text"]))
        pal.setColor(QPalette.Button, QColor(c["card"]))
        pal.setColor(QPalette.ButtonText, QColor(c["text"]))
        pal.setColor(QPalette.Highlight, QColor(c["accent"]))
        pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ToolTipBase, QColor(c["card"]))
        pal.setColor(QPalette.ToolTipText, QColor(c["text"]))
        QApplication.instance().setPalette(pal)
        self.setStyleSheet(QSS.substitute(c))

        self.sim_switch.colors = c
        self.done_glyph.colors = c
        self.drop.glyph.color = QColor(c["tertiary"])
        for w in (self.sim_switch, self.done_glyph, self.drop.glyph):
            w.update()
        set_windows_titlebar_dark(self, dark)

    def closeEvent(self, event) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.wait()                   # termina o lote com segurança
        super().closeEvent(event)


def main() -> None:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")                       # base neutra para o QSS
    app.setFont(ui_font())
    app.setWindowIcon(app_icon())
    if sys.platform == "win32":                  # ícone certo na barra de tarefas
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "OpusCleaner.Desktop.2")
        except Exception:
            pass
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
