"""Janela (GTK4/libadwaita) de tamanho fixo, com três cartões. Cada cartão tem três partes:
a linha (nome, controle principal, chave), sempre à vista; as configs rápidas; e o resto, que aparece ao expandir.
Nenhum aberto: os três mostram as rápidas e dividem a janela. Um aberto: ele fica com o espaço e os outros viram só a linha."""
import math, re, time
from gi.repository import Adw, Gdk, GLib, Gtk
from . import atalhos, telas
from .atalhos import CORES

LARGURA, ALTURA = 802, 680
CSS = """
window.fhub { background: #131417; }
.fhub headerbar { background: transparent; box-shadow: none; }
.fhub .cartao { background: #1d1f24; border-radius: 20px; }
.fhub .cartao.aberto { background: #212329; }
.fhub .fita { --accent-bg-color: #ff8a4c; --accent-fg-color: #1b1310; --accent-color: #ffa36f; }
.fhub .ventilador { --accent-bg-color: #45c4b0; --accent-fg-color: #0d1b19; --accent-color: #6bd8c7; }
.fhub .lampada { --accent-bg-color: #f5bd4f; --accent-fg-color: #1d1708; --accent-color: #f9cf7c; }
.fhub .cabeca { padding: 12px 8px 12px 14px; border-radius: 20px; font-weight: normal; }
.fhub .nome { font-weight: 700; font-size: 1.15em; }
.fhub .estado { opacity: .65; font-size: .92em; }
.fhub .seta { opacity: .5; transition: transform 200ms ease; }
.fhub .aberto .seta { transform: rotate(180deg); }
.fhub .rapidas { padding: 2px 18px 14px 18px; }
.fhub .corpo { padding: 2px 18px 16px 18px; }
.fhub .expandir { min-width: 34px; padding: 0; }
.fhub .painel { background: #17181c; border-radius: 14px; padding: 12px; }
.fhub .cor { min-width: 24px; min-height: 24px; padding: 0; border-radius: 99px; box-shadow: none; border: 2px solid transparent; }
.fhub .cor.atual { outline: 2px solid var(--accent-color); outline-offset: 2px; }
.fhub .tecla { min-height: 34px; font-weight: 600; }
.fhub .tecla.vazia label { opacity: .5; font-weight: normal; }
.fhub .tecla.ouvindo { outline: 2px solid var(--accent-color); outline-offset: -2px; }
.fhub .fixa { background: #26282f; border-radius: 9px; padding: 0 10px; }
.fhub scale.temp trough { background-image: linear-gradient(to right, #ff9a3d, #fff1dc, #9cc8ff); }
""" + "".join(f".fhub .cor-{n} {{ background: {c}; }}\n" for n, c in CORES.items())

virgula = lambda v: f"{v:.1f}".replace(".", ",")
pct = lambda v: f"{v:.0f}%"


class Deslizador(Gtk.Box):
    """Rótulo + valor em cima, barra embaixo. Não pula enquanto a pessoa arrasta."""
    def __init__(self, nome, a, b, passo, fmt, mandar, temp=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        topo = Gtk.Box(); topo.append(Gtk.Label(label=nome, xalign=0, hexpand=True))
        self.valor = Gtk.Label(css_classes=["estado"]); topo.append(self.valor)
        self.esc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, a, b, passo)
        self.esc.update_property([Gtk.AccessibleProperty.LABEL], [nome])
        if temp: self.esc.add_css_class("temp"); self.esc.set_has_origin(False)
        # a rodinha do mouse rola a janela, não muda o valor sem querer
        for c in list(self.esc.observe_controllers()):
            if isinstance(c, Gtk.EventControllerScroll): self.esc.remove_controller(c)
        self.append(topo); self.append(self.esc)
        self.fmt, self.mandar, self._mexeu, self._espera, self._quieto = fmt, mandar, 0, 0, False
        self.esc.connect("value-changed", self._mudou)

    def _mudou(self, _e):
        v = self.esc.get_value(); self.valor.set_label(self.fmt(v))
        if self._quieto: return
        self._mexeu = time.monotonic()
        if not self._espera: self._espera = GLib.timeout_add(80, self._ir)

    def _ir(self): self._espera = 0; self.mandar(self.esc.get_value()); return False

    def por(self, v):
        if self._espera or time.monotonic() - self._mexeu < 2: return
        self._quieto = True; self.esc.set_value(v); self.valor.set_label(self.fmt(v)); self._quieto = False


class Paleta(Gtk.Box):
    """Bolinhas de cor prontas + o seletor livre."""
    def __init__(self, ao_escolher):
        super().__init__(spacing=9)
        self.ao_escolher, self._quieto, self.bts = ao_escolher, False, {}
        self.append(Gtk.Label(label="Cor", xalign=0, hexpand=True))
        for n, c in CORES.items():
            b = Gtk.Button(css_classes=["cor", "cor-" + n], valign=Gtk.Align.CENTER, tooltip_text=n.capitalize())
            b.connect("clicked", lambda _b, c=c: ao_escolher(c)); self.bts[c] = b; self.append(b)
        self.livre = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False), tooltip_text="Outra cor", valign=Gtk.Align.CENTER)
        self.livre.connect("notify::rgba", self._livre); self.append(self.livre)

    def _livre(self, b, _p):
        c = b.get_rgba()
        if not self._quieto: self.ao_escolher("#%02x%02x%02x" % tuple(round(x * 255) for x in (c.red, c.green, c.blue)))

    def por(self, cor, vale):
        self._quieto = True
        c = Gdk.RGBA(); c.parse(cor); self.livre.set_rgba(c)
        for k, b in self.bts.items(): (b.add_css_class if vale and k == cor.lower() else b.remove_css_class)("atual")
        self._quieto = False


def coluna(*filhos, esp=12, classes=()):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=esp, css_classes=list(classes))
    for f in filhos: b.append(f)
    return b


def linha(*filhos, esp=8):
    b = Gtk.Box(spacing=esp)
    for f in filhos: b.append(f)
    return b


def rotulo(t, *classes, **k): return Gtk.Label(label=t, css_classes=list(classes), **k)


def botao(texto, acao, dica=None, largo=True):
    b = Gtk.Button(label=texto, tooltip_text=dica, hexpand=largo); b.connect("clicked", lambda *_: acao()); return b


class Cartao(Gtk.Box):
    def __init__(self, jan, mod, desenhar, ao_ligar, principal, rapidas, esq, dir):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["cartao", mod])
        self.jan, self.aberto, nome = jan, False, atalhos.MODULOS[mod]
        self.area = Gtk.DrawingArea(content_width=48, content_height=48, valign=Gtk.Align.CENTER); self.area.set_draw_func(desenhar)
        self.estado = rotulo("", "estado", xalign=0, ellipsize=3)
        txt = coluna(rotulo(nome, "nome", xalign=0), self.estado, esp=2); txt.set_hexpand(True); txt.set_valign(Gtk.Align.CENTER)
        self.cab = Gtk.Button(css_classes=["flat", "cabeca"], hexpand=True, child=linha(self.area, txt, esp=14))
        self.seta = Gtk.Button(css_classes=["flat", "circular", "expandir"], valign=Gtk.Align.CENTER, tooltip_text="Mais configurações",
                               child=Gtk.Image(icon_name="pan-down-symbolic", css_classes=["seta"]))
        for b in (self.cab, self.seta): b.connect("clicked", lambda *_: jan.abrir_cartao(None if self.aberto else self))
        self.chave = Gtk.Switch(valign=Gtk.Align.CENTER, margin_end=18, margin_start=4, tooltip_text=f"Ligar ou desligar: {nome.lower()}")
        self.chave.connect("notify::active", lambda s, _p: None if jan._quieto else ao_ligar(s.get_active()))
        principal.set_size_request(300, -1); principal.set_hexpand(False); principal.set_valign(Gtk.Align.CENTER)
        self.atl = PainelAtalhos(jan, mod)
        rapidas.add_css_class("rapidas"); rapidas.set_valign(Gtk.Align.CENTER)
        esq.set_size_request(290, -1); dir.set_hexpand(True); dir.set_valign(Gtk.Align.CENTER)
        self.pilha = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.pilha.add_named(linha(esq, dir, esp=24), "controles"); self.pilha.add_named(self.atl, "atalhos")
        self.t_atl = rotulo("Atalhos"); self.i_atl = Gtk.Image(icon_name="input-keyboard-symbolic")
        self.b_atl = Gtk.Button(child=linha(self.i_atl, self.t_atl)); self.b_atl.get_child().set_halign(Gtk.Align.CENTER)
        self.b_atl.connect("clicked", lambda *_: self.ver_atalhos(self.pilha.get_visible_child_name() != "atalhos"))
        desce = Gtk.RevealerTransitionType.SLIDE_DOWN
        self.rap = Gtk.Revealer(transition_type=desce, transition_duration=200, child=rapidas)
        self.rev = Gtk.Revealer(transition_type=desce, transition_duration=200, child=coluna(self.pilha, self.b_atl, classes=["corpo"]))
        for w in (linha(self.cab, principal, self.seta, self.chave), self.rap, self.rev): self.append(w)

    def por(self, aberto, algum):
        """aberto = este; algum = há um aberto (este ou outro)."""
        self.aberto = aberto
        if not aberto: self.ver_atalhos(False)
        self.rap.set_reveal_child(aberto or not algum); self.rap.set_vexpand(not algum)
        self.rev.set_reveal_child(aberto); self.rev.set_vexpand(aberto)
        self.set_vexpand(aberto or not algum)
        (self.add_css_class if aberto else self.remove_css_class)("aberto")
        self.seta.update_state([Gtk.AccessibleState.EXPANDED], [int(aberto)])

    def ver_atalhos(self, v):
        if not v: self.atl.ouvir(0)
        self.pilha.set_visible_child_name("atalhos" if v else "controles")
        if self.aberto: self.rap.set_reveal_child(not v)  # dá o espaço todo para a lista
        self.t_atl.set_label("Voltar aos controles" if v else "Atalhos")
        self.i_atl.set_from_icon_name("go-previous-symbolic" if v else "input-keyboard-symbolic")


class PainelAtalhos(Gtk.Box):
    """[Atalho 1] + [Atalho 2] = [função] ✓, com os já feitos embaixo."""
    def __init__(self, jan, mod):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["painel"])
        self.jan, self.mod, self.app = jan, mod, jan.app
        self.mods, self.tecla, self.com_shift, self.niveis, self.codigo, self.ouvindo, self._seguras = [], None, None, {}, 0, 0, set()
        self.funcoes = atalhos.funcoes(self.app.cfg)[mod]; self.nomes = dict(self.funcoes)
        self.cx = []
        for i in (1, 2):
            b = Gtk.Button(css_classes=["tecla"], hexpand=True, tooltip_text="Clique e aperte as teclas"); b.set_child(Gtk.Label(ellipsize=3))
            b.connect("clicked", lambda _b, i=i: self.ouvir(0 if self.ouvindo == i else i)); self.cx.append(b)
        self.lista = Gtk.DropDown.new_from_strings(["Função", *(n for _c, n in self.funcoes)]); self.lista.set_size_request(220, -1)
        self.lista.connect("notify::selected", lambda *_: self.mostrar())
        self.ok = Gtk.Button(icon_name="object-select-symbolic", css_classes=["suggested-action"], tooltip_text="Adicionar o atalho")
        self.ok.connect("clicked", lambda *_: self.adicionar())
        self.aviso = rotulo("", "estado", wrap=True, xalign=0)
        self.feitos = coluna(esp=8)
        rolo = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self.feitos)
        for w in (self._linha(*self.cx, self.lista, self.ok), self.aviso, rolo): self.append(w)
        self.dizer(); self.mostrar(); self.listar()

    def _linha(self, a, b, f, fim):
        duas = linha(a, rotulo("+", "estado"), b, esp=6); duas.set_hexpand(True)
        a.set_size_request(92, -1); b.set_size_request(92, -1)
        return linha(duas, rotulo("=", "estado"), f, fim, esp=6)

    def dizer(self, t=None): self.aviso.set_label(t or "Clique numa caixa e aperte as teclas. Ex.: Ctrl + L.")

    def mostrar(self):
        textos = (" + ".join(self.mods), atalhos.rotulo_tecla(self.tecla) if self.tecla else "")
        for i, (b, t) in enumerate(zip(self.cx, textos), 1):
            b.get_child().set_label("Aperte…" if self.ouvindo == i and not t else t or f"Atalho {i}")
            (b.remove_css_class if t else b.add_css_class)("vazia")
            (b.add_css_class if self.ouvindo == i else b.remove_css_class)("ouvindo")
        self.ok.set_sensitive(bool(self.tecla and self.lista.get_selected()))

    def listar(self):
        while f := self.feitos.get_first_child(): self.feitos.remove(f)
        feitos = self.app.atalhos.do_modulo(self.mod)
        self.feitos.set_visible(bool(feitos))
        for a in reversed(feitos):
            fixa = lambda t, **k: rotulo(t, "tecla", "fixa", ellipsize=3, tooltip_text=t, **k)
            nome = fixa(self.nomes.get(a["cmd"], a["cmd"]), xalign=0); nome.set_size_request(220, -1); nome.set_max_width_chars(1)
            x = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Remover o atalho"); x.connect("clicked", lambda _b, a=a: self.tirar(a))
            m = fixa(" + ".join(m for m in atalhos.MODS if m in a["mods"]) or "—", hexpand=True)
            self.feitos.append(self._linha(m, fixa(atalhos.rotulo_tecla(a["tecla"]), hexpand=True), nome, x))

    # ---- captura das teclas (a janela repassa)
    def ouvir(self, i):
        if i == self.ouvindo: return
        if i: self.jan.parar_captura(self)
        sup = self.jan.get_surface()
        if sup:  # enquanto escuta, o sistema deixa as teclas dele passarem para cá
            if i and not self.ouvindo: sup.inhibit_system_shortcuts(None)
            elif not i: sup.restore_system_shortcuts()
        self.ouvindo, self._seguras = i, set()
        self.jan.captando = self if i else None
        self.mostrar()

    MODS = {"Super": "Super", "Control": "Ctrl", "Alt": "Alt", "Meta": "Alt", "Shift": "Shift"}
    MASCARAS = ((Gdk.ModifierType.SUPER_MASK, "Super"), (Gdk.ModifierType.CONTROL_MASK, "Ctrl"), (Gdk.ModifierType.ALT_MASK, "Alt"), (Gdk.ModifierType.SHIFT_MASK, "Shift"))

    def _mod(self, nome): return "AltGr" if nome == "ISO_Level3_Shift" else self.MODS.get(nome[:-2]) if nome.endswith(("_L", "_R")) else None

    def apertou(self, nome, base, estado, niveis, codigo):
        if m := self._mod(nome):
            self._seguras.add(m); self.mods = [x for x in atalhos.MODS if x in self._seguras]; self.mostrar(); return
        if re.match(r"ISO_(?!Left_Tab)|Caps_Lock|Num_Lock|Hyper_", nome): return
        mods = [n for n in atalhos.MODS if n in {n for m, n in self.MASCARAS if estado & m} | self._seguras & {"AltGr"}]  # o GTK não informa o AltGr no estado
        if nome == "Escape" and not mods: self.ouvir(0); self.dizer(); return
        if mods or self.ouvindo == 1: self.mods = mods
        self.tecla, self.com_shift, self.niveis, self.codigo = base, nome, niveis, codigo
        self.ouvir(0); self.conferir()

    def soltou(self, nome):
        """Soltou só os modificadores: a caixa 1 está pronta, passa para a 2."""
        self._seguras.discard(self._mod(nome))
        if self.ouvindo and self.mods and not self._seguras and self._mod(nome):
            if self.tecla: self.ouvir(0); self.conferir()
            else: self.ouvir(2)

    def conferir(self):
        falta = self.tecla and not set(self.mods) - {"Shift"} and not re.fullmatch(r"F\d+|XF86\w+|Pause|Print", self.tecla)
        self.dizer("Falta Ctrl, Alt, AltGr ou Super na caixa 1: sozinha, essa tecla deixaria de funcionar nos outros programas." if falta else None)
        return not falta

    def adicionar(self):
        if not self.conferir(): return
        i = self.lista.get_selected()
        a = {"mods": self.mods, "tecla": self.tecla, "cmd": self.funcoes[i - 1][0]}
        if "Shift" in self.mods: a["com_shift"] = self.niveis.get(1) or self.com_shift  # na caixa 2 a tecla vem sem o Shift
        if "AltGr" in self.mods: atalhos.com_altgr(a, self.niveis, self.codigo, self.app.atalhos.c["lista"])
        try: perdeu = self.app.atalhos.adicionar(a)
        except ValueError as e: self.dizer(str(e)); return
        self.mods, self.tecla, self.com_shift = [], None, None
        self.lista.set_selected(0); self.mostrar()
        self.dizer(f"Atalho adicionado. A combinação saiu de “{perdeu}”." if perdeu else "Atalho adicionado.")
        if a.get("posicao"): GLib.timeout_add(1200, self._valeu, a)
        self.jan.listar_atalhos(); self.jan.atualizar()  # pode ter saído de outro cartão

    def _valeu(self, a):
        """O KWin só enxerga a pasta do teclado se ela já existia quando ele abriu: na primeira vez, falta reiniciar."""
        ok, _ks, vals = self.get_display().map_keycode(a["posicao"])
        if not ok or a["com_altgr"] not in [Gdk.keyval_name(v) for v in vals]: self.dizer("Atalho guardado. Ele começa a valer quando você reiniciar o PC.")
        return False

    def tirar(self, a):
        try: self.app.atalhos.tirar(a); self.dizer("Atalho removido."); self.jan.atualizar()
        except ValueError as e: self.dizer(str(e))
        self.listar()


class Janela(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="FHub", resizable=False, css_classes=["fhub"])
        self.app, self._quieto, self.captando, self._giro = app, False, None, 0.
        css = Gtk.CssProvider(); css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.connect("close-request", self._fechar)
        barra = Adw.HeaderBar()
        sair = Gtk.Button(icon_name="system-shutdown-symbolic", tooltip_text="Sair e desligar a fita (o X só esconde a janela)")
        sair.connect("clicked", lambda *_: app.sair()); barra.pack_start(sair)
        self.cartoes = [self._fita(), self._vent(), self._lamp()]
        corpo = coluna(*self.cartoes)
        for lado in ("start", "end", "bottom"): getattr(corpo, f"set_margin_{lado}")(12)
        rolo = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=corpo)  # só rola se a fonte do sistema for enorme
        tv = Adw.ToolbarView(); tv.add_top_bar(barra); tv.set_content(rolo); tv.set_size_request(LARGURA, ALTURA); self.set_content(tv)
        self.tec = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self.tec.connect("key-pressed", self._tecla)
        self.tec.connect("key-released", lambda _c, v, _k, _e: self.captando.soltou(Gdk.keyval_name(v) or "") if self.captando else None)
        self.add_controller(self.tec)
        self.connect("notify::is-active", lambda *_: None if self.is_active() else self.parar_captura())
        self.abrir_cartao(None)
        self._relogios, self._vista = [], None
        self.connect("map", lambda *_: self._relogio(True)); self.connect("unmap", lambda *_: self._relogio(False))

    def _fechar(self, *_): self.parar_captura(); self.set_visible(False); return True

    def abrir_cartao(self, qual):
        for c in self.cartoes: c.por(c is qual, qual is not None)

    def listar_atalhos(self):
        for c in self.cartoes: c.atl.listar()

    def parar_captura(self, menos=None):
        if self.captando and self.captando is not menos: self.captando.ouvir(0)

    def _tecla(self, _c, keyval, keycode, estado):
        if not self.captando: return False
        # a tecla sem o efeito do Shift, que é a que vale no atalho
        ok, ks, vals = self.get_display().map_keycode(keycode)
        niveis = {k.level: v for k, v in zip(ks, vals) if k.group == self.tec.get_group()} if ok else {}
        base = niveis.get(0, keyval)
        self.captando.apertou(Gdk.keyval_name(keyval) or "", Gdk.keyval_name(base) or "", estado, {n: Gdk.keyval_name(v) for n, v in niveis.items()}, keycode)
        return True

    def _escolha(self, itens, acao):
        """Botões ligados em que só um fica marcado."""
        cx, bts = Gtk.Box(css_classes=["linked"], homogeneous=True, hexpand=True), {}
        for chave, texto in itens:
            b = Gtk.ToggleButton(label=texto)
            if bts: b.set_group(next(iter(bts.values())))
            b.connect("toggled", lambda w, k=chave: acao(k) if w.get_active() and not self._quieto else None)
            bts[chave] = b; cx.append(b)
        return cx, bts

    # ------------------------------------------------------------ cartões
    def _fita(self):
        app = self.app; muda = app.fita.definir
        self.area = Gtk.DrawingArea(vexpand=True); self.area.set_draw_func(self._d_monitor)
        modos, self.b_modo = self._escolha((("tela", "Seguir a tela"), ("cor", "Cor fixa")), lambda m: app.mudar_fita(modo=m, ligada=True))
        self.b_tela = botao("Selecionar a tela", lambda: app.escolher_tela(), "Trocar o monitor que a fita segue")
        self.p_fita = Paleta(lambda c: app.mudar_fita(modo="cor", ligada=True, cor=c))
        graus = lambda v: "Neutra" if not round(v) else f"{'Quente' if v < 0 else 'Fria'} {abs(v):.0f}%"
        self.d_temp = Deslizador("Temperatura", -100, 100, 1, graus, lambda v: muda(temperatura=round(v)), temp=True)
        self.d_brilho = Deslizador("Brilho", 2, 100, 1, pct, lambda v: muda(brilho=max(5, round(v * 2.55))))
        self.d_sat = Deslizador("Saturação", 0, 3, .1, virgula, lambda v: muda(saturacao=round(v, 1)))
        self.d_gama = Deslizador("Gama", .1, 3, .1, virgula, lambda v: muda(gama=round(v, 1)))
        def apaga():
            try: app.monitores.alternar()
            except ValueError as e: self.dica_mon.set_label(str(e).capitalize())
        apagar = botao("Apagar os monitores", apaga)
        dois = linha(self.d_sat, self.d_gama, esp=20); dois.set_homogeneous(True)
        def opcao(texto, chave):
            s = Gtk.Switch(valign=Gtk.Align.CENTER, active=app.cfg["fita"][chave]); s.update_property([Gtk.AccessibleProperty.LABEL], [texto])
            s.connect("notify::active", lambda s, _p: muda(**{chave: s.get_active()}))
            return linha(rotulo(texto, xalign=0, hexpand=True), s)
        op1, op2 = opcao("Monitor apagado apaga a fita", "segue_monitor"), opcao("Acender só com o atalho", "volta_so_atalho")
        self.dica_mon = rotulo("", "estado", xalign=0, wrap=True); self.no_kde = telas.meio() == "kde"
        modos.set_hexpand(False); modos.set_size_request(290, -1); self.p_fita.set_hexpand(True)
        self.k_fita = Cartao(self, "fita", self._d_fita, lambda v: app.mudar_fita(ligada=v), self.d_brilho,
                             coluna(linha(modos, self.p_fita, esp=24), self.d_temp, esp=10), coluna(self.area),
                             coluna(linha(self.b_tela, apagar), dois, op1, op2, self.dica_mon, esp=12))
        return self.k_fita

    def _vent(self):
        v, c = self.app.vent, self.app.cfg["ventilador"]; rots = c["rotinas"]
        vels, self.b_vel = self._escolha(((0, "Off"), (1, "1"), (2, "2"), (3, "3")), v.velocidade)
        dura = lambda m: f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60:02d}" if m % 60 else "")
        prontos = Gtk.Box(css_classes=["linked"], homogeneous=True)
        for m in (30, 60, 120, 240): prontos.append(botao(dura(m), lambda m=m: v.timer(m)))
        tempo = Gtk.SpinButton.new_with_range(5, 1440, 5); tempo.set_value(c["timer"]); tempo.set_tooltip_text("Minutos até desligar")
        rapidas = linha(coluna(rotulo("Desligar em", xalign=0), prontos, esp=8), esp=24); rapidas.set_homogeneous(True)
        outro = linha(rotulo("Outro tempo (min)", xalign=0, hexpand=True), tempo, botao("Iniciar", lambda: v.timer(tempo.get_value_as_int()), largo=False))
        self.b_soltar = botao("", lambda: v.soltar(not v.solto), "O ventilador aceita uma conexão por vez")
        dir = coluna(outro, esp=16); self.so_vent = [vels, rapidas, outro]
        if rots:
            lista = Gtk.DropDown.new_from_strings([r["nome"] for r in rots]); lista.set_hexpand(True)
            rapidas.append(coluna(rotulo("Rotina", xalign=0), linha(lista, botao("Iniciar", lambda: v.rodar_rotina(rots[lista.get_selected()]), "Rodar a rotina escolhida", False)), esp=8))
            nome, passos = rotulo("", xalign=0), rotulo("", "estado", xalign=0, wrap=True)
            def mostra(*_):
                r = rots[lista.get_selected()]; nome.set_label(f"Passos de “{r['nome']}”")
                passos.set_label("  →  ".join(f"{'velocidade ' + str(x) if x else 'desligado'} por {dura(m)}" for x, m in r["passos"]))
            lista.connect("notify::selected", mostra); mostra()
            dir.append(coluna(nome, passos, esp=4, classes=["painel"]))
        dir.append(self.b_soltar)
        self.a_vent = Gtk.DrawingArea(vexpand=True); self.a_vent.set_draw_func(self._d_vent)
        self.k_vent = Cartao(self, "ventilador", self._d_vent, lambda on: v.velocidade(c["ultima"] if on else 0), vels, rapidas, coluna(self.a_vent), dir)
        return self.k_vent

    def _lamp(self):
        l = self.app.lamp
        self.m_lamp, self.b_lamp = self._escolha((("branca", "Luz branca"), ("cor", "Colorida")), lambda m: l.branca() if m == "branca" else l.mudar_cor(l.cor))
        self.p_lamp = Paleta(l.mudar_cor)
        self.d_lt = Deslizador("Temperatura", 0, 100, 1, lambda v: f"{v:.0f}% fria" if v > 50 else f"{100 - v:.0f}% quente", l.mudar_temp, temp=True)
        self.d_lb = Deslizador("Intensidade", 1, 100, 1, pct, l.mudar_brilho)
        self.d_ls = Deslizador("Saturação", 0, 100, 1, pct, l.mudar_sat)
        self.a_lamp = Gtk.DrawingArea(vexpand=True); self.a_lamp.set_draw_func(self._d_lamp)
        self.m_lamp.set_hexpand(False); self.m_lamp.set_size_request(290, -1); self.p_lamp.set_hexpand(True)
        prontas = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        for i, (n, luz, temp) in enumerate((("Leitura", 100, 60), ("Foco", 100, 100), ("Relaxar", 40, 15), ("Noite", 5, 0))):
            prontas.attach(botao(n, lambda luz=luz, temp=temp: l.luz(luz, temp), f"Luz branca, {luz}% de intensidade"), i % 2, i // 2, 1, 1)
        dir = coluna(coluna(rotulo("Luzes prontas", xalign=0), prontas, esp=8), self.d_ls, esp=16)
        rapidas = coluna(linha(self.m_lamp, self.p_lamp, esp=24), self.d_lt, esp=10); self.so_lamp = [self.d_lb, rapidas, dir]
        self.k_lamp = Cartao(self, "lampada", self._d_lamp, l.ligar, self.d_lb, rapidas, coluna(self.a_lamp), dir)
        return self.k_lamp

    # ------------------------------------------------------------ estado
    def atualizar(self):
        app, f, v, l = self.app, self.app.cfg["fita"], self.app.vent, self.app.lamp
        self._quieto = True
        tela = f["modo"] == "tela"
        self.k_fita.estado.set_label(app.txt_fita()); self.k_fita.chave.set_active(f["ligada"])
        self.b_modo[f["modo"]].set_active(True); self.p_fita.por(f["cor"], not tela)
        self.d_temp.por(f["temperatura"]); self.d_brilho.por(f["brilho"] / 2.55); self.d_sat.por(f["saturacao"]); self.d_gama.por(f["gama"])
        tem = any(a["cmd"] == "fita monitores" for a in app.cfg["atalhos"]["lista"])
        self.dica_mon.set_visible(f["volta_so_atalho"] and not (tem and self.no_kde))
        self.dica_mon.set_label("Sem atalho definido, eles voltam com mouse ou teclado." if self.no_kde else "Neste ambiente eles voltam com mouse ou teclado. Voltar só com o atalho funciona no KDE.")
        for d in (self.d_sat, self.d_gama): d.set_sensitive(tela)  # a cor fixa vai como foi escolhida
        self.k_vent.estado.set_label(app.txt_vent()); self.k_vent.chave.set_active(v.vel > 0); self.b_vel[v.vel].set_active(True)
        for w in self.so_vent: w.set_sensitive(v.conectado)
        self.k_vent.chave.set_sensitive(v.conectado)
        self.b_soltar.set_label("Pegar de volta" if v.solto else "Soltar para o celular")
        self.k_lamp.estado.set_label(app.txt_lamp()); self.k_lamp.chave.set_active(l.ligada); self.k_lamp.chave.set_sensitive(l.conectada)
        for w in self.so_lamp: w.set_sensitive(l.conectada)
        self.b_lamp["cor" if l.colorida else "branca"].set_active(True); self.p_lamp.por(l.cor, l.colorida)
        for w in (self.m_lamp, self.p_lamp, self.d_ls): w.set_visible(l.tem_cor)
        self.d_lb.por(l.brilho / 10); self.d_lt.por(l.temp / 10); self.d_ls.por(l.hsv[1] / 10)
        self.d_ls.set_sensitive(l.colorida)
        for a in (*(k.area for k in self.cartoes), self.a_vent, self.a_lamp): a.queue_draw()
        self._quieto = False

    # ------------------------------------------------------------ desenhos
    def _relogio(self, anda):
        """Só com a janela na tela: escondida, nada roda."""
        for r in self._relogios: GLib.source_remove(r)
        self._relogios = [GLib.timeout_add(50, self._animar), GLib.timeout_add_seconds(20, lambda: (self.atualizar(), True)[1])] if anda else []

    def _animar(self):
        if self.is_visible():
            vista = self.app.fita.ultimas
            if vista != self._vista:  # as luzes só são redesenhadas quando mudam
                self._vista = vista; self.k_fita.area.queue_draw()
                if self.k_fita.aberto: self.area.queue_draw()
            if self.app.vent.vel and self.app.vent.conectado and self.get_settings().get_property("gtk-enable-animations"):
                self._giro += .12 * self.app.vent.vel; self.k_vent.area.queue_draw(); self.a_vent.queue_draw()
        return True

    def _led(self, i, n):
        """A cor que está indo para o LED na posição i de n, como o olho vê; cinza se apagada."""
        c = self.app.fita.ultimas
        return tuple((v / 255) ** (1 / 2.2) for v in c[min(len(c) - 1, i * len(c) // n)]) if c else None

    def _luzes(self, cr, pts, halo, ponto):
        for i, (px, py) in enumerate(pts):
            cor = self._led(i, len(pts))
            if cor: cr.set_source_rgba(*cor, .22); cr.arc(px, py, halo, 0, 2 * math.pi); cr.fill()
            cr.set_source_rgb(*(cor or (.25, .26, .29))); cr.arc(px, py, ponto, 0, 2 * math.pi); cr.fill()

    def _d_monitor(self, _a, cr, w, h):
        """O monitor com os LEDs em volta, nas cores que estão indo para a fita."""
        f = self.app.cfg["fita"]
        lw = min(w - 24, (h - 24) * 16 / 9); lh = lw * 9 / 16
        x, y = (w - lw) / 2, (h - lh) / 2
        d, t, e = f["direita"], f["topo"], f["esquerda"]
        self._luzes(cr, [(x + lw, y + lh * (1 - (i + .5) / d)) for i in range(d)] + [(x + lw * (1 - (i + .5) / t), y) for i in range(t)]
                    + [(x, y + lh * (i + .5) / e) for i in range(e)], 11, 3.2)
        cr.set_source_rgb(.06, .06, .07); cr.rectangle(x + 8, y + 8, lw - 16, lh - 16); cr.fill()

    def _d_fita(self, _a, cr, w, h):
        self._luzes(cr, [(44, 32), (44, 23), (44, 14), (34, 9), (24, 9), (14, 9), (4, 14), (4, 23), (4, 32)], 6, 2.2)
        cr.set_source_rgb(.06, .06, .07); cr.rectangle(9, 14, 30, 20); cr.fill()
        cr.set_source_rgb(.45, .46, .5); cr.rectangle(17, 38, 14, 2.5); cr.fill()

    def _d_vent(self, _a, cr, w, h):
        v = self.app.vent; on = v.conectado and v.vel
        e = min(w, h, 230) / 48; cr.translate(w / 2, h / 2); cr.scale(e, e)
        cr.set_line_width(2); cr.set_source_rgba(.27, .77, .69, .5 if on else 0) if on else cr.set_source_rgb(.25, .26, .29)
        cr.arc(0, 0, 21, 0, 2 * math.pi); cr.stroke()
        cr.set_source_rgb(*((.27, .77, .69) if on else (.38, .39, .43)))
        cr.rotate(self._giro)
        for _ in range(3):
            cr.move_to(0, 0); cr.curve_to(-9, -6, -7, -18, 2, -17); cr.curve_to(9, -16, 6, -6, 0, 0); cr.fill(); cr.rotate(2 * math.pi / 3)
        cr.arc(0, 0, 3.4, 0, 2 * math.pi); cr.fill()

    def _d_lamp(self, _a, cr, w, h):
        l = self.app.lamp; x, y = 24, 20
        e = min(w, h, 230) / 48; cr.translate((w - 48 * e) / 2, (h - 48 * e) / 2); cr.scale(e, e)
        if l.conectada and l.ligada:
            t = l.temp / 1000
            cor = tuple(int(l.cor[i:i + 2], 16) / 255 for i in (1, 3, 5)) if l.colorida else (1 - .2 * t, .72 + .16 * t, .36 + .64 * t)
            for r in (20, 16): cr.set_source_rgba(*cor, .05 + .17 * l.brilho / 1000); cr.arc(x, y, r, 0, 2 * math.pi); cr.fill()
        else: cor = (.38, .39, .43)
        cr.set_source_rgb(*cor); cr.arc(x, y, 11, 0, 2 * math.pi); cr.fill(); cr.rectangle(x - 5, y + 8, 10, 6); cr.fill()
        cr.set_source_rgb(.55, .56, .6); cr.rectangle(x - 5, y + 16, 10, 2.5); cr.rectangle(x - 3.5, y + 20, 7, 2.5); cr.fill()
