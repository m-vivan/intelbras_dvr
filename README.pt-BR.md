<p align="center">
  <img src="custom_components/intelbras_dvr/brand/logo.png" width="128" alt="">
</p>

<h1 align="center">DVR Selfhost</h1>

<p align="center">
  Seu DVR Intelbras ou Dahua no Home Assistant: canais ao vivo e uma linha do tempo<br>
  das gravações, também para câmeras iCSee/XMEye e Tapo com cartão de memória.
</p>

> Fork de [constantini-ha/dvr-selfhost](https://github.com/constantini-ha/dvr-selfhost),
> de onde vem a maior parte deste código. Licença MIT original preservada.

<p align="center">
  <a href="https://github.com/m-vivan/intelbras_dvr/releases"><img src="https://img.shields.io/github/v/release/m-vivan/intelbras_dvr?style=flat-square&color=41BDF5" alt="versão"></a>
  <img src="https://img.shields.io/badge/Home_Assistant-2025.12+-41BDF5?style=flat-square" alt="Home Assistant">
  <img src="https://img.shields.io/badge/licença-MIT-green?style=flat-square" alt="MIT">
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Português</b> · <a href="README.es.md">Español</a>
</p>

> **Não oficial.** Intelbras® e Dahua® são marcas registradas de seus donos. Esta
> é uma integração da comunidade, sem vínculo, endosso ou suporte da Intelbras
> S.A. ou da Dahua Technology.

---

## O que você ganha

```
  DVR ──┬── ao vivo     uma entidade de câmera por canal
        │               snapshot HTTP (digest) + stream RTSP
        │
        ├── gravações   linha do tempo na página, no card e em Mídia
        │               baixadas por HTTP, convertidas em H.264 pelo Home Assistant
        │
        ├── eventos     movimento, pessoas, veículos e alarmes como sensores
        │
        └── ele mesmo   rastreado pelo MAC, então segue o IP novo sozinho

  iCSee/XMEye e Tapo ── gravações do cartão da câmera, na mesma linha do tempo
```

| | DVR | iCSee/XMEye | Tapo |
| --- | --- | --- | --- |
| Ao vivo | esta integração | `icsee_ptz` | qualquer integração |
| Gravações | convertidas para H.264 | como gravadas, em geral H.265 | como gravadas |
| Marcas na linha do tempo | pessoas | movimento | movimento |
| Velocidades | 2x, 4x, 8x | 2x, 4x | 2x, 4x |
| SD/HD | sim | não | não |
| Senha | pedida aqui | a que o `icsee_ptz` já tem | conta TP-Link, pedida aqui |

## A página Câmeras e o card

A integração coloca **Gravações** no menu lateral. Ela abre em uma câmera, ao
vivo, com a linha do tempo do dia embaixo; **Mosaico** mostra todos os canais de
uma vez e um toque em qualquer um abre aquela câmera. Administradores também têm
ali o formulário de credenciais e o botão **Adicionar ao painel**.

O botão **SD/HD** na tela Câmera troca o ao vivo para o stream principal do DVR e
converte as gravações com 1080 linhas em vez de 540, em qualquer velocidade. O
DVR costuma mandá-lo em H.265 com metade da largura (1080N), então o Home
Assistant converte para H.264 com 1080 linhas, no mesmo formato do SD, que toca em
qualquer navegador. A câmera sempre abre em SD: a conversão ao vivo só roda depois de
um toque em HD, usa uns três quartos de um núcleo do processador e para assim que
ninguém assiste (voltou para SD ou para o mosaico, fechou o app ou deixou em
segundo plano).

Faça o movimento de pinça numa câmera para dar zoom (até 4x), arraste para olhar
em volta e toque duas vezes para voltar; com mouse, Ctrl + roda, arrastar e duplo
clique.

A mesma tela é um card de dashboard. Escolha **Câmeras do DVR Selfhost** no
seletor de cards, ou escreva à mão:

```yaml
type: custom:intelbras-dvr-card
columns: 2            # opcional
default_view: grid    # opcional: grid (padrão) ou timeline
title: Câmeras        # opcional
hide_title: true      # opcional: tira o nome do card; com uma câmera só, tira a barra inteira
space_below: 60       # opcional: pixels livres abaixo do card, para botões na mesma janela
entities:             # opcional, o padrão são todos os canais do DVR
  - camera.dvr_canal_1
```

O botão de som aparece na câmera aberta quando a imagem traz áudio; toda câmera abre
muda. As gravações do DVR são convertidas sem som.

A linha do tempo funciona como no aplicativo do próprio DVR: arraste a régua
sob o ponteiro para voltar ou avançar e solte para assistir daquele momento. Os
trechos gravados aparecem pintados nela. Mude a escala (10 min, 1 h, 6 h, 24 h),
pause, pule um minuto, escolha outro dia e toque em **Ao vivo** para voltar ao
presente. Uma gravação pode rodar em 2x, 4x ou 8x.

As passagens de pessoas também aparecem marcadas na linha do tempo, e os dois
botões de pessoa pulam para a passagem anterior ou a próxima. Quem encontra as
pessoas é o próprio DVR; o Home Assistant só pergunta os horários, então isso não
pesa na máquina dele. Funciona nas câmeras com a detecção inteligente de pessoas
ligada no DVR (Inteligência Artificial, Detecção Inteligente), nos dias gravados com
ela ligada.

As gravações do DVR são convertidas para H.264 pelo Home Assistant enquanto você
assiste, por isso tocam em qualquer navegador e no iPhone. Isso usa o
processador da máquina do Home Assistant enquanto uma gravação estiver tocando.

O card também mostra câmeras iCSee/XMEye adicionadas pela integração `icsee_ptz`:
ponha uma em `camera` e a linha do tempo vem do cartão de memória da própria
câmera, com os movimentos marcados. O endereço e a senha são os que o Home
Assistant já tem. Esse vídeo não é convertido, então o navegador precisa tocar o
que a câmera grava, em geral H.265.

```yaml
type: custom:intelbras-dvr-card
camera: camera.icsee
```

Câmeras Tapo com cartão de memória funcionam do mesmo jeito. Deixe a câmera ao vivo no
Home Assistant por qualquer integração, adicione esta de novo e escolha **Gravações de
uma câmera Tapo**. Ela pede a senha da conta TP-Link, que a câmera exige para entregar as
gravações, e a "Compatibilidade com terceiros" precisa estar ligada no aplicativo Tapo.
Tudo fica na rede local. O card então precisa de `on_card`:

```yaml
type: custom:intelbras-dvr-card
camera: camera.tapo
on_card: true
```

Um painel de cards `picture-glance` pode ter um botão HD/SD, que troca as câmeras dele
entre duas entidades e lembra a escolha em cada navegador. É um selo de um card de
título. Cada canal do DVR tem uma versão leve para isso, oculta por padrão:

```yaml
type: heading
heading: Câmeras
badges:
  - type: custom:intelbras-dvr-quality-badge
    place: toolbar        # opcional: na barra do topo
    cameras:              # alta qualidade: baixa qualidade
      camera.dvr_canal_1: camera.dvr_canal_1_leve
```

Nenhuma outra biblioteca de card é necessária. A página e o card falam
português, inglês e espanhol, seguindo o Home Assistant.

## Instalação

Precisa do Home Assistant 2025.12 ou mais novo; é usada e testada na 2026.12.

1. **HACS** (ou Marketplace, a partir do 2026.11) → ⋮ → **Repositórios personalizados**
2. URL `https://github.com/m-vivan/intelbras_dvr`, categoria *Integração*
3. Instale, reinicie, e vá em **Configurações → Dispositivos e serviços → Adicionar integração → DVR Selfhost**

Na mão: copie `custom_components/intelbras_dvr/` para o seu `config/custom_components/`.

## Adicionando o DVR

| Campo | Padrão | O que é |
| --- | --- | --- |
| `host` | — | o IP do DVR, por exemplo `172.16.0.12` |
| `username` | `admin` | usuário do DVR |
| `password` | — | senha do DVR |
| `channels` | `4` | quantas entidades de câmera criar |
| `rtsp_port` | `554` | porta RTSP |
| `rtsp_subtype` | `1` | stream do ao vivo: `0` principal, `1` substream |
| `http_port` | `80` | porta HTTP |
| `event_codes` | `VideoMotion` | eventos que viram sensores binários |
| `event_auto_off` | `60` | segundos até o sensor desligar sozinho, `0` nunca |
| `track_by_mac` | `true` | seguir o DVR quando o IP dele mudar |
| `scan_interval` | `300` | de quanto em quanto tempo conferir, em segundos |

Ao enviar, a integração chama `snapshot.cgi?channel=1` com autenticação digest;
se vier HTTP 200, os canais são criados. Tudo, menos o endereço e o login, pode ser
mudado depois em **Configurar**.

## Eventos

Cada canal ganha um sensor binário por código em `event_codes`: `VideoMotion`,
`SmartMotionHuman`, `SmartMotionVehicle`, `CrossLineDetection`,
`CrossRegionDetection`, `VideoLoss`, `VideoBlind` e `AlarmLocal`. Quem avisa é o
DVR, sem consultas repetidas. O `VideoMotion` dispara com qualquer mudança na
imagem; para automações, o `SmartMotionHuman` costuma ser o útil, e exige a detecção
inteligente ligada no DVR.

## Quando o IP muda

Nada a fazer. A cada ciclo a integração lê a tabela ARP local, aprende o MAC do
DVR na primeira vez e, daí em diante, procura o aparelho por esse MAC — que
sobrevive à troca de concessão, ao contrário do endereço. Quando ele muda, a
entrada é atualizada, a integração recarrega, e toda câmera `generic` que
apontava para o endereço antigo passa a apontar para o novo. Câmeras de outros
aparelhos não são alteradas.

Isso exige o Home Assistant na mesma L2 do DVR, com `network_mode: host` ou em
máquina física. Container em bridge não enxerga a tabela ARP do host.

## Trocando as credenciais

```yaml
action: intelbras_dvr.apply_credentials
data:
  entry_id: <config_entry_id>   # opcional se só houver um DVR
  host: 172.16.0.12
  username: admin
  password: senha-nova
```

Valida contra o DVR, atualiza a entrada e recarrega no lugar — sem reiniciar o
Home Assistant. O sensor **Último resultado** conta o que aconteceu: `OK:`,
`FAIL:` ou `AUTO:`.

## O que esperar

- **Bloqueio por tentativa.** Esses DVRs travam o IP do cliente por uns 30
  minutos depois de 3 a 5 logins errados. A integração percebe o HTTP 401 e
  pausa as retentativas por 5 minutos, em vez de piorar o bloqueio.
- **Sessões de playback.** Aparelhos de entrada permitem uma ou duas por vez. Se
  um vídeo não começar, feche os outros.
- **HEVC.** O stream principal ao vivo pode ser H.265, que o Firefox toca mal; o
  substream, usado por padrão, é H.264. As gravações do DVR são
  convertidas, então o codec gravado no disco não importa; as das iCSee e Tapo não são.
- **Painel de Mídia.** Os últimos 7 dias, por hora, em trechos de 5 minutos. A linha
  do tempo vai a qualquer dia que ainda esteja no disco.
- **Câmeras iCSee.** Fazem uma coisa por vez: abrir uma gravação interrompe o ao vivo
  por um momento.

## Segurança e privacidade

- **Só na rede local.** A integração fala com o DVR e as câmeras da sua rede e com
  nada na internet. Não abra as portas deles no roteador.
- **As senhas** ficam na configuração do próprio Home Assistant, que não é
  criptografada: trate os backups como segredo. O DVR usa HTTP e RTSP sem
  criptografia, então quem conseguir escutar a sua rede consegue ver o vídeo.
- **Um usuário só para isto.** Crie no DVR um usuário para o Home Assistant, só com
  ao vivo e reprodução, em vez de usar o `admin`.
- **Quem vê.** A página abre para todo usuário do seu Home Assistant, mas o ao vivo em
  HD e as gravações seguem a permissão que cada um tem na entidade da câmera, também no
  painel de Mídia. Por padrão, o Home Assistant dá todas as entidades a todo usuário.
- **Quem muda.** Só administradores, e automações, trocam o endereço e o login do DVR.
- **Os links de vídeo** têm uma chave aleatória e não pedem login, como os players
  exigem. Cada um deixa de valer quando o vídeo é fechado, ou 5 minutos depois do
  último uso.

Achou um problema de segurança? Não ponha os detalhes numa issue pública: abra uma
pedindo um contato privado.

## Testes

```
pip install pytest-homeassistant-custom-component
python -m pytest tests --asyncio-mode=auto
```

## Licença

[MIT](LICENSE).
