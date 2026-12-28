# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Visualizador 3D de furos (só visualização).

Monta a cena a partir do banco do projeto – collar, survey (desvio pelo método da tangente
balanceada em passos de 2 m, o mesmo das seções), litologia e teores – e gera:

* uma página HTML autocontida (sem bibliotecas externas, abre offline em qualquer navegador) com
  rotação, zoom, deslocamento, exagero vertical, cor por litologia, por teor (classes por percentil)
  ou por tipo de sondagem, filtro por tipo, rótulos e consulta por clique;
* uma camada LineStringZ (drill_traces_3d) para a Vista 3D nativa do QGIS.

Só usa GDAL/OGR e a biblioteca padrão (testável fora do QGIS).
"""
from .i18n import html_, tr_
import html
import json
import math
import os
import sqlite3

from osgeo import ogr

from . import sections as S

ogr.UseExceptions()

TRACE_LAYER = "drill_traces_3d"
LITH_PALETTE = ["#8c510a", "#bf812d", "#dfc27d", "#80cdc1", "#35978f", "#01665e", "#c51b7d", "#de77ae",
                "#7fbc41", "#4d9221", "#2166ac", "#67a9cf", "#b2182b", "#ef8a62", "#542788", "#998ec3",
                "#e08214", "#fdb863", "#1b7837", "#762a83"]
TYPE_RGB = {"DDH": "#1d4e89", "RC": "#d66018", "AUGER": "#789628", "TRADO": "#a0783c", "RAB": "#8c50a0",
            "AC": "#5a96aa", "": "#555555"}
GRADE_RGB = ["#bdbdbd", "#74add1", "#fee090", "#f46d43", "#a50026"]   # < P50, P50–75, P75–90, P90–97,5, > P97,5


def _percentile(vals, q):
    if not vals:
        return None
    v = sorted(vals)
    k = (len(v) - 1) * q / 100.0
    f = math.floor(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def _types(gpkg):
    try:
        con = sqlite3.connect(gpkg)
        out = {h: (t or "") for h, t in con.execute("SELECT hole_id, hole_type FROM collar")}
        con.close()
        return out
    except sqlite3.OperationalError:
        return {}


def _area_rings(gpkg):
    """Contorno da área do projeto (no CRS do projeto, que é o dos furos)."""
    rings = []
    try:
        ds = ogr.Open(gpkg)
        lyr = ds.GetLayerByName("project_area") if ds else None
        if lyr is None:
            return rings
        for f in lyr:
            g = f.GetGeometryRef()
            if g is None:
                continue
            mp = ogr.ForceToMultiPolygon(g.Clone())
            for i in range(mp.GetGeometryCount()):
                ring = mp.GetGeometryRef(i).GetGeometryRef(0)
                if ring is not None and ring.GetPointCount():
                    rings.append([(ring.GetX(k), ring.GetY(k)) for k in range(ring.GetPointCount())])
        ds = None
    except RuntimeError:
        pass
    return rings


def build_scene(gpkg, elements=None, step=2.0, topo_tif=None):
    """Cena 3D do projeto: {'holes': [...], 'elements': {...}, 'lith': {...}, 'bbox': ..., 'origin': ...}."""
    holes = S.load_holes(gpkg)
    if not holes:
        return None
    types = _types(gpkg)
    litho = S.load_litho(gpkg)
    els = S.assay_elements(gpkg)
    if elements:
        els = [(e, u) for e, u in els if e in elements]
    assays = {e: S.load_assays(gpkg, e) for e, _u in els}
    xs = [p[0] for h in holes.values() for p in h.pts]
    ys = [p[1] for h in holes.values() for p in h.pts]
    zs = [p[2] for h in holes.values() for p in h.pts]
    ox, oy = round(min(xs), -1), round(min(ys), -1)
    rocks = []
    for iv in litho.values():
        for a, b, rock, unit, _alt, _min in iv:
            k = (rock or unit or "").strip()
            if k and k not in rocks:
                rocks.append(k)
    lith_rgb = {r: LITH_PALETTE[i % len(LITH_PALETTE)] for i, r in enumerate(rocks)}
    # outros campos do intervalo (unidade, alteração, mineralização): paleta própria por campo
    fields_rgb = {}
    for k, idx in (("unit", 3), ("alt", 4), ("min", 5)):
        vals = []
        for iv in litho.values():
            for row in iv:
                v = (row[idx] or "").strip()
                if v and v not in vals:
                    vals.append(v)
        if vals:
            fields_rgb[k] = {v: LITH_PALETTE[(i * 3 + 1) % len(LITH_PALETTE)] for i, v in enumerate(vals)}
    from . import lithgroups as LG
    try:
        gmap = LG.load(gpkg)
    except Exception:  # noqa: BLE001 – banco antigo: só a sugestão
        gmap = {}
    lgrp, gcol = {}, {}
    for r in rocks:
        g, c = LG.group_of(gmap, r)
        lgrp[r] = g
        gcol.setdefault(g, c)
    el_info = {}
    for e, u in els:
        vals = [g for iv in assays[e].values() for _a, _b, g in iv if g is not None and g > 0]
        if not vals:
            continue
        el_info[e] = {"unit": u or "", "n": len(vals),
                      "breaks": [round(_percentile(vals, q), 6) for q in (50, 75, 90, 97.5)],
                      "max": max(vals)}
    out = []
    meters = 0.0
    for hid, h in sorted(holes.items()):
        pts = [[round(p[0] - ox, 2), round(p[1] - oy, 2), round(p[2], 2), round(m, 2)]
               for p, m in zip(h.pts, h.md)]
        meters += h.md[-1]
        lit = [[a, b, (rock or unit or "").strip(), (unit or "").strip(), (alt or "").strip(), (mn or "").strip()]
               for a, b, rock, unit, alt, mn in litho.get(hid, [])]
        asy = {e: [[a, b, g] for a, b, g in assays[e].get(hid, [])] for e in el_info}
        out.append({"id": hid, "type": types.get(hid, ""), "pts": pts, "litho": lit,
                    "assays": {e: v for e, v in asy.items() if v}})
    zmin, zmax = min(zs), max(zs)
    rings = [[[round(x - ox, 2), round(y - oy, 2)] for x, y in r] for r in _area_rings(gpkg)]
    scene = {"holes": out, "elements": el_info, "lith": lith_rgb, "types": TYPE_RGB, "grade_rgb": GRADE_RGB,
             "origin": [ox, oy], "zr": [zmin, zmax], "meters": round(meters, 1),
             "area": rings, "topo": None, "lgrp": lgrp, "groups": gcol, "lf": fields_rgb}
    if topo_tif:
        from . import topo
        scene["topo"] = topo.grid_for_scene(topo_tif, (ox, oy))
    return scene


def add_solids(scene, paths):
    """Acrescenta à cena os sólidos de arquivos DXF/OBJ/STL (softwares de modelagem 3D). Devolve avisos."""
    from . import meshes as MS
    notes, all_m = [], []
    for p in paths or []:
        try:
            ms = MS.read(p)
        except (MS.MeshError, OSError, ValueError) as e:
            notes.append(f"{os.path.basename(p)}: {e}")
            continue
        w = MS.check_crs(ms, scene["origin"], scene.get("meters", 0))
        if w:
            notes.append(f"{os.path.basename(p)}: {w}")
        all_m += ms
    scene["solids"] = MS.for_scene(all_m, scene["origin"]) if all_m else []
    scene["solid_notes"] = notes
    scene["_meshes"] = all_m
    return notes


def summary(scene):
    if not scene:
        return tr_("Nenhum furo com collar e comprimento no banco.")
    n = len(scene["holes"])
    nl = sum(1 for h in scene["holes"] if h["litho"])
    els = ", ".join(f"{e} ({v['unit']})" if v["unit"] else e for e, v in scene["elements"].items()) or "nenhum"
    m = f"{scene['meters']:,.0f}".replace(",", ".")
    t = scene.get("topo")
    tt = f" Topografia: {t['source']} ({t['zr'][0]:.0f}–{t['zr'][1]:.0f} m)." if t else ""
    so = scene.get("solids") or []
    st = (tr_(" Sólidos: ") + ", ".join(f"{x['name']} ({x['n']:,} faces)".replace(",", ".") for x in so) + ".") if so else ""
    return f"{n} furo(s), {m} m perfurados, {nl} com litologia; teores: {els}.{tt}{st}"


def page(scene, title=tr_("DHARMA – furos em 3D"), credit=""):
    """HTML autocontido do visualizador."""
    data = json.dumps({k: v for k, v in scene.items() if not k.startswith("_")}, ensure_ascii=False,
                      separators=(",", ":")).replace("</", "<\\/")
    # rótulos traduzidos antes de inserir os dados (nomes de furos e litologias ficam como estão)
    return (html_(_HTML).replace("__TITLE__", html.escape(title)).replace("__CREDIT__", html.escape(credit))
            .replace("__DATA__", data))


SOLID_LAYER = "solidos_3d"


def write_solids(gpkg, scene, epsg, max_tris=40000):
    """Camada MultiPolygonZ (um registro por sólido) para a Vista 3D do QGIS."""
    from osgeo import osr
    from . import meshes as MS
    ms = scene.get("_meshes") or []
    ds = ogr.Open(gpkg, 1)
    if ds.GetLayerByName(SOLID_LAYER) is not None:
        ds.DeleteLayer(SOLID_LAYER)
    if not ms:
        return 0
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(epsg))
    lyr = ds.CreateLayer(SOLID_LAYER, srs, ogr.wkbMultiPolygon25D)
    for n, t in (("nome", ogr.OFTString), ("arquivo", ogr.OFTString), ("faces", ogr.OFTInteger),
                 ("cor", ogr.OFTString)):
        lyr.CreateField(ogr.FieldDefn(n, t))
    colors = {x["name"]: x["color"] for x in scene.get("solids", [])}
    for m in ms:
        sm = MS.simplify(m, max_tris)
        g = ogr.Geometry(ogr.wkbMultiPolygon25D)
        V = sm["v"]
        for a, b, c in sm["t"]:
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for i in (a, b, c, a):
                ring.AddPoint(*V[i])
            poly = ogr.Geometry(ogr.wkbPolygon25D)
            poly.AddGeometry(ring)
            g.AddGeometry(poly)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("nome", m["name"])
        f.SetField("arquivo", m.get("file", ""))
        f.SetField("faces", len(sm["t"]))
        f.SetField("cor", colors.get(m["name"], "#e8a93a"))
        f.SetGeometry(g)
        lyr.CreateFeature(f)
    n = len(ms)
    ds = None
    return n


def write_traces(gpkg, scene, epsg):
    """Camada LineStringZ com um trecho por intervalo (litologia + teores) para a Vista 3D do QGIS."""
    from osgeo import osr
    ds = ogr.Open(gpkg, 1)
    if ds.GetLayerByName(TRACE_LAYER) is not None:
        ds.DeleteLayer(TRACE_LAYER)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(epsg))
    lyr = ds.CreateLayer(TRACE_LAYER, srs, ogr.wkbLineString25D)
    els = list(scene["elements"])
    for n, t in [("hole_id", ogr.OFTString), ("hole_type", ogr.OFTString), ("from_m", ogr.OFTReal),
                 ("to_m", ogr.OFTReal), ("rock", ogr.OFTString)] + [(f"g_{e}", ogr.OFTReal) for e in els]:
        lyr.CreateField(ogr.FieldDefn(n, t))
    ox, oy = scene["origin"]
    lyr.StartTransaction()
    n = 0
    for h in scene["holes"]:
        md = [p[3] for p in h["pts"]]
        cuts = sorted({0.0, md[-1]} | {float(v) for a, b, _r, *_x in h["litho"] for v in (a, b) if 0 <= v <= md[-1]} |
                      {float(v) for iv in h["assays"].values() for a, b, _g in iv for v in (a, b) if 0 <= v <= md[-1]})
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 1e-6:
                continue
            g = ogr.Geometry(ogr.wkbLineString25D)
            for p in _path(h["pts"], a, b):
                g.AddPoint(p[0] + ox, p[1] + oy, p[2])
            f = ogr.Feature(lyr.GetLayerDefn())
            f.SetField("hole_id", h["id"])
            f.SetField("hole_type", h["type"])
            f.SetField("from_m", a)
            f.SetField("to_m", b)
            mid = (a + b) / 2.0
            rock = next((r for x, y, r, *_x in h["litho"] if x <= mid < y), "")
            if rock:
                f.SetField("rock", rock)
            for e in els:
                gv = next((gg for x, y, gg in h["assays"].get(e, []) if x <= mid < y), None)
                if gv is not None:
                    f.SetField(f"g_{e}", float(gv))
            f.SetGeometry(g)
            lyr.CreateFeature(f)
            n += 1
    lyr.CommitTransaction()
    ds = None
    return n


def _at(pts, d):
    for p0, p1 in zip(pts, pts[1:]):
        if p0[3] <= d <= p1[3]:
            t = (d - p0[3]) / (p1[3] - p0[3]) if p1[3] > p0[3] else 0.0
            return [p0[k] + (p1[k] - p0[k]) * t for k in range(3)]
    return pts[-1][:3]


def _path(pts, a, b):
    return [_at(pts, a)] + [p[:3] for p in pts if a < p[3] < b] + [_at(pts, b)]


_HTML = r"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>__TITLE__</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
html,body{margin:0;height:100%;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;background:#0b1220;color:#e8eef3}
#wrap{display:flex;height:100%}
#side{width:270px;min-width:270px;overflow:auto;background:#111a2b;padding:12px 14px;box-sizing:border-box;font-size:13px}
#side h1{font-size:15px;margin:0 0 2px;letter-spacing:1px;color:#5fd3ee}
#side .sub{font-size:11px;color:#9fb3c8;margin-bottom:10px}
#side label{display:block;margin:8px 0 3px;color:#9fb3c8;font-size:12px}
#side select,#side input[type=range]{width:100%}
#side select{background:#0b1220;color:#e8eef3;border:1px solid #2b3a52;border-radius:5px;padding:4px}
.row{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
button{background:#1c2a42;color:#e8eef3;border:1px solid #2b3a52;border-radius:6px;padding:4px 8px;cursor:pointer;font-size:12px}
button:hover{border-color:#0f9bbd}
#legend div,#legend2 div{display:flex;align-items:center;gap:6px;margin:2px 0;font-size:12px}
#legend span.sw,#legend2 span.sw{width:14px;height:10px;border-radius:2px;display:inline-block}
#info{margin-top:10px;background:#0b1220;border:1px solid #2b3a52;border-radius:6px;padding:8px;font-size:12px;min-height:40px}
#cv{flex:1 1 0;min-width:0;height:100%;display:block;cursor:grab}
.foot{font-size:10px;color:#6f8399;margin-top:12px}
.chk{display:flex;align-items:center;gap:6px;margin-top:6px;font-size:12px;color:#c9d6e2}
</style></head><body><div id="wrap"><div id="side">
<div style="text-align:center"><canvas id="logo3d" width="190" height="96" title="DHARMA – Drill Holes, Area Ranking, Mapping &amp; Analysis"></canvas>
<h1>DHARMA · 3D</h1><div class="sub" style="margin:0">Drill Holes · Area Ranking · Mapping &amp; Analysis</div></div>
<div class="sub">__TITLE__</div>
<div id="stats" class="sub"></div>
<label>Traço do furo colorido por</label><select id="mode"></select>
<label>Teor ao lado do traço</label><select id="mode2"><option value="">nenhum</option></select>
<label>Como mostrar o teor</label><select id="style2"><option value="bar">barras (tamanho = teor) + valores</option><option value="line">linha colorida</option></select>
<div id="barui"><label>Tamanho das barras</label><input id="bsz" type="range" min="15" max="140" step="5" value="55">
<div class="chk"><input type="checkbox" id="bval" checked><span>valores nas barras (≥ P50)</span></div></div>
<div id="legend"></div><div id="legend2"></div>
<label>Tipo de sondagem</label><select id="ftype"><option value="">todos</option></select>
<label>Exagero vertical: <b id="vev">1×</b></label><input id="ve" type="range" min="1" max="5" step="0.5" value="1">
<label>Espessura dos traços</label><input id="lw" type="range" min="1" max="8" step="1" value="3">
<div class="chk"><input type="checkbox" id="lab" checked><span>rótulos dos furos</span></div>
<div class="chk"><input type="checkbox" id="box" checked><span>caixa e eixos</span></div>
<div class="chk"><input type="checkbox" id="area" checked><span>área do projeto</span></div>
<div id="topoui" style="display:none"><div class="chk"><input type="checkbox" id="topo" checked><span>topografia <span id="toposrc" style="color:#6f8399"></span></span></div>
<label>Transparência da topografia</label><input id="ta" type="range" min="0.1" max="1" step="0.05" value="0.55"></div>
<div id="solui" style="display:none"><label>Sólidos (DXF, OBJ, STL)</label><div id="sollist"></div>
<label>Opacidade dos sólidos</label><input id="sa" type="range" min="0.1" max="1" step="0.05" value="0.55"></div>
<label>Vistas</label><div class="row"><button data-v="3d">3D</button><button data-v="plan">Planta</button>
<button data-v="n">Olhando N</button><button data-v="e">Olhando L</button><button id="fit">Enquadrar</button></div>
<div id="info">Clique num furo para ver o intervalo, a litologia e os teores.</div>
<div class="foot">Arrastar: girar · Shift+arrastar ou botão direito: mover · Roda: zoom.<br>
Coordenadas relativas à origem E <span id="ox"></span> / N <span id="oy"></span>.<br>__CREDIT__</div>
</div><canvas id="cv"></canvas></div>
<script>
const D=__DATA__;
const cv=document.getElementById('cv'),ctx=cv.getContext('2d');
let W=0,H=0,dpr=window.devicePixelRatio||1;
let yaw=-0.6,pitch=0.55,scale=1,panx=0,pany=0,ve=1,lw=3;
const C=[0,0,0];let R=1;
const holes=D.holes;
document.getElementById('ox').textContent=D.origin[0].toLocaleString('pt-BR');
document.getElementById('oy').textContent=D.origin[1].toLocaleString('pt-BR');
document.getElementById('stats').textContent=holes.length+' furo(s) · '+Math.round(D.meters).toLocaleString('pt-BR')+' m';
const mode=document.getElementById('mode');
const opts=[['type','Tipo de sondagem']];
const LF={unit:['Unidade geológica',3],alt:['Alteração',4],min:['Mineralização',5]};
if(Object.keys(D.lith).length){const lo=[];if(D.groups&&Object.keys(D.groups).length)lo.push(['grp','Grupo litológico']);lo.push(['lith','Litologia (rocha)']);
 for(const k in LF)if(D.lf&&D.lf[k])lo.push(['lf:'+k,LF[k][0]]);opts.unshift(...lo);}
for(const e in D.elements)opts.push(['el:'+e,'Teor de '+e+(D.elements[e].unit?' ('+D.elements[e].unit+')':'')]);
for(const [v,t] of opts){const o=document.createElement('option');o.value=v;o.textContent=t;mode.appendChild(o);}
const mode2=document.getElementById('mode2');
for(const e in D.elements){const o=document.createElement('option');o.value=e;o.textContent='Teor de '+e+(D.elements[e].unit?' ('+D.elements[e].unit+')':'');mode2.appendChild(o);}
if(Object.keys(D.lith).length&&Object.keys(D.elements).length)mode2.value=Object.keys(D.elements)[0];
const ft=document.getElementById('ftype');
[...new Set(holes.map(h=>h.type||''))].sort().forEach(t=>{const o=document.createElement('option');o.value=t||'_';o.textContent=t||'não informado';ft.appendChild(o);});
function bounds(){let mn=[1e18,1e18,1e18],mx=[-1e18,-1e18,-1e18];
 for(const h of vis())for(const p of h.pts)for(let k=0;k<3;k++){const v=k==2?p[2]*ve:p[k];mn[k]=Math.min(mn[k],v);mx[k]=Math.max(mx[k],v);}
 for(const s of (typeof SOL!=='undefined'?SOL:[]))if(s.on)for(let k=0;k<s.V.length;k+=3)for(let j=0;j<3;j++){const v=j==2?s.V[k+2]*ve:s.V[k+j];mn[j]=Math.min(mn[j],v);mx[j]=Math.max(mx[j],v);}
 if(mn[0]>mx[0]){mn=[0,0,0];mx=[1,1,1];}
 return [mn,mx];}
function vis(){const t=ft.value;return holes.filter(h=>!t||(t=='_'?!h.type:h.type==t));}
function fit(){const [mn,mx]=bounds();for(let k=0;k<3;k++)C[k]=(mn[k]+mx[k])/2;
 R=Math.max(mx[0]-mn[0],mx[1]-mn[1],mx[2]-mn[2],10)/2;scale=Math.min(W,H)*0.42/R;panx=pany=0;}
function proj(x,y,z){x-=C[0];y-=C[1];z=z*ve-C[2];
 const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
 const x1=x*cy-y*sy,y1=x*sy+y*cy;            // gira em torno do eixo vertical
 const yv=y1*sp+z*cp,dep=y1*cp-z*sp;          // inclina a câmera
 return [W/2+panx+x1*scale,H/2+pany-yv*scale,dep];}
function gradeColor(e,g){const b=D.elements[e].breaks;let i=0;while(i<4&&g>=b[i])i++;return D.grade_rgb[i];}
function gradeAt(h,e,md){for(const [a,b,g] of (h.assays[e]||[]))if(md>=a&&md<b)return gradeColor(e,g);return null;}
function colorAt(h,md){const m=mode.value;
 if(m.startsWith('lf:')){const k=m.slice(3),ix=LF[k][1];for(const r of h.litho)if(md>=r[0]&&md<r[1])return (r[ix]&&D.lf[k][r[ix]])||'#555d6b';return '#555d6b';}
 if(m=='type')return D.types[h.type||'']||'#888';
 if(m=='lith'){for(const [a,b,r] of h.litho)if(md>=a&&md<b)return D.lith[r]||'#888';return '#555d6b';}
 if(m=='grp'){for(const [a,b,r] of h.litho)if(md>=a&&md<b)return D.groups[D.lgrp[r]]||'#888';return '#555d6b';}
 const e=m.slice(3);for(const [a,b,g] of (h.assays[e]||[]))if(md>=a&&md<b)return gradeColor(e,g);return '#3a4456';}
function gradeItems(e){const b=D.elements[e].breaks.map(v=>(+v.toPrecision(3)).toLocaleString('pt-BR'));
 return [[D.grade_rgb[4],'> '+b[3]+' (P97,5)'],[D.grade_rgb[3],b[2]+' – '+b[3]+' (P90)'],[D.grade_rgb[2],b[1]+' – '+b[2]+' (P75)'],
  [D.grade_rgb[1],b[0]+' – '+b[1]+' (P50)'],[D.grade_rgb[0],'< '+b[0]]];}
function legend(){legend1();const L=document.getElementById('legend2');L.innerHTML='';const e=mode2.value;if(!e)return;
 const t=document.createElement('div');t.innerHTML='<b style="color:#9fb3c8">'+(style2.value=='bar'?'barras':'ao lado')+': teor de '+e+'</b>';L.appendChild(t);
 for(const [c,x] of gradeItems(e)){const d=document.createElement('div');d.innerHTML='<span class="sw" style="background:'+c+'"></span>'+x;L.appendChild(d);}}
function legend1(){const L=document.getElementById('legend');L.innerHTML='';const m=mode.value;let items=[];
 if(m.startsWith('lf:')){const k=m.slice(3);items=Object.entries(D.lf[k]).map(([v,c])=>[c,v]).concat([['#555d6b','sem informação']]);}
 if(m=='type')items=Object.entries(D.types).filter(([k])=>holes.some(h=>(h.type||'')==k)).map(([k,c])=>[c,k||'não informado']);
 else if(m=='lith')items=Object.entries(D.lith).map(([k,c])=>[c,k]).concat([['#555d6b','sem descrição']]);
 else if(m=='grp')items=Object.entries(D.groups).map(([g,c])=>[c,g+' ('+Object.keys(D.lgrp).filter(r=>D.lgrp[r]==g).slice(0,4).join(', ')+')']).concat([['#555d6b','sem descrição']]);
 else{const e=m.slice(3),b=D.elements[e].breaks.map(v=>(+v.toPrecision(3)).toLocaleString('pt-BR'));
  items=[[D.grade_rgb[4],'> '+b[3]+' (P97,5)'],[D.grade_rgb[3],b[2]+' – '+b[3]+' (P90)'],[D.grade_rgb[2],b[1]+' – '+b[2]+' (P75)'],
  [D.grade_rgb[1],b[0]+' – '+b[1]+' (P50)'],[D.grade_rgb[0],'< '+b[0]],['#3a4456','sem análise']];}
 for(const [c,t] of items){const d=document.createElement('div');d.innerHTML='<span class="sw" style="background:'+c+'"></span>'+t;L.appendChild(d);}}
const T=D.topo||null;let tquads=[],ta=0.55;
if(T){document.getElementById('topoui').style.display='';document.getElementById('toposrc').textContent='('+T.source+', '+Math.round(T.zr[0])+'–'+Math.round(T.zr[1])+' m)';
 const Z=(i,j)=>T.z[j*T.nx+i];
 for(let j=0;j<T.ny-1;j++)for(let i=0;i<T.nx-1;i++){const a=Z(i,j),b=Z(i+1,j),c=Z(i+1,j+1),d=Z(i,j+1);if(a==null||b==null||c==null||d==null)continue;
  const x=T.x0+i*T.dx,y=T.y0+j*T.dy;tquads.push({p:[[x,y,a],[x+T.dx,y,b],[x+T.dx,y+T.dy,c],[x,y+T.dy,d]],z:(a+b+c+d)/4});}}
const RAMP=[[60,110,71],[141,163,91],[201,178,124],[162,123,92],[232,226,216]];
function topoRGB(q){const t=Math.max(0,Math.min(1,(q.z-T.zr[0])/Math.max(T.zr[1]-T.zr[0],1)))*(RAMP.length-1),k=Math.min(RAMP.length-2,Math.floor(t)),f=t-k;
 const c=RAMP[k].map((v,n)=>v+(RAMP[k+1][n]-v)*f);const P=q.p;
 const ux=P[1][0]-P[0][0],uy=P[1][1]-P[0][1],uz=(P[1][2]-P[0][2])*ve,vx=P[3][0]-P[0][0],vy=P[3][1]-P[0][1],vz=(P[3][2]-P[0][2])*ve;
 let nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;const nl=Math.hypot(nx,ny,nz)||1;if(nz<0){nx=-nx;ny=-ny;nz=-nz;}
 const sh=0.55+0.45*Math.max(0,(-0.5*nx+0.5*ny+0.7*nz)/nl/1.0247);return 'rgba('+c.map(v=>Math.round(v*sh)).join(',')+','+ta+')';}
// sólidos importados (DXF/OBJ/STL): triângulos com sombreamento pela normal
const SOL=(D.solids||[]).map(s=>{const V=s.v,T3=s.t,tr=[],rgb=[parseInt(s.color.slice(1,3),16),parseInt(s.color.slice(3,5),16),parseInt(s.color.slice(5,7),16)];
 for(let k=0;k<T3.length;k+=3){const a=T3[k]*3,b=T3[k+1]*3,c=T3[k+2]*3;
  const ux=V[b]-V[a],uy=V[b+1]-V[a+1],uz=V[b+2]-V[a+2],vx=V[c]-V[a],vy=V[c+1]-V[a+1],vz=V[c+2]-V[a+2];
  const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx,nl=Math.hypot(nx,ny,nz)||1;
  const sh=0.42+0.58*Math.abs((-0.45*nx+0.55*ny+0.7*nz)/nl);tr.push([a,b,c,rgb.map(v=>Math.round(v*sh)).join(',')]);}
 return {name:s.name,file:s.file,color:s.color,V,tr,on:true,n:s.n,n0:s.n_orig};});
let sa=0.55;
if(SOL.length){document.getElementById('solui').style.display='';const L=document.getElementById('sollist');
 SOL.forEach((s,i)=>{const d=document.createElement('div');d.className='chk';
  d.innerHTML='<input type="checkbox" checked data-i="'+i+'"><span><span class="sw" style="background:'+s.color+'"></span>'+s.name+
   ' <span style="color:#6f8399">('+s.n.toLocaleString('pt-BR')+' faces'+(s.n0>s.n?', simplificado de '+s.n0.toLocaleString('pt-BR'):'')+')</span></span>';
  d.querySelector('input').onchange=e=>{s.on=e.target.checked;draw();};L.appendChild(d);});
 document.getElementById('sa').oninput=e=>{sa=+e.target.value;draw();};}
let segs=[];
const style2=document.getElementById('style2');
function posAt(h,md){const P=h.pts;if(md<=P[0][3])return P[0];
 for(let i=1;i<P.length;i++)if(P[i][3]>=md){const a=P[i-1],b=P[i],f=(md-a[3])/Math.max(b[3]-a[3],1e-9);
  return [a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f,a[2]+(b[2]-a[2])*f,md];}
 return P[P.length-1];}
function fmtG(g){const a=Math.abs(g);return (a>=100?g.toFixed(0):a>=10?g.toFixed(1):a>=1?g.toFixed(2):(+g.toPrecision(2)).toString()).replace('.',',');}
// barras de teor perpendiculares ao traço na tela, com o valor na ponta (litologia continua no próprio traço)
function drawBars(e){const B=D.elements[e].breaks,ref=Math.max(B[3]||0,1e-9),bmax=+document.getElementById('bsz').value,
  showV=document.getElementById('bval').checked,used=[];ctx.font='10px sans-serif';
 const items=[];
 for(const h of vis())for(const [a,b,g] of (h.assays[e]||[])){if(g==null||g<=0)continue;
  const p0=proj(...posAt(h,a).slice(0,3)),p1=proj(...posAt(h,b).slice(0,3));
  const vx=p1[0]-p0[0],vy=p1[1]-p0[1],Ls=Math.hypot(vx,vy);if(Ls<0.3)continue;
  let nx=-vy/Ls,ny=vx/Ls;if(nx<0){nx=-nx;ny=-ny;}       // barras sempre para a direita do traço
  const o=lw/2+1.5,len=bmax*Math.min(g/ref,1.25);
  items.push({p0,p1,nx,ny,o,len,g,c:gradeColor(e,g),d:(p0[2]+p1[2])/2});}
 items.sort((u,v)=>v.d-u.d);
 for(const it of items){const {p0,p1,nx,ny,o,len}=it;ctx.fillStyle=it.c;ctx.globalAlpha=0.92;ctx.beginPath();
  ctx.moveTo(p0[0]+nx*o,p0[1]+ny*o);ctx.lineTo(p1[0]+nx*o,p1[1]+ny*o);ctx.lineTo(p1[0]+nx*(o+len),p1[1]+ny*(o+len));ctx.lineTo(p0[0]+nx*(o+len),p0[1]+ny*(o+len));
  ctx.closePath();ctx.fill();ctx.globalAlpha=1;ctx.strokeStyle='rgba(11,18,32,.6)';ctx.lineWidth=0.5;ctx.stroke();}
 if(!showV)return;
 for(const it of items.filter(i=>i.g>=B[0]).sort((u,v)=>v.g-u.g)){const tx=(it.p0[0]+it.p1[0])/2+it.nx*(it.o+it.len+3),ty=(it.p0[1]+it.p1[1])/2+it.ny*(it.o+it.len+3)+3;
  if(used.some(u=>Math.abs(u[0]-tx)<34&&Math.abs(u[1]-ty)<10))continue;used.push([tx,ty]);
  const t=fmtG(it.g);ctx.fillStyle='rgba(11,18,32,.75)';ctx.fillRect(tx-1,ty-9,ctx.measureText(t).width+3,11);ctx.fillStyle='#ffe9b8';ctx.fillText(t,tx,ty);}}
function draw(){ctx.setTransform(dpr,0,0,dpr,0,0);ctx.fillStyle='#0b1220';ctx.fillRect(0,0,W,H);
 const [mn,mx]=bounds();
 if(document.getElementById('box').checked)drawBox(mn,mx);
 if(document.getElementById('area').checked&&D.area.length){const z=mx[2]/ve;ctx.strokeStyle='rgba(232,169,58,.8)';ctx.lineWidth=1.2;ctx.setLineDash([6,4]);
  for(const r of D.area){ctx.beginPath();r.forEach((p,i)=>{const q=proj(p[0],p[1],z);i?ctx.lineTo(q[0],q[1]):ctx.moveTo(q[0],q[1]);});ctx.stroke();}ctx.setLineDash([]);}
 segs=[];
 for(const h of vis()){const P=h.pts;
  for(let i=1;i<P.length;i++){const a=proj(P[i-1][0],P[i-1][1],P[i-1][2]),b=proj(P[i][0],P[i][1],P[i][2]);
   const md=(P[i-1][3]+P[i][3])/2;
   segs.push({a,b,d:(a[2]+b[2])/2,c:colorAt(h,md),g:mode2.value&&style2.value=='line'?gradeAt(h,mode2.value,md):null,h,md});}}
 const prims=segs.slice();
 if(T&&document.getElementById('topo').checked)for(const q of tquads){const pp=q.p.map(v=>proj(v[0],v[1],v[2]));prims.push({q:pp,d:(pp[0][2]+pp[1][2]+pp[2][2]+pp[3][2])/4,c:topoRGB(q)});}
 for(const s of SOL){if(!s.on)continue;const V=s.V,P=new Array(V.length/3);
  for(let k=0;k<V.length;k+=3)P[k/3]=proj(V[k],V[k+1],V[k+2]);
  for(const t of s.tr){const a=P[t[0]/3],b=P[t[1]/3],c=P[t[2]/3];prims.push({tri:[a,b,c],d:(a[2]+b[2]+c[2])/3,c:'rgba('+t[3]+','+sa+')'});}}
 prims.sort((s,t)=>t.d-s.d);ctx.lineCap='round';
 for(const s of prims){if(s.tri){ctx.fillStyle=s.c;ctx.beginPath();ctx.moveTo(s.tri[0][0],s.tri[0][1]);ctx.lineTo(s.tri[1][0],s.tri[1][1]);ctx.lineTo(s.tri[2][0],s.tri[2][1]);ctx.closePath();ctx.fill();continue;}
  if(s.q){ctx.fillStyle=s.c;ctx.beginPath();ctx.moveTo(s.q[0][0],s.q[0][1]);for(let k=1;k<4;k++)ctx.lineTo(s.q[k][0],s.q[k][1]);ctx.closePath();ctx.fill();continue;}
  ctx.lineWidth=lw;ctx.strokeStyle=s.c;ctx.beginPath();ctx.moveTo(s.a[0],s.a[1]);ctx.lineTo(s.b[0],s.b[1]);ctx.stroke();
  if(s.g){const vx=s.b[0]-s.a[0],vy=s.b[1]-s.a[1],L=Math.hypot(vx,vy)||1,o=lw+2.5,nx=-vy/L*o,ny=vx/L*o;
   ctx.lineWidth=Math.max(2,lw*0.9);ctx.strokeStyle=s.g;ctx.beginPath();ctx.moveTo(s.a[0]+nx,s.a[1]+ny);ctx.lineTo(s.b[0]+nx,s.b[1]+ny);ctx.stroke();}}
 if(mode2.value&&style2.value=='bar')drawBars(mode2.value);
 const lab=document.getElementById('lab').checked;ctx.font='11px sans-serif';
 for(const h of vis()){const p=proj(h.pts[0][0],h.pts[0][1],h.pts[0][2]);ctx.fillStyle='#ffffff';ctx.beginPath();ctx.arc(p[0],p[1],3,0,7);ctx.fill();
  if(lab){ctx.fillStyle='#cfe3f0';ctx.fillText(h.id,p[0]+5,p[1]-5);}}
 if(sel){const p=proj(sel.p[0],sel.p[1],sel.p[2]);ctx.strokeStyle='#ffcc00';ctx.lineWidth=2;ctx.beginPath();ctx.arc(p[0],p[1],8,0,7);ctx.stroke();}
 drawNorth();}
function drawBox(mn,mx){const c=[];for(const x of [mn[0],mx[0]])for(const y of [mn[1],mx[1]])for(const z of [mn[2],mx[2]])c.push([x,y,z/ve]);
 const E=[[0,1],[2,3],[4,5],[6,7],[0,2],[1,3],[4,6],[5,7],[0,4],[1,5],[2,6],[3,7]];ctx.strokeStyle='rgba(120,150,180,.35)';ctx.lineWidth=1;
 for(const [i,j] of E){const a=proj(...c[i]),b=proj(...c[j]);ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();}
 ctx.fillStyle='rgba(160,190,215,.8)';ctx.font='10px sans-serif';
 const tk=(lo,hi)=>{const s=Math.pow(10,Math.floor(Math.log10(Math.max(hi-lo,1))));const st=(hi-lo)/s>5?s:s/2;const o=[];for(let v=Math.ceil(lo/st)*st;v<=hi;v+=st)o.push(v);return o;};
 for(const v of tk(mn[0],mx[0])){const p=proj(v,mn[1],mn[2]/ve);ctx.fillText('E '+Math.round(v+D.origin[0]).toLocaleString('pt-BR'),p[0],p[1]+12);}
 for(const v of tk(mn[1],mx[1])){const p=proj(mx[0],v,mn[2]/ve);ctx.fillText('N '+Math.round(v+D.origin[1]).toLocaleString('pt-BR'),p[0]+4,p[1]+12);}
 for(const v of tk(mn[2]/ve,mx[2]/ve)){const p=proj(mn[0],mn[1],v);ctx.fillText(Math.round(v)+' m',p[0]-44,p[1]);}}
function drawNorth(){const cx=W-48,cy=48,cyw=Math.cos(yaw),syw=Math.sin(yaw);const dx=-syw,dy=-cyw*Math.sin(pitch);
 const L=24,n=Math.hypot(dx,dy)||1;ctx.strokeStyle='#e8a93a';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(cx,cy);ctx.lineTo(cx+dx/n*L,cy+dy/n*L);ctx.stroke();
 ctx.fillStyle='#e8a93a';ctx.font='bold 12px sans-serif';ctx.fillText('N',cx+dx/n*(L+8)-4,cy+dy/n*(L+8)+4);}
let fitted=false;function resize(){const r=cv.getBoundingClientRect();W=r.width;H=r.height;cv.width=W*dpr;cv.height=H*dpr;if(!fitted){fit();fitted=true;}draw();}
let drag=null,sel=null;
cv.addEventListener('mousedown',e=>{drag={x:e.clientX,y:e.clientY,b:e.button,s:e.shiftKey,m:false};cv.style.cursor='grabbing';});
window.addEventListener('mouseup',e=>{if(drag&&!drag.m)pick(e);drag=null;cv.style.cursor='grab';});
window.addEventListener('mousemove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>2)drag.m=true;
 if(drag.b==2||drag.s){panx+=dx;pany+=dy;}else{yaw+=dx*0.008;pitch=Math.max(-1.55,Math.min(1.55,pitch+dy*0.008));}
 drag.x=e.clientX;drag.y=e.clientY;draw();});
cv.addEventListener('contextmenu',e=>e.preventDefault());
cv.addEventListener('wheel',e=>{e.preventDefault();const k=Math.exp(-e.deltaY*0.0015);const r=cv.getBoundingClientRect();
 const mx=e.clientX-r.left-W/2-panx,my=e.clientY-r.top-H/2-pany;panx-=mx*(k-1);pany-=my*(k-1);scale*=k;draw();},{passive:false});
function pick(e){const r=cv.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;let best=null;
 for(const s of segs){const vx=s.b[0]-s.a[0],vy=s.b[1]-s.a[1],L2=vx*vx+vy*vy||1;let t=((x-s.a[0])*vx+(y-s.a[1])*vy)/L2;t=Math.max(0,Math.min(1,t));
  const d=Math.hypot(s.a[0]+vx*t-x,s.a[1]+vy*t-y);if(d<8&&(!best||d<best.d||(Math.abs(d-best.d)<1&&s.d<best.s.d)))best={d,s};}
 const I=document.getElementById('info');if(!best){sel=null;I.textContent='Nenhum furo aqui.';draw();return;}
 const h=best.s.h,md=best.s.md;const f1=v=>(+v).toLocaleString('pt-BR',{maximumFractionDigits:1});
 let t='<b>'+h.id+'</b>'+(h.type?' · '+h.type:'')+'<br>profundidade ≈ '+f1(md)+' m (furo com '+f1(h.pts[h.pts.length-1][3])+' m)';
 for(const [a,b,rk,un,al,mi] of h.litho)if(md>=a&&md<b){t+='<br>litologia: <b>'+rk+'</b>'+(D.lgrp&&D.lgrp[rk]?' · '+D.lgrp[rk]:'')+' ('+f1(a)+'–'+f1(b)+' m)';
  if(un)t+='<br>unidade: '+un;if(al)t+='<br>alteração: '+al;if(mi)t+='<br>mineralização: '+mi;}
 for(const e2 in h.assays)for(const [a,b,g] of h.assays[e2])if(md>=a&&md<b)t+='<br>'+e2+': <b>'+(+g.toPrecision(4)).toLocaleString('pt-BR')+'</b> '+(D.elements[e2]?D.elements[e2].unit:'')+' ('+f1(a)+'–'+f1(b)+' m)';
 I.innerHTML=t;let p=null;for(let i=1;i<h.pts.length;i++)if(h.pts[i][3]>=md){p=h.pts[i];break;}sel={p:p||h.pts[0]};draw();}
document.querySelectorAll('[data-v]').forEach(b=>b.onclick=()=>{const v=b.dataset.v;
 if(v=='plan'){yaw=0;pitch=1.5707;}else if(v=='n'){yaw=0;pitch=0;}else if(v=='e'){yaw=-Math.PI/2;pitch=0;}else{yaw=-0.6;pitch=0.55;}draw();});
document.getElementById('fit').onclick=()=>{fit();draw();};
mode.onchange=()=>{legend();draw();};mode2.onchange=()=>{legend();draw();};
style2.onchange=()=>{document.getElementById('barui').style.display=style2.value=='bar'?'':'none';legend();draw();};
document.getElementById('bsz').oninput=draw;document.getElementById('bval').onchange=draw;ft.onchange=()=>{fit();draw();};
document.getElementById('ve').oninput=e=>{ve=+e.target.value;document.getElementById('vev').textContent=ve+'×';fit();draw();};
document.getElementById('lw').oninput=e=>{lw=+e.target.value;draw();};
['lab','box','area','topo'].forEach(i=>document.getElementById(i).onchange=draw);
document.getElementById('ta').oninput=e=>{ta=+e.target.value;draw();};
window.addEventListener('resize',resize);
legend();requestAnimationFrame(resize);
// símbolo DHARMA 3D: tetraedro SiO4 (base dos silicatos) brilhando e girando no centro, com o emblema DH em órbita
(function(){const c=document.getElementById('logo3d');if(!c)return;const g=c.getContext('2d');
 const W2=c.width,H2=c.height,cx=W2/2,cy=H2/2+2;
 const V=[[1,1,1],[1,-1,-1],[-1,1,-1],[-1,-1,1]].map(v=>v.map(x=>x/Math.sqrt(3)));   // vértices = oxigênios
 const F=[[0,1,2],[0,3,1],[0,2,3],[1,3,2]];
 const D2=[[0,0],[0.55,0],[0.85,0.12],[1,0.5],[0.85,0.88],[0.55,1],[0,1]];
 const H3=[[1.25,0],[1.45,0],[1.45,0.4],[1.85,0.4],[1.85,0],[2.05,0],[2.05,1],[1.85,1],[1.85,0.6],[1.45,0.6],[1.45,1],[1.25,1]];
 const L=[-0.35,0.75,-0.55],Ln=Math.hypot(...L);let t=0;
 function rotY(v,a){const ca=Math.cos(a),sa=Math.sin(a);return [v[0]*ca+v[2]*sa,v[1],-v[0]*sa+v[2]*ca];}
 function rotX(v,a){const ca=Math.cos(a),sa=Math.sin(a);return [v[0],v[1]*ca-v[2]*sa,v[1]*sa+v[2]*ca];}
 function P(v){const s=(H2*0.36)/(1+v[2]*0.18);return [cx+v[0]*s,cy-v[1]*s,v[2]];}
 function frame(){if(document.hidden){requestAnimationFrame(frame);return;}t+=0.016;
  g.clearRect(0,0,W2,H2);const prims=[];
  // brilho pulsante atrás do tetraedro
  const pulse=0.55+0.45*Math.sin(t*2.4),gr=g.createRadialGradient(cx,cy,2,cx,cy,H2*0.42);
  gr.addColorStop(0,'rgba(140,230,255,'+(0.55*pulse)+')');gr.addColorStop(0.5,'rgba(60,170,220,'+(0.18*pulse)+')');gr.addColorStop(1,'rgba(60,170,220,0)');
  g.fillStyle=gr;g.fillRect(0,0,W2,H2);
  // tetraedro SiO4: faces translúcidas, oxigênios nos vértices e silício no centro
  const R=0.62,vv=V.map(v=>rotX(rotY([v[0]*R,v[1]*R,v[2]*R],t*0.8),0.45+0.15*Math.sin(t*0.6)));
  for(const tri of F){const a=vv[tri[0]],b=vv[tri[1]],q=vv[tri[2]];
   const u=[b[0]-a[0],b[1]-a[1],b[2]-a[2]],w=[q[0]-a[0],q[1]-a[1],q[2]-a[2]];
   let n=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]];const nl=Math.hypot(...n)||1;n=n.map(x=>x/nl);
   const cz=(a[2]+b[2]+q[2])/3;
   const sh=0.35+0.65*Math.max(0,-(n[0]*L[0]+n[1]*L[1]+n[2]*L[2])/Ln);
   prims.push({k:'f',glow:1,p:[P(a),P(b),P(q)],z:cz,c:'rgba('+Math.round(70+90*sh)+','+Math.round(170+80*sh)+','+Math.round(200+55*sh)+','+(0.38+0.25*pulse)+')'});}
  for(const v of vv)prims.push({k:'o',p:[P(v)],z:v[2]-0.02,r:5.2,c:'#ff6b5b'});
  prims.push({k:'o',p:[P([0,0,0])],z:0.01,r:4.2,c:'#ffd36b'});
  // emblema DH em órbita inclinada
  const ang=t*1.3,orb=[Math.cos(ang)*1.3,Math.sin(ang)*0.2,Math.sin(ang)*0.6];const sc=0.4,face=0.35*Math.sin(t*2.1);   // sempre de frente (legível), com leve balanço
  for(const [S,col,top] of [[D2,'#0f9bbd','#5fd3ee'],[H3,'#bfe6f2','#ffffff']]){const n=S.length,dep=0.1;
   const pt=(x,y,z)=>{let v=rotY([(x-1.02)*sc,-(y-0.5)*sc,z*sc],face);return P([v[0]+orb[0],v[1]+orb[1],v[2]+orb[2]]);};
   for(let i=0;i<n;i++){const a=S[i],b=S[(i+1)%n];const q=[pt(a[0],a[1],-dep),pt(b[0],b[1],-dep),pt(b[0],b[1],dep),pt(a[0],a[1],dep)];
    prims.push({k:'f',p:q,z:q.reduce((s2,v)=>s2+v[2],0)/4,c:col});}
   const fr=S.map(p=>pt(p[0],p[1],-dep));prims.push({k:'f',p:fr,z:orb[2]-0.05,c:top});}
  // rastro da órbita
  const trail=[];for(let k=0;k<40;k++){const a2=ang-k*0.05;trail.push(P([Math.cos(a2)*1.3,Math.sin(a2)*0.2,Math.sin(a2)*0.6]));}
  prims.push({k:'t',p:trail,z:orb[2]+0.02});
  prims.sort((u,v)=>v.z-u.z);
  for(const q of prims){if(q.k=='o'){const [x,y]=q.p[0],rg=g.createRadialGradient(x-1.5,y-1.5,0.5,x,y,q.r);
     rg.addColorStop(0,'#ffffff');rg.addColorStop(0.35,q.c);rg.addColorStop(1,'rgba(0,0,0,0.35)');
     g.save();g.shadowColor=q.c;g.shadowBlur=8*pulse+3;g.fillStyle=rg;g.beginPath();g.arc(x,y,q.r,0,6.2832);g.fill();g.restore();continue;}
   if(q.k=='t'){for(let k=1;k<q.p.length;k++){g.strokeStyle='rgba(255,211,107,'+(0.55*(1-k/q.p.length))+')';g.lineWidth=1.6;
     g.beginPath();g.moveTo(q.p[k-1][0],q.p[k-1][1]);g.lineTo(q.p[k][0],q.p[k][1]);g.stroke();}continue;}
   g.beginPath();q.p.forEach((v,i)=>i?g.lineTo(v[0],v[1]):g.moveTo(v[0],v[1]));g.closePath();g.fillStyle=q.c;g.fill();
   if(q.glow){g.save();g.shadowColor='rgba(150,235,255,0.95)';g.shadowBlur=10*pulse+2;g.strokeStyle='rgba(200,245,255,0.95)';g.lineWidth=1.3;g.stroke();g.restore();}
   else{g.strokeStyle='rgba(11,18,32,.55)';g.lineWidth=0.6;g.stroke();}}
  requestAnimationFrame(frame);}
 requestAnimationFrame(frame);})();
</script></body></html>"""
