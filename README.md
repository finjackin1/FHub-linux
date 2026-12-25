# FHub para Linux

Fita de LED, ventilador e lâmpada numa janela só, com atalhos de teclado e comandos de terminal. É a versão para Linux do [FHub do Windows](https://github.com/finjackin1/FHub).

## O que ele faz

- **Fita:** acompanha as cores da tela ou fica numa cor fixa. Também apaga e acende os monitores.
- **Ventilador:** velocidades, timer e rotinas pelo Bluetooth.
- **Lâmpada:** liga, desliga, intensidade, temperatura e cor pela rede de casa, sem nuvem.
- **Atalhos globais** no KDE Plasma, no COSMIC e no GNOME. Nos outros ambientes, crie o atalho nas configurações do sistema com o comando, por exemplo `fhub ventilador alternar`.

## Aparelhos

Foi feito para estes modelos. Outros podem não funcionar.

| Parte | Aparelho |
|---|---|
| Fita | Robobloq USB (`1A86:FE07`) |
| Ventilador | Arno Ultra Silence Force com Bluetooth |
| Lâmpada | Elgin Smart 15W (Tuya, protocolo local 3.5) |

## Requisitos

- Linux com systemd e PipeWire. Funciona melhor no KDE Plasma 6 e no COSMIC, em Wayland.
- Python 3 com PyGObject, GTK 4, libadwaita e GStreamer.
- BlueZ, só para o ventilador.
- `ddcutil`, opcional e só no KDE: apaga os monitores pelo cabo, e eles só voltam com o atalho.

No Arch e derivados:

```
sudo pacman -S --needed python-gobject gtk4 libadwaita gst-plugins-base gst-plugin-pipewire bluez ddcutil
```

No Debian, Ubuntu e Pop!_OS:

```
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gst-plugins-base-1.0 gstreamer1.0-plugins-base gstreamer1.0-gl gstreamer1.0-pipewire bluez
```

No Fedora:

```
sudo dnf install python3-gobject gtk4 libadwaita gstreamer1-plugins-base pipewire-gstreamer bluez
```

Feito e testado no CachyOS (KDE) e no Pop!_OS 26.04 (COSMIC). No GNOME e em outros ambientes ainda não foi testado de verdade.

## Como usar

1. Baixe `FHub-linux.tar.gz` em [Releases](https://github.com/finjackin1/FHub-linux/releases) e extraia onde ele vai ficar.
2. Dentro da pasta, rode `./instalar.sh`. Ele pede a senha para liberar a fita no USB, põe o FHub no menu e o abre junto com o sistema.
3. Abra o FHub pelo menu. Na primeira vez, o sistema pergunta qual tela a fita deve acompanhar.

No terminal, `fhub ajuda` lista os comandos.

**Lâmpada:** esta versão ainda não tem tela para cadastrar a lâmpada. Feche com `fhub sair` e preencha `id` e `chave` (16 caracteres) em `lampada`, no arquivo `~/.config/fhub-linux/config.json`. O [tinytuya](https://github.com/jasonacox/tinytuya#setup-wizard---getting-local-keys) mostra como obter os dois. Não compartilhe esse arquivo.

## Desinstalar

```
fhub sair
sudo rm /etc/udev/rules.d/70-robobloq.rules
rm ~/.local/bin/fhub ~/.local/share/applications/io.github.finjackin1.FHub.desktop ~/.config/autostart/io.github.finjackin1.FHub.desktop
```

Depois apague a pasta do programa e `~/.config/fhub-linux`. Antes, remova na janela os atalhos que você criou.

## Licença

GPLv3, veja [LICENSE](LICENSE). Avisos em [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).

O FHub não tem ligação com os fabricantes dos aparelhos.
