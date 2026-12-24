"""Ventilador Arno Ultra Silence Force por Bluetooth LE (BlueZ via D-Bus). Porte de VentiladorArno/Ble.cs."""
import threading, time
from gi.repository import Gio, GLib

SERVICO, STATUS, CONTROLE = (f"0{n}000000-8000-1000-8000-111111111111" for n in (1, 2, 3))
FIO = {0: 0, 1: 3, 2: 2, 3: 1}  # no fio a velocidade é invertida
BZ, DEV = "org.bluez", "org.bluez.Device1"


def p_velocidade(v): return bytes([0, FIO[v]])


def p_programa(passos):
    b = bytearray([2, len(passos)])
    for v, m in passos: b += min(m, 0xFFFF).to_bytes(2, "little") + bytes([FIO[v], 0])
    return bytes(b)


def ler_status(d):
    if len(d) <= 2: return None
    prog = d[1] != 0
    i = 7 if prog else 2
    return (FIO.get(d[i], 0), prog) if i < len(d) else None


class Ventilador:
    def __init__(self, cfg, mudou, log):
        self.cfg, self.c, self.mudou, self.log = cfg, cfg["ventilador"], mudou, log
        self.conectado, self.solto, self.erro = False, False, "Procurando o ventilador"
        self.vel, self.fim_em, self.rotina = 0, None, None
        self._pedido, self._ignorar = None, 0
        self._acorda, self._fim = threading.Event(), False
        self._t = threading.Thread(target=self._rodar, name="ventilador", daemon=True)

    def iniciar(self): self._t.start()
    def encerrar(self): self._fim = True; self._acorda.set(); self._t.join(6)

    def _enviar(self, dados, vel, minutos=None, rotina=None):
        self._pedido, self._ignorar = (time.monotonic(), dados), time.monotonic() + 1.5
        self.vel, self.rotina, self.fim_em = vel, rotina, time.time() + minutos * 60 if minutos else None
        self._acorda.set(); self.mudou()

    def velocidade(self, v):
        if v: self.c["ultima"] = v; self.cfg.gravar()
        self._enviar(p_velocidade(v), v)
    def alternar(self): self.velocidade(0 if self.vel else self.c["ultima"])
    def timer(self, minutos):
        v = self.vel or self.c["ultima"]
        self.c["timer"] = minutos; self.cfg.gravar()
        self._enviar(p_programa([(v, minutos)]), v, minutos)
    def rodar_rotina(self, r): self._enviar(p_programa(r["passos"]), r["passos"][0][0], sum(m for _, m in r["passos"]), r["nome"])
    def soltar(self, v=True): self.solto = v; self._acorda.set(); self.mudou()

    # ---- BlueZ
    def _chamar(self, cam, iface, metodo, args=None, espera=10000):
        return self.bus.call_sync(BZ, cam, iface, metodo, args, None, 0, espera, None)
    def _objetos(self): return self._chamar("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects").unpack()[0]
    def _dorme(self, s): self._acorda.wait(s); self._acorda.clear()

    def _estado(self, ok, erro=""):
        if (ok, erro) != (self.conectado, self.erro):
            self.conectado, self.erro = ok, erro
            self.log("ventilador: " + (erro or "conectado")); self.mudou()

    def _achar(self, objs):
        """Só vale quem está anunciando agora (RSSI) ou já conectado."""
        fan = None
        for cam, i in objs.items():
            d = i.get(DEV)
            if not d or not ("RSSI" in d or d.get("Connected")): continue
            if self.c["endereco"] and d["Address"] == self.c["endereco"]: return cam
            if "FAN" in d.get("Name", ""): fan = cam
        return fan

    def _procurar(self, adaptador, segundos):
        A1 = "org.bluez.Adapter1"
        self._chamar(adaptador, A1, "SetDiscoveryFilter", GLib.Variant("(a{sv})", ({"Transport": GLib.Variant("s", "le")},)))
        try: self._chamar(adaptador, A1, "StartDiscovery")
        except GLib.Error as e:
            if "InProgress" not in e.message: raise
        try:
            fim = time.monotonic() + segundos
            while time.monotonic() < fim and not self._fim and not self.solto:
                if cam := self._achar(self._objetos()): return cam
                self._dorme(.7)
        finally:
            try: self._chamar(adaptador, A1, "StopDiscovery")
            except GLib.Error: pass

    def _sessao(self, cam):
        try:
            self._chamar(cam, DEV, "Connect", None, 20000)
            for _ in range(50):
                objs = self._objetos()
                if objs.get(cam, {}).get(DEV, {}).get("ServicesResolved"): break
                time.sleep(.2)
            G = "org.bluez.GattCharacteristic1"
            carac = {i[G]["UUID"]: (c, i[G]["Flags"]) for c, i in objs.items() if G in i and c.startswith(cam)}
            if CONTROLE not in carac or STATUS not in carac: self._estado(False, "Achei um aparelho, mas não é o ventilador"); return
            ctl, flags = carac[CONTROLE]
            tipo = {"type": GLib.Variant("s", "request" if "write" in flags else "command")}
            self.c["endereco"] = objs[cam][DEV]["Address"]; self.cfg.gravar()
            self._estado(True)
            falhas = 0
            while True:
                try:
                    p, self._pedido = self._pedido, None
                    if p and time.monotonic() - p[0] < 20:
                        self._chamar(ctl, G, "WriteValue", GLib.Variant("(aya{sv})", (p[1], tipo)), 5000)
                        time.sleep(.12)
                    if self._fim or self.solto: return
                    s = ler_status(bytes(self._chamar(carac[STATUS][0], G, "ReadValue", GLib.Variant("(a{sv})", ({},)), 5000).unpack()[0]))
                    if s and time.monotonic() > self._ignorar and (s[0] != self.vel or (not s[1] and self.fim_em)):
                        self.vel = s[0]
                        if not s[1]: self.fim_em = self.rotina = None
                        self.mudou()
                    falhas = 0
                except GLib.Error as e:
                    falhas += 1
                    self.log(f"ventilador: operação falhou ({falhas}/3): {e.message}")
                    if falhas >= 3 or "Not connected" in e.message: return
                if not self._pedido: self._dorme(1)
        finally:
            try: self._chamar(cam, DEV, "Disconnect")  # fica livre na hora para o celular
            except GLib.Error: pass

    def _rodar(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        pausa = 3
        while not self._fim:
            try:
                if self.solto: self._estado(False, "Solto para o celular"); self._dorme(3600); pausa = 3; continue
                objs = self._objetos()
                ad = next(((c, i["org.bluez.Adapter1"]) for c, i in objs.items() if "org.bluez.Adapter1" in i), None)
                if not ad or not ad[1]["Powered"]: self._estado(False, "Bluetooth desligado"); self._dorme(4); continue
                cam = self._achar(objs) or self._procurar(ad[0], 8)
                if cam: self._sessao(cam); pausa = 3
                elif not self.solto and not self._fim: self._estado(False, "Ventilador não encontrado (na tomada?)"); pausa = min(30, pausa * 2)  # busca sem parar atrapalha o DualSense
            except GLib.Error as e: self.log("ventilador: " + e.message)
            if self.conectado: self._estado(False, "Procurando o ventilador")
            if not self._fim and not self.solto: self._dorme(pausa)
