"""Config em ~/.config/fhub-linux/config.json (0600: guarda a chave da lâmpada).
Na 1ª abertura importa as opções do FHub do Windows, só lendo."""
import json, os, threading
from pathlib import Path

ARQ = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "fhub-linux" / "config.json"
ANTIGO = Path(__file__).resolve().parents[2] / "FHub" / "dist" / "FHub" / "dados"
PADRAO = {
    "fita": {"ligada": True, "modo": "tela", "cor": "#ff8a4c", "brilho": 200, "saturacao": 1.3, "gama": 1.0, "temperatura": 0, "direita": 17,
             "topo": 31, "esquerda": 17, "suavizacao": 5, "corte_escuro": 6, "peso_borda": 4, "token_tela": "",
             "segue_monitor": True, "volta_so_atalho": True},
    "ventilador": {"endereco": "", "ultima": 1, "timer": 60, "rotinas": []},
    "lampada": {"id": "", "chave": "", "nome": "", "ip": ""},
    "atalhos": {"lista": [], "importado": False},
}


def _importar(c):
    def ler(p):
        try: return json.loads((ANTIGO / p / "config.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError): return {}
    def copiar(destino, origem, nomes):
        for novo, velho in nomes.items():
            if velho in origem: destino[novo] = origem[velho]
    copiar(c["fita"], ler("ambisync"), {"ligada": "Ligada", "brilho": "Brilho", "saturacao": "Saturacao", "gama": "Gama", "direita": "Direita",
           "topo": "Topo", "esquerda": "Esquerda", "suavizacao": "Suavizacao", "corte_escuro": "CorteEscuro", "peso_borda": "PesoBorda"})
    v = ler("ventiladorarno")
    copiar(c["ventilador"], v, {"endereco": "Endereco", "ultima": "UltimaVelocidade", "timer": "TimerMinutos"})
    c["ventilador"]["rotinas"] = [{"nome": r["Nome"], "passos": r["Passos"]} for r in v.get("Rotinas", [])]
    copiar(c["lampada"], ler("lightwireless"), {"id": "Id", "chave": "Chave", "nome": "Nome", "ip": "Ip"})


class Config:
    def __init__(self):
        self._trava = threading.Lock()
        self.d = json.loads(json.dumps(PADRAO))
        if ARQ.exists():
            for k, v in json.loads(ARQ.read_text()).items(): self.d.setdefault(k, {}).update(v)
        else:
            _importar(self.d)
        f = self.d["fita"]
        if f["direita"] + f["topo"] + f["esquerda"] > 65: f.update(direita=17, topo=31, esquerda=17)
        self.gravar()

    def __getitem__(self, k): return self.d[k]

    def gravar(self):
        with self._trava:
            ARQ.parent.mkdir(parents=True, exist_ok=True)
            tmp = ARQ.with_suffix(".tmp")
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as a:
                json.dump(self.d, a, ensure_ascii=False, indent=2)
            os.replace(tmp, ARQ)
