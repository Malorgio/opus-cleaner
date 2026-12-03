# Changelog

Todas as mudanças relevantes do Opus Cleaner. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto usa [versionamento semântico](https://semver.org/lang/pt-BR/).

## [2.1.0] — 2026-12-03

### Adicionado
- **Versão para Linux**: pacote `.tar.gz` com executável, `install.sh` (sem sudo) e atalho de menu, gerado e testado no GitHub Actions.
- Pastas do sistema lidas pelo padrão XDG no Linux (inclusive nomes traduzidos, como "Documentos").
- **Modo Limpar**, escolhido no novo controle segmentado do topo (*Organizar | Limpar*).
- Grupos revisáveis, cada um com interruptor: temporários e downloads incompletos, arquivos vazios, cópias duplicadas, prints de tela antigos, instaladores antigos e a pasta `_Duplicados`.
- Os arquivos vão para a **Lixeira do sistema**, nunca são excluídos de forma permanente, e o *Desfazer* os traz de volta.
- Proteções: downloads em andamento (menos de 1 hora) e prints recentes não são tocados.

## [2.0.0] — 2026-12-03

### Adicionado
- Nova interface em **PySide6 (Qt 6)** com visual minimalista: cards com cantos de 14 px, tipografia Segoe UI Variable e azul `#007AFF` só no botão principal.
- **Modo claro/escuro automático**, com alternância manual (◐) e barra de título escura no Windows.
- **Arrastar e soltar** pastas, além dos atalhos para Downloads e Área de Trabalho.
- **Prévia** com métricas: arquivos encontrados, duplicados detectados e pastas que serão criadas.
- **Interruptor animado** para o Modo Simulação e botão "Organizar de verdade" após simular.
- Barra de progresso fina com animação e transições suaves entre as telas.
- Detecção de duplicados também contra arquivos já organizados em execuções anteriores.
- Ícone próprio (`.ico`, `.icns`, `.png`).
- Build automático do `.exe` portátil no GitHub Actions, com teste de abertura.

### Alterado
- Categorias renomeadas: `PDFs`, `Documentos` (texto e apresentações), `Vídeos` e `Áudios`.

## [1.0.0] — 2026-12-03

### Adicionado
- Primeira versão em Tkinter, só com a biblioteca padrão (`opus_cleaner_classico.py`).
- Duplicados por SHA-256, organização por categoria, renomeação `AAAA-MM-DD_Nome.ext`, simulação (Dry Run) e desfazer via JSON.
