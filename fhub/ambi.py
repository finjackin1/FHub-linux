"""Ambilight: captura da tela pelo portal do Wayland + PipeWire, e a cadeia de cor de AmbiSync/Sincronia.cs."""
import ctypes
import os
import threading
import time
import gi
gi.require_version("Gst", "1.0"); gi.require_version("GstApp", "1.0")
from gi.repository import Gio, GLib, Gst, GstApp  # noqa: F401  (GstApp dá o try_pull_sample)

L, A = 96, 54  # o GStreamer entrega a tela já reduzida
PASSO = L * 3
# Leve: o compositor manda só 30 quadros por segundo (o que a fita usa) e a cor só é convertida no fim, com a imagem já pequena.
# Não pôr outro tamanho no meio do caminho: ele chega ao compositor, que então manda só um pedaço da tela.
REDUZIR = (f"video/x-raw,max-framerate=30/1 ! videoscale method=bilinear2 add-borders=false ! video/x-raw,width={L},height={A},pixel-aspect-ratio=1/1 ! "
           "videoconvert ! video/x-raw,format=BGR")
# O mesmo na placa de vídeo: a tela nem passa pela memória, só a imagem de 96x54 desce. O filtro é o do bilinear2 (triângulo de 2 casas).
# Se a placa ou o portal não aceitarem, a captura volta sozinha para o caminho de cima.
REDUZIR_PLACA = (f"video/x-raw(memory:DMABuf),format=DMA_DRM,drm-format=(string){{%s}},max-framerate=30/1 ! glupload ! glshader name=g ! "
                 f"video/x-raw(memory:GLMemory),width={L},height={A},pixel-aspect-ratio=1/1 ! gldownload ! videoconvert ! video/x-raw,format=BGR")
FILTRO = """#version 100
#ifdef GL_ES
precision highp float;
#endif
varying vec2 v_texcoord; uniform sampler2D tex;
void main() {
  vec3 s = vec3(0.); float t = 0.; vec2 c = vec2(1./%d., 1./%d.);
  for (int y = 0; y < 20; y++) for (int x = 0; x < 20; x++) {
    vec2 d = (vec2(float(x), float(y)) + .5) / 10. - 1.;
    float p = (1. - abs(d.x)) * (1. - abs(d.y));
    s += texture2D(tex, clamp(v_texcoord + c * d, 0., 1.)).rgb * p; t += p;
  }
  gl_FragColor = vec4(s / t, 1.);
}""" % (L, A)
INTERVALO = 1 / 30
LIN = [255 * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4) for x in (i / 255 for i in range(256))]


def _serve(m):
    """O GStreamer 1.28 só abre imagem de um plano: ficam de fora as comprimidas da AMD (DCC) e da Intel (CCS)."""
    marca, resto = m >> 56, m & (1 << 56) - 1
    if marca == 2: return not m >> 13 & 1
    if marca == 1: return resto in (1, 2, 3, 9)  # X, Y, Yf e 4
    return m != (1 << 56) - 1  # "não sei qual é"


def formatos():
    """O que esta placa sabe abrir direto, de qualquer marca, perguntado ao driver (EGL). Vazio = fica no processador."""
    try:
        egl = ctypes.CDLL("libEGL.so.1"); P, I, U64 = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint64
        egl.eglGetProcAddress.restype = P; egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]
        def funcao(nome, volta, *args):
            f = egl.eglGetProcAddress(nome)
            if not f: raise OSError(nome.decode())
            return ctypes.CFUNCTYPE(volta, *args)(f)
        tela = funcao(b"eglGetPlatformDisplayEXT", P, I, P, P)(0x31DD, None, None)  # sem janela (surfaceless), como o GStreamer
        egl.eglInitialize.argtypes = [P, P, P]
        if not tela or not egl.eglInitialize(tela, None, None): return ""
        # sem eglTerminate: a tela é a mesma que o GStreamer usa
        pergunta = funcao(b"eglQueryDmaBufModifiersEXT", I, P, I, I, P, P, P)
        sai = []
        for cod in ("AR24", "AB24", "XR24", "XB24"):
            n, mods, fora = I(), (U64 * 256)(), (I * 256)()
            if pergunta(tela, int.from_bytes(cod.encode(), "little"), 256, mods, fora, ctypes.byref(n)):
                sai += [(m, cod) for m, f in zip(mods[:n.value], fora) if not f and _serve(m)]
        # só o linear (0) = PC sem placa de verdade (vídeo simulado no processador): o outro caminho é mais leve
        return ",".join(f"{c}:0x{m:016x}" for m, c in sai if m)
    except (OSError, AttributeError): return ""


def _srgb(l):
    y = max(0., min(1., l / 255))
    return 255 * (y * 12.92 if y <= .0031308 else 1.055 * y ** (1 / 2.4) - .055)


def _faixas(ini, fim, n):
    tot = fim - ini
    return [(ini + i * tot // n, max(ini + i * tot // n + 1, ini + (i + 1) * tot // n)) for i in range(n)]


def barras(b):
    """Tarja preta (letterbox): devolve a área útil."""
    def linha(y): return max(b[y * PASSO:(y + 1) * PASSO]) <= 18
    def coluna(x, y0, y1): return max(max(b[y0 * PASSO + x * 3 + k:y1 * PASSO:PASSO]) for k in range(3)) <= 18
    t, f, e, d = 0, A, 0, L
    while t < A // 3 and linha(t): t += 1
    if t >= A // 3: return 0, 0, L, A  # tela toda escura: não é tarja
    while f > A * 2 // 3 and linha(f - 1): f -= 1
    while e < L // 3 and coluna(e, t, f): e += 1
    if e >= L // 3: return 0, 0, L, A
    while d > L * 2 // 3 and coluna(d - 1, t, f): d -= 1
    return e, t, d, f


class Cores:
    def __init__(self, c):
        self.c, self._mapas, self._ant, self._ultimo, self._saida, self._chave = c, {}, None, None, None, None
        self.assentada = False

    def fixa(self, cor):
        self._ultimo, self.assentada = None, True
        n = self.c["direita"] + self.c["topo"] + self.c["esquerda"]
        return [self._led(*(int(cor[i:i + 2], 16) for i in (1, 3, 5)))] * n

    def quadro(self, buf):
        """Cores prontas, do LED 1 (embaixo à direita) em diante. None = ainda sem imagem."""
        if buf is None: self.assentada = True; return None
        chave = tuple(self.c[k] for k in ("saturacao", "gama", "temperatura", "suavizacao", "corte_escuro", "peso_borda"))
        if buf is self._ultimo and chave == self._chave and self.assentada: return self._saida
        if buf is not self._ultimo: self._bruto = self._extrair(buf)
        self._ultimo, self._chave = buf, chave
        s = self._processar(self._bruto)
        self.assentada, self._saida = s == self._saida, s
        return s

    def _mapa(self, area):
        chave = (area, self.c["direita"], self.c["topo"], self.c["esquerda"], self.c["peso_borda"])
        if chave not in self._mapas:
            if len(self._mapas) > 20: self._mapas.clear()
            x0, y0, x1, y1 = area
            px, py = max(1, (x1 - x0) // 10), max(1, (y1 - y0) // 10)
            reg = [(x1 - px, a, x1, b, "d") for a, b in reversed(_faixas(y0, y1, self.c["direita"]))]
            reg += [(a, y0, b, y0 + py, "t") for a, b in reversed(_faixas(x0, x1, self.c["topo"]))]
            reg += [(x0, a, x0 + px, b, "e") for a, b in _faixas(y0, y1, self.c["esquerda"])]
            mapa = []
            for xa, ya, xb, yb, lado in reg:
                n = py if lado == "t" else px
                pts = []
                for y in range(ya, yb):
                    for x in range(xa, xb):
                        k = x - xa if lado == "d" else xb - 1 - x if lado == "e" else yb - 1 - y
                        pts.append((y * PASSO + x * 3, ((k + .5) / n) ** self.c["peso_borda"]))
                soma = sum(p for _, p in pts)
                mapa.append([(o, o + 1, o + 2, p / soma) for o, p in pts])
            self._mapas[chave] = mapa
        return self._mapas[chave]

    def _extrair(self, buf):
        lin, saida = LIN, []
        for pts in self._mapa(barras(buf)):
            r = g = b = 0.
            for i, j, k, p in pts:
                b += lin[buf[i]] * p; g += lin[buf[j]] * p; r += lin[buf[k]] * p
            saida.append((_srgb(r), _srgb(g), _srgb(b)))
        return saida

    def _processar(self, c):
        # suavização adaptativa: mudança pequena filtra, troca de verdade passa direto
        if self._ant is None or len(self._ant) != len(c): self._ant = [list(x) for x in c]
        lento = 2 / (max(1, self.c["suavizacao"]) + 1)
        resto, corte = 1 - lento, 255 * self.c["corte_escuro"] / 100
        cor, saida = self._cor, []
        for (r, g, b), ant in zip(c, self._ant):  # contas soltas de propósito: roda 65 vezes por quadro
            x, y, z = ant
            dr, dg, db = r - x, g - y, b - z
            dist = max(dr, -dr, dg, -dg, db, -db)
            a = lento if dist <= 12 else lento + resto * 1. if dist >= 70 else lento + resto * ((dist - 12) / 58)
            x += a * dr; y += a * dg; z += a * db
            ant[0], ant[1], ant[2] = x, y, z
            saida.append((0, 0, 0) if x < corte and y < corte and z < corte else cor(x, y, z))
        return saida

    def _cor(self, r, g, b):
        gama, t = self.c["gama"], self.c["saturacao"]
        r = 255 * (r / 255 if r < 255 else 1.) ** gama if r > 0 else 0.
        g = 255 * (g / 255 if g < 255 else 1.) ** gama if g > 0 else 0.
        b = 255 * (b / 255 if b < 255 else 1.) ** gama if b > 0 else 0.
        luz = .299 * r + .587 * g + .114 * b
        # satura sem estourar o matiz: só a cor mais longe da luz, de cada lado, limita
        d = max(r, g, b) - luz
        if d > 1e-9: t = min(t, (255 - luz) / d)
        d = min(r, g, b) - luz
        if d < -1e-9: t = min(t, -luz / d)
        if t < 0: t = 0.
        return self._led(luz + (r - luz) * t, luz + (g - luz) * t, luz + (b - luz) * t)

    def _led(self, r, g, b):
        """Temperatura (-100 quente a 100 fria), curva do LED (2,2) e teto de corrente (R+G+B ≤ 255)."""
        t = self.c["temperatura"] / 100
        if t < 0: g *= 1 + .2 * t; b *= 1 + .55 * t
        elif t > 0: r *= 1 - .45 * t; g *= 1 - .12 * t
        r = 255 * (r / 255 if r < 255 else 1.) ** 2.2 if r > 0 else 0.
        g = 255 * (g / 255 if g < 255 else 1.) ** 2.2 if g > 0 else 0.
        b = 255 * (b / 255 if b < 255 else 1.) ** 2.2 if b > 0 else 0.
        soma = r + g + b
        f = 255 / soma if soma > 255 else 1.
        return int(r * f), int(g * f), int(b * f)


class Captura:
    """Pede a tela ao portal (a pessoa escolhe uma vez; o token evita perguntar de novo) e guarda o último quadro em .quadro."""
    NOME, CAM, IFACE = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.ScreenCast"

    def __init__(self, cfg, mudou, log):
        # EGL sem janela: é o modo em que o GStreamer recebe a tela direto da placa
        os.environ.setdefault("GST_GL_PLATFORM", "egl"); os.environ.setdefault("GST_GL_WINDOW", "surfaceless")
        os.environ.setdefault("GST_GL_API", "opengl3 gles2")  # placa antiga, sem OpenGL 3: usa o GLES, que também aceita o FILTRO
        Gst.init(None)
        self.cfg, self.mudou, self.log = cfg, mudou, log
        self._placa = None  # os formatos da placa; None = ainda não perguntou, vazio = processador
        self.novo = threading.Event()  # chegou imagem diferente: acorda a fita
        self.quadro, self.estado, self._pipe, self._sessao, self._n, self._falhas, self._voltou = None, "parada", None, None, 0, 0, -1e9
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def _ir(self, estado):
        if estado != self.estado: self.estado = estado; self.log("captura: " + estado); self.mudou()

    def iniciar(self, escolher=False):
        self.parar()
        if escolher: self.cfg["fita"]["token_tela"] = ""
        self._ir("pedindo")
        self._pedir("CreateSession", "(a{sv})", lambda o: (o,), {"session_handle_token": GLib.Variant("s", f"fhub{os.getpid()}_{self._n}")}, self._criada)

    def parar(self):
        if self._pipe: self._pipe.set_state(Gst.State.NULL); self._pipe = None
        if self._sessao:
            self.bus.call(self.NOME, self._sessao, "org.freedesktop.portal.Session", "Close", None, None, 0, -1, None, None)
            self._sessao = None
        self.quadro = None
        self._ir("parada")

    def _pedir(self, metodo, tipo, args, opcoes, feito):
        self._n += 1
        token = f"fhub{os.getpid()}_r{self._n}"
        cam = f"/org/freedesktop/portal/desktop/request/{self.bus.get_unique_name()[1:].replace('.', '_')}/{token}"
        def resposta(_b, _s, _c, _i, _sig, params):
            self.bus.signal_unsubscribe(sid)
            cod, res = params.unpack()
            if cod: 
                self.log(f"captura: {metodo} recusado ({cod})"); self._ir("negada")
                if cod == 2: self._de_novo()  # 1 = a pessoa cancelou; 2 = o portal falhou
            else: feito(res)
        sid = self.bus.signal_subscribe(self.NOME, "org.freedesktop.portal.Request", "Response", cam, None, 0, resposta)
        def enviado(b, r):
            try: b.call_finish(r)
            except GLib.Error as e: self.bus.signal_unsubscribe(sid); self.log(f"captura: {metodo}: {e.message}"); self._ir("negada"); self._de_novo()
        self.bus.call(self.NOME, self.CAM, self.IFACE, metodo, GLib.Variant(tipo, args({"handle_token": GLib.Variant("s", token), **opcoes})), None, 0, -1, None, enviado)

    def _de_novo(self):
        """O portal deu erro (não foi a pessoa que recusou): no login ele pode ainda estar subindo."""
        self._falhas += 1
        if self._falhas <= 6: GLib.timeout_add_seconds(5, lambda: self.iniciar() if self.estado == "negada" else None)

    def _caiu(self):
        """O KDE fecha a captura quando o monitor some (PC dormiu, cabo): volta sozinho com o token.
        Caiu de novo em menos de 20 s: foi a pessoa que parou pelo ícone do KDE; fica parado."""
        self.parar(); self._ir("negada")
        if time.monotonic() - self._voltou < 20: return
        self._voltou = time.monotonic() + 3
        GLib.timeout_add_seconds(3, lambda: self.iniciar() if self.estado == "negada" else None)

    def _criada(self, r):
        self._sessao = r["session_handle"]
        def fechada(*_):
            self.bus.signal_unsubscribe(sid)
            if self._sessao == s: self._sessao = None; self._caiu()
        s = self._sessao
        sid = self.bus.signal_subscribe(self.NOME, "org.freedesktop.portal.Session", "Closed", s, None, 0, fechada)
        o = {"types": GLib.Variant("u", 1), "multiple": GLib.Variant("b", False), "persist_mode": GLib.Variant("u", 2)}
        if self.cfg["fita"]["token_tela"]: o["restore_token"] = GLib.Variant("s", self.cfg["fita"]["token_tela"])
        self._pedir("SelectSources", "(oa{sv})", lambda x: (s, x), o, lambda _r: self._pedir("Start", "(osa{sv})", lambda x: (s, "", x), {}, self._comecou))

    def _comecou(self, r):
        if r.get("restore_token"): self.cfg["fita"]["token_tela"] = r["restore_token"]; self.cfg.gravar()
        no = r["streams"][0][0]
        if self._placa is None:
            self._placa = formatos() if all(Gst.ElementFactory.find(x) for x in ("glupload", "glshader", "gldownload")) else ""
        v, fds = self.bus.call_with_unix_fd_list_sync(self.NOME, self.CAM, self.IFACE, "OpenPipeWireRemote",
                                                     GLib.Variant("(oa{sv})", (self._sessao, {})), GLib.VariantType("(h)"), 0, -1, None, None)
        fd = fds.get(v.unpack()[0])
        self._pipe = Gst.parse_launch(
            f"pipewiresrc name=o fd={fd} path={no} do-timestamp=true max-buffers=2 ! {REDUZIR_PLACA % self._placa if self._placa else REDUZIR} ! "
            "appsink name=s emit-signals=true max-buffers=1 drop=true sync=false")
        if self._placa: self._pipe.get_by_name("g").set_property("fragment", FILTRO)
        self._pipe.get_by_name("s").connect("new-sample", self._amostra)
        # O portal do COSMIC ignora o max-framerate e copia a tela na taxa do monitor (144/s). Segurar a imagem aqui o deixa sem
        # lugar livre, e ele só copia de novo quando ela volta. No KDE, que já respeita os 30/s, quase não há espera.
        prox = [0.]
        def segurar(_pad, _info):
            agora = time.monotonic()
            if prox[0] > agora: time.sleep(min(INTERVALO, prox[0] - agora))
            prox[0] = max(agora, prox[0]) + INTERVALO
            return Gst.PadProbeReturn.OK
        self._pipe.get_by_name("o").get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, segurar)
        bus = self._pipe.get_bus(); bus.add_signal_watch()
        pipe, placa = self._pipe, self._placa
        def sem_placa():
            self._placa = ""; self.log("captura: sem a placa de vídeo; usando o processador"); self.iniciar()
        def erro(_b, m):
            self.log("captura: " + m.parse_error()[0].message)
            if self._pipe is not pipe: return
            if placa and self.quadro is None: sem_placa()
            else: self._caiu()
        def conferir():
            if placa and self._pipe is pipe and self.quadro is None: sem_placa()
            return False
        if placa: GLib.timeout_add_seconds(5, conferir)
        bus.connect("message::error", erro)
        self._pipe.set_state(Gst.State.PLAYING)
        self._falhas = 0
        self._ir("ativa")

    def _amostra(self, s):
        b = s.emit("pull-sample").get_buffer()
        d = b.extract_dup(0, b.get_size())
        if len(d) == PASSO * A and self._pipe and d != self.quadro: self.quadro = d; self.novo.set()  # igual ao anterior: a fita não precisa recalcular
        return Gst.FlowReturn.OK
