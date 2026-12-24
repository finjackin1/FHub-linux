"""Comandos e vida do programa (a janela está em janela.py). Uma instância só: `fhub <comando>` fala com a que está aberta."""
import math, re, sys, time
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib
from .atalhos import CORES, Atalhos
from .ambi import Captura
from .config import Config
from .fita import Fita
from .janela import Janela
from .lampada import Lampada
from .monitores import Monitores
from .ventilador import Ventilador

ID = "io.github.finjackin1.FHub"
AJUDA = """fhub                                  abre a janela
fhub fita ligar|desligar|alternar     fhub fita tela            (segue a tela)
fhub fita cor [azul|#ff8800]          fhub fita brilho 0-100|mais|menos
fhub fita temp -100..100|quente|fria  (0 = neutra)
fhub fita saturacao|gama 1.5|mais|menos
fhub fita monitores [apagar|acender]  (sem nada = alterna)
fhub ventilador 0|1|2|3|alternar      fhub ventilador timer [60]
fhub ventilador rotina "Sono profundo"
fhub ventilador soltar|pegar          (soltar = libera para o celular)
fhub lampada ligar|desligar|alternar  fhub lampada brilho 1-100|mais|menos
                                      fhub lampada temp 0-100|quente|fria
fhub lampada cor azul|#ff8800|branca  fhub lampada saturacao 0-100|mais|menos
fhub status | sair"""


def numero(t, a, b):
    if not re.fullmatch(r"\d+", t) or not a <= int(t) <= b: raise ValueError(f"use um número de {a} a {b}")
    return int(t)


def passo(t, agora, minimo):
    """Um número, ou "mais"/"menos" (10 em 10)."""
    if t in ("mais", "menos"): return max(minimo, min(100, round(agora) + (10 if t == "mais" else -10)))
    return numero(t, minimo, 100)


def ler_cor(t):
    cor = CORES.get(t.lower(), t)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", cor): raise ValueError("cor: " + ", ".join(CORES) + " ou #rrggbb")
    return cor


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.jan = None

    # ------------------------------------------------------------ vida
    def do_startup(self):
        Adw.Application.do_startup(self)
        self.hold()  # fechar a janela não para os aparelhos
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        self._agendado = False
        self.cfg = Config()
        log = lambda t: print(time.strftime("%H:%M:%S"), t, file=sys.stderr, flush=True)
        self.captura = Captura(self.cfg, self.mudou, log)
        self.fita = Fita(self.cfg, self.captura, self.mudou, log)
        self.vent = Ventilador(self.cfg, self.mudou, log)
        self.lamp = Lampada(self.cfg, self.mudou, log)
        for x in (self.fita, self.vent, self.lamp): x.iniciar()
        self.atalhos = Atalhos(self.cfg, self.executar, log)
        self.monitores = Monitores(self.cfg, lambda: any(a["cmd"] == "fita monitores" for a in self.cfg["atalhos"]["lista"]), self.mudou, log)
        self.fita.pelo_cabo = lambda: self.monitores.pelo_cabo
        self.conferir_captura()
        for sinal in (2, 15): GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sinal, self.sair)

    def sair(self):
        # solta o nome já: quem abrir de novo agora espera este terminar em vez de falar com ele
        if self.jan: self.jan.set_visible(False)
        self.get_dbus_connection().call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReleaseName",
                                             GLib.Variant("(s)", (ID,)), None, 0, -1, None)
        self.monitores.encerrar(); self.atalhos.encerrar()
        self.captura.parar()
        for x in (self.fita, self.vent, self.lamp): x.encerrar()
        self.quit()
        return False

    def conferir_captura(self, escolher=False):
        f = self.cfg["fita"]
        quer = f["ligada"] and f["modo"] == "tela"
        if not quer: self.captura.parar() if self.captura.estado != "parada" else None
        elif escolher or self.captura.estado in ("parada", "negada"): self.captura.iniciar(escolher)

    def escolher_tela(self):
        """Abre o seletor de tela do sistema e já passa a seguir a escolhida."""
        self.fita.definir(ligada=True, modo="tela"); self.conferir_captura(True)

    def mudar_fita(self, **k): self.fita.definir(**k); self.conferir_captura()

    def mudou(self):
        """Vem de qualquer thread; junta avisos seguidos numa atualização só."""
        if not self._agendado: self._agendado = True; GLib.idle_add(self._atualizar)

    def _atualizar(self):
        self._agendado = False
        if self.jan: self.jan.atualizar()
        return False

    # ------------------------------------------------------------ comandos
    def do_command_line(self, cl):
        args = cl.get_arguments()[1:]
        try:
            saida = self.executar(args)
            if saida: cl.print_literal(saida + "\n")
            return 0
        except (ValueError, IndexError, KeyError) as e:
            cl.printerr_literal(f"{e if isinstance(e, ValueError) else 'faltou um valor'}\n\n{AJUDA}\n")
            return 1

    def executar(self, a):
        if not a: self.abrir(); return
        q, r = a[0], a[1:]
        if q == "--fundo": return
        if q in ("ajuda", "--help", "-h"): return AJUDA
        if q == "status": return self.status()
        if q == "sair": GLib.idle_add(self.sair); return
        if q == "fita":
            c = r[0]
            if c in ("ligar", "desligar"): self.mudar_fita(ligada=c == "ligar")
            elif c == "alternar": self.mudar_fita(ligada=not self.cfg["fita"]["ligada"])
            elif c == "monitores": {"": self.monitores.alternar, "apagar": self.monitores.apagar, "acender": self.monitores.acender}[r[1] if r[1:] else ""]()
            elif c == "tela": self.mudar_fita(ligada=True, modo="tela")
            elif c == "cor" and not r[1:]: self.mudar_fita(ligada=True, modo="cor")
            elif c == "cor":
                self.mudar_fita(ligada=True, modo="cor", cor=ler_cor(r[1]))
            elif c == "brilho": self.mudar_fita(brilho=max(5, round(passo(r[1], self.cfg["fita"]["brilho"] / 2.55, 0) * 2.55)))
            elif c == "temp":
                t = self.cfg["fita"]["temperatura"]
                if r[1] in ("quente", "fria"): t += 10 if r[1] == "fria" else -10
                elif re.fullmatch(r"-?\d+", r[1]) and abs(int(r[1])) <= 100: t = int(r[1])
                else: raise ValueError("use quente, fria ou um número de -100 a 100")
                self.fita.definir(temperatura=max(-100, min(100, t)))
            elif c in ("saturacao", "gama"):
                v, minimo = self.cfg["fita"][c], 0 if c == "saturacao" else .1
                if r[1] in ("mais", "menos"): v += .1 if r[1] == "mais" else -.1
                elif re.fullmatch(r"\d+([.,]\d+)?", r[1]): v = float(r[1].replace(",", "."))
                else: raise ValueError("use mais, menos ou um número até 3")
                self.fita.definir(**{c: round(max(minimo, min(3, v)), 1)})
            else: raise ValueError("não conheço: fita " + c)
        elif q == "ventilador":
            c = r[0]
            if c in ("0", "1", "2", "3"): self.vent.velocidade(int(c))
            elif c == "desligar": self.vent.velocidade(0)
            elif c == "alternar": self.vent.alternar()
            elif c == "timer": self.vent.timer(numero(r[1], 1, 1440) if r[1:] else self.cfg["ventilador"]["timer"])
            elif c == "rotina":
                rot = next((x for x in self.cfg["ventilador"]["rotinas"] if x["nome"].lower() == r[1].lower()), None)
                if not rot: raise ValueError("rotinas: " + ", ".join(x["nome"] for x in self.cfg["ventilador"]["rotinas"]))
                self.vent.rodar_rotina(rot)
            elif c in ("soltar", "pegar"): self.vent.soltar(c == "soltar")
            else: raise ValueError("não conheço: ventilador " + c)
        elif q in ("lampada", "lâmpada"):
            c = r[0]
            if c in ("ligar", "desligar"): self.lamp.ligar(c == "ligar")
            elif c == "alternar": self.lamp.alternar()
            elif c == "brilho": self.lamp.mudar_brilho(passo(r[1], self.lamp.brilho / 10, 1))
            elif c == "temp": self.lamp.mudar_temp(max(0, min(100, self.lamp.temp / 10 + (10 if r[1] == "fria" else -10))) if r[1] in ("quente", "fria") else numero(r[1], 0, 100))
            elif c == "branca" or c == "cor" and r[1] == "branca": self.lamp.branca()
            elif c == "cor": self.lamp.mudar_cor(ler_cor(r[1]))
            elif c == "saturacao": self.lamp.mudar_sat(passo(r[1], self.lamp.hsv[1] / 10, 0))
            else: raise ValueError("não conheço: lampada " + c)
        else: raise ValueError("não conheço: " + q)

    def txt_fita(self):
        f = self.cfg["fita"]
        if not self.fita.conectada: return self.fita.erro
        if not f["ligada"]: return "Desligada"
        if self.monitores.apagados and f["segue_monitor"]: return "Apagada com os monitores"
        if f["modo"] == "cor": return "Cor fixa"
        return {"ativa": "Seguindo a tela", "pedindo": "Escolha a tela na janela do sistema", "negada": "Sem permissão para ver a tela"}.get(self.captura.estado, "Parada")

    def txt_vent(self):
        v = self.vent
        if not v.conectado: return v.erro
        t = f"Velocidade {v.vel}" if v.vel else "Desligado"
        if v.fim_em and v.vel:
            m = max(0, math.ceil((v.fim_em - time.time()) / 60))
            t = f"{v.rotina or t} · acaba em " + (f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min")
        return t

    def txt_lamp(self):
        l = self.lamp
        return l.erro if not l.conectada else f"Ligada · {l.brilho // 10}%" if l.ligada else "Desligada"

    def status(self): return f"Fita: {self.txt_fita()}\nVentilador: {self.txt_vent()}\nLâmpada: {self.txt_lamp()}"

    def abrir(self):
        if not self.jan: self.jan = Janela(self)
        self.jan.atualizar(); self.jan.present()
