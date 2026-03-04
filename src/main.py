#!/usr/bin/env python3
# PDFLib - Leitor de PDF com Biblioteca Visual
# Requer: PyMuPDF (fitz), GTK4, libadwaita

import sys
import os
import json
import threading
import hashlib
import uuid
from pathlib import Path
from datetime import datetime

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib, GObject, GdkPixbuf, Gio, Gdk, Pango

try:
    import fitz  # PyMuPDF
    HAS_PYMUPDF = True
except ImportError:
    HAS_PYMUPDF = False
    print("AVISO: PyMuPDF não encontrado. Instale com: pip install PyMuPDF")

# ─── Constantes ────────────────────────────────────────────────────────────────
APP_ID = "io.github.manuscritos"
APP_NAME = "Manuscritos"
DATA_DIR = Path(GLib.get_user_data_dir()) / "manuscritos"

LIBRARY_FILE = DATA_DIR / "library.json"
COVERS_DIR = DATA_DIR / "covers"
THUMB_SIZE = (180, 240)

# ─── Persistência ──────────────────────────────────────────────────────────────
class LibraryDB:
    def __init__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        COVERS_DIR.mkdir(parents=True, exist_ok=True)
        self.data = self._load()

    def _load(self):
        if LIBRARY_FILE.exists():
            try:
                with open(LIBRARY_FILE) as f:
                    return json.load(f)
            except Exception:
                pass
        return {"books": {}, "scan_folders": [], "settings": {}}

    def save(self):
        with open(LIBRARY_FILE, "w") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)

    def add_book(self, path: str, meta: dict):
        key = self._key(path)
        if key not in self.data["books"]:
            self.data["books"][key] = {
                "path": path,
                "title": meta.get("title") or Path(path).stem,
                "author": meta.get("author", ""),
                "pages": meta.get("pages", 0),
                "current_page": 0,
                "cover": meta.get("cover", ""),
                "added": datetime.now().isoformat(),
                "last_read": None,
                "annotations": [],
                "bookmarks": [],
                "favorite": False,
                "group": None,
            }
            self.save()
        return self.data["books"][key]

    def update_book(self, path: str, updates: dict):
        key = self._key(path)
        if key in self.data["books"]:
            self.data["books"][key].update(updates)
            self.save()

    def get_book(self, path: str):
        return self.data["books"].get(self._key(path))

    def all_books(self):
        return list(self.data["books"].values())

    def add_annotation(self, path: str, annotation: dict):
        key = self._key(path)
        if key in self.data["books"]:
            self.data["books"][key]["annotations"].append(annotation)
            self.save()

    def remove_annotation(self, path: str, ann_id: str):
        key = self._key(path)
        if key in self.data["books"]:
            self.data["books"][key]["annotations"] = [
                a for a in self.data["books"][key]["annotations"]
                if a.get("id") != ann_id
            ]
            self.save()

    def add_scan_folder(self, folder: str):
        if folder not in self.data["scan_folders"]:
            self.data["scan_folders"].append(folder)
            self.save()

    def get_scan_folders(self):
        return self.data["scan_folders"]

    def toggle_favorite(self, path: str) -> bool:
        key = self._key(path)
        if key in self.data["books"]:
            cur = self.data["books"][key].get("favorite", False)
            self.data["books"][key]["favorite"] = not cur
            self.save()
            return not cur
        return False

    def set_book_group(self, path: str, group_id):
        key = self._key(path)
        if key in self.data["books"]:
            self.data["books"][key]["group"] = group_id
            self.save()

    def create_group(self, name: str, color: str = "#ffd864") -> str:
        if "groups" not in self.data:
            self.data["groups"] = {}
        gid = str(uuid.uuid4())[:8]
        self.data["groups"][gid] = {"id": gid, "name": name, "color": color}
        self.save()
        return gid

    def rename_group(self, gid: str, name: str, color: str = None):
        if "groups" not in self.data:
            return
        if gid in self.data["groups"]:
            self.data["groups"][gid]["name"] = name
            if color:
                self.data["groups"][gid]["color"] = color
            self.save()

    def delete_group(self, gid: str):
        if "groups" not in self.data:
            return
        if gid in self.data["groups"]:
            del self.data["groups"][gid]
            for book in self.data["books"].values():
                if book.get("group") == gid:
                    book["group"] = None
            self.save()

    def all_groups(self):
        return list(self.data.get("groups", {}).values())

    def get_group(self, gid: str):
        return self.data.get("groups", {}).get(gid)

    def _key(self, path: str):
        return hashlib.md5(path.encode()).hexdigest()[:16]


# ─── Gerador de capas ──────────────────────────────────────────────────────────
def generate_cover(pdf_path: str, output_path: str) -> bool:
    if not HAS_PYMUPDF:
        return False
    try:
        doc = fitz.open(pdf_path)
        page = doc[0]
        mat = fitz.Matrix(0.5, 0.5)
        pix = page.get_pixmap(matrix=mat)
        pix.save(output_path)
        doc.close()
        return True
    except Exception as e:
        print(f"Erro ao gerar capa: {e}")
        return False


def get_pdf_meta(pdf_path: str) -> dict:
    meta = {"title": "", "author": "", "pages": 0}
    if not HAS_PYMUPDF:
        return meta
    try:
        doc = fitz.open(pdf_path)
        m = doc.metadata
        meta["title"] = m.get("title", "") or Path(pdf_path).stem
        meta["author"] = m.get("author", "")
        meta["pages"] = doc.page_count
        doc.close()
    except Exception:
        meta["title"] = Path(pdf_path).stem
    return meta


# ─── Widgets ───────────────────────────────────────────────────────────────────

class BookCard(Gtk.Box):
    """Card de livro na biblioteca"""
    def __init__(self, book: dict, on_open, on_favorite=None, on_assign_group=None, db=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.book = book
        self.on_open = on_open
        self.on_favorite = on_favorite
        self.on_assign_group = on_assign_group
        self.db = db

        self.add_css_class("book-card")
        self.set_size_request(THUMB_SIZE[0], -1)

        # Container da capa
        cover_overlay = Gtk.Overlay()
        cover_frame = Gtk.Frame()
        cover_frame.add_css_class("cover-frame")

        if book.get("cover") and os.path.exists(book["cover"]):
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    book["cover"], THUMB_SIZE[0], THUMB_SIZE[1], False)
                img = Gtk.Picture.new_for_pixbuf(pixbuf)
                img.set_content_fit(Gtk.ContentFit.COVER)
                img.set_size_request(THUMB_SIZE[0], THUMB_SIZE[1])
                cover_frame.set_child(img)
            except Exception:
                cover_frame.set_child(self._placeholder())
        else:
            cover_frame.set_child(self._placeholder())

        # Progresso
        pages = book.get("pages", 0)
        current = book.get("current_page", 0)
        if pages > 0:
            progress = Gtk.ProgressBar()
            progress.set_fraction(current / pages)
            progress.add_css_class("reading-progress")
            cover_overlay.set_child(cover_frame)
            cover_overlay.add_overlay(self._progress_badge(current, pages))
        else:
            cover_overlay.set_child(cover_frame)

        self.append(cover_overlay)

        # Título
        title_lbl = Gtk.Label(label=book.get("title", "Sem título"))
        title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        title_lbl.set_max_width_chars(18)
        title_lbl.add_css_class("book-title")
        title_lbl.set_xalign(0)
        self.append(title_lbl)

        # Autor
        if book.get("author"):
            author_lbl = Gtk.Label(label=book["author"])
            author_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            author_lbl.set_max_width_chars(20)
            author_lbl.add_css_class("book-author")
            author_lbl.set_xalign(0)
            self.append(author_lbl)

        # Botão favorito sobre a capa
        self.fav_btn = Gtk.Button(label="★" if book.get("favorite") else "☆")
        self.fav_btn.add_css_class("fav-button")
        if book.get("favorite"):
            self.fav_btn.add_css_class("fav-active")
        self.fav_btn.set_halign(Gtk.Align.START)
        self.fav_btn.set_valign(Gtk.Align.START)
        self.fav_btn.connect("clicked", self._on_fav_clicked)
        cover_overlay.add_overlay(self.fav_btn)

        # Clique
        click = Gtk.GestureClick()
        click.connect("released", lambda g, n, x, y: self.on_open(book))
        self.add_controller(click)

        # Botão direito → menu
        rc = Gtk.GestureClick()
        rc.set_button(3)
        rc.connect("released", self._on_right_click)
        self.add_controller(rc)

    def _on_fav_clicked(self, btn):
        if self.on_favorite:
            is_fav = self.on_favorite(self.book)
            btn.set_label("★" if is_fav else "☆")
            if is_fav:
                btn.add_css_class("fav-active")
            else:
                btn.remove_css_class("fav-active")

    def _on_right_click(self, gesture, n, x, y):
        popover = Gtk.Popover()
        popover.set_parent(self)
        popover.set_has_arrow(False)
        menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        menu_box.set_margin_top(4); menu_box.set_margin_bottom(4)
        menu_box.set_margin_start(4); menu_box.set_margin_end(4)
        fav_lbl = "★ Remover dos favoritos" if self.book.get("favorite") else "☆ Adicionar aos favoritos"
        fav_btn = Gtk.Button(label=fav_lbl)
        fav_btn.add_css_class("flat")
        fav_btn.connect("clicked", lambda b: (popover.popdown(), self._on_fav_clicked(self.fav_btn)))
        grp_btn = Gtk.Button(label="⊞ Mover para grupo…")
        grp_btn.add_css_class("flat")
        grp_btn.connect("clicked", lambda b: (popover.popdown(), self.on_assign_group(self.book) if self.on_assign_group else None))
        menu_box.append(fav_btn)
        menu_box.append(grp_btn)
        popover.set_child(menu_box)
        popover.popup()

    def _placeholder(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.set_size_request(THUMB_SIZE[0], THUMB_SIZE[1])
        icon = Gtk.Image.new_from_icon_name("document-open-symbolic")
        icon.set_pixel_size(48)
        icon.add_css_class("placeholder-icon")
        box.append(icon)
        return box

    def _progress_badge(self, current, total):
        pct = int(current / total * 100)
        lbl = Gtk.Label(label=f"{pct}%")
        lbl.add_css_class("progress-badge")
        lbl.set_halign(Gtk.Align.END)
        lbl.set_valign(Gtk.Align.END)
        return lbl


class AnnotationRow(Gtk.ListBoxRow):
    def __init__(self, ann: dict, book_title: str, on_goto, on_delete):
        super().__init__()
        self.ann = ann
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(8)
        box.set_margin_bottom(8)

        header = Gtk.Box(spacing=8)
        icon_name = {"highlight": "marker-symbolic", "note": "edit-symbolic",
                     "bookmark": "user-bookmarks-symbolic"}.get(ann.get("type","note"), "edit-symbolic")
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.add_css_class(f"ann-icon-{ann.get('type','note')}")

        meta = Gtk.Label()
        meta.set_markup(f"<b>{book_title}</b> · Página {ann.get('page',1)+1}")
        meta.add_css_class("ann-meta")
        meta.set_xalign(0)
        meta.set_hexpand(True)

        del_btn = Gtk.Button.new_from_icon_name("edit-delete-symbolic")
        del_btn.add_css_class("flat")
        del_btn.add_css_class("ann-delete")
        del_btn.connect("clicked", lambda b: on_delete(ann))

        header.append(icon)
        header.append(meta)
        header.append(del_btn)

        text_lbl = Gtk.Label(label=ann.get("text", ""))
        text_lbl.set_wrap(True)
        text_lbl.set_xalign(0)
        text_lbl.add_css_class("ann-text")

        date_lbl = Gtk.Label(label=ann.get("created", "")[:10])
        date_lbl.add_css_class("ann-date")
        date_lbl.set_xalign(0)

        box.append(header)
        box.append(text_lbl)
        box.append(date_lbl)
        self.set_child(box)

        click = Gtk.GestureClick()
        click.connect("released", lambda g,n,x,y: on_goto(ann))
        self.add_controller(click)



# ─── Utilitário de ícones SVG inline ──────────────────────────────────────────
import base64, struct, zlib

def _svg_icon(svg_str: str, size: int = 18) -> Gtk.Image:
    """Cria um Gtk.Image a partir de uma string SVG."""
    try:
        from gi.repository import GLib as _GLib
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.set_size(size, size)
        loader.write(svg_str.encode())
        loader.close()
        pb = loader.get_pixbuf()
        img = Gtk.Image.new_from_pixbuf(pb)
        img.set_pixel_size(size)
        return img
    except Exception:
        return Gtk.Image()

# Ícones SVG para a toolbar do leitor
ICON_BACK = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M20 11H7.83l5.59-5.59L12 4l-8 8 8 8 1.41-1.41L7.83 13H20v-2z"/></svg>'''
ICON_PREV = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M15.41 7.41L14 6l-6 6 6 6 1.41-1.41L10.83 12z"/></svg>'''
ICON_NEXT = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M10 6L8.59 7.41 13.17 12l-4.58 4.59L10 18l6-6z"/></svg>'''
ICON_ZOOM_OUT = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14zM7 9h5v1H7z"/></svg>'''
ICON_ZOOM_IN = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14zm.5-5H9v2H7V9h2V7h1v2h2v1h-2v2H9v-2H7.5z"/></svg>'''
ICON_ZOOM_FIT = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M15 3l2.3 2.3-2.89 2.87 1.42 1.42L18.7 6.7 21 9V3h-6zM3 9l2.3-2.3 2.87 2.89 1.42-1.42L6.7 5.3 9 3H3v6zm6 12l-2.3-2.3 2.89-2.87-1.42-1.42L5.3 17.3 3 15v6h6zm12-6l-2.3 2.3-2.87-2.89-1.42 1.42 2.89 2.87L15 21h6v-6z"/></svg>'''
ICON_SCROLL = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M7.41 8.59L12 13.17l4.59-4.58L18 10l-6 6-6-6 1.41-1.41zm0 6L12 19.17l4.59-4.58L18 16l-6 6-6-6 1.41-1.41zM12 2L6 8l1.41 1.41L12 4.83l4.59 4.58L18 8 12 2z"/></svg>'''
ICON_CENTER = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M3 3h18v2H3V3zm0 16h18v2H3v-2zm8-4h2v3l4-4-4-4v3h-2V7L7 11l4 4v-3z"/></svg>'''
ICON_PEN = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#1a1a28" d="M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z"/></svg>'''
ICON_NOTES = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e8e4dc" d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm0 14H6l-2 2V4h16v12zM6 12h12v2H6zm0-3h12v2H6zm0-3h12v2H6z"/></svg>'''


# ─── Tela de leitura ──────────────────────────────────────────────────────────

class ReaderView(Gtk.Box):
    def __init__(self, app_window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.app_window = app_window
        self.db = app_window.db
        self.doc = None
        self.book = None
        self.current_page = 0
        self.zoom = 1.0
        self.annotation_mode = None
        self._scroll_mode = False   # False = página única, True = rolagem infinita
        self._centered = True       # página centralizada ou à esquerda
        self._page_pixbuf = None
        self._drag_start = None
        self._drag_rect = None
        self._scroll_pages = []     # lista de DrawingArea no modo scroll

        self._build_toolbar()
        self._build_content()

    # ── Toolbar ───────────────────────────────────────────────────────────────

    def _mk_btn(self, svg, tooltip, cls="nav-button", toggle=False):
        btn = Gtk.ToggleButton() if toggle else Gtk.Button()
        btn.set_child(_svg_icon(svg, 18))
        btn.set_tooltip_text(tooltip)
        btn.add_css_class(cls)
        return btn

    def _build_toolbar(self):
        toolbar = Gtk.Box(spacing=4)
        toolbar.add_css_class("reader-toolbar")

        # ← Voltar
        back_btn = Gtk.Button()
        back_box = Gtk.Box(spacing=6)
        back_box.append(_svg_icon(ICON_BACK, 16))
        back_box.append(Gtk.Label(label="Biblioteca"))
        back_btn.set_child(back_box)
        back_btn.add_css_class("back-button")
        back_btn.connect("clicked", lambda b: self.app_window.show_library())

        self.title_lbl = Gtk.Label(label="")
        self.title_lbl.add_css_class("reader-title")
        self.title_lbl.set_hexpand(True)
        self.title_lbl.set_ellipsize(Pango.EllipsizeMode.END)

        # Navegação
        self.page_nav_box = Gtk.Box(spacing=2)
        prev_btn = self._mk_btn(ICON_PREV, "Página anterior (←)")
        prev_btn.connect("clicked", lambda b: self.prev_page())
        self.page_entry = Gtk.Entry()
        self.page_entry.set_width_chars(4)
        self.page_entry.add_css_class("page-entry")
        self.page_entry.connect("activate", self._on_page_entry)
        self.page_total = Gtk.Label(label="/ 0")
        self.page_total.add_css_class("page-total")
        next_btn = self._mk_btn(ICON_NEXT, "Próxima página (→)")
        next_btn.connect("clicked", lambda b: self.next_page())
        self.page_nav_box.append(prev_btn)
        self.page_nav_box.append(self.page_entry)
        self.page_nav_box.append(self.page_total)
        self.page_nav_box.append(next_btn)

        # Zoom
        zoom_box = Gtk.Box(spacing=2)
        zm = self._mk_btn(ICON_ZOOM_OUT, "Reduzir zoom (Ctrl+scroll)")
        zm.connect("clicked", lambda b: self.zoom_out())
        zp = self._mk_btn(ICON_ZOOM_IN, "Aumentar zoom (Ctrl+scroll)")
        zp.connect("clicked", lambda b: self.zoom_in())
        zfit = self._mk_btn(ICON_ZOOM_FIT, "Zoom original")
        zfit.connect("clicked", lambda b: self.zoom_fit())
        zoom_box.append(zm); zoom_box.append(zp); zoom_box.append(zfit)

        # Separador visual
        sep1 = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep1.set_margin_start(4); sep1.set_margin_end(4)

        # Rolagem infinita
        self.scroll_mode_btn = self._mk_btn(ICON_SCROLL, "Rolagem infinita", toggle=True)
        self.scroll_mode_btn.connect("toggled", self._on_scroll_mode_toggled)

        # Centralizar
        self.center_btn = self._mk_btn(ICON_CENTER, "Centralizar página", toggle=True)
        self.center_btn.set_active(True)
        self.center_btn.connect("toggled", self._on_center_toggled)

        sep2 = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep2.set_margin_start(4); sep2.set_margin_end(4)

        # Marcação + seletor de cor
        self.highlight_btn = self._mk_btn(ICON_PEN, "Marcação — arraste para marcar · clique direito para apagar", cls="ann-toggle", toggle=True)
        self.highlight_btn.connect("toggled", self._on_highlight_toggle)

        self._hl_color = HIGHLIGHT_COLORS[0]  # (hex, nome, (r,g,b))
        self.hl_color_btn = Gtk.MenuButton()
        self.hl_color_btn.add_css_class("nav-button")
        self.hl_color_btn.set_tooltip_text("Cor do marcador")
        self._hl_da = Gtk.DrawingArea()
        self._hl_da.set_size_request(20, 20)
        r, g, b = self._hl_color[2]
        def draw_hl(widget, cr, w, h, r=r, g=g, b=b):
            cr.arc(w/2, h/2, min(w,h)/2-1, 0, 6.2832)
            cr.set_source_rgb(r, g, b); cr.fill()
        self._hl_da.set_draw_func(draw_hl)
        self.hl_color_btn.set_child(self._hl_da)

        hl_popover = Gtk.Popover()
        hl_popover.set_has_arrow(False)
        color_box = Gtk.Box(spacing=6)
        color_box.set_margin_top(8); color_box.set_margin_bottom(8)
        color_box.set_margin_start(8); color_box.set_margin_end(8)
        for hc in HIGHLIGHT_COLORS:
            da = Gtk.DrawingArea()
            da.set_size_request(24, 24)
            da.set_tooltip_text(hc[1])
            r2, g2, b2 = hc[2]
            def make_hl_draw(r2=r2, g2=g2, b2=b2):
                def df(widget, cr, w, h):
                    cr.arc(w/2, h/2, min(w,h)/2-1, 0, 6.2832)
                    cr.set_source_rgb(r2, g2, b2); cr.fill()
                return df
            da.set_draw_func(make_hl_draw())
            click2 = Gtk.GestureClick()
            click2.connect("released", lambda gest, n, x, y, hc=hc, pop=hl_popover: self._on_hl_color_pick(hc, pop))
            da.add_controller(click2)
            color_box.append(da)
        hl_popover.set_child(color_box)
        self.hl_color_btn.set_popover(hl_popover)

        # Notas
        self.notes_btn = Gtk.ToggleButton()
        self.notes_btn.set_child(_svg_icon(ICON_NOTES, 18))
        self.notes_btn.add_css_class("nav-button")
        self.notes_btn.set_tooltip_text("Painel de notas")
        self.notes_btn.connect("toggled", self._on_notes_toggled)

        # Notas
        self.notes_btn = self._mk_btn(ICON_NOTES, "Painel de notas", toggle=True)
        self.notes_btn.connect("toggled", self._on_notes_toggled)

        toolbar.append(back_btn)
        toolbar.append(self.title_lbl)
        toolbar.append(self.page_nav_box)
        toolbar.append(zoom_box)
        toolbar.append(sep1)
        toolbar.append(self.scroll_mode_btn)
        toolbar.append(self.center_btn)
        toolbar.append(sep2)
        toolbar.append(self.highlight_btn)
        toolbar.append(self.hl_color_btn)
        toolbar.append(self.notes_btn)
        self.append(toolbar)

    # ── Área de conteúdo ──────────────────────────────────────────────────────

    def _build_content(self):
        self.content_pane = Gtk.Box(spacing=0)
        self.content_pane.set_vexpand(True)

        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_hexpand(True)
        self.scroll.set_vexpand(True)
        self.scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.scroll.add_css_class("reader-scroll")

        self._drag_start = None
        self._drag_rect  = None
        self._centered   = True
        self._page_pixbuf = None

        # DrawingArea única — desenha pixbuf + highlights
        # Tamanho controlado por set_size_request após cada render
        # SEM hexpand, SEM vexpand — tamanho = tamanho exato do pixbuf
        self.page_da = Gtk.DrawingArea()
        self.page_da.add_css_class("pdf-page")
        self.page_da.set_draw_func(self._draw_page)

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin",  self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end",    self._on_drag_end)
        self.page_da.add_controller(drag)

        rc = Gtk.GestureClick()
        rc.set_button(3)
        rc.connect("released", self._on_page_right_click)
        self.page_da.add_controller(rc)

        scr = Gtk.EventControllerScroll()
        scr.set_flags(Gtk.EventControllerScrollFlags.VERTICAL)
        scr.connect("scroll", self._on_scroll_zoom)
        self.page_da.add_controller(scr)

        # Box modo rolagem
        self.scroll_pages_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=32)
        self.scroll_pages_box.set_halign(Gtk.Align.CENTER)
        self.scroll_pages_box.set_visible(False)

        # Viewport: centraliza page_da no scroll, margem vai AQUI não no CSS
        self.page_viewport = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.page_viewport.set_margin_top(24)
        self.page_viewport.set_margin_bottom(32)
        self.page_viewport.set_margin_start(24)
        self.page_viewport.set_margin_end(24)
        self.page_viewport.set_halign(Gtk.Align.CENTER)
        self.page_viewport.set_valign(Gtk.Align.START)
        self.page_viewport.append(self.page_da)
        self.page_viewport.append(self.scroll_pages_box)

        self.scroll.set_child(self.page_viewport)

        self.ann_indicator = Gtk.Label(label="✏ Arraste para marcar  ·  clique direito para apagar")
        self.ann_indicator.add_css_class("ann-indicator")
        self.ann_indicator.set_visible(False)
        self.ann_indicator.set_valign(Gtk.Align.END)
        self.ann_indicator.set_halign(Gtk.Align.CENTER)

        outer = Gtk.Overlay()
        outer.set_child(self.scroll)
        outer.add_overlay(self.ann_indicator)
        self.content_pane.append(outer)

        self.notes_panel = self._build_notes_panel()
        self.notes_panel.set_visible(False)
        self.content_pane.append(self.notes_panel)

        self.append(self.content_pane)


    def _build_notes_panel(self):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.set_size_request(300, -1)
        panel.add_css_class("notes-panel")

        # Cabeçalho
        header = Gtk.Box(spacing=8)
        header.add_css_class("notes-panel-header")
        self.notes_page_lbl = Gtk.Label(label="Notas — página 1")
        self.notes_page_lbl.add_css_class("notes-header-title")
        self.notes_page_lbl.set_hexpand(True)
        self.notes_page_lbl.set_xalign(0)
        header.set_margin_start(14); header.set_margin_end(14)
        header.set_margin_top(12);   header.set_margin_bottom(12)
        header.append(self.notes_page_lbl)
        panel.append(header)
        panel.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Área de texto da nota
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.notes_text = Gtk.TextView()
        self.notes_text.set_wrap_mode(Gtk.WrapMode.WORD)
        self.notes_text.add_css_class("notes-textview")
        self.notes_text.set_margin_start(14); self.notes_text.set_margin_end(14)
        self.notes_text.set_margin_top(12);   self.notes_text.set_margin_bottom(12)
        self.notes_text.set_top_margin(8)
        scroll.set_child(self.notes_text)
        panel.append(scroll)

        panel.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Botão salvar
        save_bar = Gtk.Box(spacing=0)
        save_bar.set_margin_start(14); save_bar.set_margin_end(14)
        save_bar.set_margin_top(10);   save_bar.set_margin_bottom(10)
        self.notes_save_btn = Gtk.Button(label="Salvar nota")
        self.notes_save_btn.add_css_class("suggested-action")
        self.notes_save_btn.set_hexpand(True)
        self.notes_save_btn.connect("clicked", self._on_save_note)
        save_bar.append(self.notes_save_btn)
        panel.append(save_bar)

        # Lista de notas anteriores desta página
        panel.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        prev_lbl = Gtk.Label(label="Notas salvas nesta página")
        prev_lbl.add_css_class("notes-section-label")
        prev_lbl.set_xalign(0)
        prev_lbl.set_margin_start(14); prev_lbl.set_margin_top(10); prev_lbl.set_margin_bottom(6)
        panel.append(prev_lbl)

        notes_scroll = Gtk.ScrolledWindow()
        notes_scroll.set_size_request(-1, 160)
        notes_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.notes_list = Gtk.ListBox()
        self.notes_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.notes_list.add_css_class("notes-list")
        notes_scroll.set_child(self.notes_list)
        panel.append(notes_scroll)

        return panel

    # ── Draw ──────────────────────────────────────────────────────────────────

    def _draw_page(self, widget, cr, width, height):
        if not self._page_pixbuf:
            return
        Gdk.cairo_set_source_pixbuf(cr, self._page_pixbuf, 0, 0)
        cr.paint()
        self._draw_highlights(cr, self.current_page, self.zoom)
        if self._drag_rect:
            rx, ry, rw, rh = self._drag_rect
            cr.set_source_rgba(1.0, 0.85, 0.1, 0.28)
            cr.rectangle(rx, ry, rw, rh); cr.fill()
            cr.set_source_rgba(1.0, 0.72, 0.0, 0.8)
            cr.set_line_width(1.5)
            cr.rectangle(rx, ry, rw, rh); cr.stroke()

    def _draw_highlights(self, cr, page_num, zoom):
        if not self.book:
            return
        scale = zoom * 1.5
        for ann in self.book.get("annotations", []):
            if ann.get("type") == "highlight" and ann.get("page") == page_num:
                rx = ann.get("rx", 0) * scale
                ry = ann.get("ry", 0) * scale
                rw = ann.get("rw", 60) * scale
                rh = ann.get("rh", 18) * scale
                c = ann.get("color", [1.0, 0.85, 0.1])
                cr.set_source_rgba(c[0], c[1], c[2], 0.32)
                cr.rectangle(rx, ry, rw, rh); cr.fill()
                cr.set_source_rgba(c[0], c[1], c[2], 0.75)
                cr.set_line_width(1.2)
                cr.rectangle(rx, ry, rw, rh); cr.stroke()

    # ── Drag para highlight ────────────────────────────────────────────────────

    def _on_drag_begin(self, gesture, x, y):
        if self.annotation_mode == "highlight":
            self._drag_start = (x, y)

    def _on_drag_update(self, gesture, dx, dy):
        if self.annotation_mode == "highlight" and self._drag_start:
            sx, sy = self._drag_start
            self._drag_rect = (min(sx, sx+dx), min(sy, sy+dy), abs(dx), abs(dy))
            self.page_da.queue_draw()

    def _on_drag_end(self, gesture, dx, dy):
        if self.annotation_mode == "highlight" and self._drag_start and self.book:
            sx, sy = self._drag_start
            x = min(sx, sx+dx); y = min(sy, sy+dy)
            w = abs(dx);        h = abs(dy)
            if w > 4 and h > 4:
                scale = self.zoom * 1.5
                hl_rgb = self._hl_color[2]
                ann = {
                    "id": str(uuid.uuid4())[:8],
                    "type": "highlight",
                    "page": self.current_page,
                    "rx": x/scale, "ry": y/scale,
                    "rw": w/scale, "rh": h/scale,
                    "color": list(hl_rgb),
                    "text": f"Marcação p.{self.current_page+1}",
                    "created": datetime.now().isoformat(),
                }
                self.db.add_annotation(self.book["path"], ann)
                self.book["annotations"] = self.db.get_book(self.book["path"])["annotations"]
                self.ann_indicator.set_label("✓ Salvo!")
                GLib.timeout_add(1200, lambda: self.ann_indicator.set_label("✏ Arraste para marcar") or False)
        self._drag_start = None; self._drag_rect = None
        self.page_da.queue_draw()

    # ── Modo rolagem ──────────────────────────────────────────────────────────

    def _on_scroll_mode_toggled(self, btn):
        self._scroll_mode = btn.get_active()
        self.page_nav_box.set_visible(not self._scroll_mode)
        if self.doc:
            if self._scroll_mode:
                self._render_scroll_mode()
            else:
                self.page_da.set_visible(True)
                self.scroll_pages_box.set_visible(False)
                self.render_page()
                self.page_viewport.set_halign(Gtk.Align.CENTER if self._centered else Gtk.Align.START)

    def _render_scroll_mode(self):
        """Renderiza todas as páginas em sequência num box vertical"""
        self.page_da.set_visible(False)
        self.scroll_pages_box.set_visible(True)

        # Limpa páginas anteriores
        while True:
            child = self.scroll_pages_box.get_first_child()
            if child is None: break
            self.scroll_pages_box.remove(child)
        self._scroll_pages = []

        if not self.doc:
            return

        for pg_num in range(self.doc.page_count):
            da = Gtk.DrawingArea()
            da.add_css_class("pdf-page")
            da._page_num = pg_num
            da._pixbuf = None

            def make_draw(pg):
                def draw_fn(widget, cr, w, h):
                    if widget._pixbuf:
                        Gdk.cairo_set_source_pixbuf(cr, widget._pixbuf, 0, 0)
                        cr.paint()
                        self._draw_highlights(cr, pg, self.zoom)
                return draw_fn
            da.set_draw_func(make_draw(pg_num))
            self.scroll_pages_box.append(da)
            self._scroll_pages.append(da)

        # Carrega páginas em thread
        def load_pages():
            for da in self._scroll_pages:
                pg_num = da._page_num
                page = self.doc[pg_num]
                mat = fitz.Matrix(self.zoom * 1.5, self.zoom * 1.5)
                pix = page.get_pixmap(matrix=mat)
                tmp = DATA_DIR / f"tmp_scroll_{pg_num}.png"
                pix.save(str(tmp))
                def set_pixbuf(da=da, tmp=tmp):
                    da._pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(tmp))
                    da.set_size_request(da._pixbuf.get_width(), da._pixbuf.get_height())
                    da.queue_draw()
                    return False
                GLib.idle_add(set_pixbuf)
        threading.Thread(target=load_pages, daemon=True).start()

    def _on_scroll_zoom(self, ctrl, dx, dy):
        mods = ctrl.get_current_event_state()
        if mods & Gdk.ModifierType.CONTROL_MASK:
            if dy < 0:
                self.zoom_in()
            else:
                self.zoom_out()
            return True
        return False

    # ── Centralizar ───────────────────────────────────────────────────────────

    def _on_center_toggled(self, btn):
        self._centered = btn.get_active()
        if self._centered:
            self.page_viewport.set_halign(Gtk.Align.CENTER)
        else:
            self.page_viewport.set_halign(Gtk.Align.START)

    # ── Notas ─────────────────────────────────────────────────────────────────

    def _on_notes_toggled(self, btn):
        self.notes_panel.set_visible(btn.get_active())
        if btn.get_active():
            self._refresh_notes_panel()

    def _refresh_notes_panel(self):
        if not self.book:
            return
        self.notes_page_lbl.set_label(f"Notas — página {self.current_page + 1}")

        # Carrega nota de texto desta página no editor
        page_note = self._get_page_note_text()
        buf = self.notes_text.get_buffer()
        buf.set_text(page_note)

        # Atualiza lista de notas salvas
        while True:
            row = self.notes_list.get_row_at_index(0)
            if row is None: break
            self.notes_list.remove(row)

        notes = [a for a in self.book.get("annotations", [])
                 if a.get("type") == "note" and a.get("page") == self.current_page]

        if not notes:
            row = Gtk.ListBoxRow()
            row.set_selectable(False)
            lbl = Gtk.Label(label="Nenhuma nota nesta página")
            lbl.add_css_class("notes-empty-lbl")
            lbl.set_margin_top(12); lbl.set_margin_bottom(12)
            row.set_child(lbl)
            self.notes_list.append(row)
        else:
            for note in notes:
                row = Gtk.ListBoxRow()
                row.set_selectable(False)
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                box.set_margin_start(12); box.set_margin_end(12)
                box.set_margin_top(8);   box.set_margin_bottom(8)

                text_lbl = Gtk.Label(label=note.get("text",""))
                text_lbl.set_wrap(True)
                text_lbl.set_xalign(0)
                text_lbl.add_css_class("notes-note-text")

                date_lbl = Gtk.Label(label=note.get("created","")[:10])
                date_lbl.set_xalign(0)
                date_lbl.add_css_class("ann-date")

                del_btn = Gtk.Button(label="✕ Apagar")
                del_btn.add_css_class("flat")
                del_btn.add_css_class("notes-del-btn")
                del_btn.connect("clicked", lambda b, n=note: self._delete_note(n))

                box.append(text_lbl)
                box.append(date_lbl)
                box.append(del_btn)
                row.set_child(box)
                self.notes_list.append(row)

    def _get_page_note_text(self):
        """Retorna o texto da nota de rascunho desta página (tipo 'page_note')"""
        if not self.book:
            return ""
        for ann in self.book.get("annotations", []):
            if ann.get("type") == "page_note" and ann.get("page") == self.current_page:
                return ann.get("text", "")
        return ""

    def _on_save_note(self, btn):
        if not self.book:
            return
        buf = self.notes_text.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()
        if not text:
            return

        # Remove nota anterior desta página (se existir) e salva nova
        anns = self.book.get("annotations", [])
        self.book["annotations"] = [a for a in anns
            if not (a.get("type") == "note" and a.get("page") == self.current_page
                    and a.get("_draft"))]

        ann = {
            "id": str(uuid.uuid4())[:8],
            "type": "note",
            "page": self.current_page,
            "text": text,
            "created": datetime.now().isoformat(),
        }
        self.db.add_annotation(self.book["path"], ann)
        self.book["annotations"] = self.db.get_book(self.book["path"])["annotations"]
        buf.set_text("")
        self.notes_save_btn.set_label("✓ Salvo!")
        GLib.timeout_add(1200, lambda: self.notes_save_btn.set_label("Salvar nota") or False)
        self._refresh_notes_panel()

    def _delete_note(self, note):
        self.db.remove_annotation(self.book["path"], note["id"])
        self.book["annotations"] = self.db.get_book(self.book["path"])["annotations"]
        self._refresh_notes_panel()

    # ── Highlight toggle ──────────────────────────────────────────────────────

    def _on_page_right_click(self, gesture, n, x, y):
        """Clique direito na página: se houver marcação sob o cursor, oferece apagar"""
        if not self.book:
            return
        scale = self.zoom * 1.5
        hit = None
        for ann in self.book.get("annotations", []):
            if ann.get("type") == "highlight" and ann.get("page") == self.current_page:
                rx = ann.get("rx", 0) * scale
                ry = ann.get("ry", 0) * scale
                rw = ann.get("rw", 60) * scale
                rh = ann.get("rh", 18) * scale
                if rx <= x <= rx+rw and ry <= y <= ry+rh:
                    hit = ann
                    break
        if not hit:
            return
        popover = Gtk.Popover()
        popover.set_parent(self.page_da)
        popover.set_has_arrow(True)
        rect = Gdk.Rectangle()
        rect.x = int(x); rect.y = int(y); rect.width = 4; rect.height = 4
        popover.set_pointing_to(rect)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6); box.set_margin_bottom(6)
        box.set_margin_start(6); box.set_margin_end(6)
        lbl = Gtk.Label(label="Marcação encontrada")
        lbl.add_css_class("ann-meta")
        del_btn = Gtk.Button(label="🗑 Apagar marcação")
        del_btn.add_css_class("flat")
        def do_delete(b, ann=hit):
            self.db.remove_annotation(self.book["path"], ann["id"])
            self.book["annotations"] = self.db.get_book(self.book["path"])["annotations"]
            self.page_da.queue_draw()
            popover.popdown()
        del_btn.connect("clicked", do_delete)
        box.append(lbl); box.append(del_btn)
        popover.set_child(box)
        popover.popup()

    def _on_highlight_toggle(self, btn):
        if btn.get_active():
            self.annotation_mode = "highlight"
            self.ann_indicator.set_visible(True)
        else:
            self.annotation_mode = None
            self.ann_indicator.set_visible(False)

    def _on_hl_color_pick(self, hc, popover):
        self._hl_color = hc
        r, g, b = hc[2]
        def draw_hl(widget, cr, w, h, r=r, g=g, b=b):
            cr.arc(w/2, h/2, min(w,h)/2-1, 0, 6.2832)
            cr.set_source_rgb(r, g, b); cr.fill()
        self._hl_da.set_draw_func(draw_hl)
        self._hl_da.queue_draw()
        popover.popdown()

    # ── Abrir livro ───────────────────────────────────────────────────────────

    def open_book(self, book: dict):
        if not HAS_PYMUPDF:
            self._show_no_pymupdf()
            return
        self.book = book
        try:
            self.doc = fitz.open(book["path"])
        except Exception as e:
            self._show_error("Não foi possível abrir: " + str(e))
            return
        self.current_page = book.get("current_page", 0)
        self.title_lbl.set_label(book.get("title", ""))
        self.page_total.set_label(f"/ {self.doc.page_count}")
        self.db.update_book(book["path"], {"last_read": datetime.now().isoformat()})
        if self._scroll_mode:
            self._render_scroll_mode()
        else:
            self.render_page()
        if self.notes_btn.get_active():
            self._refresh_notes_panel()

    # ── Render página única ───────────────────────────────────────────────────

    def render_page(self):
        if not self.doc:
            return
        page = self.doc[self.current_page]
        mat  = fitz.Matrix(self.zoom * 1.5, self.zoom * 1.5)
        pix  = page.get_pixmap(matrix=mat)
        tmp  = DATA_DIR / "tmp_page.png"
        pix.save(str(tmp))
        self._page_pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(tmp))
        pw = self._page_pixbuf.get_width()
        ph = self._page_pixbuf.get_height()
        # set_size_request define o tamanho mínimo EXATO — GTK não corta
        self.page_da.set_size_request(pw, ph)
        self.page_da.queue_draw()
        self.page_entry.set_text(str(self.current_page + 1))
        if self.book:
            self.db.update_book(self.book["path"], {"current_page": self.current_page})
            self.book["current_page"] = self.current_page
        if self.notes_btn.get_active():
            self._refresh_notes_panel()
    def next_page(self):
        if self.doc and self.current_page < self.doc.page_count - 1:
            self.current_page += 1
            self.render_page()

    def prev_page(self):
        if self.doc and self.current_page > 0:
            self.current_page -= 1
            self.render_page()

    def zoom_in(self):
        self.zoom = min(self.zoom + 0.2, 4.0)
        if self._scroll_mode: self._render_scroll_mode()
        else: self.render_page()

    def zoom_out(self):
        self.zoom = max(self.zoom - 0.2, 0.3)
        if self._scroll_mode: self._render_scroll_mode()
        else: self.render_page()

    def zoom_fit(self):
        self.zoom = 1.0
        if self._scroll_mode: self._render_scroll_mode()
        else: self.render_page()

    def _on_page_entry(self, entry):
        try:
            p = int(entry.get_text()) - 1
            if self.doc and 0 <= p < self.doc.page_count:
                self.current_page = p
                self.render_page()
        except ValueError:
            pass

    def _on_add_note(self, btn):
        if not self.book:
            return
        dialog = NoteDialog(self.app_window.get_root())
        dialog.connect("response", self._on_note_response)
        dialog.present()

    def _on_note_response(self, dialog, response_id):
        if response_id == "save" and self.book:
            text = dialog.get_text()
            if text.strip():
                self._add_annotation_at(0, 0, "note", text)
        dialog.destroy()

    def _add_annotation_at(self, x, y, ann_type, text):
        ann = {
            "id": str(uuid.uuid4())[:8],
            "type": ann_type,
            "page": self.current_page,
            "x": x, "y": y,
            "text": text,
            "created": datetime.now().isoformat(),
        }
        self.db.add_annotation(self.book["path"], ann)
        self.book["annotations"] = self.db.get_book(self.book["path"])["annotations"]

    def _show_no_pymupdf(self):
        lbl = Gtk.Label()
        lbl.set_markup("<big>PyMuPDF não instalado</big>\n\nInstale com:\n<tt>pip install PyMuPDF</tt>")
        lbl.set_justify(Gtk.Justification.CENTER)
        self.append(lbl)

    def _show_error(self, msg):
        lbl = Gtk.Label(label=msg)
        lbl.set_justify(Gtk.Justification.CENTER)
        self.scroll.set_child(lbl)



GROUP_COLORS = [
    "#ffd864", "#ff8c69", "#ff6b6b", "#f9a8d4",
    "#7dd3b8", "#6ee7b7", "#80b0ff", "#a78bfa",
    "#c084fc", "#80d080", "#fbbf24", "#94a3b8",
]

HIGHLIGHT_COLORS = [
    ("#ffd864", "Amarelo",  (1.0, 0.85, 0.1)),
    ("#6ee7b7", "Verde",    (0.43, 0.91, 0.72)),
    ("#80b0ff", "Azul",     (0.5, 0.69, 1.0)),
    ("#f9a8d4", "Rosa",     (0.98, 0.66, 0.83)),
    ("#ff8c69", "Laranja",  (1.0, 0.55, 0.41)),
    ("#a78bfa", "Roxo",     (0.65, 0.55, 0.98)),
]


class GroupDialog(Gtk.Window):
    """Janela de criação/edição de grupo — sem piscar (não usa Adw.MessageDialog)"""
    def __init__(self, parent, existing_name="", existing_color=None):
        super().__init__()
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_resizable(False)
        self.set_default_size(380, -1)
        self.set_title("Novo grupo" if not existing_name else "Editar grupo")
        self._result = None  # "ok" ou "cancel"

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        # Título
        title_lbl = Gtk.Label(label="Novo grupo" if not existing_name else "Editar grupo")
        title_lbl.add_css_class("group-dialog-title")
        title_lbl.set_margin_top(20); title_lbl.set_margin_bottom(12)
        outer.append(title_lbl)

        # Corpo
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        body.set_margin_start(20); body.set_margin_end(20)
        body.set_margin_bottom(16)

        self._name_entry = Gtk.Entry()
        self._name_entry.set_placeholder_text("Nome do grupo (ex: Ficção, Técnico…)")
        self._name_entry.set_text(existing_name)
        self._name_entry.add_css_class("group-name-entry")
        body.append(self._name_entry)

        # Seletor de cores
        color_lbl = Gtk.Label(label="Cor:")
        color_lbl.set_xalign(0)
        color_lbl.add_css_class("group-color-lbl")
        body.append(color_lbl)

        self._selected_color = existing_color or GROUP_COLORS[0]
        self._color_btns = []

        grid = Gtk.FlowBox()
        grid.set_max_children_per_line(6)
        grid.set_min_children_per_line(6)
        grid.set_row_spacing(8)
        grid.set_column_spacing(8)
        grid.set_selection_mode(Gtk.SelectionMode.NONE)

        for c in GROUP_COLORS:
            da = Gtk.DrawingArea()
            da.set_size_request(32, 32)
            da._color = c
            da._selected = (c == self._selected_color)
            hex_c = c.lstrip("#")
            r = int(hex_c[0:2], 16) / 255
            g = int(hex_c[2:4], 16) / 255
            b = int(hex_c[4:6], 16) / 255
            def make_draw(r, g, b, da_ref=da):
                def draw(widget, cr, w, h):
                    cr.arc(w/2, h/2, min(w,h)/2 - 2, 0, 6.2832)
                    cr.set_source_rgb(r, g, b)
                    cr.fill_preserve()
                    if da_ref._selected:
                        cr.set_source_rgb(1, 1, 1)
                        cr.set_line_width(3)
                    else:
                        cr.set_source_rgb(0.25, 0.25, 0.25)
                        cr.set_line_width(1.5)
                    cr.stroke()
                return draw
            da.set_draw_func(make_draw(r, g, b))
            click = Gtk.GestureClick()
            click.connect("released", lambda gest, n, x, y, da_ref=da, color=c: self._on_swatch_click(da_ref, color))
            da.add_controller(click)
            self._color_btns.append(da)
            grid.append(da)

        body.append(grid)
        outer.append(body)

        # Botões
        outer.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        btn_row = Gtk.Box(spacing=8)
        btn_row.set_margin_start(20); btn_row.set_margin_end(20)
        btn_row.set_margin_top(14);   btn_row.set_margin_bottom(14)
        btn_row.set_halign(Gtk.Align.END)

        cancel = Gtk.Button(label="Cancelar")
        cancel.connect("clicked", lambda b: self._close("cancel"))
        ok = Gtk.Button(label="Salvar")
        ok.add_css_class("suggested-action")
        ok.connect("clicked", lambda b: self._close("ok"))
        self._name_entry.connect("activate", lambda e: self._close("ok"))

        btn_row.append(cancel)
        btn_row.append(ok)
        outer.append(btn_row)
        self.set_child(outer)

    def _on_swatch_click(self, da, color):
        self._selected_color = color
        for b in self._color_btns:
            b._selected = (b._color == color)
            b.queue_draw()

    def _close(self, result):
        self._result = result
        self.emit("close-request")

    def get_name(self):  return self._name_entry.get_text().strip()
    def get_color(self): return self._selected_color
    def get_result(self): return self._result


class AssignGroupDialog(Adw.MessageDialog):
    def __init__(self, parent, groups, current_gid=None):
        super().__init__(transient_for=parent, heading="Mover para grupo")
        self.add_response("cancel", "Cancelar")
        self.add_response("ok", "Confirmar")
        self.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        self._selected = current_gid
        list_box = Gtk.ListBox()
        list_box.set_selection_mode(Gtk.SelectionMode.SINGLE)
        list_box.add_css_class("boxed-list")
        none_row = Gtk.ListBoxRow()
        none_row._gid = None
        lbl = Gtk.Label(label="— Sem grupo —")
        lbl.set_margin_top(10); lbl.set_margin_bottom(10)
        lbl.set_margin_start(12); lbl.set_xalign(0)
        none_row.set_child(lbl)
        list_box.append(none_row)
        for g in groups:
            row = Gtk.ListBoxRow()
            row._gid = g["id"]
            rb = Gtk.Box(spacing=10)
            rb.set_margin_top(8); rb.set_margin_bottom(8); rb.set_margin_start(12)
            dot = Gtk.Label()
            dot.set_markup(f'<span color="{g["color"]}">●</span>')
            lbl2 = Gtk.Label(label=g["name"]); lbl2.set_xalign(0)
            rb.append(dot); rb.append(lbl2)
            row.set_child(rb)
            list_box.append(row)
            if g["id"] == current_gid:
                list_box.select_row(row)
        list_box.connect("row-selected", lambda lb, r: setattr(self, "_selected", r._gid if r else None))
        self.set_extra_child(list_box)

    def get_selected_group(self):
        return self._selected


class NoteDialog(Adw.MessageDialog):
    def __init__(self, parent):
        super().__init__(
            transient_for=parent,
            heading="Nova nota",
            body="Digite sua anotação para esta página:"
        )
        self.add_response("cancel", "Cancelar")
        self.add_response("save", "Salvar")
        self.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)

        self._entry = Gtk.TextView()
        self._entry.set_size_request(300, 100)
        self._entry.set_wrap_mode(Gtk.WrapMode.WORD)
        self._entry.add_css_class("note-entry")
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(self._entry)
        scroll.set_size_request(300, 100)
        self.set_extra_child(scroll)

    def get_text(self):
        buf = self._entry.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)


# ─── Tela principal ───────────────────────────────────────────────────────────

class LibraryView(Gtk.Box):
    def __init__(self, app_window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.app_window = app_window
        self.db = app_window.db
        self._build()

    def _build(self):
        self._active_filter = "all"
        self._rebuilding_sidebar = False

        # ── HeaderBar (mantido como no original — funciona com Adw.ApplicationWindow) ──
        header = Adw.HeaderBar()
        header.add_css_class("library-header")
        header.set_title_widget(Adw.WindowTitle(title=APP_NAME, subtitle="Sua biblioteca"))

        add_btn = Gtk.Button(label="+ Pasta")
        add_btn.set_tooltip_text("Escanear pasta com PDFs")
        add_btn.add_css_class("flat")
        add_btn.connect("clicked", self._on_add_folder)
        header.pack_end(add_btn)

        new_group_btn = Gtk.Button(label="+ Grupo")
        new_group_btn.set_tooltip_text("Criar novo grupo")
        new_group_btn.add_css_class("flat")
        new_group_btn.connect("clicked", self._on_create_group)
        header.pack_end(new_group_btn)

        search_btn = Gtk.ToggleButton(label="🔍")
        search_btn.add_css_class("flat")
        header.pack_end(search_btn)

        self.append(header)

        # ── Barra de busca ──
        self.search_bar = Gtk.SearchBar()
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("search-changed", self._on_search)
        self.search_bar.set_child(self.search_entry)
        self.search_bar.connect_entry(self.search_entry)
        search_btn.bind_property("active", self.search_bar, "search-mode-enabled",
                                  GObject.BindingFlags.BIDIRECTIONAL)
        self.append(self.search_bar)

        # ── Tabs ──
        self.tab_bar = Gtk.Box(spacing=0)
        self.tab_bar.add_css_class("tab-bar")
        self.tab_lib = Gtk.ToggleButton(label="📚  Biblioteca")
        self.tab_lib.add_css_class("tab-button")
        self.tab_lib.set_active(True)
        self.tab_ann = Gtk.ToggleButton(label="✏  Anotações")
        self.tab_ann.add_css_class("tab-button")
        self.tab_ann.set_group(self.tab_lib)
        self.tab_lib.connect("toggled", self._on_tab_changed)
        self.tab_ann.connect("toggled", self._on_tab_changed)
        self.tab_bar.append(self.tab_lib)
        self.tab_bar.append(self.tab_ann)
        self.append(self.tab_bar)

        # ── Stack principal ──
        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        # ── Painel biblioteca: sidebar + grid ──
        lib_pane = Gtk.Box(spacing=0)
        lib_pane.set_vexpand(True)

        # Sidebar
        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        sidebar_box.set_size_request(190, -1)
        sidebar_box.add_css_class("sidebar")
        sidebar_scroll = Gtk.ScrolledWindow()
        sidebar_scroll.set_vexpand(True)
        sidebar_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sidebar_list = Gtk.ListBox()
        self.sidebar_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar_list.add_css_class("sidebar-list")
        self.sidebar_list.connect("row-selected", self._on_sidebar_selected)
        sidebar_scroll.set_child(self.sidebar_list)
        sidebar_box.append(sidebar_scroll)
        lib_pane.append(sidebar_box)
        lib_pane.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        # Grid
        self.lib_scroll = Gtk.ScrolledWindow()
        self.lib_scroll.set_hexpand(True)
        self.lib_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.grid_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.grid_box.set_margin_start(24); self.grid_box.set_margin_end(24)
        self.grid_box.set_margin_top(24);   self.grid_box.set_margin_bottom(24)
        self.empty_state = self._build_empty_state()
        self.grid_box.append(self.empty_state)
        self.lib_scroll.set_child(self.grid_box)
        lib_pane.append(self.lib_scroll)

        # Painel anotações
        self.ann_view = self._build_annotations_view()

        self.stack.add_named(lib_pane, "library")
        self.stack.add_named(self.ann_view, "annotations")
        self.append(self.stack)

        self.refresh_library()

    def _build_empty_state(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_top(80)
        box.add_css_class("empty-state")

        icon = Gtk.Image.new_from_icon_name("library-symbolic")
        icon.set_pixel_size(80)
        icon.add_css_class("empty-icon")

        title = Gtk.Label(label="Sua biblioteca está vazia")
        title.add_css_class("empty-title")

        subtitle = Gtk.Label(label="Clique no botão de pasta para escanear\numa pasta com seus PDFs")
        subtitle.set_justify(Gtk.Justification.CENTER)
        subtitle.add_css_class("empty-subtitle")

        add_btn = Gtk.Button(label="Adicionar pasta")
        add_btn.add_css_class("suggested-action")
        add_btn.add_css_class("pill")
        add_btn.connect("clicked", self._on_add_folder)

        box.append(icon)
        box.append(title)
        box.append(subtitle)
        box.append(add_btn)
        return box

    def _build_annotations_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_margin_start(24)
        box.set_margin_end(24)
        box.set_margin_top(16)

        header = Gtk.Label(label="Todas as anotações")
        header.add_css_class("section-title")
        header.set_xalign(0)
        box.append(header)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)

        self.ann_listbox = Gtk.ListBox()
        self.ann_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.ann_listbox.add_css_class("boxed-list")

        scroll.set_child(self.ann_listbox)
        box.append(scroll)
        return box

    def _rebuild_sidebar(self):
        self._rebuilding_sidebar = True
        while True:
            row = self.sidebar_list.get_row_at_index(0)
            if row is None: break
            self.sidebar_list.remove(row)

        self.sidebar_list.append(self._sidebar_row("all", "📚  Todos os livros", None))
        fav_count = sum(1 for b in self.db.all_books() if b.get("favorite"))
        fav_label = f"★  Favoritos  ({fav_count})" if fav_count > 0 else "★  Favoritos"
        self.sidebar_list.append(self._sidebar_row("favorites", fav_label, None))

        sep_row = Gtk.ListBoxRow()
        sep_row.set_selectable(False); sep_row.set_activatable(False)
        lbl = Gtk.Label(label="GRUPOS")
        lbl.add_css_class("sidebar-section-label")
        lbl.set_xalign(0); lbl.set_margin_start(14)
        lbl.set_margin_top(12); lbl.set_margin_bottom(4)
        sep_row.set_child(lbl)
        self.sidebar_list.append(sep_row)

        all_books = self.db.all_books()
        for g in sorted(self.db.all_groups(), key=lambda x: x["name"].lower()):
            count = sum(1 for b in all_books if b.get("group") == g["id"])
            label = f'{g["name"]}  ({count})' if count > 0 else g["name"]
            self.sidebar_list.append(self._sidebar_row(g["id"], label, g["color"], g))

        for i in range(200):
            row = self.sidebar_list.get_row_at_index(i)
            if row is None: break
            if getattr(row, "_filter_id", None) == self._active_filter:
                self.sidebar_list.select_row(row)
                break
        self._rebuilding_sidebar = False

    def _sidebar_row(self, filter_id, label, color, group=None):
        row = Gtk.ListBoxRow()
        row._filter_id = filter_id
        box = Gtk.Box(spacing=8)
        box.set_margin_start(12); box.set_margin_end(6)
        box.set_margin_top(9);    box.set_margin_bottom(9)
        if color:
            dot = Gtk.Label()
            dot.set_markup(f'<span color="{color}">●</span>')
            box.append(dot)
        lbl = Gtk.Label(label=label)
        lbl.set_xalign(0); lbl.set_hexpand(True)
        lbl.add_css_class("sidebar-item-label")
        box.append(lbl)
        if group:
            edit_btn = Gtk.Button(label="✎")
            edit_btn.add_css_class("flat"); edit_btn.add_css_class("sidebar-icon-btn")
            edit_btn.connect("clicked", lambda b, g=group: self._on_edit_group(g))
            del_btn = Gtk.Button(label="✕")
            del_btn.add_css_class("flat"); del_btn.add_css_class("sidebar-icon-btn")
            del_btn.connect("clicked", lambda b, g=group: self._on_delete_group(g))
            box.append(edit_btn); box.append(del_btn)
        row.set_child(box)
        return row

    def _on_sidebar_selected(self, listbox, row):
        if self._rebuilding_sidebar: return
        if row and hasattr(row, "_filter_id"):
            self._active_filter = row._filter_id
            self.refresh_library(self.search_entry.get_text())

    def _make_flowbox(self):
        fb = Gtk.FlowBox()
        fb.set_row_spacing(20); fb.set_column_spacing(20)
        fb.set_homogeneous(False)
        fb.set_selection_mode(Gtk.SelectionMode.NONE)
        fb.set_max_children_per_line(10)
        fb.set_min_children_per_line(2)
        return fb

    def _add_section(self, title, books, color=None):
        """Adiciona um bloco de seção ao grid_box"""
        header = Gtk.Box(spacing=8)
        header.set_margin_top(20)
        header.set_margin_bottom(12)
        if color:
            dot = Gtk.Label()
            dot.set_markup(f'<span color="{color}" size="large">●</span>')
            header.append(dot)
        lbl = Gtk.Label(label=title)
        lbl.add_css_class("section-title")
        lbl.set_xalign(0)
        header.append(lbl)
        self.grid_box.append(header)
        fb = self._make_flowbox()
        for book in books:
            card = BookCard(book, self.app_window.open_book,
                            on_favorite=self._on_toggle_favorite,
                            on_assign_group=self._on_assign_group,
                            db=self.db)
            fb.append(card)
        self.grid_box.append(fb)

    def refresh_library(self, search=""):
        self._rebuild_sidebar()

        # Limpa tudo exceto empty_state
        while True:
            child = self.grid_box.get_first_child()
            if child is None: break
            if child is self.empty_state:
                child = child.get_next_sibling()
                if child is None: break
            self.grid_box.remove(child)

        books = self.db.all_books()

        if search:
            q = search.lower()
            books = [b for b in books if q in b.get("title","").lower()
                     or q in b.get("author","").lower()]

        if self._active_filter == "favorites":
            filtered = [b for b in books if b.get("favorite")]
            self.empty_state.set_visible(len(filtered) == 0)
            if filtered:
                filtered.sort(key=lambda b: b.get("title","").lower())
                self._add_section("Favoritos", filtered)

        elif self._active_filter != "all":
            filtered = [b for b in books if b.get("group") == self._active_filter]
            self.empty_state.set_visible(len(filtered) == 0)
            if filtered:
                g = self.db.get_group(self._active_filter)
                title = g["name"] if g else "Grupo"
                color = g.get("color") if g else None
                filtered.sort(key=lambda b: b.get("title","").lower())
                self._add_section(title, filtered, color)

        else:
            # "Todos os livros" — blocos por grupo (alfa) + sem grupo por último
            groups = sorted(self.db.all_groups(), key=lambda g: g["name"].lower())
            any_books = False
            for g in groups:
                group_books = [b for b in books if b.get("group") == g["id"]]
                if group_books:
                    any_books = True
                    group_books.sort(key=lambda b: b.get("title","").lower())
                    self._add_section(g["name"], group_books, g.get("color"))
            ungrouped = [b for b in books if not b.get("group")]
            if ungrouped:
                any_books = True
                ungrouped.sort(key=lambda b: b.get("title","").lower())
                title = "Sem grupo" if groups else "Todos os livros"
                self._add_section(title, ungrouped)
            self.empty_state.set_visible(not any_books)

        self.refresh_annotations()

    def _on_toggle_favorite(self, book):
        is_fav = self.db.toggle_favorite(book["path"])
        book["favorite"] = is_fav
        if self._active_filter == "favorites":
            self.refresh_library(self.search_entry.get_text())
        return is_fav

    def _on_assign_group(self, book):
        d = AssignGroupDialog(self.app_window.get_root(), self.db.all_groups(), book.get("group"))
        d.connect("response", lambda dlg, r: self._on_assign_response(dlg, r, book))
        d.present()

    def _on_assign_response(self, dialog, response, book):
        if response == "ok":
            gid = dialog.get_selected_group()
            self.db.set_book_group(book["path"], gid)
            book["group"] = gid
            self.refresh_library(self.search_entry.get_text())
        dialog.destroy()

    def _on_create_group(self, btn=None):
        d = GroupDialog(self.app_window.get_root())
        d.connect("close-request", lambda w: self._on_group_dialog_closed(w))
        d.present()

    def _on_group_dialog_closed(self, dialog):
        if dialog.get_result() == "ok":
            name = dialog.get_name()
            color = dialog.get_color()
            if name:
                self.db.create_group(name, color)
                self.refresh_library(self.search_entry.get_text())
        dialog.destroy()
        return True

    def _on_edit_group(self, group):
        d = GroupDialog(self.app_window.get_root(), existing_name=group["name"], existing_color=group.get("color"))
        d.connect("close-request", lambda w: self._on_edit_group_response(w, group))
        d.present()

    def _on_edit_group_response(self, dialog, group):
        if dialog.get_result() == "ok":
            name = dialog.get_name(); color = dialog.get_color()
            if name:
                self.db.rename_group(group["id"], name, color)
                self.refresh_library(self.search_entry.get_text())
        dialog.destroy()
        return True

    def _on_delete_group(self, group):
        confirm = Adw.MessageDialog(
            transient_for=self.app_window.get_root(),
            heading=f'Excluir grupo "{group["name"]}"?',
            body="Os livros não serão excluídos, apenas desassociados."
        )
        confirm.add_response("cancel", "Cancelar")
        confirm.add_response("delete", "Excluir")
        confirm.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        def on_confirm(d, r):
            if r == "delete":
                self.db.delete_group(group["id"])
                if self._active_filter == group["id"]:
                    self._active_filter = "all"
                self.refresh_library()
        confirm.connect("response", on_confirm)
        confirm.present()

    def refresh_annotations(self):
        while True:
            row = self.ann_listbox.get_row_at_index(0)
            if row is None:
                break
            self.ann_listbox.remove(row)

        books = self.db.all_books()
        any_ann = False
        for book in books:
            for ann in book.get("annotations", []):
                any_ann = True
                row = AnnotationRow(
                    ann, book.get("title",""),
                    on_goto=lambda a, b=book: self._goto_annotation(b, a),
                    on_delete=lambda a, b=book: self._delete_annotation(b, a)
                )
                self.ann_listbox.append(row)

        if not any_ann:
            row = Gtk.ListBoxRow()
            lbl = Gtk.Label(label="Nenhuma anotação ainda.\nAbra um PDF e comece a marcar!")
            lbl.set_justify(Gtk.Justification.CENTER)
            lbl.set_margin_top(40)
            lbl.set_margin_bottom(40)
            lbl.add_css_class("empty-subtitle")
            row.set_child(lbl)
            self.ann_listbox.append(row)

    def _goto_annotation(self, book, ann):
        self.app_window.open_book(book, page=ann.get("page", 0))

    def _delete_annotation(self, book, ann):
        self.db.remove_annotation(book["path"], ann["id"])
        book["annotations"] = self.db.get_book(book["path"]).get("annotations", [])
        self.refresh_annotations()

    def _on_tab_changed(self, btn):
        if self.tab_lib.get_active():
            self.stack.set_visible_child_name("library")
        else:
            self.refresh_annotations()
            self.stack.set_visible_child_name("annotations")

    def _on_search(self, entry):
        self.refresh_library(entry.get_text())

    def _on_add_folder(self, btn=None):
        dialog = Gtk.FileDialog()
        dialog.set_title("Selecionar pasta com PDFs")
        dialog.select_folder(self.app_window.get_root(), None, self._on_folder_selected)

    def _on_folder_selected(self, dialog, result):
        try:
            folder = dialog.select_folder_finish(result)
            if folder:
                path = folder.get_path()
                self.db.add_scan_folder(path)
                self.app_window.scan_folder(path)
        except Exception as e:
            if "dismissed" not in str(e).lower():
                print(f"Erro ao selecionar pasta: {e}")


# ─── Janela principal ─────────────────────────────────────────────────────────

class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.set_title(APP_NAME)
        self.set_default_size(1100, 750)
        self.db = LibraryDB()

        self._load_css()

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(200)

        self.library_view = LibraryView(self)
        self.reader_view = ReaderView(self)

        self.stack.add_named(self.library_view, "library")
        self.stack.add_named(self.reader_view, "reader")

        self.set_content(self.stack)
        self.show_library()

        # Escaneia pastas salvas
        for folder in self.db.get_scan_folders():
            if os.path.isdir(folder):
                threading.Thread(target=self._scan_thread, args=(folder,), daemon=True).start()

        # Atalhos de teclado
        self._setup_shortcuts()

    def show_library(self):
        self.stack.set_visible_child_name("library")
        self.library_view.refresh_library()

    def open_book(self, book: dict, page: int = None):
        if page is not None:
            book = dict(book)
            book["current_page"] = page
        self.reader_view.open_book(book)
        self.stack.set_visible_child_name("reader")

    def scan_folder(self, folder: str):
        threading.Thread(target=self._scan_thread, args=(folder,), daemon=True).start()

    def _scan_thread(self, folder: str):
        found = []
        for root, dirs, files in os.walk(folder):
            # Ignora pastas ocultas
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for f in files:
                if f.lower().endswith(".pdf"):
                    found.append(os.path.join(root, f))

        for pdf_path in found:
            if not os.path.exists(pdf_path):
                continue
            book = self.db.get_book(pdf_path)
            if book:
                continue  # já cadastrado

            meta = get_pdf_meta(pdf_path)
            cover_path = str(COVERS_DIR / f"{hashlib.md5(pdf_path.encode()).hexdigest()[:16]}.png")
            generate_cover(pdf_path, cover_path)
            meta["cover"] = cover_path if os.path.exists(cover_path) else ""
            self.db.add_book(pdf_path, meta)

        GLib.idle_add(self.library_view.refresh_library)

    def _setup_shortcuts(self):
        # Usa EventControllerKey para capturar teclas globalmente
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

    def _on_key_pressed(self, ctrl, keyval, keycode, state):
        # Só navega se estiver no leitor
        if self.stack.get_visible_child_name() != "reader":
            return False
        rv = self.reader_view
        if keyval in (Gdk.KEY_Right, Gdk.KEY_Page_Down):
            rv.next_page(); return True
        if keyval in (Gdk.KEY_Left, Gdk.KEY_Page_Up):
            rv.prev_page(); return True
        return False

    def _load_css(self):
        css_provider = Gtk.CssProvider()
        css_provider.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


# ─── CSS ───────────────────────────────────────────────────────────────────────
CSS = """
window {
  background-color: #0f0f14;
  color: #e8e4dc;
}

/* ── Library Header ── */
.library-header {
  background-color: #1a1a24;
  border-bottom: 1px solid rgba(255,220,100,0.12);
  padding: 4px 8px;
}

/* ── Tab Bar ── */
.tab-bar {
  background-color: #12121a;
  border-bottom: 1px solid rgba(255,255,255,0.06);
  padding: 8px 24px 0px 24px;
}

.tab-button {
  background: none;
  border: none;
  border-radius: 8px 8px 0px 0px;
  padding: 8px 20px 8px 20px;
  color: rgba(232,228,220,0.5);
  font-size: 13px;
  font-weight: 500;
}

.tab-button:hover {
  background-color: rgba(255,220,100,0.06);
  color: rgba(232,228,220,0.8);
}

.tab-button:checked {
  color: #ffd864;
  background: none;
  border-bottom: 2px solid #ffd864;
}

/* ── Book Cards ── */
.book-card {
  background-color: #1c1c28;
  border-radius: 12px;
  padding: 12px;
  border: 1px solid rgba(255,255,255,0.06);
}

.book-card:hover {
  background-color: #252535;
  border-color: rgba(255,216,100,0.25);
  box-shadow: 0px 8px 24px rgba(0,0,0,0.4);
}

.cover-frame {
  border-radius: 8px;
  border: none;
  background-color: #2a2a3a;
}

.book-title {
  font-size: 12px;
  font-weight: bold;
  margin-top: 10px;
  color: #e8e4dc;
}

.book-author {
  font-size: 11px;
  color: rgba(232,228,220,0.45);
  margin-top: 2px;
}

.progress-badge {
  background-color: rgba(255,216,100,0.85);
  color: #1a1a24;
  font-size: 10px;
  font-weight: bold;
  padding: 2px 6px 2px 6px;
  border-radius: 6px;
  margin: 6px;
}

.placeholder-icon {
  color: rgba(232,228,220,0.15);
}

/* ── Empty State ── */
.empty-title {
  font-size: 20px;
  font-weight: bold;
  color: rgba(232,228,220,0.7);
}

.empty-subtitle {
  font-size: 13px;
  color: rgba(232,228,220,0.35);
}

.empty-icon {
  color: rgba(255,216,100,0.3);
}

/* ── Reader Toolbar ── */
.reader-toolbar {
  background-color: #12121a;
  border-bottom: 1px solid rgba(255,220,100,0.1);
  padding: 8px 12px 8px 12px;
  min-height: 48px;
}

.back-button {
  background-color: rgba(255,216,100,0.08);
  border: 1px solid rgba(255,216,100,0.2);
  border-radius: 8px;
  color: #ffd864;
  font-size: 13px;
  padding: 4px 12px 4px 12px;
}

.back-button:hover {
  background-color: rgba(255,216,100,0.15);
}

.reader-title {
  font-size: 14px;
  font-weight: bold;
  color: rgba(232,228,220,0.85);
  margin-left: 12px;
  margin-right: 12px;
}

.nav-button {
  background: none;
  border: 1px solid rgba(255,255,255,0.1);
  border-radius: 6px;
  color: rgba(232,228,220,0.7);
  min-width: 32px;
  min-height: 32px;
}

.nav-button:hover {
  background-color: rgba(255,216,100,0.1);
  border-color: rgba(255,216,100,0.3);
  color: #ffd864;
}

.page-entry {
  background-color: rgba(255,255,255,0.06);
  border: 1px solid rgba(255,255,255,0.1);
  border-radius: 6px;
  color: #e8e4dc;
  font-size: 13px;
  min-height: 32px;
}

.page-total {
  color: rgba(232,228,220,0.4);
  font-size: 13px;
}

.ann-toggle {
  background: none;
  border: 1px solid rgba(255,255,255,0.1);
  border-radius: 6px;
  color: rgba(232,228,220,0.7);
  min-width: 32px;
  min-height: 32px;
}

.ann-toggle:checked {
  background-color: rgba(255,200,50,0.15);
  border-color: #ffd864;
  color: #ffd864;
}

/* ── Reader ── */
.reader-scroll {
  background-color: #0a0a10;
}

.pdf-page {
  border-radius: 4px;
  box-shadow: 0px 8px 40px rgba(0,0,0,0.6);
}

.ann-indicator {
  background-color: rgba(255,216,100,0.9);
  color: #1a1a24;
  font-size: 12px;
  font-weight: bold;
  padding: 6px 16px 6px 16px;
  border-radius: 20px;
  margin: 12px;
}

/* ── Annotation Panel ── */
.ann-panel {
  background-color: #16161f;
  border-left: 1px solid rgba(255,255,255,0.07);
}

.ann-panel-header {
  padding: 12px 16px 12px 16px;
  border-bottom: 1px solid rgba(255,255,255,0.07);
  font-size: 13px;
  font-weight: bold;
  color: rgba(232,228,220,0.6);
}

/* ── Annotations List ── */
.ann-meta {
  font-size: 12px;
  font-weight: bold;
  color: rgba(232,228,220,0.8);
}

.ann-text {
  font-size: 13px;
  color: rgba(232,228,220,0.7);
}

.ann-date {
  font-size: 11px;
  color: rgba(232,228,220,0.3);
}

.ann-icon-highlight {
  color: #ffd864;
}

.ann-icon-note {
  color: #7dd3b8;
}

.ann-delete {
  color: rgba(232,228,220,0.3);
}

.ann-delete:hover {
  color: #ff6b6b;
}

.section-title {
  font-size: 18px;
  font-weight: bold;
  color: rgba(232,228,220,0.9);
  margin-bottom: 12px;
}

.note-entry {
  background-color: rgba(255,255,255,0.05);
  border-radius: 8px;
  color: #e8e4dc;
}

/* GroupDialog */
.group-dialog-title {
  font-size: 16px;
  font-weight: bold;
  color: #e8e4dc;
}
.group-name-entry {
  font-size: 13px;
}
.group-color-lbl {
  font-size: 12px;
  color: rgba(232,228,220,0.5);
}

/* Notes panel */
.notes-panel {
  background-color: #13131b;
  border-left: 1px solid rgba(255,255,255,0.07);
}
.notes-panel-header {
  background-color: #16161f;
}
.notes-header-title {
  font-size: 13px;
  font-weight: bold;
  color: rgba(232,228,220,0.75);
}
.notes-textview {
  background-color: #1a1a28;
  color: #e8e4dc;
  font-size: 13px;
  border-radius: 6px;
  border: 1px solid rgba(255,255,255,0.08);
}
.notes-textview text {
  background-color: #1a1a28;
  color: #e8e4dc;
}
.notes-section-label {
  font-size: 11px;
  font-weight: bold;
  color: rgba(232,228,220,0.4);
  letter-spacing: 0.5px;
}
.notes-list {
  background: transparent;
}
.notes-list row {
  background: transparent;
  border-bottom: 1px solid rgba(255,255,255,0.05);
}
.notes-note-text {
  font-size: 13px;
  color: rgba(232,228,220,0.8);
}
.notes-empty-lbl {
  font-size: 12px;
  color: rgba(232,228,220,0.3);
}
.notes-del-btn {
  color: rgba(232,228,220,0.3);
  font-size: 11px;
}
.notes-del-btn:hover { color: #ff6b6b; }

/* Sidebar */
.sidebar {
  background-color: #15151e;
  border-right: 1px solid rgba(255,255,255,0.06);
}
.sidebar-list { background: transparent; }
.sidebar-list row {
  background: transparent;
  border-radius: 7px;
  margin: 1px 6px;
}
.sidebar-list row:selected { background-color: rgba(255,216,100,0.13); }
.sidebar-list row:hover:not(:selected) { background-color: rgba(255,255,255,0.04); }
.sidebar-item-label { font-size: 13px; color: rgba(232,228,220,0.7); }
.sidebar-list row:selected .sidebar-item-label { color: #ffd864; font-weight: bold; }
.sidebar-section-label {
  font-size: 10px; font-weight: bold;
  color: rgba(232,228,220,0.28); letter-spacing: 1px;
}
.sidebar-icon-btn {
  min-width: 22px; min-height: 22px; padding: 0;
  color: rgba(232,228,220,0.2);
}
.sidebar-icon-btn:hover { color: #ffd864; }

/* Favorito */
.fav-button {
  background-color: rgba(0,0,0,0.35);
  border: none; border-radius: 50%;
  min-width: 28px; min-height: 28px; padding: 0;
  color: rgba(255,255,255,0.4);
  margin: 5px;
}
.fav-button:hover { color: #ffd864; background-color: rgba(0,0,0,0.55); }
.fav-active { color: #ffd864; }
"""


# ─── App ──────────────────────────────────────────────────────────────────────

class ManuscritosApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.FLAGS_NONE
        )
        self.connect("activate", self.on_activate)

    def on_activate(self, app):
        win = MainWindow(app)
        win.present()


def main():
    app = ManuscritosApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
