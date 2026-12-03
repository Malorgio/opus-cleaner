<div align="center">

<img src="assets/icon.png" width="112" alt="Ícone do Opus Cleaner">

# Opus Cleaner

**Organize e limpe pastas bagunçadas em segundos — sem risco.**

Um organizador e limpador de arquivos para Windows com visual minimalista, detecção real de duplicados e desfazer com um clique.

![Plataforma](https://img.shields.io/badge/plataforma-Windows%20%7C%20macOS%20%7C%20Linux-0078D4?style=flat-square)
![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square)
![Qt](https://img.shields.io/badge/UI-PySide6%20(Qt%206)-41CD52?style=flat-square)
![Versão](https://img.shields.io/badge/vers%C3%A3o-2.1.0-007AFF?style=flat-square)

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dark-previa.png">
  <img src="docs/screenshots/light-previa.png" width="680" alt="Prévia da análise do Opus Cleaner: 29 arquivos, 5 duplicados, 10 pastas novas">
</picture>

</div>

---

## Sumário

- [Por que o Opus Cleaner](#por-que-o-opus-cleaner)
- [Destaques](#destaques)
- [Como funciona](#como-funciona)
- [Modo Limpar](#modo-limpar)
- [Telas](#telas)
- [Instalação](#instalação)
- [Gerar o executável](#gerar-o-executável)
- [Regras de organização](#regras-de-organização)
- [Segurança e desfazer](#segurança-e-desfazer)
- [Arquitetura](#arquitetura)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Solução de problemas](#solução-de-problemas)
- [Roadmap](#roadmap)

---

## Por que o Opus Cleaner

Pastas como **Downloads** e **Área de Trabalho** acumulam centenas de arquivos soltos: cópias do mesmo PDF, instaladores esquecidos, prints com nomes ilegíveis. Organizar à mão é lento e arriscado.

O Opus Cleaner resolve isso com dois modos, escolhidos no topo da janela:

- **Organizar** — move cada arquivo para `Documentos/<Categoria>`, com nome padronizado, e isola as cópias em `_Duplicados`.
- **Limpar** — encontra cópias, prints antigos, temporários, arquivos vazios e instaladores velhos e manda para a **Lixeira**, depois que você revisa.

Nos dois casos são três passos — **soltar a pasta, conferir a prévia, agir** — com a mesma garantia: **nada é apagado de forma permanente** e tudo pode ser revertido.

## Destaques

| | |
|---|---|
| **Duplicados de verdade** | Compara o **conteúdo** com SHA-256, não o nome. `Contrato.pdf` e `Contrato (1).pdf` idênticos são detectados; arquivos diferentes com o mesmo nome, não. |
| **Prévia antes de agir** | A análise roda em segundo plano e mostra quantos arquivos, duplicados e pastas novas haverá — antes de mover qualquer coisa. |
| **Nomes limpos** | `Relatório #Q4 (2).pdf` → `2026-12-03_Relatorio_Q4_2.pdf`. Sem acentos, sem espaços, com data, sem conflitos. |
| **Desfazer com um clique** | Cada operação fica registrada em JSON. O botão *Desfazer* devolve tudo ao lugar, com os nomes originais. |
| **Modo Limpar** | Cópias, prints de tela antigos, downloads incompletos, arquivos vazios e instaladores velhos, agrupados para revisão e enviados à Lixeira. |
| **Modo Simulação** | Um interruptor mostra o resultado completo sem tocar em nenhum arquivo. |
| **Visual nativo e leve** | Modo claro/escuro automático, arrastar e soltar, animações suaves, nitidez em telas com escala. |
| **Portátil** | Um único `OpusCleaner.exe`, sem instalação e sem Python. |

## Como funciona

```mermaid
flowchart LR
    A[Pasta bagunçada] -->|arrastar ou clicar| B(Análise<br/>em segundo plano)
    B --> C{Prévia}
    C -->|Modo Simulação| D[Resumo<br/>nada é movido]
    C -->|Organizar Agora| E[Documentos/&lt;Categoria&gt;]
    C -->|cópias exatas| F[Documentos/_Duplicados]
    E --> G[(historico.json)]
    F --> G
    G -->|Desfazer| A
```

1. **Leitura** — só os arquivos do nível superior da pasta. Subpastas, atalhos, arquivos ocultos e downloads em andamento são ignorados.
2. **Duplicados** — os arquivos são agrupados por tamanho; o SHA-256 só é calculado quando há empate, o que mantém a análise rápida mesmo com arquivos grandes. Entre cópias idênticas, a **mais antiga** é mantida como original. Arquivos que já existem em `Documentos/<Categoria>` (de uma organização anterior) também contam como duplicados.
3. **Destino** — arquivos únicos vão para `Documentos/<Categoria>`; cópias vão para `Documentos/_Duplicados`.
4. **Registro** — cada movimentação é gravada de forma atômica em `%APPDATA%\OpusCleaner\historico.json`.

## Modo Limpar

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dark-limpar.png">
  <img src="docs/screenshots/light-limpar.png" width="620" alt="Revisão do modo Limpar com grupos de arquivos e interruptores">
</picture>

Selecione **Limpar** no topo, solte a pasta e revise os grupos. Cada grupo mostra quantos arquivos tem e quanto espaço ocupam; passe o mouse sobre ele para ver os nomes. Os interruptores definem o que vai para a Lixeira.

| Grupo | O que entra | Padrão |
|---|---|---|
| **Temporários e downloads incompletos** | `.crdownload`, `.part`, `.partial`, `.tmp`, `.download` e arquivos `~$` do Office **com mais de 1 hora** (downloads em andamento ficam) | ligado |
| **Arquivos vazios** | arquivos com 0 bytes | ligado |
| **Cópias duplicadas** | conteúdo idêntico por SHA-256; a cópia **mais antiga é mantida** | ligado |
| **Prints de tela antigos** | imagens com nome de captura (`Screenshot`, `Captura de Tela`, `Print`, `Snip`…) **com mais de 30 dias** | ligado |
| **Instaladores antigos** | `.exe`, `.msi`, `.msix`, `.appx`, `.dmg`, `.pkg` com mais de 30 dias | desligado |
| **Pasta `_Duplicados`** | cópias já isoladas em Documentos pelo modo Organizar | desligado |

Cada arquivo entra em um único grupo, nesta ordem de prioridade. Os prazos ficam nas constantes `OLD_DAYS` e `TEMP_MIN_AGE_HOURS` de `opus_cleaner.py`.

> **Lixeira, não exclusão.** Os arquivos vão para a Lixeira do Windows e o espaço só é liberado quando você a esvazia. Até lá, o botão *Desfazer* do app (ou a própria Lixeira) traz tudo de volta para a pasta de origem.

## Telas

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/light-inicio.png" width="400"><br><sub><b>Início</b> — arraste uma pasta ou use os atalhos</sub></td>
    <td align="center"><img src="docs/screenshots/light-progresso.png" width="400"><br><sub><b>Progresso</b> — barra fina e fluida</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/dark-simulacao.png" width="400"><br><sub><b>Modo Simulação</b> — testar sem mover nada</sub></td>
    <td align="center"><img src="docs/screenshots/dark-concluido.png" width="400"><br><sub><b>Concluído</b> — resumo e <i>Desfazer</i> discreto</sub></td>
  </tr>
</table>

> O tema segue o Windows automaticamente. O botão ◐ no canto alterna entre automático, claro e escuro.

## Instalação

### Opção 1 — Executável portátil (recomendado)

1. Abra a aba **[Actions](../../actions)** deste repositório e entre no build mais recente com ✅.
2. Baixe o artefato **OpusCleaner-Windows** e extraia o `OpusCleaner.exe`.
3. Dê dois cliques. Não precisa instalar nada.

> Na primeira execução, o Windows SmartScreen pode avisar que o app não é reconhecido (ele ainda não tem assinatura digital). Clique em **Mais informações → Executar assim mesmo**.

### Linux

1. Em **[Actions](../../actions)**, abra o build mais recente de **Build Linux** e baixe o artefato **OpusCleaner-Linux**.
2. Extraia e instale (sem `sudo`; fica só no seu usuário):

```bash
tar -xzf OpusCleaner-linux-x86_64.tar.gz
cd OpusCleaner && ./install.sh
```

O app aparece no menu como **Opus Cleaner** e também pode ser aberto com `opus-cleaner`. Para remover: `./install.sh --remove`. Se preferir não instalar, rode `./OpusCleaner` direto da pasta.

> Compatível com distribuições x86_64 da geração do Ubuntu 22.04 em diante (Debian 12, Fedora 36+, Mint 21+). Em instalações mínimas pode faltar a biblioteca do cursor do Qt: `sudo apt install libxcb-cursor0`.

No Linux, as pastas Documentos, Downloads e Área de trabalho são lidas do padrão XDG (`~/.config/user-dirs.dirs`), o histórico fica em `~/.config/OpusCleaner/` e o modo Limpar usa a Lixeira do ambiente gráfico.

### Opção 2 — A partir do código-fonte

Requisitos: **Python 3.9+**.

```bash
git clone https://github.com/Malorgio/opus-cleaner.git
cd opus-cleaner
pip install -r requirements.txt
python opus_cleaner.py
```

## Gerar o executável

### Windows (local)

Dê dois cliques em **`build_windows.bat`**. Ele cria um ambiente isolado, instala as dependências e gera `dist\OpusCleaner.exe`. O comando equivalente:

```bash
pyinstaller --noconfirm --clean --onefile --windowed --name OpusCleaner --icon assets\icon.ico --add-data "assets;assets" opus_cleaner.py
```

| Opção | Efeito |
|---|---|
| `--onefile` | Um único `.exe` portátil |
| `--windowed` | Sem janela de console |
| `--icon` | Ícone do app no Explorer e na barra de tarefas |
| `--add-data` | Embute a pasta `assets` (ícone usado pela janela) |

### Automático (GitHub Actions)

Todo `push` de código na branch `main` (mudanças só em documentação são ignoradas) dispara o workflow [`build-windows.yml`](.github/workflows/build-windows.yml), que:

1. gera o `.exe` em uma máquina Windows limpa;
2. **abre o app e confirma que ele continua rodando** (teste de fumaça);
3. publica o `OpusCleaner.exe` como artefato.

Para baixar o build mais recente pelo terminal:

```bash
gh run download -n OpusCleaner-Windows -D dist-windows
```

Também é possível rodar manualmente em **Actions → Build Windows EXE → Run workflow**.

### Linux (automático)

O workflow [`build-linux.yml`](.github/workflows/build-linux.yml) gera o executável no Ubuntu 22.04, abre o app numa tela virtual (Xvfb) para confirmar que ele inicia e publica o `OpusCleaner-linux-x86_64.tar.gz` com o executável, o ícone, o atalho de menu e o `install.sh`.

```bash
gh run download -n OpusCleaner-Linux -D dist-linux
```

### macOS (opcional)

```bash
pyinstaller --noconfirm --windowed --name OpusCleaner --icon assets/icon.icns --add-data "assets:assets" opus_cleaner.py
```

> No macOS, use um Python com Tk/Qt atual (python.org ou Homebrew). O `python3` do sistema não serve para a versão clássica em Tkinter.

## Regras de organização

### Categorias

| Pasta | Extensões |
|---|---|
| `Imagens` | jpg, jpeg, png, gif, bmp, webp, tif, tiff, svg, ico, heic, heif, raw, cr2, nef, psd |
| `PDFs` | pdf |
| `Planilhas` | xls, xlsx, xlsm, xlsb, ods, csv, numbers |
| `Documentos` | doc, docx, odt, rtf, txt, md, epub, pages, ppt, pptx, pps, ppsx, odp, key |
| `Vídeos` | mp4, mkv, avi, mov, wmv, flv, webm, m4v, mpeg, mpg, 3gp |
| `Áudios` | mp3, wav, flac, aac, ogg, m4a, wma, opus, mid, midi |
| `Compactados` | zip, rar, 7z, tar, gz, tgz, bz2, xz, cab |
| `Instaladores` | exe, msi, msix, msixbundle, appx, appxbundle, iso, img, dmg, pkg |
| `Outros` | todo o resto |
| `_Duplicados` | cópias exatas (qualquer tipo) |

As categorias ficam no dicionário `CATEGORIES`, no topo de `opus_cleaner.py`, e podem ser ajustadas livremente.

### Renomeação

Formato: **`AAAA-MM-DD_NomeLimpo.ext`**, usando a data de modificação do arquivo.

| Antes | Depois |
|---|---|
| `Foto Férias 2025 (1).jpg` | `2025-07-14_Foto_Ferias_2025_1.jpg` |
| `Relatório #Q4.pdf` | `2026-12-03_Relatorio_Q4.pdf` |
| `Orçamento 2027.XLSX` | `2026-11-28_Orcamento_2027.xlsx` |
| `2026-01-10_nota.txt` | `2026-01-10_nota.txt` *(a data não é repetida)* |
| conflito com arquivo existente | `2026-12-03_Relatorio_Q4_1.pdf` |

Regras: acentos removidos (`ç → c`), espaços e símbolos viram `_`, underlines repetidos são unidos, extensão em minúsculas, nome limitado a 120 caracteres. **Nenhum arquivo é sobrescrito.**

### O que nunca é movido

- Subpastas (só arquivos soltos são organizados)
- Atalhos: `.lnk`, `.url`
- Downloads em andamento: `.crdownload`, `.part`, `.partial`, `.tmp`, `.download`
- Arquivos ocultos ou de sistema, `desktop.ini`, `Thumbs.db` e temporários do Office (`~$…`)
- A própria pasta Documentos (o app recusa organizá-la)

## Segurança e desfazer

- **Nada é apagado de vez.** No modo Organizar, duplicados vão para `Documentos\_Duplicados`; no modo Limpar, os arquivos vão para a Lixeira do sistema.
- **Arquivos em uso ficam.** Downloads ainda em andamento (temporários com menos de 1 hora) e arquivos bloqueados por outros programas não são tocados.
- **Pastas especiais corretas.** Documentos, Downloads e Área de Trabalho são localizadas pela API do Windows (`SHGetKnownFolderPath`), então funcionam mesmo quando foram movidas para o OneDrive.
- **Histórico atômico.** O registro é escrito em arquivo temporário e trocado de uma vez, sem risco de JSON corrompido.
- **Desfazer resiliente.** Se o nome original já estiver ocupado, o arquivo volta como `nome_1.ext`. Falhas pontuais ficam no histórico para uma nova tentativa, e as pastas criadas são removidas apenas se estiverem vazias.

Exemplo de registro:

```json
{
  "id": "4f1c…",
  "data": "2026-12-03T10:42:07",
  "pasta_origem": "C:\\Users\\Voce\\Downloads",
  "moves": [
    {
      "origem": "C:\\Users\\Voce\\Downloads\\Relatório #Q4.pdf",
      "destino": "C:\\Users\\Voce\\Documents\\PDFs\\2026-12-03_Relatorio_Q4.pdf",
      "tipo": "organizar"
    }
  ],
  "pastas_criadas": ["C:\\Users\\Voce\\Documents\\PDFs"]
}
```

## Arquitetura

Tudo vive em um único arquivo, dividido em quatro camadas independentes:

| Camada | Responsabilidade | Principais elementos |
|---|---|---|
| **1. Núcleo** | Regras de negócio, sem dependência de interface | `build_plan`, `execute_plan`, `build_cleanup`, `execute_cleanup`, `undo_last`, `standardize_name`, `file_hash` |
| **2. Design system** | Cores, tipografia e folha de estilo | `THEMES`, `QSS`, `ui_font` |
| **3. Componentes** | Controles desenhados à mão | `ToggleSwitch`, `Segmented`, `DropZone`, `StatusGlyph`, `Worker` |
| **4. Janela** | Fluxo de telas e navegação | `MainWindow` (início → análise → prévia/revisão → concluído) |

**Decisões técnicas**

- **PySide6 (Qt 6):** arrastar e soltar nativo, animações com `QPropertyAnimation`, detecção do tema do sistema e High-DPI. A licença LGPL permite distribuir o executável livremente.
- **Trabalho fora da UI:** hash e movimentação rodam em `QThread`; o progresso chega por sinais, então a janela nunca congela.
- **Plano antes da ação:** `build_plan` só calcula; `execute_plan` só executa o plano. É isso que torna a simulação 100% fiel ao resultado real.
- **Núcleo testável:** as funções do núcleo recebem caminhos por parâmetro (inclusive o do histórico) e podem ser testadas sem abrir nenhuma janela.

### Design

| Token | Claro | Escuro |
|---|---|---|
| Fundo | `#F5F5F7` | `#1C1C1E` |
| Card | `#FFFFFF` | `#2C2C2E` |
| Borda | `#E5E5EA` | `#3A3A3C` |
| Ação principal | `#007AFF` | `#007AFF` |
| Interruptor ligado | `#34C759` | `#30D158` |

Cantos de 14 px nos cards, tipografia **Segoe UI Variable** (com Inter e fonte do sistema como alternativas) e azul reservado exclusivamente ao botão principal.

## Estrutura do projeto

```
opus-cleaner/
├── opus_cleaner.py              # aplicativo completo (v2, PySide6)
├── opus_cleaner_classico.py     # versão 1 em Tkinter, só biblioteca padrão
├── requirements.txt             # PySide6 + PyInstaller
├── build_windows.bat            # gera o .exe com um duplo clique
├── assets/
│   ├── icon.png                 # 1024×1024, usado na janela
│   ├── icon.ico                 # Windows (16–256 px)
│   └── icon.icns                # macOS
├── packaging/linux/
│   ├── install.sh               # instala no usuário (menu + ícone)
│   └── opus-cleaner.desktop     # atalho do menu de aplicativos
├── docs/screenshots/            # imagens desta documentação
└── .github/workflows/
    ├── build-windows.yml        # build + teste do .exe a cada push
    └── build-linux.yml          # build + teste do pacote Linux
```

## Solução de problemas

<details>
<summary><b>"O Windows protegeu o computador" ao abrir o .exe</b></summary>

O executável ainda não tem assinatura digital. Clique em **Mais informações → Executar assim mesmo**. Para eliminar o aviso em distribuição pública, assine o `.exe` com um certificado de assinatura de código.
</details>

<details>
<summary><b>O antivírus bloqueou o OpusCleaner.exe</b></summary>

Executáveis `--onefile` do PyInstaller às vezes geram falso positivo. Gere o build sem `--onefile` (uma pasta com o `.exe` e as bibliotecas) ou assine o executável.
</details>

<details>
<summary><b>A primeira abertura demora alguns segundos</b></summary>

O `.exe` portátil se descompacta em uma pasta temporária a cada execução. É normal levar de 2 a 4 segundos.
</details>

<details>
<summary><b>Um arquivo não foi movido</b></summary>

Arquivos abertos em outro programa ficam bloqueados pelo Windows. O resumo final lista quais falharam; feche o programa e rode a organização de novo.
</details>

<details>
<summary><b>Onde fica o histórico?</b></summary>

Em `%APPDATA%\OpusCleaner\historico.json`. As últimas 10 operações (organizações e limpezas) ficam guardadas; o botão *Desfazer* reverte a mais recente.
</details>

<details>
<summary><b>Esvaziei a Lixeira — dá para desfazer a limpeza?</b></summary>

Não. Depois que a Lixeira é esvaziada, os arquivos deixam de existir e o *Desfazer* avisa que não os encontrou. Revise os grupos antes de esvaziar.
</details>

## Roadmap

- [ ] Assinatura digital do executável
- [ ] Release automática com o `.exe` anexado a cada tag
- [ ] Regras personalizadas por extensão direto na interface
- [ ] Organização agendada da pasta Downloads
- [ ] Desfazer seletivo (escolher qual operação reverter)

## Licença

Projeto privado. Defina uma licença (por exemplo, MIT) antes de publicar o repositório.

<div align="center">
<br>
<sub>Feito com Python e Qt · Opus Cleaner 2.1.0</sub>
</div>
