# Tinteiro Monitor (guia do usuário)

Programa gráfico (PySide6) de manutenção e monitoramento de **impressoras jato de tinta** no Linux.
Ele lê o modelo que a própria impressora informa e oferece só o que ela consegue fazer. Reúne o que
o monitor de status e a aba de manutenção do driver oferecem no Windows, e acrescenta a análise de
qualidade por scan e o histórico. O contador das almofadas é um complemento opcional.

Testado até agora numa Epson L4150 (impressora de tanque sem sensor de nível), pelo USB e pelo
Wi-Fi; os exemplos abaixo vêm dela. O guia em inglês e a proposta do projeto estão em `README.md`
e `docs/PROPOSAL.md`.

## O que faz

| Aba | Funções |
|---|---|
| Status | Estado ao vivo pela rede (SNMP): ociosa, imprimindo, erros (sem papel, papel preso, tampa aberta...), alertas, total de páginas. Status detalhado pelo USB (`escputil -s`). Tanques com **nível estimado**: você informa o nível que vê nos tanques e o programa desconta as páginas e as limpezas (ver abaixo). |
| Manutenção | Teste de bicos, limpeza de cabeça, limpeza guiada (teste → falhas? → limpeza → espera → teste), alinhamento da cabeça (assistente sobre o `escputil -a`), limpeza das guias de papel, página de teste do sistema e página de informações. |
| Almofadas | Lê, faz backup da EEPROM e zera os contadores das almofadas de tinta residual (reinkpy). |
| Contadores | Os 21 contadores do Web Config (páginas P&B e coloridas, cópias, scans, por origem) e um histórico diário. |
| Rede | Wi-Fi e Wi-Fi Direct, configurar o Wi-Fi (a impressora busca as redes, você escolhe e digita a senha), ativar ou desativar o Wi-Fi Direct, criar a fila de impressão Wi-Fi, abrir o Web Config. |
| Fila | Trabalhos nas filas USB e Wi-Fi, cancelar. |
| Qualidade | Escaneia uma página impressa e mede faixas claras e densidade do preto. |
| Informações | Firmware, número de série, MAC, hardware, filas, driver, ferramentas instaladas. |
| Configurações | Economia de energia da impressora (repouso e desligamento automático), padrões de impressão por fila (qualidade, cor, tamanho, brilho, contraste, saturação), intervalo de monitoramento, notificações, iniciar com a sessão. |
| Histórico | Tudo o que o programa fez e os erros que a impressora informou. |

Com a janela fechada, o programa continua na bandeja e avisa quando a impressora entra em erro.

## Nível de tinta estimado

Impressoras com chip ou sensor informam o nível, e o programa mostra esse valor. Impressoras de tanque
sem sensor, como a L4150, respondem "desconhecido" (o USB devolve 105% fixo). Nesse caso o nível é
**estimado**:

1. Em **Status → Informar níveis / recarga**, você informa o nível de cada tanque (0% a 100%), olhando a
   janela frontal, ou usa **Ler de uma foto dos tanques**: abra uma foto de frente e arraste um retângulo sobre
   cada janela, da linha inferior (0%) até a superior (100%). O programa reconhece a cor de cada tanque, mostra a
   linha da tinta que encontrou e preenche os valores, que ainda podem ser ajustados. Na recarga, marque
   **Recarga** (o nível vai para 100%).
2. O programa desconta o rendimento do modelo, de `data/models.toml` (na L4150, folheto L4150/L4160,
   ISO 24711/24712: **7.500 páginas por tanque de preto** e **6.000 páginas coloridas por tanque de cor**). Páginas P&B gastam
   preto; páginas coloridas gastam ciano, magenta, amarelo e também preto. Os contadores de páginas P&B e
   coloridas vêm do Web Config.
3. Cada limpeza de cabeça feita pelo programa desconta **1% de cada tanque** (a Epson não publica o valor;
   ajustável em Configurações). Limpezas feitas pelo botão da impressora não são vistas.
4. Quando você informa um nível de novo, o programa compara o que realmente baixou com o que estimou e ajusta
   o fator daquele tanque (metade do caminho até a razão observada, entre 0,3 e 3). A estimativa melhora a cada
   correção. A recarga não muda o fator.
5. **Peso pela cobertura** (`core/coverage.py`): o que o programa imprime (páginas de manutenção e o botão
   **Imprimir arquivo (mede a tinta)...** da aba Status, para PDF e PostScript) é medido antes de ir para a fila.
   O Ghostscript renderiza cada página e o programa separa C, M, Y e K pixel a pixel (cinza e preto vão só para o
   K; cor pura só para o tanque dela). Cada página pesa `cobertura ÷ 5%` de uma página de referência (5% é a
   cobertura do padrão ISO em que o rendimento da Epson se baseia), por tanque, no lugar de 1 página. As páginas
   de outros programas, do celular ou de outro PC continuam com o peso médio: o spool do CUPS só o root lê, e a
   impressora não expõe um contador de tinta por cor (ver `SESSAO_2026-12-21.md`). Imagens (PNG, JPG) não são medidas.
6. Abaixo de 20% (ajustável), o tanque fica vermelho e o programa avisa uma vez na bandeja.

A estimativa erra conforme o que se imprime (foto gasta muito mais que texto): confira o tanque de vez em quando
e corrija o nível; a foto torna essa conferência mais rápida e mais repetível.

Leitura pela foto (`core/inkphoto.py`): você escolhe o tanque (a ordem na impressora é BK, Y, M, C, e a seleção
avança sozinha) e arrasta um retângulo sobre a janela, da marca mais baixa (0%) até a mais alta (100%). **A cor não
é usada para reconhecer o tanque**: numa L4150 de verdade a tinta amarela, magenta e ciano aparece cinza escura
pela janela, e a parte vazia, em cima, é clara e com um leve tom. O programa mede dois perfis verticais no meio da
janela (escuridão e saturação), fica com o que separa melhor tinta e vazio (limite de Otsu) e sobe a partir do
fundo até a tinta acabar por pelo menos 10% da altura (uma marca de graduação ou um reflexo é mais fino). Se não
há fronteira visível (janela toda cheia ou toda vazia), a confiança é 0 e a tela mostra "?" em vez de afirmar.

Validação em 3 fotos reais da L4150 (uma de perto, na vertical, e duas da impressora inteira, com os tanques
pequenos no quadro), tiradas no mesmo minuto, ou seja, com os mesmos níveis reais. Lidos pelo programa:

| Tanque | Foto de perto | Foto larga 1 | Foto larga 2 | Diferença entre as fotos |
|---|---|---|---|---|
| BK | 50,8% | 50,4% | 49,6% | 1,2 ponto |
| Y | 35,4% | 36,7% | 37,1% | 1,7 ponto |
| M | 29,2% | 31,2% | 33,3% | 4,1 pontos |
| C | 47,5% | 50,4% | 51,7% | 4,2 pontos |

Isso mede **consistência** entre fotos (média de 2,8 pontos), não exatidão contra o nível verdadeiro, que não
tenho como medir. A linha lida cai na fronteira visível da tinta nas duas fotos conferidas a olho. Fotos largas
e escuras dão menos contraste (confiança 0,6 a 0,8); a de perto é melhor. O 0% é a marca mais baixa da janela (a barra logo abaixo do triângulo ▼, que aponta para ela), conforme
a foto do dono da impressora; o 100% é a barra do topo.

Na tela de Status o tanque preto é desenhado 1,8 vez mais largo, com a mesma altura: a garrafa de preto tem
127 ml e as coloridas 70 ml (folheto da L4150), e o manual da Epson desenha a janela do preto mais larga.

Testes sem impressora (11): `cd monitor && QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v`.

## Como acessa a impressora

- **Rede** (preferida, não ocupa o USB): SNMP (UDP 161) para o status e o Web Config (HTTP)
  para contadores, rede e configurações. A impressora é encontrada por mDNS (avahi) ou pelo
  endereço informado em Configurações.
- **USB**: `escputil` (gutenprint) para teste de bicos, limpeza, status e alinhamento, e a
  reinkpy para a almofada. Toda operação pelo USB espera a fila esvaziar, recusa rodar enquanto
  a impressora imprime (pelo SNMP) e fecha o Epson Printer Utility. Acessar a L4150 no meio de
  uma impressão faz ela reiniciar o USB.

## Instalação

**Arch / CachyOS / Manjaro**

```bash
cd packaging/arch && makepkg -si
```

Para o driver e o scanner, instale também do AUR `epson-inkjet-printer-escpr` e `epsonscan2`.

**Debian 13+, Ubuntu 24.04+**

```bash
docker run --rm -v "$PWD":/src -w /src debian:trixie packaging/debian/build-deb.sh   # ou rode direto num Debian
sudo apt install ./dist/tinteiro-monitor_*_all.deb
```

No Ubuntu 24.04 o PySide6 não está nos repositórios: na primeira execução o lançador instala o
`PySide6-Essentials` do PyPI em `~/.local/share/tinteiro-monitor/qt` (cerca de 100 MB). O driver é o
pacote `printer-driver-escpr`; o `epsonscan2` vem do site da Epson.

**Sem instalar (desenvolvimento)**

```bash
cd src && python3 -m tinteiro_monitor
```

## reinkpy (contador da almofada)

A [reinkpy](https://codeberg.org/atufi/reinkpy) é AGPL-3.0-or-later e não vem com o programa.
Na aba Almofadas, **Instalar reinkpy** cria `~/.local/share/tinteiro-monitor/venv` e instala a
biblioteca do Codeberg (precisa de `git` e internet). O programa a executa num processo
separado (`core/waste_helper.py`), sem importá-la.

O limite das almofadas não é publicado pela Epson. As barras usam como referência os valores em
que uma L4150 travou (10921 e 13328), ajustáveis em Configurações.

## Limitações

- **Alinhamento da cabeça**: usa o modelo ET-2700 do gutenprint, que avisa que o procedimento não
  é aprovado pela Epson. A conversa com o `escputil` foi testada com um `escputil` simulado que
  segue o código do gutenprint 5.3.5; **ainda não foi feito numa L4150**. Nada é gravado sem
  escolher *Salvar* no fim.
- **Limpeza profunda (Power Cleaning)**: não disponível; o comando da Epson não é público.
- **Nível de tinta**: estimado, não medido (a L4150 não tem sensor). Ver *Nível de tinta estimado*.
- Testes de 2026-12-16 (29 verificações automáticas na janela, com a impressora real): leituras,
  status pelo USB, backup da EEPROM, contadores, rede, padrões da fila, configurações, análise
  de qualidade, notificação de erro, teste de bicos e página de informações impressos pelo
  programa, e a recusa de usar o USB enquanto a impressora imprime. Testados só com o envio
  simulado (a janela conduz os passos, mas nada foi gravado na impressora): reset da almofada,
  configurar o Wi-Fi, ativar/desativar o Wi-Fi Direct, alinhamento (com `escputil` simulado) e a
  limpeza guiada. Economia de energia foi testada reenviando os valores atuais.

## Dados do programa

- Configurações: `~/.config/tinteiro-monitor/settings.json`
- Histórico, backups da EEPROM, scans e certificados HTTPS fixados: `~/.local/share/tinteiro-monitor/`
- Na primeira execução, os dados do nome antigo (`l4150-monitor`) são copiados para cá; as pastas antigas
  ficam como estavam.

## Licença

Apache 2.0. Usa em tempo de execução o escputil (gutenprint, GPL), o CUPS, o SANE e o PySide6 (LGPL).
