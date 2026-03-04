# 📜 Manuscritos

**Manuscritos** é um leitor de biblioteca PDF para Linux, construído com GTK4 e Libadwaita. Focado em conforto de leitura e organização pessoal.

![Manuscritos screenshot](docs/screenshot.png)

---

## ✨ Recursos

- 📚 **Biblioteca visual** com capas geradas automaticamente
- 🗂️ **Grupos com cores** para organizar seus livros
- ⭐ **Favoritos**
- ✏️ **Marcações coloridas** — arraste para marcar, clique direito para apagar (6 cores)
- 📝 **Notas por página** — painel lateral com bloco de notas
- 📖 **Dois modos de leitura** — página única ou rolagem infinita
- ⌨️ **Atalhos de teclado** — setas, Page Up/Down
- 🔍 **Zoom** com botões ou Ctrl+scroll
- 📊 **Progresso de leitura** por livro
- 🔎 **Busca** na biblioteca

---

## 📦 Instalação

### Método rápido (local, sem Flatpak)

```bash
git clone https://github.com/ramoir23/manuscritos-pdf-library
cd manuscritos-pdf-library
bash install.sh
```

### Dependências necessárias

| Dependência | Pacote (Ubuntu/Debian) | Pacote (Arch) | Pacote (Fedora) |
|---|---|---|---|
| Python 3.10+ | `python3` | `python` | `python3` |
| GTK 4 | `libgtk-4-1` | `gtk4` | `gtk4` |
| Libadwaita | `libadwaita-1-0` | `libadwaita` | `libadwaita` |
| PyGObject | `python3-gi` | `python-gobject` | `python3-gobject` |
| GdkPixbuf | `python3-gi-cairo` | `python-cairo` | `python3-cairo` |
| **PyMuPDF** | `pip install PyMuPDF` | `pip install PyMuPDF` | `pip install PyMuPDF` |

**Ubuntu/Debian:**
```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1
pip3 install --user PyMuPDF
```

**Arch Linux:**
```bash
sudo pacman -S python python-gobject python-cairo gtk4 libadwaita
pip install --user PyMuPDF
```

**Fedora:**
```bash
sudo dnf install python3 python3-gobject python3-cairo gtk4 libadwaita
pip3 install --user PyMuPDF
```

### Executar sem instalar

```bash
git clone https://github.com/ramoir23/manuscritos-pdf-library
cd manuscritos-pdf-library
pip install --user PyMuPDF
python3 src/main.py
```

---

## 🎮 Atalhos

| Tecla | Ação |
|---|---|
| `→` / `Page Down` | Próxima página |
| `←` / `Page Up` | Página anterior |
| `Ctrl` + scroll | Zoom in/out |
| Clique direito na marcação | Apagar marcação |

---

## 🗂️ Estrutura do projeto

```
manuscritos-pdf-library/
├── src/
│   ├── main.py              # Aplicação principal
│   └── icons/
│       └── manuscritos.svg  # Ícone fonte
├── data/
│   ├── io.github.ramoir23.Manuscritos.desktop
│   ├── io.github.ramoir23.Manuscritos.metainfo.xml
│   └── icons/hicolor/
│       └── scalable/apps/
│           └── io.github.ramoir23.Manuscritos.svg
├── io.github.ramoir23.Manuscritos.yml   # Manifesto Flatpak
├── install.sh
├── uninstall.sh
└── README.md
```

---

## 🔮 Roadmap

- [ ] Publicação no Flathub
- [ ] Exportar anotações como `.md` / `.txt`
- [ ] Tema claro
- [ ] Barra de progresso de leitura na tela do leitor
- [ ] Ordenação da biblioteca (título, autor, data)
- [ ] Suporte a múltiplas janelas
- [ ] Sincronização de progresso

---

## 🤝 Contribuindo

Issues e Pull Requests são bem-vindos! Para reportar bugs, use a aba [Issues](https://github.com/ramoir23/manuscritos-pdf-library/issues).

---

## 📄 Licença

GPL-3.0 — veja [LICENSE](LICENSE) para detalhes.
