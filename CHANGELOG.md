# DHARMA – changelog

Version history (also in `metadata.txt`, shown in the QGIS plugin manager).

## 1.0.3

Mining-claim polygons (REPEM): the grid now starts on a multiple of the cell, so vertices fall exactly on the grid and polygons no longer drift up to one cell outside the open area or overlap neighbours; areas and memorial distances are computed on the GRS80 ellipsoid (SIRGAS 2000) instead of the polyconic projection (about 1.5% high in Minas Gerais). Drill-database export for 3D modelling in three generic CSV conventions (HOLE_ID/X/Y/Z, HOLEID/EAST/NORTH/RL, BHID/XCOLLAR/YCOLLAR/ZCOLLAR) without trade names; settings saved with the old names keep working. Column "depth" recognised as the collar total depth on import. QAQC report fully translated (status, levels, control types).

## 1.0.2

Fix: QGIS could crash on macOS with the English interface (application-wide event filter used to translate dialogs). Dialogs are now translated through their own show event. English interface completed in Data Intelligence (confidence, commodity names in the reading and map labels), heat map, project, mineralisation, geochemistry thresholds and QAQC charts and tables.

## 1.0.1

Packaging for plugins.qgis.org: errors that were silently ignored are now written to the debug log (security scan); QGIS 4 compatibility declared only through `qgisMaximumVersion` (`supportsQt6` removed).

## 1.0.0

First public release on the QGIS plugin repository: the eleven modules (Bases, Project, Data Intelligence, Mapping, Geochemistry, Trenches, Drilling, QAQC, Cross Sections, 3D Viewer, SIGMINE Search), bilingual interface (English and Portuguese) and installation self-test. Same features as 0.23.0.

## 0.23.0

Bilingual interface: English and Portuguese (Brazil). Follows the QGIS language automatically or choose it in Plugins → DHARMA → Idioma / Language… (restart QGIS). Panels, dialogs, messages, reports (HTML/PDF), workbooks and the 3D viewer are translated; data stored in the databases stays the same in both languages, so a project opens in either.

## 0.22.3

Self-test in the Diagnostics window (synthetic data in a temporary folder: drill database, QAQC audit, intercepts, CSV export for 3D modelling, 3D viewer, Excel/CSV, SIGMINE search, QField, stereonet, file-in-use). 3D section exports no longer fail on Windows when the old file is open: written alongside with the time.

## 0.22.2

Examples of process numbers in hints and help now use the fictitious 999.xxx series.

## 0.22.1

SIGMINE Search: base summary counts distinct processes (and polygons).

## 0.22.0

New tab 11 · SIGMINE Search: mining rights by process (single or pasted list), holder, CPF/CNPJ (from your own process → CNPJ table; the public SIGMINE has no document field), commodity, phase, state, use, last event and date, year and area, plus spatial filters with buffer (point + radius, project area, layer features, map extent, neighbours of a claim, municipality). Summary by holder, commodity and phase; results to the map coloured by phase, Excel, CSV or GeoPackage. Attribute index cached per SIGMINE version for instant searches.

## 0.21.0

3D Viewer: glowing SiO₄ tetrahedron symbol; solids from 3D modelling software (DXF 3DFACE, polyface and MESH; OBJ; STL) shown with the drill holes, saved in the project and written as a MultiPolygonZ layer. Drilling: validated export in generic CSV for 3D modelling (wide assays, lithology groups, holes with audit errors left out, validation report). QAQC: validation report in PDF with all charts (PNG/SVG too). Targeting: one-page target sheet in PDF with location map, criteria and neighbouring claims. Airborne geophysics products from the clipped XYZ: magnetic derivatives (vertical, horizontal gradient, analytic signal, tilt), K-eTh-eU ternary, potassium anomaly Kd, F factor, magnetic lineaments and lineament density, used as new evidence in potential and ranking. Field work via QField: package with forms (GeoPackage + .qgs + zip) and safe import back (new, changed, conflicts, deletions never applied).

## 0.20.2

Data Intelligence: Stop button, window stays responsive during long steps, step-by-step timing log (DHARMA_intel/analise_log.txt in the project folder), hard 40 s limit per request to the SGB geoportal (corporate proxies that hold the connection), and SGB detail geology now off by default (opt-in).

## 0.20.1

Much faster Data Intelligence with SGB detail geology: server-side generalization and only the needed fields in the download, coarser scales skipped when the most detailed sheet already covers the area (download and analysis), geometries simplified to 10 m, single cascaded union instead of pairwise unions, bounding-box prefilters in targets and ranking, 90 s download budget; the ranking now prefers the detail sheet over the 1:1M where it covers the target (as the potential already did).

## 0.20.0

Larger, readable expansion of the name under the logo; web 3D symbol is a spinning crystal with the DH emblem in orbit; drilling: single-table imports (Collar, Survey, Litho or Assay) through the full import dialog (wide assays, QAQC, cross-validation), lithology grouping functions (keyword rules, merging of contiguous intervals by group, rock, unit, alteration or mineralization with minimum thickness, table litho_grouped and CSV), mineralization from assays (intercepts by cut-off grade with internal dilution, isopach, isograde, grade-thickness and top-of-mineralization surfaces with contours) and assay statistics, Spearman correlation and anomaly thresholds; cross sections and web 3D show lithology on the trace and grade bars with values beside it (two elements in sections); ranking gains an airborne-geophysics criterion by the method that suits each commodity group, a Geophysics preset, a methods table and an airborne background grid under the ranking layer.

## 0.19.0

Name reads Drill Holes, Area Ranking, Mapping & Analysis (DH = drill hole); shorter welcome window; Processing-script warning removed from diagnostics; Data Intelligence uses SGB airborne geophysics: XYZ line data of 125 GeoSGB surveys downloaded on request, clipped to the project area and turned into evidence (K/eTh potassic alteration, uranium, thorium, high magnetics) in the potential score, the ranking and a new map layer (file index from the MIT-licensed Acervo Aerogeofísico SGB plugin catalogue); cross-section viewer with legend panel, hole traces coloured by any LITHO field (group, rock, unit, alteration, mineralization), grade element and value labels chosen in the viewer; web 3D viewer with spinning DHARMA 3D symbol, traces coloured by any LITHO field or grade and an optional grade line beside each trace.

## 0.18.0

Name expanded as Drill Holes, Area Ranking, Mapping & Analysis, with a short note on the Sanskrit origin at start-up; navigation bar between modules (previous/next and module list); Data Intelligence refines lithology with SGB 1:50k/1:100k/1:250k geological maps fetched only for the analysis area (cached per project) and adds SGB gold provinces and districts; drill-hole import of master workbooks (HEADER/SURVEY/LITHO/SAMPLES/ASSAY): qualified headers, per-hole datum and zone, oxides, duplicated element columns, QAQC rows (standards, blanks, pulp duplicates) sent to the QAQC module, invalid dates as warnings, negative LOI accepted; Windows/macOS robustness: environment diagnostics, detection of old DARMA/DHARMA plugins and Processing scripts, provider conflict handled, locked GeoPackages no longer stop base updates, incomplete downloads never used as latest version; more lithology codes in the group suggestions.

## 0.17.0

Data Intelligence with more public evidence downloaded directly from SGB services and clipped to the area: regional geochemistry (panned concentrates, gold-grain counts, stream sediments, soil, rock; anomalies above the regional P95, common heavy minerals ignored), mineral provinces, 1:1M structures (shear zones and faults for structurally controlled commodities) and kimberlites/diamond indicators, feeding the potential score, the targeting ranking (new criteria and presets) and the heat map, with new map layers; column-mapping dialog for every table import (pick which columns hold X, Y, hole, from/to; remembered per header set) and CSV/TXT/TSV/ODS reading with delimiter detection; drillholes, mapping points, geochemical samples and trenches linked to the ANM claim they fall in (latest SIGMINE), adding new claims to the project; lithology groups (suggested from codes and keywords, editable) used by sections and the 3D viewer; section sheets exported to PDF/JPG with a ready layout at a chosen or automatic scale (A4–A0, batch); 3D viewer with topography from collars or a DEM and a button that opens the QGIS 3D map view with the DEM as terrain; REPEM files named priority_N by free-area priority; clearer USGS/ArcGIS download logs with per-source fallback; welcome window with a summary of the tools; logo reads [DH]ARMA.

## 0.16.0

Data Intelligence redesigned: tile navigator that fits narrow panels and tip boxes describing what each page produces; commodity potential scored on geological criteria only (occurrences and deposits 45%, favourable lithology 30%, mining claims proving mineralisation 25%; exploration claims no longer score); targeting is now a simple 1, 2, 3… ranking by geological prospectivity (favourable geology, known mineralisation, mineral district, project geochemistry, regional potential) with no monetary valuation, Kilburn factors, classes or competition matrix. New USGS evidence bases: Major Mineral Deposits of the World (OFR 2005-1294), critical-mineral deposits (PP 1802), mineral facilities of the world (mines) and VMS deposits, clipped to Brazil with fallback sources. Bases: catalogue of online services and portals (SGB GeoSGB WMS, USGS, Macrostrat vector tiles, OneGeology, BRGM Andes/Africa, Colombia, Mexico, Australian state surveys) registered as QGIS Browser connections or live layers; daily versioning with a central version inventory and a versions dialog to load older versions; aerogeophysics images default to the bases folder. QAQC: chart viewer and SVG export with CRM control charts, z-score chart of all standards, bias by standard, blank sequence and carry-over, duplicate scatter with HARD lines, ranked HARD, Thompson–Howarth and relative difference, and check assays (scatter with RMA regression, Q-Q, relative difference, inter-laboratory bias). Drilling: import of the full drill database (Collar, Survey, Litho, Assay at once, CSV or multi-sheet Excel, long or wide assay tables, missing-value codes, cross-table validation, error report); project data filled in automatically; scrollable panel. Project: list of aerogeophysical surveys over the area with links to the official image folders (replaces the unreliable automatic GeoTIFF download). New 3D Viewer tab: self-contained offline HTML viewer of drillholes coloured by lithology, grade percentiles or hole type, and a LineStringZ layer for the QGIS 3D map view.

## 0.15.0

Data Intelligence split into sub-tabs (Analysis, Potential, Targeting, Heat map, Details, Export); favourability heat maps per commodity (same evidence model as the targets, A–D classes, best-commodity mode, A/B zones as polygons) and occurrence kernel density; REPEM export of free ground as orthogonal N–S/E–W polygons inscribed in the free area (SIRGAS 2000, batch-coordinate CSV, memorial, split above the area limit); Excel workbook with the ranked areas and the justification of each score. Geochemistry data analysis: statistics by sample type without QAQC controls, anomaly thresholds by percentiles, Tukey boxplot, median + 2 MAD, mean + 2 SD and concentration–area fractal, levelling by lithology, IDW/linear/moving-average grids of log grade, iso-grade contours, anomalous zones, stream-sediment catchment basins from a DEM, Spearman correlation, z-score index and clr PCA, HTML report with histogram, probability and C–A plots. New QAQC tab: database audit, sampling plan with standards, blanks and duplicates, standards library, CRM control charts (2/3 SD, 2-2s rule, bias, label swaps), blanks (contamination, carry-over), duplicates (HARD, CV%) and batch approval. Structural module in Mapping: Schmidt stereonets with Kamb contours, rose diagrams, mean attitude, beta axis and Woodcock parameters, strike/dip symbols on the map. Drilling: hole type (DDH, RC, Auger, hand auger, RAB, aircore) with map style and filter; assay import accepts <LD values and rejects negative grades. Author credit in English in a fixed panel footer and when the plugin is activated.

## 0.14.0

USGS Mineral Resources Data System (MRDS) as a new base (downloaded and clipped to Brazil, commodities translated) and as additional evidence in the Data Intelligence potential: records within 1 km of a Geobank occurrence of the same commodity count as confirmation, records only in the USGS add evidence and show as squares on the map. About window, author in the panel header and in reports.

## 0.13.0

Data Intelligence targeting tool: ranks free ground and claims in availability for new applications with a weighted multi-criteria attractiveness score (editable weights and presets), a competition index (recent applications, nearby holders, producing neighbours, availability status read from the last ANM event), relative value by the modified Kilburn geoscience rating (optional base acquisition cost in R$/ha and market factor), A–D classes and a strategy from the attractiveness × competition matrix; uses project geochemistry, 1:1M roads and urban areas and an optional restrictions layer; clickable matrix, target card, map layer and report section.

## 0.12.0

Cross Sections tab: sections from plan traces (drawn, imported from line layers/files, centre point + azimuth, or along a hole) as typical, serial or fence sections, with front/back clipping window, automatic or inverted view direction and vertical exaggeration; drillholes desurveyed with lithology and assay bars, DEM topography, 1:1M surface geology, mapping points with apparent dip and trenches; section viewer with interpretation tools (contacts, faults, ore-body polygons and more, snapping to drillhole contacts) and 3D export of interpretations, drillholes and section planes to GeoPackage, DXF and CSV for explicit modelling.

## 0.11.0

First public release. Data Intelligence: target areas for new exploration applications (free blocks and claims in availability, scored by the highest-potential commodities). New workflow tabs: Mapping, Geochemistry (stream sediments, soil, sediments, rocks, lab results with percentile anomaly maps), Trenches and Drilling. Datum/zone default to the project CRS. Panel always opposite the Layers panel; geophysics layers load switched off.

## 0.10.0

Data Intelligence tab: neighbourhood analysis against Geobank occurrences, SIGMINE claims and 1:1M geology; ranked mineral potential with confidence and evidence; landscape (holders, availability, free area, mines); suggested next steps; HTML/CSV report.

## 0.9.0

New interface (header, icons, highlighted primary actions, numbered steps). Multiple mining claims per project. SGB 1:1M base loads only lithology, roads and hydrography switched on; occurrences coloured by main commodity.

## 0.8.0

Airborne geophysics GeoTIFF download for the project area; default styles stored in the GeoPackages (SIGMINE outline, USGS age colours for geology).

## 0.6.0

Renamed DHARMA; collar as spatial layer in a single project CRS; CSV/Excel import with validation; QGIS 4 ready.
