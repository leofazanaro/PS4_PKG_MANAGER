# PS4 PKG Manager

Interface web para organizar pacotes `.pkg` de PS4 entre o seu computador, um HD externo e o console.
Mostra capa, nome, versão e tipo de cada pacote, descobre pela rede o que já está instalado no PS4
e mantém o HD externo só com o que ainda falta instalar.

Funciona em **Windows, macOS e Linux** e roda no navegador de qualquer aparelho da sua rede, inclusive no celular.
Não precisa instalar nada: se faltar o Python, o script de inicialização oferece instalar.

![Tela principal](docs/principal.png)

<p align="center">
  <img src="docs/celular.png" alt="No celular" width="300">
  &nbsp;
  <img src="docs/inicio.png" alt="Página inicial com QR code" width="480">
</p>

## O que ele faz

- **Lê os pacotes de verdade**: título, ID (CUSA…), versão, tipo (jogo, atualização, DLC) e capa vêm de dentro do `.pkg`, não do nome do arquivo.
- **Agrupa por jogo**: as atualizações e DLCs aparecem embaixo do jogo base.
- **Verifica o PS4 pela rede**: conecta no FTP do GoldHEN, lista o que está instalado (incluindo a versão das atualizações) e marca cada pacote como *No PS4*, *Instalando* ou *Não instalada*. Acha o PS4 na rede sozinho, mesmo que o IP mude.
- **Fila de instalação do PS4 em tempo real**: mostra o que o console está copiando (com porcentagem e velocidade) e o que já foi transferido e espera ser aplicado.
- **Sincroniza o HD com um clique**: apaga do HD o que já foi instalado, copia o que ainda falta e numera os arquivos na ordem certa de instalação (`01_jogo`, `02_atualização`…).
- **Corrige nomes de arquivo** baixados com nomes estranhos: usa o título, o ID, o tipo e a versão que estão dentro do pacote (`Sky Racer [CUSA90001] [Update v1.05].pkg`), mostrando antes a lista do que vai mudar.
- **Copia com segurança**: fila de cópias com barra de progresso, velocidade e tempo restante. Cada arquivo é gravado como `.part` e só ganha o nome final depois de conferido.
- **Discos externos**: mostra os discos conectados, monta automaticamente no Linux e ejeta com segurança.
- **Filtros**: todos, já instalados, ainda não instalados ou com atualização pendente.
- **Celular**: a página inicial mostra um QR code com o endereço na rede local.
- **Visual inspirado no painel do PS4**: fundo azul em degradê, painéis translúcidos e relógio. Funciona sem internet e sem dependências externas.

## Como usar

### 1. Baixe o PKG Manager

Clique em **Code > Download ZIP** nesta página e descompacte, ou:

```bash
git clone https://github.com/leofazanaro/PS4_PKG_MANAGER.git
```

### 2. Abra

| Sistema | Como abrir |
|---|---|
| Windows | Dois cliques em **`Iniciar-Windows.bat`** |
| macOS | Dois cliques em **`Iniciar-macOS.command`** (na primeira vez: botão direito > Abrir) |
| Linux | `./iniciar-linux.sh` |

Se o computador não tiver o Python 3.8 ou mais novo, o script pergunta se pode instalar e cuida disso
(Windows pelo `winget`, macOS pelo Homebrew ou pelo instalador oficial, Linux pelo gerenciador de pacotes da distribuição).

Depois o navegador abre a página inicial. Dali você entra na interface neste computador ou aponta a câmera do celular para o QR code.
Deixe a janela do PKG Manager aberta enquanto usa.

> **Windows:** na primeira vez, o Firewall pode perguntar se o Python pode acessar a rede. Permita em **redes privadas** para usar pelo celular.

### 3. Configure (só na primeira vez)

A tela de configuração abre sozinha:

1. **Pasta dos seus PKGs**: onde ficam os `.pkg` neste computador.
2. **HD externo**: o disco que você liga no PS4.
3. **PS4** (opcional): o IP do console, ou clique em **Procurar** para achar sozinho.

Dá para mudar depois no menu de três pontos, em **Configuração**.

## Preparando o PS4 e o HD

- **HD externo**: para instalar `.pkg` pela USB, o PS4 só lê discos em **exFAT** (ou FAT32) com tabela de partição **MBR**. Discos com tabela GPT aparecem como "dispositivo não compatível". Se o PS4 oferecer formatar o HD como armazenamento estendido, recuse: isso apaga tudo e o disco deixa de servir para `.pkg`.
- **Verificar o que está instalado**: ative o **servidor FTP** nas configurações do GoldHEN (porta 2121). O PS4 e o computador precisam estar na mesma rede.
- **Ordem de instalação**: jogo base primeiro, depois as atualizações (da menor para a maior versão), depois as DLCs. O botão de numerar já deixa os arquivos nessa ordem.

## Opções de linha de comando

```
python3 pkgman.py [opções]

  --open              abre a página inicial no navegador
  --port 8800         porta (padrão 8800)
  --host 127.0.0.1    aceita conexões só deste computador (padrão: toda a rede local)
  --password SENHA    pede senha para abrir a interface (ou variável PKGMAN_PASSWORD)
  --root PASTA        pastas que a interface pode acessar (pode repetir)
  --ps4 IP            IP do PS4 (padrão: o configurado, ou procura na rede)
  --data-dir PASTA    onde salvar configurações e dados
  --no-automount      Linux: não montar discos USB automaticamente
```

Por padrão, a interface só acessa a sua pasta pessoal e os locais onde o sistema monta discos externos
(`/media`, `/run/media` e `/mnt` no Linux, `/Volumes` no macOS e as unidades no Windows).

## Segurança

Sem senha, **qualquer pessoa na sua rede local** que abrir o endereço pode copiar e apagar arquivos nas pastas permitidas.
Em redes que não são só suas, use `--password` ou `--host 127.0.0.1`.
O programa recusa pedidos vindos de outros sites abertos no navegador (proteção contra CSRF) e nunca acessa nada fora das pastas permitidas.

## Onde ficam os dados

As configurações (`settings.json`) e a lista do que está instalado no PS4 (`installed.json`) ficam em:

- Linux: `~/.local/share/pkgman`
- macOS: `~/Library/Application Support/pkgman`
- Windows: `%APPDATA%\pkgman`

## Limitações conhecidas

- Testado principalmente no Linux. No Windows e no macOS a lista de discos e o botão de ejetar usam as ferramentas do próprio sistema e podem variar conforme o disco.
- A montagem automática de discos só existe no Linux. No Windows e no macOS o próprio sistema monta.
- Pacotes criptografados (não fake-signed) não mostram capa nem título.

## Aviso

Este projeto é uma ferramenta de organização de arquivos para consoles com homebrew. Ele não baixa, não distribui
e não modifica jogos. Use apenas com conteúdo que você tem direito de usar.
PlayStation e PS4 são marcas da Sony Interactive Entertainment. Este projeto não tem relação com a Sony.

## Licença

[MIT](LICENSE)

Ícones: [Material Design Icons](https://pictogrammers.com/library/mdi/), da comunidade Pictogrammers, sob a licença Apache 2.0.

---

### English

**PS4 PKG Manager** is a dependency-free web UI (Python 3.8+, Windows/macOS/Linux) to organize PS4 `.pkg` files between your computer,
an external drive and the console. The launch scripts offer to install Python if it is missing. It reads title, ID, version, type and cover art from inside each package, checks what is installed
on the PS4 through the GoldHEN FTP server (port 2121, auto-discovered on the LAN), and syncs the external drive in one click: it deletes
what is already installed, copies what is missing and numbers the files in install order. Start it with `Iniciar-Windows.bat`,
`Iniciar-macOS.command` or `./iniciar-linux.sh`; the start page shows a QR code to open it on your phone. The UI is in Brazilian Portuguese.
