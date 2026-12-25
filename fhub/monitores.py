"""Apagar os monitores. Porte de AmbiSync/Monitor.cs, sem a animação.
Volta com mouse ou teclado: DPMS do ambiente (telas.py).
Volta só com o atalho (KDE): monitor com DDC/CI vai para espera pelo cabo (D6=04) e o KDE nem fica sabendo; quem não tem DDC sai da área de
trabalho. Na volta, um ciclo de sinal acorda o monitor em espera (o AOC não volta só com D6=01).
A marca em disco traz tudo de volta se o FHub cair com os monitores apagados."""
import json, re, shutil, subprocess, threading, time
from gi.repository import Gio, GLib
from . import telas
from .config import ARQ
from .fita import tela_apagada

MARCA = ARQ.with_name("monitores_apagados.json")
CARENCIA, CICLO = 1.5, 1.2


def rodar(*cmd, espera=15):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=espera)
    if r.returncode: raise OSError(f"{cmd[0]}: {(r.stderr or r.stdout).strip()[:200] or r.returncode}")
    return r.stdout


def dpms(v): telas.energia(v)


def saidas():
    """{nome: comandos do kscreen-doctor que põem a tela como está agora}, só das ligadas."""
    r = {}
    for o in json.loads(rodar("kscreen-doctor", "-j"))["outputs"]:
        if o["enabled"] and o["connected"]:
            p = f"output.{o['name']}."
            r[o["name"]] = [p + "enable", f"{p}mode.{o['currentModeId']}", f"{p}position.{o['pos']['x']},{o['pos']['y']}", f"{p}scale.{o['scale']}", f"{p}priority.{o['priority']}"]
    return r


def com_ddc():
    """{conector: barramento i2c} de quem deixa ler o D6 (energia)."""
    r = {}
    if not shutil.which("ddcutil"): return r
    for b in re.split(r"\n(?=\S)", rodar("ddcutil", "detect", "--brief", espera=30)):
        bus, con = re.search(r"/dev/i2c-(\d+)", b), re.search(r"DRM connector:\s*card\d+-(\S+)", b)
        if not (b.startswith("Display") and bus and con): continue
        try: rodar("ddcutil", "--bus", bus[1], "getvcp", "D6"); r[con[1]] = bus[1]
        except (OSError, subprocess.SubprocessError): pass
    return r


def d6(bus, v): rodar("ddcutil", "--bus", bus, "--noverify", "setvcp", "D6", str(v))


class Monitores:
    def __init__(self, cfg, tem_atalho, mudou, log):
        self.c, self.tem_atalho, self.mudou, self.log = cfg["fita"], tem_atalho, mudou, log
        self.apagados = self.pelo_cabo = False
        self._ocupado, self._voltou, self._toques, self._trava, self._cookie = False, -99, [], threading.Lock(), None
        if MARCA.exists(): self._fundo(self._acender, "o FHub tinha caído com eles apagados")

    def _fundo(self, f, *a): threading.Thread(target=f, args=a, name="monitores", daemon=True).start()

    def alternar(self):
        """O botão e o atalho. 3 toques em 3 s religam à força."""
        t = time.monotonic()
        self._toques = [x for x in self._toques if t - x < 3] + [t]
        if len(self._toques) >= 3: self._toques = []; self._fundo(self._acender, "à força"); return
        if self.apagados: self._fundo(self._acender, "pedido"); return
        if self._ocupado or t - self._voltou < 3: return  # a própria tecla acabou de acordar a tela
        self.apagar()

    def apagar(self):
        if not telas.meio(): raise ValueError("este ambiente não deixa programas apagarem os monitores")
        if not (self.apagados or self._ocupado): self._ocupado = True; self._fundo(self._apagar)

    def acender(self): self._fundo(self._acender, "pedido")

    def _apagar(self):
        try:
            time.sleep(.8)  # soltar a tecla ou o mouse acordaria a tela
            with self._trava:
                # sem atalho definido, "só o atalho" deixaria a pessoa sem volta
                if not (self.c["volta_so_atalho"] and self.tem_atalho() and self._cabo()): self._dpms()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            self.log(f"monitores: não apaguei ({e})")
            if MARCA.exists(): self._acender("deu erro ao apagar")
        finally: self._ocupado = False; self.mudou()

    def _cabo(self):
        if telas.meio() != "kde": self.log("monitores: voltar só com o atalho é só no KDE; apago do jeito comum"); return False
        ddc, tem = com_ddc(), saidas()
        ddc = {c: b for c, b in ddc.items() if c in tem}
        if not ddc: self.log("monitores: nenhum aceita DDC/CI; apago pelo KDE"); return False
        fora = [c for c in tem if c not in ddc]
        MARCA.write_text(json.dumps({"voltar": [x for c in tem for x in tem[c]] if fora else [], "ddc": ddc}))
        self._segurar(True)
        self.apagados = self.pelo_cabo = True; self.mudou()
        if fora: rodar("kscreen-doctor", *(f"output.{c}.disable" for c in fora)); time.sleep(1.5)  # mexe no sinal de todos
        for b in ddc.values(): d6(b, 4)
        self.log(f"monitores: apagados pelo cabo ({', '.join(ddc)}); fora da área de trabalho: {', '.join(fora) or 'nenhum'}")
        return True

    def _dpms(self):
        dpms(False); self.apagados, self.pelo_cabo = True, False; self.mudou()
        self.log("monitores: apagados (voltam com mouse ou teclado)")
        self._fundo(self._vigiar)

    def _vigiar(self):
        """Quem acorda é o ambiente ou, se ele não faz isso, o FHub. No começo um tremor do mouse não vale: apaga de novo."""
        t0, viu = time.monotonic(), False
        uso = None if telas.meio() == "kde" else telas.Uso()
        try: self._esperar(t0, viu, uso)
        except (OSError, subprocess.SubprocessError) as e: self.log(f"monitores: {e}"); self.apagados = False; self.mudou()
        finally:
            if uso: uso.fechar()

    def _esperar(self, t0, viu, uso):
        while self.apagados and not self.pelo_cabo:
            time.sleep(.25)
            dt, mexeu = time.monotonic() - t0, bool(uso and uso.mexeu())
            if tela_apagada():
                viu = True
                if mexeu and dt >= CARENCIA: dpms(True)
                continue
            if not viu and dt < 4: continue
            if viu and dt < CARENCIA: dpms(False); continue
            self.apagados, self._voltou = False, time.monotonic(); self.log("monitores: acesos"); self.mudou()

    def _acender(self, motivo):
        with self._trava:
            self.log(f"monitores: acendendo ({motivo})")
            try: m = json.loads(MARCA.read_text())
            except (OSError, ValueError): m = {}
            forca, falhou = motivo == "à força", False
            passos = [lambda: dpms(False), lambda: time.sleep(CICLO)] if m or forca else []
            passos.append(lambda: dpms(True))
            if m.get("voltar"): passos += [lambda: rodar("kscreen-doctor", *m["voltar"]), lambda: time.sleep(.5),
                                          # a principal só pega com todas já ligadas
                                          lambda: rodar("kscreen-doctor", *sorted((x for x in m["voltar"] if ".priority." in x), key=lambda x: int(x.rsplit(".", 1)[1])))]
            passos += [lambda b=b: d6(b, 1) for b in m.get("ddc", {}).values()]
            for p in passos:  # um passo que falha não impede os outros
                try: p()
                except (OSError, subprocess.SubprocessError) as e: falhou = True; self.log(f"monitores: {e}")
            if not falhou: MARCA.unlink(missing_ok=True)
            self._segurar(False)
            self.apagados = self.pelo_cabo = False; self._voltou = time.monotonic()
        self.mudou()

    def _segurar(self, v):
        """Pelo cabo, o KDE não pode apagar a tela sozinho: ao acordar, o sinal religaria o monitor."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            ch = lambda m, a: bus.call_sync("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver", m, a, None, 0, 2000, None).unpack()
            if v and self._cookie is None: self._cookie = ch("Inhibit", GLib.Variant("(ss)", ("FHub", "Monitores apagados")))[0]
            elif not v and self._cookie is not None: c, self._cookie = self._cookie, None; ch("UnInhibit", GLib.Variant("(u)", (c,)))
        except GLib.Error as e: self.log(f"monitores: {e.message}")

    def encerrar(self):
        if self.apagados: self._acender("o FHub está saindo")
