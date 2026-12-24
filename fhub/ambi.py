"""Ambilight: captura da tela pelo portal do Wayland + PipeWire, e a cadeia de cor de AmbiSync/Sincronia.cs."""
import time
import os
import gi
gi.require_version("Gst", "1.0"); gi.require_version("GstApp", "1.0")
from gi.repository import Gio, GLib, Gst, GstApp  # noqa: F401  (GstApp dá o try_pull_sample)

L, A = 96, 54  # o GStreamer entrega a tela já reduzida
PASSO = L * 3
# Leve: o compositor manda só 30 quadros por segundo (o que a fita usa) e a cor só é convertida no fim, com a imagem já pequena.
# Não pôr outro tamanho no meio do caminho: ele chega ao compositor, que então manda só um pedaço da tela.
REDUZIR = (f"video/x-raw,max-framerate=30/1 ! videoscale method=bilinear2 add-borders=false ! video/x-raw,width={L},height={A},pixel-aspect-ratio=1/1 ! "
           "videoconvert ! video/x-raw,format=BGR")
LIN = [255 * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4) for x in (i / 255 for i in range(256))]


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

    def fixa(self, cor):
        self._ultimo = None
        n = self.c["direita"] + self.c["topo"] + self.c["esquerda"]
        return [self._led(*(int(cor[i:i + 2], 16) for i in (1, 3, 5)))] * n

    def quadro(self, buf):
        """Cores prontas, do LED 1 (embaixo à direita) em diante. None = ainda sem imagem."""
        if buf is None: return None
        chave = tuple(self.c[k] for k in ("saturacao", "gama", "temperatura", "suavizacao", "corte_escuro", "peso_borda"))
        if buf is self._ultimo and chave == self._chave and self._assentada: return self._saida
        if buf is not self._ultimo: self._bruto = self._extrair(buf)
        self._ultimo, self._chave = buf, chave
        s = self._processar(self._bruto)
        self._assentada, self._saida = s == self._saida, s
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
                mapa.append([(o, p / soma) for o, p in pts])
            self._mapas[chave] = mapa
        return self._mapas[chave]

    def _extrair(self, buf):
        lin, saida = LIN, []
        for pts in self._mapa(barras(buf)):
            r = g = b = 0.
            for o, p in pts:
                b += lin[buf[o]] * p; g += lin[buf[o + 1]] * p; r += lin[buf[o + 2]] * p
            saida.append((_srgb(r), _srgb(g), _srgb(b)))
        return saida

    def _processar(self, c):
        # suavização adaptativa: mudança pequena filtra, troca de verdade passa direto
        if self._ant is None or len(self._ant) != len(c): self._ant = [list(x) for x in c]
        lento = 2 / (max(1, self.c["suavizacao"]) + 1)
        for novo, ant in zip(c, self._ant):
            dist = max(abs(novo[k] - ant[k]) for k in range(3))
            a = lento + (1 - lento) * max(0., min(1., (dist - 12) / 58))
            for k in range(3): ant[k] += a * (novo[k] - ant[k])
        corte = 255 * self.c["corte_escuro"] / 100
        return [(0, 0, 0) if max(x) < corte else self._cor(*x) for x in self._ant]

    def _cor(self, r, g, b):
        gama, sat = self.c["gama"], self.c["saturacao"]
        r, g, b = (255 * max(0., min(1., v / 255)) ** gama for v in (r, g, b))
        luz = .299 * r + .587 * g + .114 * b
        t = sat
        for v in (r, g, b):  # satura sem estourar o matiz
            d = v - luz
            if d > 1e-9: t = min(t, (255 - luz) / d)
            elif d < -1e-9: t = min(t, -luz / d)
        return self._led(*(luz + (v - luz) * max(0., t) for v in (r, g, b)))

    def _led(self, r, g, b):
        """Temperatura (-100 quente a 100 fria), curva do LED (2,2) e teto de corrente (R+G+B ≤ 255)."""
        t = self.c["temperatura"] / 100
        if t < 0: g *= 1 + .2 * t; b *= 1 + .55 * t
        elif t > 0: r *= 1 - .45 * t; g *= 1 - .12 * t
        v = [255 * max(0., min(1., x / 255)) ** 2.2 for x in (r, g, b)]
        f = min(1., 255 / sum(v)) if sum(v) else 1.
        return tuple(int(x * f) for x in v)


class Captura:
    """Pede a tela ao portal (a pessoa escolhe uma vez; o token evita perguntar de novo) e guarda o último quadro em .quadro."""
    NOME, CAM, IFACE = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.ScreenCast"

    def __init__(self, cfg, mudou, log):
        Gst.init(None)
        self.cfg, self.mudou, self.log = cfg, mudou, log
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
        v, fds = self.bus.call_with_unix_fd_list_sync(self.NOME, self.CAM, self.IFACE, "OpenPipeWireRemote",
                                                     GLib.Variant("(oa{sv})", (self._sessao, {})), GLib.VariantType("(h)"), 0, -1, None, None)
        fd = fds.get(v.unpack()[0])
        self._pipe = Gst.parse_launch(
            f"pipewiresrc fd={fd} path={no} do-timestamp=true ! {REDUZIR} ! "
            "appsink name=s emit-signals=true max-buffers=1 drop=true sync=false")
        self._pipe.get_by_name("s").connect("new-sample", self._amostra)
        bus = self._pipe.get_bus(); bus.add_signal_watch()
        def erro(_b, m): self.log("captura: " + m.parse_error()[0].message); self._caiu()
        bus.connect("message::error", erro)
        self._pipe.set_state(Gst.State.PLAYING)
        self._falhas = 0
        self._ir("ativa")

    def _amostra(self, s):
        b = s.emit("pull-sample").get_buffer()
        d = b.extract_dup(0, b.get_size())
        if len(d) == PASSO * A and self._pipe and d != self.quadro: self.quadro = d  # igual ao anterior: a fita não precisa recalcular
        return Gst.FlowReturn.OK
