"""Lâmpada Tuya 3.5 pela rede local. Porte de LightWireless/Tuya.cs e Lampada.cs; AES-GCM direto do libcrypto do sistema."""
import colorsys, ctypes, ctypes.util, hashlib, hmac, json, os, queue, select, socket, struct, threading, time

LIGADO, MODO, BRILHO, TEMP, COR = "20", "21", "22", "23", "24"

_c = ctypes.CDLL(ctypes.util.find_library("crypto"))
_c.EVP_CIPHER_CTX_new.restype = _c.EVP_aes_128_gcm.restype = ctypes.c_void_p
_c.EVP_CIPHER_CTX_free.argtypes = [ctypes.c_void_p]
_c.EVP_CIPHER_CTX_ctrl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
_c.EVP_CipherInit_ex.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
_c.EVP_CipherUpdate.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_int]
_c.EVP_CipherFinal_ex.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]


def _gcm(chave, iv, dados, aad, tag=None):
    """Sem tag: cifra e devolve (cifrado, tag). Com tag: decifra e devolve o texto, ou None se não confere."""
    ctx, n, out = _c.EVP_CIPHER_CTX_new(), ctypes.c_int(), ctypes.create_string_buffer(len(dados) + 16)
    try:
        ok = _c.EVP_CipherInit_ex(ctx, _c.EVP_aes_128_gcm(), None, chave, iv, 0 if tag else 1)  # IV de 12 bytes é o padrão
        if aad: ok &= _c.EVP_CipherUpdate(ctx, None, ctypes.byref(n), aad, len(aad))
        ok &= _c.EVP_CipherUpdate(ctx, out, ctypes.byref(n), dados, len(dados))
        if tag: ok &= _c.EVP_CIPHER_CTX_ctrl(ctx, 0x11, 16, ctypes.create_string_buffer(tag, 16))
        fim = _c.EVP_CipherFinal_ex(ctx, ctypes.create_string_buffer(16), ctypes.byref(n))
        if ok != 1: raise RuntimeError("AES-GCM falhou")
        if tag: return out.raw[:len(dados)] if fim == 1 else None
        t = ctypes.create_string_buffer(16)
        _c.EVP_CIPHER_CTX_ctrl(ctx, 0x10, 16, t)
        return out.raw[:len(dados)], t.raw
    finally: _c.EVP_CIPHER_CTX_free(ctx)


def empacotar(seq, cmd, dados, chave):
    cab = struct.pack(">HIII", 0, seq, cmd, 12 + len(dados) + 16)
    iv = os.urandom(12)
    ct, tag = _gcm(chave, iv, dados, cab)
    return b"\0\0\x66\x99" + cab + iv + ct + tag + b"\0\0\x99\x66"


def abrir(q, chave):
    """Quadro 0x6699 inteiro → (cmd, dados ainda com o código de retorno)."""
    cmd, tam = struct.unpack(">II", q[10:18])
    if len(q) < 22 + tam or tam < 28: return None
    pt = _gcm(chave, q[18:30], q[30:18 + tam - 16], q[4:18], q[18 + tam - 16:18 + tam])
    return None if pt is None else (cmd, pt)


class Sessao:
    def __init__(self, ip, chave, espera):
        self.k = self.real = chave.encode()
        self.seq, self.buf = 1, b""
        self.s = socket.create_connection((ip, 6668), espera)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            local = os.urandom(16)
            self.enviar(3, local)
            m = self.receber(espera)
            if not m or m[0] != 4 or len(m[1]) < 48: raise OSError("a lâmpada não aceitou a chave")
            remoto = m[1][:16]
            if not hmac.compare_digest(hmac.digest(self.real, local, "sha256"), m[1][16:48]): raise OSError("chave da lâmpada errada")
            self.enviar(5, hmac.digest(self.real, remoto, "sha256"))
            self.k = _gcm(self.real, local[:12], bytes(a ^ b for a, b in zip(local, remoto)), b"")[0]
        except BaseException: self.s.close(); raise

    def enviar(self, cmd, dados=b"{}"):
        self.s.sendall(empacotar(self.seq, cmd, dados, self.k)); self.seq += 1

    def receber(self, espera):
        fim = time.monotonic() + espera
        while True:
            i = self.buf.find(b"\0\0\x66\x99")
            if i >= 0 and len(self.buf) >= i + 18:
                total = 22 + struct.unpack(">I", self.buf[i + 14:i + 18])[0]
                if total > 100_000: self.buf = b""; continue
                if len(self.buf) >= i + total:
                    q, self.buf = self.buf[i:i + total], self.buf[i + total:]
                    m = abrir(q, self.k)
                    if m: return m[0], m[1][4:]
                    continue
            resta = fim - time.monotonic()
            if resta < 0 or not select.select([self.s], [], [], resta)[0]: return None
            d = self.s.recv(4096)
            if not d: raise OSError("a lâmpada fechou a conexão")
            self.buf += d

    def mandar(self, dps):
        j = json.dumps({"protocol": 5, "t": int(time.time()), "data": {"dps": dps}}, separators=(",", ":"))
        self.enviar(0x0d, b"3.5" + bytes(12) + j.encode())


def ler_dps(d):
    i = d.find(b"{")
    if i < 0: return {}
    try: j = json.loads(d[i:])
    except ValueError: return {}
    return j.get("dps") or (j.get("data") or {}).get("dps") or {}


def procurar(ident, espera=6):
    """A lâmpada se anuncia por UDP 6667; o pedido na 7000 apressa."""
    chave = hashlib.md5(b"yGAdlopoPVldABfn").digest()
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    with u:
        u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        u.bind(("", 6667)); u.settimeout(1.5)
        fim = time.monotonic() + espera
        while time.monotonic() < fim:
            try:
                u.sendto(empacotar(0, 0x25, b'{"from":"app","ip":"0.0.0.0"}', chave), ("255.255.255.255", 7000))
                d, de = u.recvfrom(4096)
            except OSError: continue
            m = abrir(d, chave) if d[:4] == b"\0\0\x66\x99" else None
            if m and ident.encode() in m[1]: return de[0]


class Lampada:
    def __init__(self, cfg, mudou, log):
        self.cfg, self.c, self.mudou, self.log = cfg, cfg["lampada"], mudou, log
        self.conectada, self.erro, self.dps = False, "Procurando a lâmpada", {}
        self._fila, self._fim = queue.Queue(), threading.Event()
        self._r, self._w = os.pipe()
        self._t = threading.Thread(target=self._rodar, name="lampada", daemon=True)

    def iniciar(self): self._t.start()
    def encerrar(self): self._fim.set(); os.write(self._w, b"x"); self._t.join(3)
    @property
    def ligada(self): return bool(self.dps.get(LIGADO))
    @property
    def brilho(self): return self.hsv[2] if self.colorida else int(self.dps.get(BRILHO, 1000))
    @property
    def tem_cor(self): return COR in self.dps
    @property
    def colorida(self): return self.dps.get(MODO) == "colour" and self.tem_cor
    @property
    def hsv(self):
        """Matiz 0-360, saturação e valor 0-1000 (a lâmpada guarda em 12 dígitos hexa)."""
        try: return tuple(int(self.dps[COR][i:i + 4], 16) for i in (0, 4, 8))
        except (KeyError, ValueError, TypeError): return 0, 1000, 1000
    @property
    def cor(self):
        h, s, _v = self.hsv
        return "#%02x%02x%02x" % tuple(round(x * 255) for x in colorsys.hsv_to_rgb(h / 360, s / 1000, 1))
    @property
    def temp(self): return int(self.dps.get(TEMP, 0))

    def definir(self, dps):
        """dps ou uma função que os calcula na hora de mandar (alternar)."""
        self._fila.put((time.monotonic(), dps)); os.write(self._w, b"x")
    def ligar(self, v): self.definir({LIGADO: bool(v)})
    def alternar(self): self.definir(lambda: {LIGADO: not self.ligada})
    def mudar_brilho(self, pct):
        n = max(10, min(1000, round(pct * 10)))
        self.definir(lambda: self._cor(v=n) if self.colorida else {LIGADO: True, MODO: "white", BRILHO: n})
    def mudar_cor(self, cor):
        h, s, _v = colorsys.rgb_to_hsv(*(int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        self.definir(lambda: self._cor(round(h * 360), round(s * 1000), self.brilho))
    def mudar_sat(self, pct): self.definir(lambda: self._cor(s=max(0, min(1000, round(pct * 10)))))
    def luz(self, brilho, temp): self.definir({LIGADO: True, MODO: "white", BRILHO: max(10, brilho * 10), TEMP: temp * 10})
    def branca(self): self.definir({LIGADO: True, MODO: "white"})
    def _cor(self, h=None, s=None, v=None):
        a = self.hsv
        h, s, v = (x if n is None else n for n, x in zip((h, s, v), a))
        return {LIGADO: True, MODO: "colour", COR: f"{h:04x}{s:04x}{max(10, v):04x}"}
    def mudar_temp(self, pct): self.definir({LIGADO: True, MODO: "white", TEMP: max(0, min(1000, round(pct * 10)))})

    def _estado(self, ok, erro=""):
        if (ok, erro) != (self.conectada, self.erro):
            self.conectada, self.erro = ok, erro
            self.log("lâmpada: " + (erro or "conectada")); self.mudou()

    def _abrir(self, ip, espera):
        try:
            s = Sessao(ip, self.c["chave"], espera)
            s.enviar(0x10)
            fim = time.monotonic() + espera
            while time.monotonic() < fim:
                m = s.receber(max(.01, fim - time.monotonic()))
                if m and (d := ler_dps(m[1])): self.dps = d; return s
            s.s.close(); self.log("lâmpada: não mandou o estado")
        except OSError as e: self.log(f"lâmpada: não abri ({e})")

    def _conectar(self):
        s = self._abrir(self.c["ip"], 3) if self.c["ip"] else None
        if s: return s
        ip = procurar(self.c["id"])
        if not ip: self._estado(False, "Lâmpada não encontrada na rede"); return None
        s = self._abrir(ip, 5)
        if s: self.c["ip"] = ip; self.cfg.gravar()
        else: self._estado(False, "A lâmpada não aceitou a conexão")
        return s

    def _rodar(self):
        s = None
        while not self._fim.is_set():
            if not self.c["id"] or len(self.c["chave"]) != 16: self._estado(False, "Sem a chave da lâmpada"); self._fim.wait(60); continue
            try:
                if s is None:
                    s = self._conectar()
                    if s is None: self._fim.wait(5); continue
                    batida, mandei = time.monotonic() + 8, 0
                    self._estado(True); self.mudou()
                pronto = select.select([s.s, self._r], [], [], max(0, batida - time.monotonic()))[0]
                if self._r in pronto: os.read(self._r, 4096)
                if self._fim.is_set(): break
                juntos = {}
                while not self._fila.empty():
                    quando, d = self._fila.get()
                    if time.monotonic() - quando < 15: d = d() if callable(d) else d; juntos.update(d); self.dps = {**self.dps, **d}
                if juntos: s.mandar(juntos); mandei = time.monotonic(); self.dps = {**self.dps, **juntos}; self.mudou()
                if s.s in pronto and (m := s.receber(.5)) and (d := ler_dps(m[1])) and time.monotonic() - mandei > 1.5:
                    self.dps = {**self.dps, **d}; self.mudou()  # mudou por fora (celular)
                if time.monotonic() >= batida: s.enviar(9); batida = time.monotonic() + 8
            except OSError as e:
                if s: s.s.close(); s = None
                self._estado(False, f"Conexão perdida; reconectando"); self.log(f"lâmpada: {e}"); self._fim.wait(1)
        if s: s.s.close()
