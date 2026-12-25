"""Atalhos globais. A lista mora no config do FHub; daqui ela vai para o KDE (KGlobalAccel, por D-Bus), o arquivo do COSMIC ou os atalhos do GNOME."""
import contextlib, fcntl, hashlib, json, os, re, shlex, subprocess
from pathlib import Path
from gi.repository import Gdk, Gio, GLib

PASTA = "com.system76.CosmicSettings.Shortcuts/v1"
ARQ = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "cosmic" / PASTA / "custom"
PADRAO = Path("/usr/share/cosmic") / PASTA / "defaults"
CMD = str(Path.home() / ".local/bin/fhub")
AMBIENTE = os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
MODS = ("Super", "Ctrl", "Alt", "AltGr", "Shift")
CORES = {"vermelho": "#ff0000", "laranja": "#ff7000", "amarelo": "#ffd000", "verde": "#00ff00", "ciano": "#00ffff", "azul": "#0000ff",
         "roxo": "#8000ff", "rosa": "#ff40a0", "branco": "#ffffff"}
MODULOS = {"fita": "Ambilight", "ventilador": "Ventilador", "lampada": "Lâmpada"}


def funcoes(cfg):
    """{módulo: [(comando, nome)]}: tudo o que um atalho pode fazer."""
    return {
        "fita": [("fita alternar", "Ligar ou desligar"), ("fita ligar", "Ligar"), ("fita desligar", "Desligar"),
                 ("fita monitores", "Apagar ou acender os monitores"),
                 ("fita tela", "Seguir a tela"), ("fita cor", "Cor fixa"),
                 ("fita brilho mais", "Brilho +"), ("fita brilho menos", "Brilho −"),
                 ("fita temp quente", "Temperatura mais quente"), ("fita temp fria", "Temperatura mais fria"),
                 ("fita saturacao mais", "Saturação +"), ("fita saturacao menos", "Saturação −"),
                 ("fita gama mais", "Gama +"), ("fita gama menos", "Gama −"), *((f"fita cor {c}", f"Cor: {c}") for c in CORES)],
        "ventilador": [("ventilador alternar", "Ligar ou desligar"), ("ventilador 1", "Velocidade 1"), ("ventilador 2", "Velocidade 2"),
                       ("ventilador 3", "Velocidade 3"), ("ventilador 0", "Desligar"), ("ventilador timer", "Iniciar o timer"),
                       *((shlex.join(["ventilador", "rotina", r["nome"]]), f"Rotina: {r['nome']}") for r in cfg["ventilador"]["rotinas"])],
        "lampada": [("lampada alternar", "Ligar ou desligar"), ("lampada ligar", "Ligar"), ("lampada desligar", "Desligar"),
                    ("lampada brilho mais", "Intensidade +"), ("lampada brilho menos", "Intensidade −"),
                    ("lampada temp quente", "Temperatura mais quente"), ("lampada temp fria", "Temperatura mais fria"),
                    ("lampada branca", "Luz branca"), ("lampada saturacao mais", "Saturação +"), ("lampada saturacao menos", "Saturação −"),
                    *((f"lampada cor {c}", f"Cor: {c}") for c in CORES)]}


def rotulo_tecla(t):
    nome = next((n for n in (t, t.capitalize(), t.upper()) if Gdk.keyval_from_name(n) != Gdk.KEY_VoidSymbol), t)
    from gi.repository import Gtk
    return Gtk.accelerator_get_label(Gdk.keyval_from_name(nome), 0)


def rotulo(a): return " + ".join([m for m in MODS if m in a["mods"]] + [rotulo_tecla(a["tecla"])])
def mesma(a, b): return set(a["mods"]) == set(b["mods"]) and a["tecla"].lower() == b["tecla"].lower()


# ---------------------------------------------------------------- KDE
QT = {"Escape": 0x01000000, "Tab": 0x01000001, "BackSpace": 0x01000003, "Return": 0x01000004, "KP_Enter": 0x21000005, "Insert": 0x01000006,
      "Delete": 0x01000007, "Pause": 0x01000008, "Print": 0x01000009, "Home": 0x01000010, "End": 0x01000011, "Left": 0x01000012,
      "Up": 0x01000013, "Right": 0x01000014, "Down": 0x01000015, "Page_Up": 0x01000016, "Prior": 0x01000016, "Page_Down": 0x01000017,
      "Next": 0x01000017, "Menu": 0x01000055, "XF86AudioLowerVolume": 0x01000070, "XF86AudioMute": 0x01000071,
      "XF86AudioRaiseVolume": 0x01000072, "XF86AudioPlay": 0x01000080, "XF86AudioStop": 0x01000081, "XF86AudioPrev": 0x01000082,
      "XF86AudioNext": 0x01000083, "XF86MonBrightnessUp": 0x010000b2, "XF86MonBrightnessDown": 0x010000b3,
      **{f"F{i}": 0x0100002f + i for i in range(1, 36)},
      **{f"dead_{n}": 0x01001250 + i for i, n in enumerate(("grave", "acute", "circumflex", "tilde", "macron", "breve", "abovedot",
                                                             "diaeresis", "abovering", "doubleacute", "caron", "cedilla"))}}
QT_MIN = {k.lower(): v for k, v in QT.items()}
QT_MODS = {"Shift": 0x02000000, "Ctrl": 0x04000000, "Alt": 0x08000000, "Super": 0x10000000}


def _qt(nome):
    if nome.lower() in QT_MIN: return QT_MIN[nome.lower()]
    u = Gdk.keyval_to_unicode(Gdk.keyval_to_upper(Gdk.keyval_from_name(nome)))
    return (u | (0x20000000 if nome.startswith("KP_") else 0)) if u else None


def codigos(a):
    """Números que o Qt usa para a combinação. Com Shift num símbolo o KWin entrega o símbolo já trocado (Ctrl+! e não Ctrl+Shift+1): valem os dois."""
    k = _qt(a["tecla"])
    if not k: return []
    if "AltGr" in a["mods"]:
        # o KWin não conta o AltGr como modificador, só entrega o símbolo que ele faz (AltGr+L = ø); se não faz nenhum, seria a tecla pura
        s = _qt(a.get("com_altgr") or "")
        if not s or s == k: return []
        mods = sum(QT_MODS[m] for m in a["mods"] if m != "AltGr")
        return [mods | s] + ([mods & ~QT_MODS["Shift"] | s] if "Shift" in a["mods"] and not chr(s if s < 0x01000000 else 65).isalpha() else [])
    mods = sum(QT_MODS[m] for m in a["mods"])
    r, com = [mods | k], a.get("com_shift")
    if "Shift" in a["mods"] and com and not chr(k & 0xffffff if k < 0x01000000 else 65).isalpha():
        s = _qt(com)
        if s: r.append(mods & ~QT_MODS["Shift"] | s)
    return r


# Enter, G, F5, setas... não fazem símbolo nenhum com AltGr e chegariam ao KDE como a tecla pura. Para as que têm atalho, e só para elas,
# uma opção de teclado do usuário faz AltGr + tecla virar F13 a F35, teclas que não existem no teclado.
SINAIS = [f"F{i}" for i in range(13, 36)]
NOMES = {9: "ESC", 22: "BKSP", 23: "TAB", 36: "RTRN", 65: "SPCE", 104: "KPEN", 110: "HOME", 111: "UP", 112: "PGUP", 113: "LEFT", 114: "RGHT", 115: "END",
         116: "DOWN", 117: "PGDN", 118: "INS", 119: "DELE", 135: "COMP", 95: "FK11", 96: "FK12", **{66 + i: f"FK{i:02}" for i in range(1, 11)},
         **{23 + i: f"AD{i:02}" for i in range(1, 11)}, **{37 + i: f"AC{i:02}" for i in range(1, 11)}, **{51 + i: f"AB{i:02}" for i in range(1, 11)}}
FORMAS = {"um": ('type[Group1]="FHUB_ALTGR", ', "NoSymbol, {0}"), "letra": ('type[Group1]="FOUR_LEVEL_SEMIALPHABETIC", ', "NoSymbol, NoSymbol, {0}, {0}"),
          "dois": ('type[Group1]="FOUR_LEVEL", ', "NoSymbol, NoSymbol, {0}, {0}"), "quatro": ("", "NoSymbol, NoSymbol, {0}, {0}")}
XKB = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "xkb"
MARCA = ("// FHub: início", "// FHub: fim")


def com_altgr(a, niveis, codigo, lista):
    """Completa um atalho com AltGr: o símbolo que a tecla faz ou, se ela não faz nenhum, um sinal só dela. niveis = {nível: nome}."""
    shift = "Shift" in a["mods"]
    niveis = {n: s for n, s in niveis.items() if s not in SINAIS}
    s = niveis.get(3 if shift else 2)
    if s and s != "nobreakspace" and _qt(s) not in (None, _qt(a["tecla"])): a["com_altgr"] = s; return
    forma = ("quatro" if max(niveis, default=0) >= 2 else "um" if set(niveis) == {0} else "dois" if codigo == 23 or niveis.get(0) == niveis.get(1) else
             "letra" if len(a["tecla"]) == 1 and a["tecla"].isalpha() else None)
    if codigo not in NOMES or not forma: return
    usados = {x["com_altgr"]: x["posicao"] for x in lista if x.get("posicao")}
    s = next((s for s, p in usados.items() if p == codigo), None) or next((s for s in SINAIS if s not in usados), None)
    if s: a.update(com_altgr=s, posicao=codigo, forma=forma)


def _escrever(p, t):
    if p.exists() and p.read_text() == t: return
    p.parent.mkdir(parents=True, exist_ok=True); tmp = p.with_name(p.name + ".fhub"); tmp.write_text(t); os.replace(tmp, p)


def teclado(lista):
    """Deixa a opção de teclado do KDE igual à lista. True se mudou."""
    teclas = {a["posicao"]: a for a in lista if a.get("posicao") and "AltGr" in a["mods"]}
    linhas = "".join(f' key <{NOMES[p]}> {{ {FORMAS[a["forma"]][0]}symbols[Group1]=[{FORMAS[a["forma"]][1].format(a["com_altgr"])}] }};\n' for p, a in sorted(teclas.items()))
    ler = lambda k: subprocess.run(["kreadconfig6", "--file", "kxkbrc", "--group", "Layout", "--key", k], capture_output=True, text=True, timeout=5).stdout.strip()
    def por(k, v): subprocess.run(["kwriteconfig6", "--notify", "--file", "kxkbrc", "--group", "Layout", "--key", k, *([v] if v else ["--delete", ""])], check=True, timeout=5)
    # o nome muda com o conteúdo: o KWin só relê o teclado quando a opção muda
    opcao = "fhub:altgr_" + hashlib.sha1(linhas.encode()).hexdigest()[:8] if teclas else None
    regras = XKB / "rules/evdev"
    velho = regras.read_text() if regras.exists() else "! include %S/evdev\n"
    velho = re.sub(re.escape(MARCA[0]) + ".*?" + re.escape(MARCA[1]) + "\n", "", velho, flags=re.S)
    bloco = "".join(f"! option = {s}\n  {opcao} = +fhub(altgr)\n\n" for s in ("symbols", "types")) if opcao else ""
    # os arquivos ficam mesmo sem uso: o KWin só enxerga a pasta se ela já existe quando ele abre
    _escrever(XKB / "types/fhub", 'partial default xkb_types "altgr" {\n virtual_modifiers LevelThree;\n type "FHUB_ALTGR" { modifiers = LevelThree; map[LevelThree] = 2; '
                                  'level_name[1] = "Base"; level_name[2] = "AltGr"; };\n};\n')
    _escrever(XKB / "symbols/fhub", 'partial xkb_symbols "altgr" {\n' + linhas + "};\n")
    _escrever(regras, velho + f"{MARCA[0]}\n{bloco}{MARCA[1]}\n")
    ligadas = ler("ResetOldOptions") == "true"   # sem isto o KDE ignora as opções
    tem = [o for o in ler("Options").split(",") if o] if ligadas else []
    quer = [o for o in tem if not o.startswith("fhub:")] + ([opcao] if opcao else [])
    if quer == tem: return False
    if quer and not ligadas: por("ResetOldOptions", "true")
    por("Options", ",".join(quer))
    if not quer: por("ResetOldOptions", None)
    return True


class KDE:
    NOME, COMP = "org.kde.kglobalaccel", "fhub"

    def __init__(self, ao_apertar, nomes, log):
        self.bus, self.log, self.nomes, self._tem = Gio.bus_get_sync(Gio.BusType.SESSION), log, nomes, set()
        for sinal in ("globalShortcutPressed", "globalShortcutRepeated"):
            self.bus.signal_subscribe(self.NOME, "org.kde.kglobalaccel.Component", sinal, None, self.COMP, 0,
                                      lambda _b, _s, _c, _i, sig, p: ao_apertar(p.unpack()[1], sig.endswith("Repeated")))

    def _ch(self, metodo, tipo, *args):
        return self.bus.call_sync(self.NOME, "/kglobalaccel", "org.kde.KGlobalAccel", metodo, GLib.Variant(tipo, args), None, 0, 2000, None).unpack()

    def _id(self, cmd): return [self.COMP, cmd, "FHub", self.nomes().get(cmd, cmd)]

    def aplicar(self, lista):
        try:
            if teclado(lista): self.bus.emit_signal(None, "/Layouts", "org.kde.keyboard", "reloadConfig", None)
        except (OSError, subprocess.SubprocessError, KeyError) as e: self.log(f"atalhos: opção de teclado: {e}")
        por = {}
        for a in lista: por.setdefault(a["cmd"], []).extend(codigos(a))
        # primeiro solta: uma combinação pode estar passando de uma função para outra
        for cmd in self._tem - set(por): self._ch("unregister", "(ss)", self.COMP, cmd)
        self._tem = set(por)
        for cmd in por: self._ch("doRegister", "(as)", self._id(cmd)); self._ch("setShortcutKeys", "(asa(ai)u)", self._id(cmd), [], 6)
        for cmd, ks in por.items():
            teve = self._ch("setShortcutKeys", "(asa(ai)u)", self._id(cmd), [([k, 0, 0, 0],) for k in ks], 6)[0]  # 6 = ativo já, sem reler o antigo
            if len([t for t in teve if t[0][0]]) < len(ks): self.log(f"atalhos: o KDE não aceitou tudo de “{cmd}”")

    def ocupado(self, a):
        for k in codigos(a):
            for i in self._ch("globalShortcutsByKey", "((ai)(i))", ([k, 0, 0, 0],), (0,))[0]:
                if i[2] != self.COMP: return f"“{i[1]}” ({i[3]})"

    def soltar(self):
        for cmd in self._tem:
            try: self._ch("setInactive", "(as)", self._id(cmd))
            except GLib.Error: return


# ---------------------------------------------------------------- COSMIC
def separar(texto):
    """As entradas de um mapa RON, cada uma como estava escrita."""
    t = texto.strip()
    if not t: return []
    if t[0] != "{" or t[-1] != "}": raise ValueError("não entendi o arquivo de atalhos do COSMIC")
    itens, ini, nivel, aspas, pula = [], 1, 0, False, False
    for i in range(1, len(t) - 1):
        c = t[i]
        if pula: pula = False
        elif aspas: pula, aspas = c == "\\", c != '"'
        elif c == '"': aspas = True
        elif c in "([{": nivel += 1
        elif c in ")]}": nivel -= 1
        elif c == "," and nivel == 0: itens.append(t[ini:i].strip()); ini = i + 1
    if nivel or aspas: raise ValueError("não entendi o arquivo de atalhos do COSMIC")
    itens.append(t[ini:-1].strip())
    return [x for x in itens if x]


def _entrada(e):
    """Uma entrada do COSMIC no formato daqui (cmd None = não é do FHub); None se for só modificador."""
    m, k = re.search(r"modifiers:\s*\[(.*?)\]", e, re.S), re.search(r'\bkey:\s*(?:Some\()?"([^"]+)"', e)
    if not (m and k): return None
    s = re.search(r':\s*Spawn\(("(?:[^"\\]|\\.)*")\)\s*$', e)
    try: c = json.loads(s[1]) if s else ""
    except ValueError: c = ""
    return {"mods": re.findall(r"\w+", m[1]), "tecla": k[1], "cmd": c[len(CMD) + 1:] if c.startswith(CMD + " ") else None}


def _ler(p): return separar(p.read_text()) if p.exists() else []
def do_cosmic(): return [a for e in _ler(ARQ) if (a := _entrada(e)) and a["cmd"]]


@contextlib.contextmanager
def trava_cosmic():
    """FAH, FHub e Mirra mudam o mesmo arquivo, muitas vezes juntos, quando a sessão abre."""
    with open(Path(GLib.get_user_runtime_dir()) / "atalhos-cosmic.lock", "w") as f: fcntl.flock(f, fcntl.LOCK_EX); yield


class COSMIC:
    def __init__(self, nomes): self.nomes = nomes

    def aplicar(self, lista):
        with trava_cosmic(): self._gravar(lista)

    def _gravar(self, lista):
        tem = _ler(ARQ); itens = [e for e in tem if not ((a := _entrada(e)) and a["cmd"])]
        aspas = lambda t: json.dumps(t, ensure_ascii=False)
        for a in lista:
            if "AltGr" in a["mods"]: continue  # não existe no arquivo do COSMIC
            mods = ", ".join(m for m in MODS if m in a["mods"])
            itens.append(f'(modifiers: [{mods}], key: "{a["tecla"]}", description: Some({aspas(self.nomes().get(a["cmd"], a["cmd"]))})): Spawn({aspas(CMD + " " + a["cmd"])})')
        if itens == tem: return
        ARQ.parent.mkdir(parents=True, exist_ok=True)
        tmp = ARQ.with_name("custom.tmp")
        tmp.write_text("{\n" + "".join(f"    {e},\n" for e in itens) + "}\n")
        os.replace(tmp, ARQ)

    def ocupado(self, a):
        for e in _ler(ARQ):
            o = _entrada(e)
            if o and not o["cmd"] and mesma(a, o): return None if re.search(r":\s*Disable\s*$", e) else "outro atalho seu no COSMIC"
        return "um atalho do sistema" if any(o and mesma(a, o) for o in map(_entrada, _ler(PADRAO))) else None

    def soltar(self): pass


# ---------------------------------------------------------------- GNOME
class GNOME:
    """Configurações > Teclado > atalhos personalizados."""
    ESQ = "org.gnome.settings-daemon.plugins.media-keys"
    BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
    GMODS = {"Super": "<Super>", "Ctrl": "<Control>", "Alt": "<Alt>", "Shift": "<Shift>"}

    def __init__(self, nomes): self.nomes = nomes

    @classmethod
    def tem(cls):
        f = Gio.SettingsSchemaSource.get_default()
        return bool({"GNOME", "Unity", "Budgie"} & set(AMBIENTE) and f and f.lookup(cls.ESQ, True) and f.lookup(cls.ESQ + ".custom-keybinding", True))

    def _um(self, onde): return Gio.Settings.new_with_path(self.ESQ + ".custom-keybinding", onde)
    def _combo(self, a): return "".join(m for k, m in self.GMODS.items() if k in a["mods"]) + a["tecla"]
    def _todos(self): return list(Gio.Settings.new(self.ESQ).get_strv("custom-keybindings"))
    def _outros(self): return [p for p in self._todos() if not p.startswith(self.BASE + "fhub-")]

    def aplicar(self, lista):
        tem, outros, meus = self._todos(), self._outros(), []
        for a in lista:
            if "AltGr" in a["mods"]: continue
            b = self._combo(a); p = f"{self.BASE}fhub-{hashlib.sha1(b.lower().encode()).hexdigest()[:8]}/"; u = self._um(p); meus.append(p)
            for k, v in (("name", "FHub: " + self.nomes().get(a["cmd"], a["cmd"])), ("command", CMD + " " + a["cmd"]), ("binding", b)): u.set_string(k, v)
        for p in set(tem) - set(outros) - set(meus): [self._um(p).reset(k) for k in ("name", "command", "binding")]
        if outros + meus != tem: Gio.Settings.new(self.ESQ).set_strv("custom-keybindings", outros + meus)
        Gio.Settings.sync()

    def ocupado(self, a):
        b = self._combo(a).lower()
        return "outro atalho seu no GNOME" if any(self._um(p).get_string("binding").lower() == b for p in self._outros()) else None

    def soltar(self): pass


class Nenhum:
    """O ambiente não deixa programas criarem atalhos: o FHub diz isso em vez de fingir que funcionou."""
    def aplicar(self, lista):
        if lista: raise ValueError("Este ambiente não deixa o FHub criar atalhos. Crie nas configurações dele com o comando: " + CMD + " " + lista[-1]["cmd"])
    def ocupado(self, a): return None
    def soltar(self): pass


# ---------------------------------------------------------------- o que o resto do FHub usa
class Atalhos:
    def __init__(self, cfg, executar, log):
        self.cfg, self.c, self.executar, self.log = cfg, cfg["atalhos"], executar, log
        if not self.c["importado"]:
            try: self.c.update(lista=do_cosmic(), importado=True); cfg.gravar()
            except (OSError, ValueError) as e: log(f"atalhos: não importei os do COSMIC ({e})")
        if "KDE" in AMBIENTE:
            self.sis = KDE(self._apertou, self.nomes, log)
            # aplica quando o KGlobalAccel aparece, e de novo se ele reiniciar
            Gio.bus_watch_name(Gio.BusType.SESSION, KDE.NOME, Gio.BusNameWatcherFlags.AUTO_START, lambda *_: self._tentar(), None)
        else: self.sis = COSMIC(self.nomes) if "COSMIC" in AMBIENTE else GNOME(self.nomes) if GNOME.tem() else Nenhum(); self._tentar()

    def nomes(self): return {c: f"{MODULOS[m]}: {n}" for m, l in funcoes(self.cfg).items() for c, n in l}
    def do_modulo(self, m): return [a for a in self.c["lista"] if a["cmd"].split()[0] == m]

    def _apertou(self, cmd, repetindo):
        if repetindo and cmd.split()[-1] not in ("mais", "menos", "quente", "fria"): return
        try: self.executar(shlex.split(cmd))
        except (ValueError, IndexError) as e: self.log(f"atalhos: {cmd}: {e}")

    def _tentar(self):
        try: self.sis.aplicar(self.c["lista"])
        except (OSError, ValueError, GLib.Error) as e: self.log(f"atalhos: {e}"); return str(e)

    def adicionar(self, a):
        """Grava e ativa. Devolve a função que perdeu essa combinação, se houver. ValueError se não der."""
        if "AltGr" in a["mods"] and not (isinstance(self.sis, KDE) and codigos(a)): raise ValueError("Essa tecla não funciona com AltGr. Escolha outra tecla, ou use Ctrl, Alt ou Super.")
        if isinstance(self.sis, KDE) and not codigos(a): raise ValueError("O KDE não aceita essa tecla em atalhos.")
        try: dono = self.sis.ocupado(a)
        except (OSError, GLib.Error) as e: raise ValueError(f"Não consegui falar com os atalhos do sistema: {e}")
        if dono: raise ValueError(f"{rotulo(a)} já é usado por {dono}.")
        velho = next((x for x in self.c["lista"] if mesma(x, a)), None)
        self._trocar([x for x in self.c["lista"] if x is not velho] + [a])
        return self.nomes().get(velho["cmd"], velho["cmd"]) if velho and velho["cmd"] != a["cmd"] else None

    def tirar(self, a): self._trocar([x for x in self.c["lista"] if x is not a])

    def _trocar(self, lista):
        antes, self.c["lista"] = self.c["lista"], lista
        if erro := self._tentar(): self.c["lista"] = antes; self._tentar(); raise ValueError(erro)
        self.cfg.gravar()

    def encerrar(self): self.sis.soltar()
