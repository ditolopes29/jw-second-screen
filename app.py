"""JW Second Screen Overlay - Control panel and fullscreen second-monitor image display."""

from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageOps, ImageTk

from config import AppConfig, load_config, save_config
from detector import capture_window_sample, find_jw_library_window, frame_difference
from hotkey import HOTKEY_OPTIONS, GlobalHotkeyListener
from monitors import MonitorInfo, enable_dpi_awareness, list_monitors

FIT_MODE_LABELS = {
    "contain": "Ajustar (manter proporção)",
    "cover": "Preencher tela (cortar bordas)",
    "stretch": "Esticar na tela inteira",
}
LABEL_TO_FIT_MODE = {v: k for k, v in FIT_MODE_LABELS.items()}

SUPPORTED_IMAGE_TYPES = [
    ("Imagens", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"),
    ("Todos os arquivos", "*.*"),
]


def render_image_for_size(
    image_path: Path,
    target_width: int,
    target_height: int,
    fit_mode: str,
) -> Image.Image:
    """Load and resize an image to match the target screen dimensions."""
    with Image.open(image_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img).convert("RGB")

    if fit_mode == "cover":
        return ImageOps.fit(img, (target_width, target_height), Image.Resampling.LANCZOS)
    if fit_mode == "stretch":
        return img.resize((target_width, target_height), Image.Resampling.LANCZOS)

    # Default: "contain" centered on a black background
    contained = ImageOps.contain(img, (target_width, target_height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (target_width, target_height), (0, 0, 0))
    offset_x = (target_width - contained.width) // 2
    offset_y = (target_height - contained.height) // 2
    canvas.paste(contained, (offset_x, offset_y))
    return canvas


class SecondScreenApp:
    """Main application coordinating the control panel, overlay window, and hotkey."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Segunda Tela - Imagem de Fundo")
        self.root.resizable(False, False)

        icon_base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        icon_file = icon_base / "icon.ico"
        if icon_file.is_file():
            try:
                self.root.iconbitmap(str(icon_file))
            except Exception:
                pass

        self.config: AppConfig = load_config()
        self.monitors: list[MonitorInfo] = []
        self.is_overlay_visible = False
        self._year_text_ref: Image.Image | None = None
        self._poll_job: str | None = None

        self._overlay_photo: ImageTk.PhotoImage | None = None
        self._preview_photo: ImageTk.PhotoImage | None = None

        self.overlay = tk.Toplevel(self.root)
        self.overlay.overrideredirect(True)
        self.overlay.configure(bg="#000000")
        self.overlay.withdraw()
        self.overlay_label = tk.Label(self.overlay, bg="#000000", bd=0, highlightthickness=0)
        self.overlay_label.pack(fill="both", expand=True)
        self.overlay.bind("<Escape>", lambda _e: self.hide_overlay())

        self.hotkey_listener = GlobalHotkeyListener(
            on_trigger=lambda: self.root.after(0, self.toggle_overlay)
        )

        self._build_ui()
        self.refresh_monitors(initial=True)
        self._update_preview()
        self._apply_hotkey()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}
        main = ttk.Frame(self.root, padding=14)
        main.pack(fill="both", expand=True)

        # Status banner
        self.status_var = tk.StringVar(value="OCULTA — JW Library visível")
        self.status_label = tk.Label(
            main,
            textvariable=self.status_var,
            font=("Segoe UI", 10, "bold"),
            fg="#ffffff",
            bg="#475569",
            pady=8,
        )
        self.status_label.pack(fill="x", pady=(0, 12))

        # Image selection
        img_frame = ttk.LabelFrame(main, text="1. Imagem de Fundo", padding=10)
        img_frame.pack(fill="x", pady=(0, 10))

        self.preview_label = tk.Label(
            img_frame,
            text="Nenhuma imagem selecionada",
            bg="#111827",
            fg="#9ca3af",
            width=42,
            height=9,
        )
        self.preview_label.pack(fill="x", pady=(0, 8))

        self.image_name_var = tk.StringVar(value="Nenhum arquivo")
        ttk.Label(img_frame, textvariable=self.image_name_var).pack(anchor="w", pady=(0, 6))
        ttk.Button(img_frame, text="Escolher Imagem...", command=self.choose_image).pack(fill="x")

        # Display settings
        cfg_frame = ttk.LabelFrame(main, text="2. Configurações da Segunda Tela", padding=10)
        cfg_frame.pack(fill="x", pady=(0, 10))

        ttk.Label(cfg_frame, text="Monitor de destino:").grid(row=0, column=0, sticky="w", **pad)
        self.monitor_var = tk.StringVar()
        self.monitor_combo = ttk.Combobox(
            cfg_frame, textvariable=self.monitor_var, state="readonly", width=30
        )
        self.monitor_combo.grid(row=0, column=1, sticky="ew", **pad)
        self.monitor_combo.bind("<<ComboboxSelected>>", self._on_monitor_changed)

        ttk.Button(cfg_frame, text="Atualizar", command=self.refresh_monitors).grid(
            row=0, column=2, padx=(4, 0), pady=6
        )

        ttk.Label(cfg_frame, text="Ajuste da imagem:").grid(row=1, column=0, sticky="w", **pad)
        initial_fit_label = FIT_MODE_LABELS.get(self.config.fit_mode, FIT_MODE_LABELS["contain"])
        self.fit_var = tk.StringVar(value=initial_fit_label)
        self.fit_combo = ttk.Combobox(
            cfg_frame,
            textvariable=self.fit_var,
            values=list(FIT_MODE_LABELS.values()),
            state="readonly",
            width=30,
        )
        self.fit_combo.grid(row=1, column=1, columnspan=2, sticky="ew", **pad)
        self.fit_combo.bind("<<ComboboxSelected>>", self._on_fit_changed)

        ttk.Label(cfg_frame, text="Atalho global:").grid(row=2, column=0, sticky="w", **pad)
        hotkey_val = self.config.hotkey if self.config.hotkey in HOTKEY_OPTIONS else "F9"
        self.hotkey_var = tk.StringVar(value=hotkey_val)
        self.hotkey_combo = ttk.Combobox(
            cfg_frame,
            textvariable=self.hotkey_var,
            values=list(HOTKEY_OPTIONS.keys()),
            state="readonly",
            width=30,
        )
        self.hotkey_combo.grid(row=2, column=1, columnspan=2, sticky="ew", **pad)
        self.hotkey_combo.bind("<<ComboboxSelected>>", self._on_hotkey_changed)

        self.hotkey_status_var = tk.StringVar(value="")
        ttk.Label(cfg_frame, textvariable=self.hotkey_status_var, foreground="#4b5563").grid(
            row=3, column=0, columnspan=3, sticky="w", padx=12, pady=(2, 0)
        )

        cfg_frame.columnconfigure(1, weight=1)

        # Automatic mode section
        auto_frame = ttk.LabelFrame(
            main, text="3. Modo Automático (sem precisar apertar atalho)", padding=10
        )
        auto_frame.pack(fill="x", pady=(0, 10))

        self.auto_var = tk.BooleanVar(value=False)
        self.auto_check = ttk.Checkbutton(
            auto_frame,
            text="Ocultar automaticamente quando o JW Library exibir foto ou vídeo",
            variable=self.auto_var,
            command=self._on_auto_toggled,
        )
        self.auto_check.pack(anchor="w")

        auto_row = ttk.Frame(auto_frame)
        auto_row.pack(fill="x", pady=(6, 0))
        ttk.Button(
            auto_row,
            text="Calibrar Texto do Ano",
            command=self.calibrate_year_text,
        ).pack(side="left")

        self.auto_status_var = tk.StringVar(
            value="Desligado. Deixe o JW Library no Texto do Ano e ative acima."
        )
        ttk.Label(
            auto_frame,
            textvariable=self.auto_status_var,
            foreground="#4b5563",
            wraplength=360,
        ).pack(anchor="w", pady=(6, 0))

        # Toggle button
        self.toggle_btn = tk.Button(
            main,
            text=f"Mostrar Imagem ({hotkey_val})",
            font=("Segoe UI", 11, "bold"),
            bg="#0f766e",
            fg="#ffffff",
            activebackground="#115e59",
            activeforeground="#ffffff",
            relief="flat",
            pady=10,
            cursor="hand2",
            command=self.toggle_overlay,
        )
        self.toggle_btn.pack(fill="x", pady=(4, 0))

    def _selected_monitor(self) -> MonitorInfo | None:
        idx = self.monitor_combo.current()
        if 0 <= idx < len(self.monitors):
            return self.monitors[idx]
        return self.monitors[0] if self.monitors else None

    def refresh_monitors(self, initial: bool = False) -> None:
        """Reload connected monitors and select the saved or secondary monitor."""
        self.monitors = list_monitors()
        labels = [m.label for m in self.monitors]
        self.monitor_combo["values"] = labels

        if not self.monitors:
            self.monitor_var.set("")
            return

        selected_idx = 0
        if self.config.monitor_device:
            for i, mon in enumerate(self.monitors):
                if mon.device_name == self.config.monitor_device:
                    selected_idx = i
                    break
        elif initial:
            # Prefer the first non-primary monitor by default
            for i, mon in enumerate(self.monitors):
                if not mon.is_primary:
                    selected_idx = i
                    break

        self.monitor_combo.current(selected_idx)
        self.config.monitor_device = self.monitors[selected_idx].device_name
        save_config(self.config)

        if self.is_overlay_visible:
            self.show_overlay()

    def choose_image(self) -> None:
        """Open file dialog to select a background image."""
        initial_dir = str(Path(self.config.image_path).parent) if self.config.image_path else None
        chosen = filedialog.askopenfilename(
            title="Escolher imagem para a segunda tela",
            initialdir=initial_dir,
            filetypes=SUPPORTED_IMAGE_TYPES,
        )
        if not chosen:
            return

        self.config.image_path = chosen
        save_config(self.config)
        self._update_preview()

        if self.is_overlay_visible:
            self.show_overlay()

    def _update_preview(self) -> None:
        path_str = self.config.image_path
        if not path_str or not Path(path_str).is_file():
            self._preview_photo = None
            self.preview_label.configure(
                image="",
                text="Nenhuma imagem selecionada",
                width=42,
                height=9,
            )
            self.image_name_var.set("Nenhum arquivo")
            return

        path = Path(path_str)
        self.image_name_var.set(path.name)
        try:
            rendered = render_image_for_size(path, 340, 170, self.config.fit_mode)
            self._preview_photo = ImageTk.PhotoImage(rendered)
            self.preview_label.configure(
                image=self._preview_photo,
                text="",
                width=340,
                height=170,
            )
        except Exception as exc:
            self._preview_photo = None
            self.preview_label.configure(image="", text=f"Erro ao carregar: {exc}")

    def _on_monitor_changed(self, _event=None) -> None:
        mon = self._selected_monitor()
        if mon:
            self.config.monitor_device = mon.device_name
            save_config(self.config)
            if self.is_overlay_visible:
                self.show_overlay()

    def _on_fit_changed(self, _event=None) -> None:
        self.config.fit_mode = LABEL_TO_FIT_MODE.get(self.fit_var.get(), "contain")
        save_config(self.config)
        self._update_preview()
        if self.is_overlay_visible:
            self.show_overlay()

    def _on_hotkey_changed(self, _event=None) -> None:
        self.config.hotkey = self.hotkey_var.get()
        save_config(self.config)
        self._apply_hotkey()
        self._refresh_status_ui()

    def _apply_hotkey(self) -> None:
        ok = self.hotkey_listener.start(self.config.hotkey)
        if ok:
            self.hotkey_status_var.set(
                f"Atalho {self.config.hotkey} ativo (funciona mesmo com o JW Library em foco)."
            )
        else:
            self.hotkey_status_var.set(
                f"Não foi possível registrar {self.config.hotkey} (talvez outro app esteja usando)."
            )

    def show_overlay(self) -> None:
        """Display the chosen image fullscreen on the selected monitor."""
        path_str = self.config.image_path
        if not path_str or not Path(path_str).is_file():
            messagebox.showwarning(
                "Imagem não selecionada",
                "Escolha uma imagem primeiro antes de exibir na segunda tela.",
            )
            return

        mon = self._selected_monitor()
        if mon is None:
            messagebox.showerror("Erro", "Nenhum monitor encontrado.")
            return

        try:
            rendered = render_image_for_size(
                Path(path_str), mon.width, mon.height, self.config.fit_mode
            )
        except Exception as exc:
            messagebox.showerror("Erro ao abrir imagem", str(exc))
            return

        self._overlay_photo = ImageTk.PhotoImage(rendered)
        self.overlay_label.configure(image=self._overlay_photo)
        self.overlay.geometry(f"{mon.width}x{mon.height}+{mon.x}+{mon.y}")
        self.overlay.deiconify()
        self.overlay.lift()
        self.overlay.attributes("-topmost", True)
        self.is_overlay_visible = True
        self._refresh_status_ui()

    def hide_overlay(self) -> None:
        """Hide the overlay so JW Library's second screen is visible."""
        self.overlay.withdraw()
        self.is_overlay_visible = False
        self._refresh_status_ui()

    def toggle_overlay(self) -> None:
        """Toggle between showing and hiding the overlay image."""
        if self.auto_var.get():
            self.auto_var.set(False)
            self._stop_polling()
            self.auto_status_var.set("Pausado pelo atalho manual.")
        if self.is_overlay_visible:
            self.hide_overlay()
        else:
            self.show_overlay()

    def calibrate_year_text(self) -> bool:
        """Capture the current JW Library window on the target monitor as Year Text reference."""
        mon = self._selected_monitor()
        if mon is None:
            messagebox.showerror("Erro", "Nenhum monitor selecionado.")
            return False

        hwnd = find_jw_library_window(mon)
        if hwnd is None:
            self.auto_status_var.set(
                "Janela do JW Library não encontrada nessa tela. Abra a segunda tela do JW Library."
            )
            return False

        sample = capture_window_sample(hwnd)
        if sample is None:
            self.auto_status_var.set("Não foi possível capturar a janela do JW Library.")
            return False

        self._year_text_ref = sample
        self.auto_status_var.set("Texto do Ano calibrado! Monitoramento pronto.")
        return True

    def _on_auto_toggled(self) -> None:
        if self.auto_var.get():
            if not self.config.image_path or not Path(self.config.image_path).is_file():
                self.auto_var.set(False)
                messagebox.showwarning(
                    "Imagem não selecionada",
                    "Escolha uma imagem primeiro antes de ativar o modo automático.",
                )
                return
            if self._year_text_ref is None and not self.calibrate_year_text():
                self.auto_var.set(False)
                return
            self._start_polling()
        else:
            self._stop_polling()
            self.auto_status_var.set("Modo automático desligado.")

    def _start_polling(self) -> None:
        self._stop_polling()
        self._poll_jw_library()

    def _stop_polling(self) -> None:
        if self._poll_job is not None:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None

    def _poll_jw_library(self) -> None:
        if not self.auto_var.get():
            return

        mon = self._selected_monitor()
        if mon is not None and self._year_text_ref is not None:
            hwnd = find_jw_library_window(mon)
            if hwnd is None:
                self.auto_status_var.set("Aguardando janela do JW Library na tela selecionada...")
            else:
                sample = capture_window_sample(hwnd)
                if sample is not None:
                    diff = frame_difference(self._year_text_ref, sample)
                    if diff <= self.config.auto_threshold:
                        if not self.is_overlay_visible:
                            self.show_overlay()
                        self.auto_status_var.set(
                            "Monitorando: Texto do Ano detectado (sua imagem está visível)."
                        )
                    else:
                        if self.is_overlay_visible:
                            self.hide_overlay()
                        self.auto_status_var.set(
                            "Monitorando: Foto/vídeo detectado no JW Library (imagem oculta)."
                        )

        self._poll_job = self.root.after(250, self._poll_jw_library)

    def _refresh_status_ui(self) -> None:
        hk = self.config.hotkey
        if self.is_overlay_visible:
            self.status_var.set("EXIBINDO — Sua imagem está na segunda tela")
            self.status_label.configure(bg="#0f766e")
            self.toggle_btn.configure(
                text=f"Ocultar Imagem ({hk})",
                bg="#b91c1c",
                activebackground="#991b1b",
            )
        else:
            self.status_var.set("OCULTA — JW Library visível na segunda tela")
            self.status_label.configure(bg="#475569")
            self.toggle_btn.configure(
                text=f"Mostrar Imagem ({hk})",
                bg="#0f766e",
                activebackground="#115e59",
            )

    def _on_close(self) -> None:
        self._stop_polling()
        self.hotkey_listener.stop()
        self.overlay.destroy()
        self.root.destroy()


def main() -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    SecondScreenApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
