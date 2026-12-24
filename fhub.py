#!/usr/bin/env python3
"""Porta de entrada. Se o FHub não está rodando, sobe em segundo plano (systemd do usuário) e então manda o comando."""
import os, subprocess, sys, time
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from fhub.app import App, ID
from gi.repository import Gio, GLib


def rodando():
    return Gio.bus_get_sync(Gio.BusType.SESSION).call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                                                          GLib.Variant("(s)", (ID,)), None, 0, -1, None).unpack()[0]


def esperar_fim():
    for _ in range(150):
        e = subprocess.run(["systemctl", "--user", "show", "fhub", "-p", "ActiveState", "--value"], capture_output=True, text=True).stdout.strip()
        if e in ("inactive", "failed"): return
        time.sleep(.1)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--servico"]: sys.exit(App().run([sys.argv[0], "--fundo"]))
    if not rodando():
        if a == ["sair"]: sys.exit(0)
        amb = [f"--setenv={k}={os.environ[k]}" for k in ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE") if k in os.environ]
        esperar_fim()  # se acabou de sair, o antigo ainda está soltando os aparelhos
        subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit=fhub", "--property=PartOf=graphical-session.target", *amb, sys.executable, os.path.realpath(__file__), "--servico"], stderr=subprocess.DEVNULL)  # falha se outro abriu no mesmo instante: usa o dele
        for _ in range(100):
            if rodando(): break
            time.sleep(.1)
        else: sys.exit("o FHub não abriu; veja: journalctl --user -u fhub")
    rc = App().run([sys.argv[0], *a])
    if a == ["sair"]: esperar_fim()
    sys.exit(rc)
