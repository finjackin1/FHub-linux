"""Fita Robobloq (USB HID 1a86:fe07) por /dev/hidraw. Porte de AmbiSync/Fita.cs e do laço de Programa.cs."""
import glob, os, select, threading, time
from .ambi import Cores

LIMITE = 65  # 200 LEDs já travou a controladora por horas: não aumente
_sessao = 0


def _s():
    global _sessao
    _sessao = _sessao % 255 + 1
    return _sessao


def _soma(b): return bytes(b) + bytes([sum(b) & 0xFF])
def _rb(acao, *carga): return _soma([0x52, 0x42, 6 + len(carga), _s(), acao, *carga])
def p_info(): return _rb(0x82)
def p_brilho(v): return _rb(0x87, max(5, min(255, int(v))))
def p_desligar(): return _rb(0x97)


def p_cores(c):
    if len(c) > LIMITE: raise ValueError(f"{len(c)} LEDs passa do limite seguro de {LIMITE}")
    tam = 7 + len(c) * 5
    d = [0x53, 0x43, tam >> 8, tam & 0xFF, _s(), 0x80]
    for i, (r, g, b) in enumerate(c, 1): d += (i, r, g, b, i)
    return _soma(d)


def achar():
    """O hidraw da interface 0 (a 1 é um teclado falso)."""
    for h in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        real = os.path.realpath(h + "/device")
        if "1A86:FE07" in real and ":1.0/" in real: return "/dev/" + os.path.basename(h)


class Dispositivo:
    def __init__(self, caminho): self.fd = os.open(caminho, os.O_RDWR | os.O_NONBLOCK)
    def fechar(self): os.close(self.fd)

    def enviar(self, pacote):
        for i in range(0, len(pacote), 64):
            if i: time.sleep(0.0005)  # o CH55x trava se chegarem colados
            os.write(self.fd, b"\0" + pacote[i:i + 64].ljust(64, b"\0"))

    def perguntar(self, pacote):
        while select.select([self.fd], [], [], 0)[0]: os.read(self.fd, 64)
        self.enviar(pacote)
        if not select.select([self.fd], [], [], 0.7)[0]: return None
        d = os.read(self.fd, 64)
        return d if d[:2] == b"RB" else None


def tela_apagada():
    """Todos os monitores ligados na placa estão em DPMS off."""
    estados = []
    for p in glob.glob("/sys/class/drm/card*-*/dpms"):
        try:
            if open(os.path.dirname(p) + "/enabled").read().strip() == "enabled": estados.append(open(p).read().strip())
        except OSError: pass
    return bool(estados) and all(e == "Off" for e in estados)


class Fita:
    FPS = 30

    def __init__(self, cfg, captura, mudou, log):
        self.cfg, self.c, self.captura, self.mudou, self.log = cfg, cfg["fita"], captura, mudou, log
        self.conectada, self.erro, self.ultimas = False, "Procurando a fita no USB", []
        self._brilho, self._fim, self.pelo_cabo = True, threading.Event(), lambda: False
        self._t = threading.Thread(target=self._rodar, name="fita", daemon=True)

    def iniciar(self): self._t.start()
    def encerrar(self): self._fim.set(); self.captura.novo.set(); self._t.join(3)

    def definir(self, **k):
        self.c.update(k)
        if "brilho" in k: self._brilho = True
        self.captura.novo.set(); self.cfg.gravar(); self.mudou()

    def _estado(self, conectada, erro=""):
        if (conectada, erro) != (self.conectada, self.erro):
            self.conectada, self.erro = conectada, erro
            self.log("fita: " + (erro or "conectada")); self.mudou()

    def _rodar(self):
        disp, cores, apagada, envio, prox_dpms, dpms = None, Cores(self.c), False, 0, 0, False
        while not self._fim.is_set():
            t0 = time.monotonic(); self.captura.novo.clear()
            try:
                if disp is None:
                    caminho = achar()
                    if not caminho: self._estado(False, "Fita não encontrada no USB"); self._fim.wait(3); continue
                    disp = Dispositivo(caminho)
                    if disp.perguntar(p_info()) is None: self.log("fita: não respondeu ao pedido de informação")
                    self._brilho, apagada = True, False
                    self._estado(True)
                if self._brilho:
                    self._brilho = False
                    # logo depois de abrir, a fita às vezes perde o 1º pacote
                    if disp.perguntar(p_brilho(self.c["brilho"])) is None: disp.perguntar(p_brilho(self.c["brilho"]))
                if t0 >= prox_dpms: prox_dpms, dpms = t0 + 1, tela_apagada()
                novas = None
                if self.c["ligada"] and not (self.c["segue_monitor"] and (dpms or self.pelo_cabo())):
                    novas = cores.fixa(self.c["cor"]) if self.c["modo"] == "cor" else cores.quadro(self.captura.quadro)
                if novas:
                    # tela parada: só um sinal a cada 500 ms para a fita não achar que o PC sumiu
                    if novas != self.ultimas or apagada or t0 - envio >= .5: disp.enviar(p_cores(novas)); envio = t0
                    self.ultimas, apagada = novas, False
                elif not apagada:
                    disp.perguntar(p_desligar()); self.ultimas, apagada = [], True
                self._fim.wait(max(.001, 1 / self.FPS - (time.monotonic() - t0)))
                # cor já assentada: dorme até vir imagem nova ou um ajuste (no máximo 0,1 s, para os sinais da fita e do monitor)
                if not novas or cores.assentada: self.captura.novo.wait(max(.001, .1 - (time.monotonic() - t0)))
            except PermissionError:
                self._estado(False, "Sem permissão no USB (rode instalar.sh)"); self._fim.wait(3)
            except OSError as e:
                self.log(f"fita: caiu ({e})")
                if disp: disp.fechar(); disp = None
                self._estado(False, "A fita caiu; reconectando"); self._fim.wait(3)
        if disp:
            try: disp.perguntar(p_desligar())
            except OSError: pass
            disp.fechar()
