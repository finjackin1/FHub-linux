#!/usr/bin/env bash
# Libera a fita no USB, cria o comando `fhub` e o item no menu. Pode rodar de novo sem problema.
set -e
D="$(cd "$(dirname "$0")" && pwd)"
/usr/bin/python3 - <<'P' || exit 1
import sys
try:
    import gi
    for n, v in (("Gtk", "4.0"), ("Adw", "1"), ("Gst", "1.0"), ("GstApp", "1.0")): gi.require_version(n, v)
    from gi.repository import Adw, Gst, GstApp, Gtk
except (ImportError, ValueError) as e: sys.exit(f"Falta um programa necessário: {e}\nVeja os requisitos no README.md.")
Gst.init(None)
falta = [x for x in ("pipewiresrc", "videoscale", "videoconvert", "appsink") if not Gst.ElementFactory.find(x)]
if falta: sys.exit("Faltam partes do GStreamer: " + ", ".join(falta) + "\nVeja os requisitos no README.md.")
if not all(Gst.ElementFactory.find(x) for x in ("glupload", "glshader", "gldownload")):
    # não impede de usar: só fica mais pesado
    import shutil
    print("Aviso: falta a parte do GStreamer que usa a placa de vídeo. O FHub funciona, mas gasta mais processador.")
    como = next((c for p, c in (("apt", "apt install gstreamer1.0-gl"), ("dnf", "dnf install gstreamer1-plugins-base"),
                                ("pacman", "pacman -S gst-plugins-base-libs"), ("zypper", "zypper install gstreamer-plugins-base")) if shutil.which(p)), None)
    print(f"  Para ficar leve: sudo {como}" if como else "  Para ficar leve, instale o plugin OpenGL do GStreamer (libgstopengl.so).")
    print("  Depois feche com `fhub sair` e abra de novo.")
P
sudo install -m644 "$D/70-robobloq.rules" /etc/udev/rules.d/70-robobloq.rules
sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=hidraw
mkdir -p ~/.local/bin ~/.local/share/applications
printf '#!/bin/sh\nexec /usr/bin/python3 "%s/fhub.py" "$@"\n' "$D" > ~/.local/bin/fhub
chmod +x ~/.local/bin/fhub
cat > ~/.local/share/applications/io.github.finjackin1.FHub.desktop <<F
[Desktop Entry]
Type=Application
Name=FHub
Comment=Fita de LED, ventilador e lâmpada
Exec=$HOME/.local/bin/fhub
Icon=preferences-desktop-display
Categories=Utility;
F
mkdir -p ~/.config/autostart
sed "s#^Exec=.*#& --fundo#" ~/.local/share/applications/io.github.finjackin1.FHub.desktop > ~/.config/autostart/io.github.finjackin1.FHub.desktop
echo "Pronto: abra FHub no menu ou rode ~/.local/bin/fhub"
