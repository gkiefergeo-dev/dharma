<img src="img/dharma_logo.png" alt="DHARMA – Drill Holes, Area Ranking, Mapping & Analysis" width="640">

# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis

**A mineral-exploration workflow for QGIS** – from public base maps and mining claims to data intelligence on mineral potential and field databases (mapping, geochemistry, trenches, drilling), all in one GeoPackage per project.

- **Author:** Gustavo Kiefer – geologist, Belo Horizonte, Brazil
- **License:** GNU GPL v2 or later (see [LICENSE](LICENSE))
- **Install:** QGIS → *Plugins → Manage and Install Plugins* → search for **DHARMA** (enable *Show also experimental plugins*)
- **Issues and suggestions:** [issue tracker](https://github.com/gkiefergeo-dev/dharma/issues)

| Tab | What it does |
|---|---|
| 1 · Bases | Downloads and updates public base layers (ANM SIGMINE, SGB/CPRM 1:1M geology, Geobank occurrences, USGS MRDS, Major Deposits, critical minerals, mineral facilities and VMS, airborne geophysics) from a customizable catalog, in one folder with daily versions and a version inventory; catalogue of online services (WMS/WFS/XYZ/vector tiles/ArcGIS REST) and portals registered as QGIS Browser connections |
| 2 · Project | Creates the project GeoPackage + QGIS project from one or more ANM claims or a central coordinate |
| 3 · Data Intelligence | Pages Analysis · Potential · Ranking · Heat map · Details · Export, each with a tip box: reads the neighbourhood (Geobank occurrences, USGS deposits, mining claims, 1:1M lithology refined by SGB 1:250k/1:100k/1:50k maps fetched for the area, SGB regional geochemistry, mineral provinces, gold districts and structures), scores the mineral potential on geological criteria only, ranks free ground and claims in availability 1, 2, 3… by geological prospectivity, favourability heat maps, REPEM polygons for free ground and an Excel workbook with the justification of each score |
| 4 · Mapping | Outcrop points (lithology, structures, alteration, mineralization, magnetic susceptibility) and a Structural sub-tab: stereonets with Kamb contours, rose diagrams, mean attitude, beta axis, strike/dip symbols |
| 5 · Geochemistry | Stream sediments, soil, sediments and rocks; lab-certificate import; data analysis with anomaly thresholds (percentiles, Tukey, MAD, C–A fractal), iso-grade grids and contours, anomalous zones, catchment basins and multi-element statistics |
| 6 · Trenches | Trench layout (start, azimuth, length), descriptions and channel samples |
| 7 · Drilling | Collar (with hole type: DDH, RC, Auger…), survey, lithology and assays with validation; import of the full drill database (Collar, Survey, Litho, Assay at once, long or wide assay tables); project data filled in automatically |
| 8 · QAQC | Database audit, sampling plan with controls, standards library, batch approval and industry-standard charts: CRM control charts, z-scores and bias, blanks and carry-over, duplicates (HARD, Thompson–Howarth, relative difference) and check assays (RMA, Q-Q) |
| 9 · Cross Sections | Vertical sections from plan traces (drawn, imported, point + azimuth, or along a hole; typical, serial or fence), with clipping window, view direction and vertical exaggeration; drillholes with lithology and assay bars, topography from a DEM, surface geology, apparent dips and trenches; interpretation tools (contacts, faults, ore bodies) and 3D export (GeoPackage, DXF, CSV) for explicit modelling |
| 10 · 3D Viewer | View-only 3D drillholes coloured by lithology group, lithology, grade percentiles or hole type, with topography (from collars or a DEM): offline HTML viewer, or one click to open a QGIS 3D map view with the DEM as terrain |
| 11 · SIGMINE Search | Search the ANM mining-rights database by process number (single or pasted list), holder, CPF/CNPJ (from your own process → CNPJ table, since the public SIGMINE has no document field), commodity, phase, state, use, last event and its date, year and area; spatial filters with buffer: point + radius, project area, features of any layer, map extent, neighbours of a claim, municipality. Summary by holder, commodity and phase; results to the map (coloured by phase), Excel, CSV or GeoPackage |

The public data sources cover **Brazil**; the field databases work anywhere (any datum/UTM zone, converted to the project CRS). The user interface is **bilingual – Portuguese (Brazil) and English**: it follows the QGIS language automatically, or choose it in *Plugins → DHARMA → Idioma / Language…* (restart QGIS to switch). No external Python dependencies – Windows, macOS and Linux, QGIS 3.22+ and QGIS 4.

> Data Intelligence suggestions are indicative, based on regional public data. They are not resource estimates and do not replace geological assessment. Always confirm claim status with ANM before filing.

*DHARMA is an independent personal project. It is not affiliated with, endorsed by, or developed for any company.*

---

## Em português

**DHARMA** é um plugin para o QGIS (Windows, macOS e Linux), criado por **Gustavo Kiefer**, geólogo, Belo Horizonte. É o sucessor do DARMA.
O nome vem do sânscrito *dharma* (धर्म), cuja raiz *dhṛ* significa "sustentar, segurar":
"aquilo que sustenta" – aqui, a base de dados que sustenta cada decisão da pesquisa mineral. A sigla
lê-se **D**rill **H**oles, **A**rea **R**anking, **M**apping & **A**nalysis: o *DH* do cartão do logo é o furo de sondagem e o *ARMA*, o resto da rotina – ranquear áreas, mapear, analisar.

O plugin organiza a rotina de um projeto de exploração mineral em dez módulos, na ordem dos trabalhos:
**1 Bases** (bases públicas de fundo) → **2 Projeto** (GeoPackage + projeto QGIS a partir de processos ANM ou coordenada) → **3 Data Intelligence** (potencial mineral e alvos para requerimento) → **4 Mapping** → **5 Geochemistry** → **6 Trenches** → **7 Drilling** → **8 QAQC** → **9 Cross Sections** → **10 3D Viewer** → **11 SIGMINE Search**.
A barra de navegação abaixo do cabeçalho (◀ módulo anterior · lista de módulos · próximo ▶) leva a qualquer módulo
com um clique, mesmo com o painel estreito. O botão de alerta ao lado abre o **Diagnóstico**.

## Compatibilidade

| | |
|---|---|
| Sistemas | **Windows 10/11** e **macOS** (Intel e Apple Silicon). O QGIS não existe para iPhone/iPad. |
| QGIS | 3.22 ou superior. Pronto para o QGIS 4 (Qt6): enums com escopo e `qgis.PyQt` em todo o código. |
| Planilhas | CSV com `,` `;` ou tab, em UTF-8 ou Windows-1252 (CSV salvo pelo Excel), e Excel `.xlsx` |
| Caminhos | Nomes de arquivo higienizados (sem `: / \ ? *`), para funcionar no Windows e no Mac |
| Rede | Downloads pelo gerenciador de rede do QGIS (usa o proxy configurado no QGIS – redes corporativas) |

### Idioma / Language
A interface é bilíngue: **português** e **inglês**. Por padrão segue o idioma do QGIS (português se o QGIS estiver em
português; inglês nos demais). Para fixar um idioma: *Complementos → DHARMA → Idioma / Language…* e reinicie o QGIS.
Só os textos da interface, relatórios e planilhas mudam; os dados gravados nos bancos (litologias, tipos de amostra,
fases do SIGMINE, nomes das tabelas e campos) ficam iguais nos dois idiomas, então um mesmo projeto abre em qualquer um.
Nomes de camadas e grupos criados no mapa saem no idioma em uso. As traduções estão em `i18n/en.json` (o texto em
português é a chave); um texto que ainda não tenha tradução aparece em português.

### Diagnóstico e versões antigas
**DHARMA → Diagnóstico do ambiente** (menu Complementos, ou o botão de alerta na barra de navegação) gera um
relatório para copiar: sistema, QGIS, Qt, Python, numpy, GDAL e formatos, permissão de escrita nas pastas e
**conflitos com versões antigas** (complemento DARMA/DHARMA antigo em outra pasta). Se uma versão antiga registrou o mesmo provedor de Processamento
(`dharma`), o DHARMA atual assume o provedor (para nunca abrir o algoritmo antigo) e avisa qual pasta desativar.
No Windows, uma base aberta no QGIS fica travada: se a versão do dia não puder ser substituída, a nova é gravada
ao lado com a hora (`…_AAAAMMDD_HHMMSS.gpkg`) e passa a ser a usada. O mesmo vale para as exportações de seções
em 3D (DXF, GeoPackage, CSV) abertas em outro programa.

**Rodar autoteste** (na janela do diagnóstico) confere uma instalação nova em 1 minuto: cria numa pasta temporária,
com acento e espaço no nome, um banco de sondagem sintético e passa por auditoria QAQC, intercepções, exportação
Leapfrog/Datamine, visualizador 3D, Excel e CSV do Excel do Windows (cp1252), busca no SIGMINE (base sintética),
pacote QField, estereograma e gravação por cima de um arquivo em uso. Mostra ✓/✗ por etapa (com o erro, se houver)
e apaga a pasta no fim. Não mexe nos seus dados nem usa internet. Copie o resultado e envie se algo falhar.

---

## Aba 1 · Bases de fundo

Escolha uma **pasta das bases** (ela serve a todos os projetos), marque as bases e clique em
**Baixar / atualizar marcadas**. Cada base vira um GeoPackage datado:

```
<pasta das bases>/<BASE>/00_raw/            downloads brutos datados
<pasta das bases>/<BASE>/01_unzipped/<data> extração
<pasta das bases>/<BASE>/02_gpkg/<base>_AAAAMMDD.gpkg   uma versão por dia (a mais nova é usada)
<pasta das bases>/<BASE>/99_logs/atualizacoes.log
<pasta das bases>/00_inventario_versoes.csv  inventário central: data, hora, base, arquivo, feições, MB, fonte
<pasta das bases>/AEROGEOFISICA_IMAGENS/     imagens geofísicas (pasta sugerida)
<pasta das bases>/dharma_bases.json         seu catálogo (editável)
```

**Versionamento:** todo download fica nesta pasta única, com uma versão por dia. As versões antigas de
GeoPackage são mantidas (configurável no algoritmo); a coluna *Versões* da lista mostra quantas existem, e
**Versões da base…** (ou duplo clique) lista data, feições e tamanho e carrega uma versão antiga no mapa.
**Inventário de versões** abre o `00_inventario_versoes.csv`.

Catálogo padrão:

| Base | Fonte | Marcada por padrão |
|---|---|---|
| SIGMINE – processos minerários | ANM, dados abertos (ZIP) | sim |
| Geologia do Brasil 1:1M, base SIG completa (todas as camadas do ZIP) | SGB/CPRM, RIGeo | sim |
| Ocorrências minerais (Geobank) | SGB, ArcGIS REST | sim |
| Depósitos minerais – USGS MRDS (recorte Brasil) | U.S. Geological Survey, `mrds-csv.zip`; o DHARMA recorta o Brasil, traduz as substâncias e grava pontos | sim |
| Depósitos minerais maiores do mundo – USGS OFR 2005-1294 | USGS (CSV ZIP; alternativa: ArcGIS REST) | sim |
| Minerais críticos – USGS PP 1802 (minas, depósitos e distritos) | USGS/ScienceBase (shapefile ZIP; alternativa: ArcGIS REST) | sim |
| Minas do mundo – USGS Mineral Facilities (fora dos EUA) | USGS, ArcGIS REST (só minas; usinas ficam de fora) | sim |
| Sulfetos maciços vulcanogênicos – USGS VMS | USGS, ArcGIS REST | não |
| Geoquímica regional do SGB – concentrado de bateia, pintas de ouro, sedimento de corrente | SGB, ArcGIS REST (recorte pela área do projeto) | sim |
| Geoquímica regional do SGB – solo e rocha | SGB, ArcGIS REST | não |
| Províncias minerais | SGB, ArcGIS REST | sim |
| Estruturas 1:1M (falhas, zonas de cisalhamento, lineamentos) | SGB, ArcGIS REST | sim |
| Kimberlitos e minerais indicadores de diamante | SGB, ArcGIS REST | não |
| Aerolevantamentos geofísicos (áreas dos projetos) | SGB, ArcGIS REST | sim |
| Aerolevantamentos (camada 1), geofísica terrestre, geocronologia, furos de sondagem, afloramentos | SGB, ArcGIS REST | não |

- **Adicionar base…:** inclui qualquer fonte: ZIP com shapefiles (URL), camada ArcGIS REST (`…/MapServer/0`), WFS, OGC API Features ou arquivo no computador.
- **Editar catálogo:** abre o `dharma_bases.json` no editor do sistema. **Restaurar padrão:** volta ao catálogo original e guarda uma cópia `.bak`.
- O download roda pela Caixa de Ferramentas (barra de progresso e botão cancelar). Se uma base falhar, as outras seguem normalmente.
- **USGS MRDS:** base mundial de minas, depósitos e ocorrências do USGS (sem atualização sistemática desde 2011). O arquivo é baixado inteiro (algumas dezenas de MB) e só o Brasil é gravado. A situação do registro vira a convenção do Geobank: *Producer/Past Producer* = depósito/mina, *Prospect* = ocorrência, *Occurrence* = indício; usinas (*Plant*) ficam de fora. Se o download falhar, baixe `mrds-csv.zip` no navegador e, em *Editar catálogo*, troque na base `usgs_mrds` o `"tipo": "zip"` por `"arquivo"` e a `"url"` pelo caminho do arquivo baixado.
- **Log de importação (USGS e ArcGIS):** cada tentativa aparece como *Fonte i de N (rótulo): url*; se uma fonte falha, o log diz o motivo e passa para a alternativa. Ao fim mostra lidos, fora do Brasil, sem coordenada, usinas, sem substância e gravados. Se todas falharem, a mensagem lista o erro de cada fonte e dá a dica de proxy e de download manual. O inventário registra a fonte que funcionou.
- Bases novas de versões futuras do plugin entram sozinhas no seu catálogo personalizado; para esconder uma, liste o `id` em `"_ocultas"` no `dharma_bases.json`.

**Estilos padrão** (gravados dentro do próprio GeoPackage, por isso a camada abre estilizada em qualquer projeto):
- **SIGMINE:** só contorno, linha preta de 0,26 mm, sem preenchimento.
- **Base SIG 1:1M do SGB:** abrem **ligadas** só a litologia, as estradas (marrom) e a hidrografia (azul: rios em linha azul e rios largos com preenchimento azul-claro). As demais camadas (limites, áreas urbanas) carregam **desligadas**.
- **Ocorrências minerais:** cor pela **substância principal** (a primeira listada). Os bens mais relevantes recebem cores convencionais (ouro dourado, cobre acobreado, ferro vermelho-escuro, manganês roxo, grafita preta, lítio rosa, diamante ciano...). Os demais recebem a cor da classe utilitária. A legenda mostra a contagem de ocorrências.
- **Ordem no painel de camadas:** pontos em cima, depois linhas, contornos e, no fundo, a geologia.
- **Geologia 1:1M:** categorizada pela **sigla da unidade** (`SIGLA_UNID`), com as cores de idade do **USGS** (esquema americano, USGS TM 11-B1 / FGDC-STD-013-2006). A idade vem do prefixo da sigla (Q, N, E, K, J, T, P, C, D, S, O, Є, NP, MP, PP, A) ou, na falta dele, dos campos de idade. Unidades da mesma idade recebem variações leves de tom. A legenda mostra "sigla – nome [idade]", em ordem do mais novo para o mais antigo.
- O botão **Reaplicar estilos padrão** restaura esses estilos nas bases já carregadas.

### Serviços online e portais
O quadro **Serviços online e portais** lista serviços que não são baixados: geologia do SGB (GeoSGB WMS em
1:1M, 1:250k, 1:100k/1:50k, estaduais, aerogeofísica, relevo), USGS (Major Deposits e minerais críticos em
WFS/WMS, MRDS, mapa global e serviços ArcGIS REST), Macrostrat (vector tiles e XYZ), OneGeology CGMW, BRGM
(Andes, África), serviços geológicos da Colômbia e do México e os serviços estaduais da Austrália (SARIG, NSW,
Queensland, Victoria, Northern Territory, Tasmânia, WA). **Conectar marcados no Navegador** cria as conexões
(prefixo "DHARMA ·") no painel Navegador do QGIS; **Abrir no mapa** adiciona as camadas de tiles ao vivo;
**Abrir página** abre portais e APIs. Para guardar versões diárias de uma camada WFS/ArcGIS, inclua-a com
*Adicionar base…*. Parte da lista veio da planilha de fontes do usuário e parte de plugins publicados
(*Mineral Exploration Web Services*, *Acervo SIG – CPRM*, *DBDG INDE*).

### Aerolevantamentos geofísicos da área
O botão **Aerolevantamentos geofísicos da área…**, na aba Projeto, lista os levantamentos do SGB que cobrem
a área (título, métodos, ano, espaçamento das linhas, % da área coberta, situação) e abre no navegador a pasta
oficial das imagens. O download automático dos GeoTIFF foi retirado na 0.16: os links do SGB mudaram de
servidor e o método não funcionava de forma confiável. Sugestão: guarde as imagens em
`<pasta das bases>/AEROGEOFISICA_IMAGENS`.

**Dados de linha (XYZ) para o Data Intelligence (0.19):** a coluna *Dados XYZ* mostra o tamanho do arquivo do
SGB para os 125 levantamentos com XYZ publicado no GeoSGB. Selecione um e clique em **Baixar XYZ e recortar
para o projeto**: o plugin pede confirmação (os ZIPs vão de poucos MB a alguns GB), baixa o ZIP uma vez para
`<pasta das bases>/AEROGEOFISICA_XYZ`, lê os .XYZ sem descompactar e grava só os pontos da área + 20 km
(afinados a um ponto a cada ~50 m) em `aerogeofisica_<id>.gpkg`, na pasta do projeto, com os canais que
reconhece: magnético (MAGIGRF, MAGCOR…), K, eTh, eU e contagem total. Coordenadas em graus (LONG/LAT) ou UTM
(X/Y) com o fuso declarado no cabeçalho (MC= ou ZONA); arquivos sem coordenada reconhecível são recusados com
aviso, nunca adivinhados. O índice dos arquivos (`aerogeofisica_xyz.json`) vem do catálogo do plugin
*Acervo Aerogeofísico SGB*, de Blenda Bastos, sob licença MIT (texto da licença dentro do próprio arquivo).

**Produtos aerogeofísicos (0.21):** no mesmo diálogo, **Gerar produtos…** transforma os pontos recortados em
grades GeoTIFF de 100 m no CRS do projeto (pasta `aerogeofisica_produtos/`) e carrega o grupo
*DHARMA – Aerogeofísica (produtos)*:
- magnetometria: campo anômalo, 1ª derivada vertical (FFT, depois de continuar o campo 1 célula para cima para
  atenuar o ruído de linha), amplitude do gradiente horizontal (contatos), amplitude do sinal analítico (corpos,
  sem depender da direção do campo – perto do equador magnético a redução ao polo é instável e não é feita) e
  derivada tilt (bordas no zero, independe da profundidade);
- gamaespectrometria: K, eTh, eU, contagem total, razão K/eTh, **potássio anômalo Kd** (Saunders et al. 1987;
  Pires 1995), **fator F** = K·eU/eTh (Efimov 1978) e o **ternário K-eTh-eU** em RGB (P2–P98);
- **lineamentos magnéticos:** zero da derivada tilt onde o gradiente horizontal passa do P70 e do nível de ruído
  (mediana + 3 desvios absolutos), trechos de 5 células ou mais, e a **densidade de lineamentos** (km/km², janela
  de 1 km).
Com as grades geradas, o potencial (Data Intelligence) e o ranking usam duas evidências novas: Kd alto (acima do
P90 da janela e de 0,15) para ouro, cobre e prata, e densidade alta de lineamentos (P95) para os bens de controle
estrutural. Rode a análise de novo depois de gerar os produtos.

## Aba 2 · Projeto

1. Defina a **pasta dos projetos** (uma vez só).
2. Dê um **nome** ao projeto e escolha a base **SIGMINE** (a mais recente da pasta de bases, uma camada carregada ou um arquivo).
3. Defina a área por um destes modos:
   - **Direito(s) minerário(s):** digite um ou mais processos ANM (um por linha, ou separados por `;` ou `,`; aceita `999.123/2015`, `999123/2015` ou `9991232015`) ou importe a lista de CSV/Excel (coluna PROCESSO, ou NUMERO + ANO). A área é o polígono do processo ou a união dos polígonos. Os processos não encontrados são listados.
   - **Coordenada central**, em UTM (datum + zona) ou em lat/long decimal: se o ponto cair em processo(s), a área é esse(s) processo(s); se não, é um círculo de **raio R km**. Os processos vizinhos dentro do raio aparecem como "vizinho".
4. **Localizar no SIGMINE** mostra a prévia no mapa e a tabela dos processos (titular, fase, substância, área).
5. **Criar projeto** gera a pasta `<projetos>/<Nome>/` com:
   - `<Nome>.gpkg`: área do projeto, processos ANM, centro e o banco de sondagem;
   - `<Nome>.qgz`: projeto QGIS já montado (grupo do projeto + grupo "Bases de fundo") no **CRS SIRGAS 2000 / UTM da área**. O CRS pode ser trocado em "Alterar…".

**Abrir projeto existente…** aceita o `.qgz` ou o `.gpkg`. Se faltar o `.qgz`, ele é recriado. A aba Sondagem já fica ligada ao projeto.

## Aba 3 · Data Intelligence

Faz uma leitura automática da vizinhança do projeto e sugere o potencial mineral que os dados públicos sustentam, **só por critérios geológicos** (sem valoração em reais). A navegação é um quadro de seis botões – **1 · Análise**, **2 · Potencial**, **3 · Ranking**, **4 · Mapa de calor**, **5 · Detalhes**, **6 · Exportar** – e cada página abre com uma dica do que faz e do que gera; as de resultado ficam ativas depois de rodar a análise.

1. **Ponto de partida:** o projeto ativo (centro e área gravados no GeoPackage), a área localizada na aba Projeto (prévia) ou um ponto qualquer (lat/long digitada ou clique em *Escolher no mapa*).
2. **Raio de busca** em km ou m (atalhos 2, 5, 10, 20 e 50 km), a partir do centro ou do limite da área do projeto.
3. **Analisar vizinhança** cruza três linhas de evidência:
   - **Ocorrências minerais** do Geobank e **depósitos do USGS** (MRDS, depósitos maiores do mundo, minerais críticos, minas do mundo e VMS, as que estiverem baixadas): peso pela importância (depósito > ocorrência > indício), pelo status (mina, garimpo) e pela distância. O registro do USGS do mesmo bem a até 1 km de uma ocorrência do Geobank é tratado como o mesmo local: não soma peso, mas a ocorrência aparece como *confirmada pelo USGS*. Registros que só existem no USGS somam evidência com peso 0,8 (posição menos precisa) e aparecem como quadrados no mapa; a tabela de ocorrências tem a coluna *Fonte*;
   - **Processos do SIGMINE como prova de mineralização:** só contam os processos com lavra do bem (concessão de lavra, lavra garimpeira, requerimento de lavra, licenciamento), pela distância; os do próprio projeto contam em dobro. Requerimentos e autorizações de pesquisa mostram interesse, não mineralização, e **não pontuam**;
   - **Geologia de detalhe do SGB (1:50.000, 1:100.000, 1:250.000)**, opção desligada por padrão desde a 0.20.2 (marque quando quiser): as cartas de semidetalhe do GeoSGB são consultadas no geoportal do SGB **só no retângulo do raio** e guardadas em `geologia_detalhe_sgb.gpkg` na pasta do projeto (reaproveitadas por 30 dias). Cada ponto usa a folha mais detalhada que o cobre; na afinidade litológica, L = (1 − w)·L₁ₘ + w·L_detalhe, com w = 0,7 × fração do raio coberta pelo detalhe; nos candidatos a alvo, onde a folha de detalhe cobre o bloco, ela substitui a 1:1M. Sem internet, a análise segue só com a 1:1M e avisa. Desempenho (0.20.1): o download pede só os campos usados e a geometria já generalizada (~10 m) pelo servidor; se a folha mais detalhada cobre ≥ 97% da área, as escalas menores não são baixadas nem processadas; o download tem limite de 90 s. No ranking, a folha de detalhe também substitui a 1:1M onde cobre o alvo. Na 0.20.2: cada pedido ao geoportal tem limite de 40 s, o botão **Parar** interrompe a análise e o arquivo `DHARMA_intel/analise_log.txt` da pasta do projeto registra o tempo de cada etapa.
   - **Geologia 1:1M:** afinidade rocha → bem mineral (itabirito → Fe, pegmatito → Li/Ta/Be/gemas, komatiito/greenstone → Au/Ni, carbonatito → Nb/P/ETR, kimberlito → diamante, xisto grafitoso → grafita…), ponderada pela fração da área coberta pela unidade.
   - **Bases complementares do SGB** (quando baixadas na aba Bases), com download direto e recorte pela área:
     - **geoquímica regional:** concentrado de bateia (minerais de minério por coluna ou texto; magnetita, ilmenita, zircão e outros pesados comuns são ignorados), contagem de pintas de ouro, sedimento de corrente, solo e rocha. Os elementos são reconhecidos pelo nome da coluna (`Au_ppb`, `Cu_ppm`…) ou no formato longo; anomalia = acima do **P95 regional** (raio + 25 km, mínimo de 20 amostras). As → ouro como farejador;
     - **províncias minerais** e **províncias e distritos auríferos do Brasil** (SGB, 2022): o bem da província soma quando a área está dentro (1,0) ou no raio (0,6); nos distritos auríferos o bem é o ouro;
     - **estruturas 1:1M:** zonas de cisalhamento, falhas e lineamentos perto da área, só para bens de **controle estrutural** (ouro, cobre, chumbo-zinco, tungstênio, fluorita…);
     - **kimberlitos e minerais indicadores** para diamante.
   - **Aerogeofísica do SGB** (opção ligada por padrão; usa os `aerogeofisica_*.gpkg` do projeto, criados na aba Projeto): em células de 250 m, com percentis da própria janela (raio + 5 km) e só quando ≥ 3 pontos e ≥ 40% da célula passam do limiar: **K/eTh ≥ P90 com K ≥ P75** (alteração potássica) → ouro e cobre; **eU ≥ P97,5 com eU/eTh ≥ P90** → urânio; **eTh ≥ P97,5** → terras raras; **magnético ≥ P95** → ferro (e, com peso menor, cobre/ouro tipo IOCG). Entra com 10% na nota (renormalizado) e na geoquímica regional do Ranking; camada `intel_aerogeofisica` no mapa.
     A geoquímica só entra na nota de um bem que as amostras conseguem detectar (ferro não perde nota porque a bateia não mede ferro). As camadas `intel_geoq_regional`, `intel_estruturas` e `intel_provincias` vão para o mapa.

**O que aparece:**
- **Panorama:** ocorrências, depósitos/minas, processos vizinhos, % do raio sem processo, áreas em disponibilidade, unidades geológicas.
- **Potencial mineral sugerido:** nota de 0 a 100 (45% ocorrências e depósitos, 30% litologia, 25% lavras do bem; com as bases complementares entram geoquímica regional 12%, aerogeofísica 10%, província 5% e estruturas 8%, pesos renormalizados; bônus quando as linhas convergem) e confiança alta/média/baixa (3, 2 ou 1 linha de evidência), sempre com as evidências por extenso. Ao clicar num bem, as ocorrências e os processos dele ficam em destaque no mapa.
- **Candidatos a alvo:** a área livre do raio (sem processo no SIGMINE) é dividida em blocos (1.000 ha por padrão, ajustável) e entra junto com as áreas em **disponibilidade** e **aptas para disponibilidade** (processos com mais de um polígono são unidos).
- **Ranking (1 = melhor):** roda sozinho depois da análise (e de novo com *Ranquear de novo*, depois de mudar os pesos). Cada área livre e cada disponibilidade recebe uma **nota de prospectividade geológica (0–100)**, análise multicritério com pesos editáveis (perfis *Equilibrado*, *Mineralização primeiro*, *Conceitual (geologia + estruturas)*, *Distrito produtor*, *Geoquímica (projeto + regional)*, *Geofísica (aerolevantamentos)* ou personalizado):
  - **Geologia favorável:** afinidade das litologias que ocupam o alvo com o bem;
  - **Mineralização no alvo:** ocorrências, depósitos, minas e garimpos do bem dentro do alvo ou a até 2 km;
  - **Distrito mineral:** depósitos, minas e lavras do mesmo bem a até 10 km;
  - **Geoquímica do projeto:** amostras do projeto acima do P90 no alvo (área amostrada sem anomalia rebaixa; sem geoquímica, o critério sai da conta);
  - **Geoquímica regional (SGB):** positivos do bem a até 3 km, com decaimento pela distância;
  - **Aerogeofísica (método do bem, 0.20):** células anômalas da aerogeofísica recortada no projeto, no alvo ou a até 1,5 km, pelo método que responde a cada grupo de substância – K/eTh (e magnético) para ouro e prata; magnético e K para cobre/molibdênio/cobalto (pórfiro, IOCG); magnético para ferro, titânio, vanádio, máficas-ultramáficas (Ni, Cr, platinoides) e kimberlitos; eU e eU/eTh para urânio; eTh (e magnético) para terras raras, nióbio e fosfato; K, eU e eTh para granitos e pegmatitos (Li, Sn, Ta, W, Be, gemas). Bens sem resposta direta (grafita, Mn, bauxita, calcário, construção) ficam fora do critério. O botão **Métodos por bem…** mostra a tabela, e **Fundo aerogeofísico no mapa** gera a grade do canal (automático pelo bem nº 1, ou magnético, K/eTh, K, eTh, eU, contagem total) embaixo da camada do ranking;
  - **Estruturas:** proximidade de zonas de cisalhamento e falhas, para bens de controle estrutural; estar na província mineral do bem também soma;
  - **Potencial regional do bem.**
  A lista sai em ordem **1, 2, 3…** (mostra os 10 ou 20 melhores, ou todos), com um gráfico de barras clicável, a tabela e a **ficha do alvo** (por quê, alertas e a nota de cada critério). **Ficha em PDF (0.21):** uma página por alvo (o escolhido ou os 10 primeiros) com mapa de localização, nota, confiança, processo, alertas, motivos, critérios e pesos, método aerogeofísico do bem e os processos vizinhos até 3 km. Não há valoração em reais, fatores de Kilburn, classes nem matriz de concorrência. Situação na ANM, sobreposição com área urbana ou com uma camada de restrições, faixas estreitas e áreas acima do limite aparecem só como **avisos**; disponibilidades com prioridade já declarada a terceiro vão para o fim da lista. No mapa, a camada *Targeting – ranking (1 = melhor)* (`intel_targeting`) tem rótulo "#1 Ferro" e cor pela nota.
- **Leitura dos dados** em texto e **próximos passos sugeridos:** ocorrência a visitar, áreas em disponibilidade com o mesmo bem, área livre para requerimento, alvos conceituais (só litologia), titulares vizinhos em lavra.
- **Detalhes:** ocorrências, processos, litologias, titulares e disponibilidade. Um duplo clique aproxima o mapa.
- **No mapa** (grupo *DHARMA – Data Intelligence*): raio, ocorrências por substância, processos (do projeto em vermelho, disponibilidade em verde, lavra em laranja) e litologias USGS.
- **Mapa de calor:** favorabilidade contínua (0–100) por bem mineral, célula a célula, só com critérios geológicos (afinidade litológica 45%, ocorrências e depósitos do bem com decaimento de 2 km 40%, lavras do bem a até 3 km 15%), ponderada pelo potencial regional do bem; com as bases do SGB entram também geoquímica regional (15%) e estruturas (10%); legenda muito alta ≥ 70, alta ≥ 55, média ≥ 40, baixa ≥ 15. Opção *melhor bem em cada célula*, zonas favoráveis em polígono e densidade de ocorrências (kernel quártico, raio 2 km). GeoTIFF na pasta `DHARMA_intel` do projeto.
- **Exportar:**
  - **Planilha Excel (.xlsx)** com as áreas potenciais em ordem (1 = melhor) e a **justificativa de cada nota** (motivos, alertas e a nota de cada critério), o potencial por bem, as ocorrências, os processos e os pesos usados;
  - **REPEM:** para cada área livre marcada (as 3 melhores vêm marcadas), uma poligonal com lados só N–S/L–O verdadeiros, **inscrita na área livre** (só entram células inteiramente livres, então não encosta nos processos vizinhos), em SIRGAS 2000, com o 1º vértice (o mais a noroeste) como ponto de amarração. Acima do limite (2.000 ha, 10.000 ha na Amazônia Legal ou outro), a área vira mais de um requerimento; enclaves são cortados. Sai um CSV por poligonal, nomeado pela **prioridade da área livre** (`priority_1.csv`, `priority_2.csv`…, e `priority_1_parte2.csv` quando a área vira mais de um requerimento), no formato de *coordenadas em lote* do REPEM (`sinal;grau;min;seg;milésimos` da latitude e depois da longitude, separador `;`, sem repetir o 1º vértice), o memorial (vértices, rumos e distâncias) e a camada `intel_repem`. O passo da grade (em segundos de arco) controla o número de vértices. **Confira no REPEM antes de protocolar.**
  - Relatório HTML autocontido (abre no navegador e imprime em PDF) e tabelas CSV. Com um projeto aberto, o resultado também fica gravado no GeoPackage (camadas `intel_*`).

É um motor de regras transparente sobre bases regionais: indica onde olhar, não estima recurso.

## Abas de campo: 4 · Mapping, 5 · Geochemistry, 6 · Trenches

Seguem o fluxo da pesquisa mineral e gravam no GeoPackage do projeto, nas camadas `map_points`, `geochem_samples`, `trenches`, `trench_intervals` e `lab_results`, criadas automaticamente quando o projeto é aberto. Em todas:

- **Coordenadas de entrada:** datum e zona já vêm no padrão do projeto (por exemplo, SIRGAS 2000 / 23S). Se o GPS usou outro datum (SAD69, WGS84…), troque ali; o ponto é convertido para o CRS do projeto ao gravar e a coordenada original fica guardada.
- O botão de alvo ao lado das coordenadas pega X/Y com um clique no mapa.
- Salvar valida os dados (ID repetido, coordenadas fora da faixa UTM, mergulho de 0 a 90°, azimute de 0 a 360°, intervalos sobrepostos). Importar CSV/Excel aceita cabeçalhos em português ou inglês; Exportar gera CSV para o Excel. A lista mostra os registros, e um duplo clique aproxima o mapa.

**4 · Mapping:** subaba **Pontos** – ponto, litologia principal e secundária, unidade, intemperismo, estrutura (azimute do mergulho/mergulho e lineação), alteração, mineralização, minerais indicadores, susceptibilidade magnética, amostra e fotos. Subaba **Structural** – trata as medidas: estereograma de Schmidt (hemisfério inferior) com polos e densidade de Kamb (contornos a cada 2σ), grandes círculos, roseta das direções ou dos rumos das lineações, plano médio, eixo construído β/π (autovetor menor do tensor de orientação dos polos), parâmetros de Woodcock (K forma, C força: cluster × guirlanda) e α95; filtro por tipo de estrutura e por unidade; relatório HTML e camada *Atitudes estruturais* com o traço da direção, o tique do mergulho e o valor.

**5 · Geochemistry:** subabas **Stream sediments** (ordem da drenagem, fluxo, material, fração, bateia), **Soil** (linha/estação, horizonte, profundidade, cor, textura), **Sediments** (ambiente, material, profundidade) e **Rocks** (grab, chip, canal, bloco rolado; litologia, alteração, mineralização), com QA/QC (duplicatas, padrões, brancos). A subaba **Lab results** importa o certificado em formato largo (uma coluna por elemento: `Au_ppb`, `Cu ppm`, `Fe %`; `<LD` vira LD/2) e gera o **mapa de anomalias** por percentis (P50, P75, P90, P95, P98) para o elemento e o tipo de amostra escolhidos. O campo *Padrão (CRM)* guarda o código do padrão inserido.

A subaba **Data analysis** faz o tratamento geoquímico usual:
- **estatística** por elemento e por tipo de amostra (populações nunca misturadas), sem os controles de QAQC, com a fração &lt;LD (o LD vem do certificado);
- **limiares de anomalia** comparados lado a lado: percentis (P50–P98), boxplot de Tukey em log (cerca interna Q3 + 1,5·IQR), mediana + 2 MAD em log (robusto, Reimann et al. 2005), média + 2 DP em log (clássico) e **concentração–área fractal** (Cheng et al. 1994, quebras na curva log–log calculada na grade); **nivelamento** opcional por litologia, rochas da bacia, horizonte, material ou linha (limiar de cada grupo com ≥ 15 amostras);
- **produtos no mapa:** pontos por classe, **grade de isoteores** (IDW, triangulação ou média móvel sobre log10 do teor, sem extrapolar além do raio de busca), **isolinhas** nos limiares, **zonas anômalas** em polígono e, para sedimento de corrente (que não se interpola), **bacias de captação** de cada amostra a partir de um MDE (preenchimento de depressões, direção de fluxo D8, bacia exclusiva entre a amostra e as amostras a montante) e a rede de drenagem;
- **multielementar:** correlação de Spearman, PCA sobre a transformação clr (dado composicional) e mapa do índice aditivo (média dos z-scores de log10, ex. Au–As–Sb–Bi);
- **relatório HTML** com tabelas, histograma em log, gráfico de probabilidade acumulada e gráfico C–A.

**Campo via QField (0.21):** subaba **Mapping › QField**. **Exportar para o QField…** cria a pasta
`<projeto>_QField/` (e um .zip para mandar por e-mail, WhatsApp ou nuvem) com `campo.gpkg` (pontos de
mapeamento, amostras, trincheiras e furos, mais área, processos e alvos só para consulta), o projeto
`<projeto>_campo.qgs` com os formulários do DHARMA (listas de litologia, alteração etc. como no painel, data de
hoje, X/Y pela posição, geólogo repetido do último ponto, foto com a câmera na pasta `DCIM`), o fundo
OpenStreetMap (com internet) e um LEIA-ME. No QField (Android e iOS, gratuito) basta abrir o .qgs. Na volta,
**Importar do QField…** mostra a prévia e grava: registros **novos** entram no banco com X/Y/lat/lon e
datum/zona do projeto; **alterados** atualizam o banco, a menos que o banco também tenha mudado depois da
exportação (conflito: nada é sobrescrito e ele é listado); **apagados** no campo nunca são apagados do banco;
código repetido é ignorado e listado. Importar duas vezes o mesmo pacote não duplica nada. As fotos são copiadas
para `<projeto>/fotos_campo`.

**6 · Trenches:** a trincheira é cadastrada pelo início, azimute e comprimento (a linha é desenhada no mapa). Depois vêm os intervalos de/até com amostra de canal, litologia, alteração e mineralização: o próximo "de" é preenchido sozinho, e intervalos sobrepostos ou além do comprimento da trincheira são barrados.

## Aba 7 · Drilling (banco de sondagem)

### Como usar
1. Abra o painel pelo ícone **DHARMA** na barra de ferramentas.
2. Em **"..."**, escolha um `.gpkg` existente ou digite um nome novo.
3. Clique em **Conectar**:
   - **Banco novo:** o DHARMA pergunta o **CRS do projeto** (ex.: SIRGAS 2000 / UTM 23S = EPSG:31983). Todos os furos ficam nesse sistema.
   - **Banco do DARMA v0.5:** o DHARMA cria uma **cópia migrada** (`<nome>_dharma.gpkg`). **O original não é alterado.**
4. As camadas entram no grupo "DHARMA – <arquivo>" do painel de camadas.

### Coordenadas
- **Datum** e **Zona UTM**, no painel, indicam em que sistema estão as coordenadas que você digita ou importa (GPS, levantamento).
- O furo é gravado **convertido para o CRS do projeto**. Os X/Y originais, o datum e a zona ficam como atributos, junto com lat/lon em WGS84.
- Num banco que tenha furos em zonas diferentes, todos ficam num único CRS. Isso deixa medições e mapas consistentes.

### Tabelas (GeoPackage padrão OGC)

| Tabela | Tipo | Campos |
|---|---|---|
| `collar` | **pontos 3D** (CRS do projeto) | hole_id (único), hole_type, x, y, z, azimuth, dip, length, start_date, end_date, datum, utm_zone, lat, lon, project_name, deposit_name, permit_id, anm_process, comments |
| `survey` | tabela | hole_id, depth, azimuth, dip |
| `litho` | tabela | hole_id, from_m, to_m, unit, primary_rock, alteration, mineralization_style, mag_sus, mag_sus_device, descr |
| `assays` | tabela | hole_id, sample_id, from_m, to_m, element, grade, units, jobid |
| `picklists` | tabela | picklist_name, value (listas de rocha, alteração, estilo de mineralização, datum e zona) |
| `dharma_meta` | tabela | key, value (CRS do projeto e versão do schema) |

As datas são gravadas como `AAAA-MM-DD`. No formulário, "—" significa data vazia.

### Validações (formulário e importação)
- **collar:** HOLE-ID obrigatório e sem duplicata; X/Y numéricos e com cara de UTM; azimute entre 0 e 360; dip entre -90 e 90; comprimento maior que 0; data final não anterior à inicial.
- **survey:** o furo precisa existir; profundidade até o comprimento do furo (tolerância de 0,5 m); sem leitura repetida.
- **litho/assays:** o furo precisa existir; `de < até`; `até` dentro do comprimento do furo; **sem sobreposição** de intervalos no mesmo furo, incluindo o que já está no banco. Nos assays, a sobreposição é verificada por elemento.
- Números aceitam vírgula decimal (`12,5`) e separador de milhar (`1.234,5`). Datas aceitam `DD/MM/AAAA` e `AAAA-MM-DD`.

### Importar banco completo (Collar · Survey · Litho · Assay)
O botão **Importar banco completo…** importa de uma vez as quatro tabelas usuais de um banco de sondagem,
como saem do acQuire, Datamine, Leapfrog, Micromine ou Excel:
- escolha vários CSV ou um Excel com várias abas; cada tabela é reconhecida pelo nome do arquivo/aba e pelas colunas (confira em *Importar como*);
- o **Assay** pode vir no formato longo (elemento + teor) ou **largo** (uma coluna por elemento: `Au_ppm`, `Cu_pct`, `Fe (%)`, `As ppm`, `Au_ppm_FA`…), convertido para o formato do DHARMA com elemento e unidade;
- códigos de "sem análise" (`-99`, `-999`, `NS`, `IS`, `LNR`…) não são gravados; opcionalmente, valor negativo = abaixo do limite de detecção (`-0,005` → `<0,005`);
- validação cruzada na ordem collar → survey → litho → assay, considerando os furos novos do próprio lote e o que já está no banco; relatório `banco_sondagem_dharma_erros.csv` com arquivo, linha, furo e motivo;
- a coluna **Colunas → Conferir…** abre a conferência de colunas: uma prévia das primeiras linhas e, para cada campo do DHARMA (X, Y, furo, de/até…), a coluna do arquivo. Ela abre sozinha quando falta um campo obrigatório (ex.: X e Y com nomes que o DHARMA não reconhece) e pode **lembrar** a escolha para arquivos com os mesmos cabeçalhos;
- o nome do projeto entra no collar quando o arquivo não traz essa coluna;
- **bancos no formato "master" (uma planilha com abas HEADER, SURVEY, LITHO, SAMPLES e ASSAY)** entram direto:
  - cabeçalhos com qualificadores (`AZIMUTH (AVG)`, `DIP (AVG)`, `DEPTH_m`) e sinônimos (`LITHO`, `DRILL METHOD`, `PROJECT`, `TARGET`, `WORKORDER`) são reconhecidos;
  - `DATUM` e `ZONE` por furo (ex.: SIRGAS 2000 / 24S) são respeitados e convertidos para o CRS do projeto;
  - óxidos (`SiO2_pct`, `Fe2O3_pct`, `V2O5_pct`, `U3O8_pct`, `LOI_pct`…) viram elemento + unidade; coluna repetida do mesmo elemento (`TiO2_pct` e `TiO2_pct2`) vale a primeira;
  - a aba de amostras com colunas de **QAQC** (`QAQC`, `QAQC TYPE`, `DUP TYPE`, `ORIGINAL SAMPLE`) separa os controles: padrões (com o nome, ex.: o código do CRM), brancos fino/grosso e duplicatas de polpa vão para a aba **8 · QAQC** (tipo em `qc_samples`, análises em `lab_results`), ligados à amostra original; a mesma análise em duas abas entra uma vez;
  - data inválida (ex.: 31/06) não barra o furo: fica vazia, com aviso; perda ao fogo (LOI) negativa é aceita.

### Processo ANM pelo SIGMINE
Furos, pontos de mapeamento, amostras de geoquímica e trincheiras recebem o **processo ANM onde caem**, pelo
SIGMINE mais recente (primeiro os processos do projeto, depois os demais). Se o ponto cai num processo que
não estava no projeto, esse processo é **incluído** na tabela de processos do projeto com o papel
*dados de campo*. Roda sozinho depois de gravar ou importar; o botão **Vincular processos ANM pelo SIGMINE**
refaz tudo.

### Grupos litológicos
**Grupos litológicos…** sugere agrupar os códigos de litologia (ex.: IF, IFR, HC, HM → *Formação ferrífera /
itabirito*; SAP → *Saprolito*; XIS → *Xisto / filito*) por palavras-chave e códigos usuais; dá para trocar o
grupo e a cor de cada rocha. A sugestão aparece como dica depois de importar a litologia, e as seções e o 3D
podem colorir por grupo.

**Funções de agrupamento (0.20):**
- **regra por palavra-chave:** toda litologia que contém um texto (ex.: `itab`, `xist`, `QV`) vai para um grupo;
- **agrupar intervalos** por grupo litológico, litologia, unidade, alteração ou mineralização: junta os intervalos
  contíguos iguais e, com **espessura mínima**, absorve os mais finos no vizinho mais espesso (composição
  litológica antes da modelagem). O resultado vai para a tabela `litho_grouped` (a `litho` não muda) e para CSV.

O formulário do collar também já vem com o nome do projeto e os processos ANM, e datum/zona seguem o CRS
do projeto.

### Importação de uma tabela só (Collar, Survey, Litho ou Assay)
Os botões **Importar só: Collar… Survey… Litho… Assay…** (e os botões *Importar* de cada página do formulário)
usam o mesmo diálogo da importação completa, restrito a uma tabela: conferência de colunas, Assay longo ou
**largo** (uma coluna por elemento), controles QAQC, validação contra o que já está no banco (o furo precisa
existir no Collar) e relatório de erros.

### Mineralização e geoquímica dos assays
O botão **Mineralização e geoquímica dos assays…** abre duas abas:
- **Intercepções e superfícies:** elemento, **teor de corte** (sugestão pelo P75), intercepção mínima e estéril
  interno máximo (diluição só quando o composto continua ≥ corte), espessura ao longo do furo ou vertical. Cada
  furo recebe espessura mineralizada, teor médio ponderado, teor × espessura (GT) e o topo da mineralização
  (profundidade e cota); furos estéreis entram com espessura zero e fecham as curvas. Saem as superfícies de
  **isópacas**, **isoteores**, **GT** e **topo da mineralização** (GeoTIFF em `DHARMA_mineralizacao` + isolinhas e
  pontos `min_<elemento>_<corte>_*` no GeoPackage), carregadas no grupo *DHARMA – Mineralização (sondagem)*, e a
  tabela das intercepções (CSV).
- **Estatística, correlação e limiares:** n, quartis, P90, P97,5, média simples e ponderada pelo comprimento e CV de
  cada elemento; **correlação de Spearman** entre elementos do mesmo intervalo; limiares de anomalia (percentis,
  Tukey, MAD, C–A fractal) do elemento escolhido; relatório HTML.

### Importação por tabela
- Lê **CSV** (`,` `;` ou tab, detectado pelo cabeçalho; vírgula decimal aceita), TXT/TSV e Excel/ODS. Antes de gravar, a conferência de colunas mostra qual coluna vai para X, Y e os demais campos.
- Os cabeçalhos podem estar em português ou inglês. Exemplos: `FURO`/`BHID` → hole_id, `LESTE` → x, `NORTE` → y, `COTA` → z, `DE`/`FROM` → from_m, `ATÉ`/`TO` → to_m, `PROF_FINAL`/`EOH` → length.
- Quando há linhas com problema, o DHARMA grava `<arquivo>_dharma_erros.csv` (linha, furo e motivo) e pergunta se deve importar só as linhas válidas.
- A gravação é feita em uma única transação: ou entra tudo o que foi aprovado, ou nada.

Cada furo tem o **tipo de sondagem** (DDH – diamantada, RC – circulação reversa, Auger – trado mecanizado, trado manual, RAB, aircore), escolhido no formulário ou importado (`TIPO`, `TIPO_FURO`, `DRILL_TYPE`…; "diamantada", "DD", "reverse circulation" e "trado" são reconhecidos). No mapa, os collars ficam com cor e forma por tipo, e o seletor *Furos no mapa* mostra só um tipo. Os furos antigos ficam como "tipo não informado". Na importação de assays, `<0,005` entra como metade do limite e teor negativo é barrado.

---

## Aba 8 · QAQC

- **Auditoria:** confere o banco inteiro – HOLE-ID duplicado, dados sem collar, furos sem descrição ou survey, intervalos invertidos, sobrepostos, além do furo ou com lacunas na descrição, desvio brusco no survey (> 10°/30 m), teores negativos, elementos com mais de uma unidade, amostras repetidas, amostras de campo sem resultado (e resultados sem amostra), padrão sem código, duplicata sem original e coordenadas a mais de 5 km da área do projeto. Exporta em CSV.
- **Plano de amostragem:** numeração (prefixo, primeiro número, dígitos) com padrões, brancos e duplicatas já posicionados (1 a cada 20 por padrão; padrões alternados; posição variável dentro do bloco, opcional; branco no início do lote). Gera o CSV de etiquetas e grava os controles na tabela `qc_samples`.
- **Padrões e controles:** biblioteca de padrões certificados (`qc_standards`: padrão, elemento, valor, desvio-padrão, unidade) e lista de controles da sondagem e das trincheiras (`qc_samples`), importadas de CSV/Excel. Os controles da geoquímica de superfície vêm do campo *Controle (QA/QC)*.
- **Avaliação** por elemento (resultados do `lab_results` e dos `assays`, com conversão de unidades):
  - **padrões:** ±2 DP ok, 2–3 DP aviso, > 3 DP falha; regra 2-2s (dois seguidos além de 2 DP do mesmo lado); viés médio > ±5%; aviso de **troca de etiqueta** (valor bate com outro padrão) e de branco no lugar do padrão;
  - **brancos:** aviso acima de 3× o LD, falha acima de 5× o LD, com a amostra anterior da sequência (arraste);
  - **duplicatas:** HARD = 100·|a−b|/(a+b); meta de 90% dos pares abaixo de 30% (campo), 20% (preparação), 10% (polpa e 2º laboratório), sem os pares abaixo de 10× o LD; CV% médio;
  - **check assays (2º laboratório):** viés médio entre laboratórios, regressão RMA (eixo maior reduzido) e correlação;
  - **lotes/certificados** aprovados, em atenção ou reprovados.
- **Gráficos** (no painel, com escolha do gráfico e exportação em SVG, e no relatório HTML): gráfico de controle de cada padrão (±2/±3 DP), escore z de todos os padrões em sequência, viés por padrão (±5%), brancos em sequência (3×/5× LD) e arraste da amostra anterior, duplicatas original × duplicata com as linhas de HARD, HARD por posto, Thompson–Howarth e diferença relativa, e check assays (dispersão com 1:1, ±10% e RMA, Q-Q e diferença relativa com o viés).
- **Relatório de validação em PDF (0.21):** auditoria do banco e, para cada elemento com controles, as tabelas e os gráficos acima (padrões, brancos, duplicatas, check assays) num PDF A4 para anexar a um relatório; os gráficos também são salvos em PNG e SVG.
- **Exportar para modelagem 3D (0.21):** botão na aba Drilling. Gera os CSV prontos para **Leapfrog** (collar, survey, assay, lithology e lithology_grouped; HOLEID, EAST, NORTH, RL, MAX_DEPTH; mergulho negativo para baixo), **Datamine** (dm_collars, dm_surveys, dm_assays, dm_geology; BHID, XCOLLAR…, AT, BRG, DIP com mergulho positivo para baixo, como o HOLES3D espera) ou um formato genérico. Os assays saem em formato largo (uma coluna por elemento_unidade), a litologia leva o grupo litológico, os furos com erro na auditoria ficam de fora (opcional) e vão junto `validacao.csv` e um LEIA-ME com o CRS e o que foi excluído.
- Referências: Thompson e Howarth (1976, 1978), Long (1998, 2000), Sinclair e Bentzen (1998), Abzalov (2008), Westgard (1981), Dominy et al. (2024).

---

## Aba 9 · Cross Sections (seções verticais)

**Passo 1 · Traço em planta**, de quatro formas:
- **desenhar no mapa:** cliques nos vértices; botão direito ou duplo clique termina. Com mais de dois vértices vira uma seção em **cerca** (fence);
- **importar** de uma camada ou arquivo de linhas (shapefile, GeoPackage, KML, DXF): cada linha vira uma seção, com o nome tirado de um campo;
- **ponto central + azimute + comprimento**, com o centro pego no mapa;
- **pelo furo:** a seção passa pelo furo, na direção dele.

**Passo 2 · Orientação, janela e série**
- **Visada automática** (olhando para N, NW ou W, a convenção usual), invertida ou como desenhada. O traço vai sempre da esquerda para a direita de quem olha.
- **Janela (buffer)** com larguras independentes à frente e atrás do plano: entram os trechos dos furos dentro dela.
- **Exagero vertical.** Se ele mudar depois, as interpretações já traçadas são reescaladas.
- **Série de seções paralelas:** espaçamento e quantidade atrás e à frente da seção base.

**Passo 3 · Conteúdo**
- furos desviados pelo survey, com a litologia em cores ao longo do traço;
- **barras de teor** do elemento escolhido, em classes por percentil;
- rótulo do furo, fim do furo e o ponto onde o furo atravessa o plano (×);
- **topografia** de um MDE em qualquer CRS; sem MDE, liga as cotas dos collars;
- **geologia 1:1M** em faixa sob a superfície;
- **pontos de mapeamento** com **mergulho aparente** calculado para o azimute da seção;
- trincheiras;
- grade de cotas e distâncias, coordenadas das pontas e título com azimute, visada, janela e exagero.

**Passo 4 · Interpretação** no visualizador (janela própria, embaixo do mapa):
- ferramentas **Contato**, **Falha**, **Corpo** (polígono) e **Outra** (topo da rocha fresca, base do intemperismo, veio, dique…), com a **unidade** de cada traço;
- o cursor **gruda nos contatos dos furos** e nos vértices já traçados;
- Backspace desfaz o último vértice, Esc cancela, há botão para desfazer a última interpretação e para selecionar e excluir;
- a barra de status mostra distância, cota e E/N reais do cursor;
- dá para navegar entre seções e salvar a imagem da seção;
- litologia colorida por **grupo litológico** ou por rocha.

**No visualizador:** segunda barra com **Furo · litologia por** (grupo litológico, litologia, unidade geológica,
alteração ou mineralização – qualquer campo do LITHO, no próprio traço), **teor** (barras à direita do traço,
comprimento proporcional ao teor e cor pela classe P50/P75/P90/P97), **teor 2 (esquerda)** (um segundo elemento,
em barras roxas do outro lado), **largura das barras**, **valores** (teor escrito na ponta de cada barra) e
**Legenda** (painel lateral com litologia e as classes de cada teor). A seção é refeita mantendo o zoom.

**Prancha em PDF/JPG em escala:** botão **PDF/JPG** no visualizador ou **Exportar PDF / JPG em escala…** na aba.
Layout pronto: título, azimute, visada, comprimento e janela, projeto e data, a seção na **escala escolhida**
(ou automática, arredondada: 1:1.000, 1:2.000, 1:2.500, 1:5.000…), escalas horizontal e vertical (com o
exagero), barra de escala, legenda e rodapé. Página A4 a A0, retrato ou paisagem, DPI do JPG e opção de
exportar **todas as seções** de uma vez.

**Passo 5 · Exportar para modelagem 3D:** as interpretações voltam para coordenadas reais (X, Y, Z no CRS do projeto). Nas seções em cerca, os vértices extras ficam nas dobras. Opcionalmente vão junto os traços 3D dos furos e os planos das seções. Formatos:
- **GeoPackage 3D** (LineStringZ / PolygonZ);
- **DXF 3D**, com uma camada por tipo/unidade, pronto para Leapfrog, Datamine, Micromine, Surpac e outros;
- **CSV** com os vértices x, y, z.

Tudo fica no GeoPackage do projeto:
- traços e janelas em planta: `sections`, `section_corridors`;
- conteúdo das seções: `sec_*`;
- interpretações: `sec_interp`, `sec_interp_poly`.

O "espaço de seção" usa X = distância e Y = cota × exagero vertical.

## Aba 10 · 3D Viewer (só visualização)

Monta os furos do banco do projeto em 3D – collar, desvio pelo survey (passos de 2 m, o mesmo das seções),
litologia e teores – sem alterar nada no banco.
- **Abrir visualizador 3D** grava `<projeto>/DHARMA_3D/<projeto>_furos_3d.html` e abre no navegador. A página é
  autocontida (funciona offline e pode ser enviada a quem não usa QGIS): girar, zoom, mover, vistas prontas
  (3D, planta, olhando N, olhando L), exagero vertical, espessura dos traços, filtro por tipo de sondagem,
  rótulos, caixa com coordenadas, contorno da área do projeto e consulta do intervalo com um clique
  (litologia e teores na profundidade clicada).
- **Topografia:** gerada pelas cotas dos collars (interpolação IDW com tamanho de célula ajustável) ou
  recortada de um **MDE** (camada aberta ou arquivo); aparece como superfície com rampa hipsométrica,
  liga/desliga e transparência ajustável.
- **Traço do furo colorido por** grupo litológico, litologia, unidade, alteração, mineralização, **teor** (classes P50, P75, P90 e P97,5 de cada elemento) ou tipo de sondagem.
- **Teor ao lado do traço**, no mesmo furo: **barras** (comprimento = teor, cor = classe) com o **valor** na ponta (intervalos ≥ P50, sem sobrepor rótulos) ou uma linha colorida paralela; tamanho das barras ajustável; legenda da litologia e do teor.
- **Sólidos de outros programas (0.21):** *Sólidos 3D › Adicionar…* lê DXF (3DFACE, POLYLINE polyface e MESH, como o Leapfrog, o Datamine e o Micromine exportam), OBJ e STL, no mesmo CRS dos furos. Cada sólido aparece com cor própria, liga/desliga e transparência; malhas grandes são simplificadas (agrupamento de vértices) para a página continuar leve, e um aviso aparece se o sólido estiver longe dos furos (CRS trocado). A lista fica salva no projeto, e *Criar camada 3D* grava também `solidos_3d` (MultiPolygonZ) para a Vista 3D do QGIS.
- Símbolo DHARMA 3D: um tetraedro SiO₄ (a unidade dos silicatos) brilhando e girando, com o emblema DH em órbita.
- **Criar camada 3D** grava `drill_traces_3d` (LineStringZ, um trecho por intervalo de litologia/teor) no
  GeoPackage e carrega com símbolo 3D.
- **Abrir na Vista 3D do QGIS** cria a camada 3D, define a topografia escolhida como **terreno** do projeto e
  abre uma nova Vista 3D do QGIS direto.

## Aba 11 · SIGMINE Search (busca de processos minerários)

Busca na versão do **SIGMINE** baixada na aba 1 · Bases (escolha a versão na lista). Na primeira busca de cada
versão o DHARMA monta um índice só dos atributos (segundos) e o guarda ao lado do arquivo
(`sigmine_AAAAMMDD.gpkg.dharma_idx.json.gz`); as buscas seguintes são instantâneas.

Os filtros se somam (E); dentro de um campo, vários valores valem como OU:

- **Processo(s)**: `999.123/2019`, `999123/2019`, só o número (`999123`, todos os anos) ou só o ano (`/2021`);
  cole uma lista inteira (vírgula, ponto e vírgula ou uma por linha).
- **Titular**: contém, todas as palavras, começa com ou exato; sem diferença de acentos e maiúsculas;
  vários nomes separados por `;`. Sugestões aparecem enquanto digita.
- **CPF/CNPJ**: confere os dígitos verificadores. O SIGMINE público **não traz** o documento do titular, então
  a busca usa uma coluna de documento quando a base tiver, ou uma tabela sua (**Tabela de CNPJ…**: CSV/Excel
  com as colunas PROCESSO e CNPJ ou CPF/CNPJ, opcionalmente TITULAR). Número incompleto busca pelo começo.
- **Substância, Fase, UF, Uso**: listas com a contagem de processos de cada valor.
- **Último evento**: texto contido (ex.: alvará, RFP, exigência) e/ou *desde* uma data – a data vem do próprio
  texto do evento ("… EM dd/mm/aaaa").
- **Ano** e **Área (ha)**: faixas.

**Localização** (buffer em km calculado em UTM SIRGAS 2000; *que tocam a área* ou *inteiramente dentro*):
ponto lat/long + raio (ou o centro do mapa), área do projeto aberto, feições de qualquer camada (todas ou só as
selecionadas), extensão atual do mapa, vizinhos de um processo (com ou sem ele) e **município** – o SIGMINE não
tem município, então escolha uma malha municipal carregada no mapa (ex.: IBGE) e o campo do nome.

Processos com vários polígonos aparecem numa linha só (área somada). O resumo traz o total de processos, a área,
os titulares (por área), as substâncias e as fases. Duplo clique numa linha aproxima o mapa e destaca o polígono.
**No mapa** cria uma camada no grupo "DHARMA – Busca SIGMINE", com cor por fase e rótulo com o processo
(gravada em `DHARMA_busca/buscas_sigmine.gpkg` na pasta do projeto, ou na pasta pessoal sem projeto aberto);
**Excel** (processos, titulares e resumo da busca), **CSV** (separado por `;`) e **GeoPackage** exportam o
resultado.

## Caixa de Ferramentas (Processamento → DHARMA)

Os algoritmos também ficam no menu **Complementos → DHARMA**.

| Algoritmo | O que faz |
|---|---|
| **Bases de fundo → 1 · Baixar / atualizar** | O mesmo download da aba Bases (escolha as bases e a pasta) |
| **Processos minerários → 3 · Buffer do processo e vizinhos** | Localiza um processo ANM e gera o buffer em km (UTM SIRGAS 2000 automático) e a lista de vizinhos, com GeoPackages e CSV para BI |

Detalhes:
- **Download robusto:** tempo-limite, 2 novas tentativas, barra de progresso e botão cancelar. O arquivo é baixado como `.part` e só é renomeado se for um ZIP válido. Se o download falhar, a versão anterior continua intacta.
- **Versões a manter:** apaga ZIPs e extrações antigas (0 = manter tudo). Os GeoPackages só são apagados se você pedir (parâmetro avançado).
- **URL nos parâmetros avançados:** se a ANM ou o SGB mudarem o endereço, basta colar o novo.
- **Buffer:**
  - a busca do processo é **exata**: `999.123/2015`, `999123/2015` e `9991232015` são o mesmo processo, e `1999.123/2015` não é confundido com ele;
  - a camada SIGMINE e o campo do processo são escolhidos na janela do algoritmo;
  - o algoritmo recorta antes de reprojetar, por isso não processa o Brasil inteiro e é bem mais rápido;
  - o CSV traz `is_main_claim` (1 = processo principal), `dist_km` (distância até o processo principal) e `area_ha`.

---

## Instalação manual

Copie a pasta `dharma` para a pasta de plugins do QGIS:

- **macOS:** `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/dharma`
- **Windows:** `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\dharma`

Depois, no QGIS, ative o DHARMA em **Complementos → Gerenciar e instalar complementos → Instalados**.
Se uma versão antiga (DARMA) estiver instalada, desative-a.

Também dá para instalar por ZIP: compacte a pasta `dharma` (a pasta precisa estar dentro do ZIP)
e use **Complementos → Instalar a partir do ZIP**.

---

## Estrutura do código

```
dharma/
  dharma_plugin.py      # liga painel, menu e provedor de processamento
  dockwidget.py / .ui   # painel (abas) e aba Sondagem
  ui_bases.py           # aba Bases de fundo
  ui_project.py         # aba Projeto
  ui_intel.py           # aba Data Intelligence (painel, mapa, relatório)
  ui_targeting.py       # Data Intelligence · Ranking (pesos, gráfico 1…N, ficha)
  ui_services.py        # serviços online: conexões no Navegador e camadas ao vivo
  ui_drill_import.py    # importação do banco de sondagem completo
  ui_viewer3d.py        # aba 3D Viewer
  ui_search.py          # aba SIGMINE Search
  i18n/en.json          # traduções para o inglês (chave = texto original em português)
  ui_about.py           # boas-vindas: resumo dos recursos e primeiros passos
  ui_colmap.py          # conferência de colunas (qual coluna é X, Y, furo…)
  ui_anm.py             # vínculo de furos e amostras ao processo ANM pelo SIGMINE
  ui_lithgroups.py      # grupos litológicos (sugestão, regras e agrupamento de intervalos)
  ui_mineral.py         # mineralização dos assays: intercepções, isópacas/isoteores, estatística
  ui_section_export.py  # pranchas das seções em PDF/JPG em escala
  ui_field.py           # abas Mapping, Geochemistry e Trenches
  ui_geochem.py         # Geochemistry · Data analysis (limiares, isoteores, bacias, multielementar)
  ui_structural.py      # Mapping · Structural (estereogramas, rosetas, símbolos de atitude)
  ui_qaqc.py            # aba QAQC (auditoria, plano, padrões, avaliação)
  ui_heatmap.py         # Data Intelligence · Mapa de calor
  ui_intel_export.py    # Data Intelligence · Exportar (Excel, REPEM, HTML, CSV)
  ui_sections.py        # aba Cross Sections e visualizador de seção
  ui_qfield.py          # Mapping · QField (projeto .qgs com formulários, ida e volta)
  ui_geoproducts.py     # produtos aerogeofísicos no mapa
  ui_export_model.py    # exportação para modelagem 3D
  report_pdf.py         # HTML → PDF A4 (relatório de validação, fichas)
  target_sheet.py       # ficha do alvo em PDF com mapa
  bases_catalogo.json   # catálogo padrão de bases
  core/                 # sem interface, testável fora do QGIS
    schema.py           # criação, migração v0.5 e gravação no GeoPackage
    validation.py       # regras de validação
    io_tables.py        # leitura de CSV/Excel e relatório de erros
    crs.py              # datum + zona UTM → EPSG
    catalog.py          # catálogo e versões das bases de fundo
    project.py          # busca no SIGMINE e criação do projeto
    intel.py            # Data Intelligence: evidências, nota de potencial, panorama, alvos
    usgs.py             # bases de pontos do USGS (MRDS, depósitos maiores, minerais críticos, minas, VMS)
    targeting.py        # ranking 1…N por prospectividade geológica (multicritério)
    drill_import.py     # Collar/Survey/Litho/Assay de uma vez; Assay largo → longo; validação cruzada
    viewer3d.py         # cena 3D dos furos, página HTML offline e camada LineStringZ
    sigmine_search.py   # índice e filtros da busca no SIGMINE, buffers e exportações
    i18n.py             # idioma (automático pelo QGIS, PT ou EN), tradução dos textos e das janelas
    selftest.py         # autoteste da instalação (janela do diagnóstico)
    topo.py             # topografia por collars (IDW) ou recorte de MDE
    lithgroups.py       # regras de grupos litológicos
    anm_link.py         # processo ANM onde cada furo/amostra cai
    evidence_extra.py   # bases complementares do SGB no Data Intelligence
    geology_detail.py   # cartas de detalhe do SGB (1:50k–1:250k) baixadas só para a área
    diagnostics.py      # diagnóstico do ambiente e conflitos com versões antigas
    aero.py             # aerolevantamentos do SGB sobre a área do projeto
    geophys.py          # XYZ de aerogeofísica do SGB: leitura, recorte, evidências, métodos por bem, fundo
    geoproducts.py      # grades e derivadas magnéticas, Kd, fator F, ternário, lineamentos e densidade
    qfield.py           # pacote de campo para o QField e volta dos dados ao banco
    export_model.py     # CSV para Leapfrog, Datamine ou genérico
    meshes.py           # leitura de sólidos DXF/OBJ/STL e simplificação
    mineralization.py   # intercepções por teor de corte, superfícies e estatística dos assays
    fieldwork.py        # tabelas de campo, validação, gravação e resultados de laboratório
    sections.py         # seções: geometria, desurvey, conteúdo, interpretação ⇄ 3D
    geochem.py          # estatística, limiares, interpolação, isolinhas, zonas, bacias, PCA
    qaqc.py             # auditoria, plano de amostragem, padrões, brancos, duplicatas, lotes
    structural.py       # rede de Schmidt, Kamb, tensor de orientação, rosetas
    heatmap.py          # favorabilidade em grade e densidade de ocorrências
    repem.py            # poligonal ortogonal inscrita e CSV do REPEM
    xlsx.py             # gravação de planilhas Excel sem bibliotecas extras
    svgplot.py          # gráficos SVG dos relatórios
  styles.py             # estilos padrão (SIGMINE, geologia com cores USGS por idade)
  processing/           # algoritmos (bases de fundo, buffer)
  img/dharma_icon.svg   # ícone (D em cristal + H como sonda, superfície e estratos)
  img/dharma_logo.*     # logo: o cartão DH completa o nome ([DH]ARMA)
```

Autor: Gustavo Kiefer, geólogo (Belo Horizonte, Brasil). O crédito em inglês (*Developed by Gustavo Kiefer, Geologist · Belo Horizonte, Brazil*) fica fixo no rodapé do painel, aparece na barra de mensagens do QGIS quando o plugin é ativado, no cabeçalho do painel, na janela de **boas-vindas** (resumo dos recursos e primeiros passos; abre sozinha só na primeira vez, e depois pelo botão de informação no cabeçalho e pelo menu Complementos) e no rodapé dos relatórios.

## Autor e licença

Copyright (C) 2026 Gustavo Kiefer.

Este programa é software livre: você pode redistribuí-lo e/ou modificá-lo sob os termos da GNU General Public License, versão 2 ou (a seu critério) qualquer versão posterior, publicada pela Free Software Foundation. É distribuído na esperança de ser útil, mas **sem nenhuma garantia**. Veja o arquivo [LICENSE](LICENSE).

O nome **DHARMA**, o ícone e o logo identificam este projeto. Versões derivadas devem manter os avisos de autoria e licença e deixar claro que foram modificadas.
