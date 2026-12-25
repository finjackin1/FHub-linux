"""Apagar e acender todas as telas fora do KDE: protocolos do Wayland (COSMIC, Sway, Hyprland, niri...), GNOME ou X11."""
import os, select, shutil, socket, struct, subprocess
from gi.repository import Gio, GLib


class Wayland:
    """Cliente mínimo, direto no soquete: só o necessário para a energia das telas e para saber que alguém mexeu no PC."""
    ENERGIA, PARADO = "zwlr_output_power_manager_v1", "ext_idle_notifier_v1"

    def __init__(self):
        nome = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC); self.s.settimeout(3)
        self.id, self.resto, self.tem = 1, b"", []
        try:
            self.s.connect(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), nome))
            self.registro = self.novo(); self.pedir(1, 1, struct.pack("=I", self.registro))
            for ob, op, d in self.volta():
                if ob == self.registro and op == 0:
                    n, t = struct.unpack_from("=II", d); self.tem.append((n, d[8:8 + t - 1].decode()))
        except BaseException: self.s.close(); raise

    def __enter__(self): return self
    def __exit__(self, *_): self.s.close()
    def novo(self): self.id += 1; return self.id
    def pedir(self, ob, op, d=b""): self.s.sendall(struct.pack("=II", ob, (8 + len(d)) << 16 | op) + d)

    def ler(self):
        """Os avisos que já chegaram: [(objeto, número, dados)]."""
        d = self.s.recv(65536)
        if not d: raise OSError("o ambiente fechou a conexão")
        self.resto += d; r = []
        while len(self.resto) >= 8:
            ob, x = struct.unpack_from("=II", self.resto); n = x >> 16
            if len(self.resto) < n: break
            r.append((ob, x & 0xffff, self.resto[8:n])); self.resto = self.resto[n:]
            if ob == 1 and x & 0xffff == 0: raise OSError("o ambiente recusou o pedido")
        return r

    def volta(self):
        """Espera o ambiente tratar tudo o que foi pedido."""
        cb = self.novo(); self.pedir(1, 0, struct.pack("=I", cb)); r = []
        while not any(ob == cb for ob, _, _ in r): r += self.ler()
        return r

    def pegar(self, interface):
        r = []
        for n, i in self.tem:
            if i != interface: continue
            nome = i.encode() + b"\0"; ob = self.novo(); r.append(ob)
            self.pedir(self.registro, 0, struct.pack("=II", n, len(nome)) + nome.ljust((len(nome) + 3) & ~3, b"\0") + struct.pack("=II", 1, ob))
        return r

    def energia(self, v):
        g, telas = self.pegar(self.ENERGIA), self.pegar("wl_output")
        if not g or not telas: raise OSError("este ambiente não deixa apagar as telas")
        meus = []
        for t in telas: meus.append(self.novo()); self.pedir(g[0], 0, struct.pack("=II", meus[-1], t))
        for m in meus: self.pedir(m, 0, struct.pack("=I", 1 if v else 0))
        if sum(ob in meus and op == 1 for ob, op, _ in self.volta()) == len(meus): raise OSError("o ambiente não apagou nem acendeu as telas")

    def mexeu(self):
        """Função que diz se alguém usou o mouse ou o teclado desde a última pergunta; None se o ambiente não informa."""
        g, assento = self.pegar(self.PARADO), self.pegar("wl_seat")
        if not g or not assento: return None
        n = self.novo(); self.pedir(g[0], 1, struct.pack("=III", n, 500, assento[0])); self.volta()
        def ver():
            r = False
            while select.select([self.s], [], [], 0)[0]: r |= any(ob == n and op == 1 for ob, op, _ in self.ler())
            return r
        return ver


def _gnome(metodo, nome, onde, iface, args):
    return Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(nome, onde, iface, metodo, args, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()


def meio():
    """Como este ambiente apaga as telas: "kde", "wayland", "gnome", "x11" ou None."""
    amb = os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
    if "KDE" in amb and shutil.which("kscreen-doctor"): return "kde"
    if "GNOME" in amb: return "gnome"
    if os.environ.get("WAYLAND_DISPLAY"):
        try:
            with Wayland() as w: return "wayland" if any(i == w.ENERGIA for _, i in w.tem) else None
        except (OSError, struct.error): return None
    return "x11" if os.environ.get("DISPLAY") and shutil.which("xset") else None


def energia(v):
    m = meio()
    if m == "wayland":
        with Wayland() as w: w.energia(v)
    elif m == "gnome":
        try: _gnome("Set", "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.freedesktop.DBus.Properties",
                    GLib.Variant("(ssv)", ("org.gnome.Mutter.DisplayConfig", "PowerSaveMode", GLib.Variant("i", 0 if v else 3))))
        except GLib.Error as e: raise OSError(e.message)
    elif m:
        r = subprocess.run(["kscreen-doctor", "--dpms", "on" if v else "off"] if m == "kde" else ["xset", "dpms", "force", "on" if v else "off"],
                           capture_output=True, text=True, timeout=15)
        if r.returncode: raise OSError((r.stderr or r.stdout).strip()[:200] or f"erro {r.returncode}")
    else: raise OSError("este ambiente não deixa apagar as telas")


class Uso:
    """Fora do KDE nem todo ambiente religa a tela sozinho quando alguém mexe no PC: quem avisa é isto."""
    def __init__(self):
        self.w = self.ver = None
        m = meio()
        try:
            if m == "wayland": self.w = Wayland(); self.ver = self.w.mexeu()
            elif m == "gnome": self.antes = self._parado(); self.ver = self._gnome
        except (OSError, GLib.Error, struct.error): self.fechar()

    def _parado(self): return _gnome("GetIdletime", "org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core", "org.gnome.Mutter.IdleMonitor", None)[0]
    def _gnome(self): t, self.antes = self.antes, self._parado(); return self.antes < t

    def mexeu(self):
        try: return bool(self.ver and self.ver())
        except (OSError, GLib.Error, struct.error): self.fechar(); return False

    def fechar(self):
        if self.w: self.w.s.close()
        self.w = self.ver = None
