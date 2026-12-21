#!/usr/bin/env python3
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Confere e empacota o DHARMA para o repositório oficial de plugins do QGIS.

Uso (na pasta do repositório):
    python3 tools/release.py --github USUARIO --email EMAIL   # só na primeira vez: preenche os dados
    python3 tools/release.py                                    # confere e gera dist/dharma-<versão>.zip

Confere: campos obrigatórios do metadata.txt, LICENSE, versão nova, árvore Git sem
alterações pendentes e palavras privadas (lista opcional em .git/info/dharma_private_words, sensível a maiúsculas,
uma por linha – esse arquivo nunca é publicado). Se bandit/detect-secrets estiverem instalados,
roda as mesmas verificações bloqueantes do site.
"""
import argparse
import configparser
import os
import re
import shutil
import subprocess  # nosec B404 - só chama git/bandit/detect-secrets com argumentos fixos
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUIRED = ("name", "qgisMinimumVersion", "description", "about", "version", "author", "email",
            "repository", "tracker", "homepage")
MAX_MB = 25


def run(args, **kw):
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, **kw)  # nosec B603


def fill(github, email):
    for name in ("metadata.txt", "README.md"):
        p = os.path.join(ROOT, name)
        s = open(p, encoding="utf-8").read()
        s = s.replace("__GITHUB_USER__", github).replace("__EMAIL__", email)
        open(p, "w", encoding="utf-8").write(s)
    print(f"Dados preenchidos: github.com/{github}/dharma · {email}")


def meta():
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read(os.path.join(ROOT, "metadata.txt"), encoding="utf-8")
    return dict(cp["general"])


def check():
    errors, warns = [], []
    m = meta()
    for k in REQUIRED:
        if not m.get(k, "").strip():
            errors.append(f"metadata.txt: campo '{k}' vazio")
    blob = open(os.path.join(ROOT, "metadata.txt"), encoding="utf-8").read()
    blob += open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    if "__GITHUB_USER__" in blob or "__EMAIL__" in blob:
        errors.append("faltam usuário do GitHub e/ou e-mail: rode com --github e --email")
    if not os.path.isfile(os.path.join(ROOT, "LICENSE")):
        errors.append("falta o arquivo LICENSE (sem extensão)")
    ver = m.get("version", "")
    if run(["git", "tag", "-l", f"release-{ver}"]).stdout.strip():
        errors.append(f"a versão {ver} já foi publicada (tag release-{ver}); aumente a versão")
    if run(["git", "status", "--porcelain"]).stdout.strip():
        errors.append("há alterações não commitadas (git status): faça o commit antes de empacotar")
    words_file = os.path.join(ROOT, ".git", "info", "dharma_private_words")
    if os.path.isfile(words_file):
        words = [w.strip() for w in open(words_file, encoding="utf-8") if w.strip() and not w.startswith("#")]
        files = run(["git", "ls-files"]).stdout.split()
        for f in files:
            p = os.path.join(ROOT, f)
            if not f.endswith((".py", ".md", ".txt", ".json", ".ui", ".svg")):
                continue
            text = open(p, encoding="utf-8", errors="ignore").read()
            for w in words:
                if re.search(rf"\b{re.escape(w)}\b", text):
                    errors.append(f"palavra privada '{w}' em {f}")
    else:
        warns.append("sem lista de palavras privadas (.git/info/dharma_private_words) – checagem pulada")
    if shutil.which("bandit"):
        r = run(["bandit", "-r", ".", "-q", "-x", "./tools"])
        if "Issue:" in r.stdout:
            errors.append("bandit encontrou problemas (o site do QGIS bloqueia qualquer severidade):\n" + r.stdout[:2000])
    else:
        warns.append("bandit não instalado (pip install bandit) – checagem pulada")
    if shutil.which("detect-secrets"):
        import json
        res = json.loads(run(["detect-secrets", "scan", "--all-files", "."]).stdout or "{}").get("results", {})
        if res:
            errors.append(f"detect-secrets encontrou possíveis segredos em: {', '.join(res)}")
    else:
        warns.append("detect-secrets não instalado (pip install detect-secrets) – checagem pulada")
    return m, errors, warns


def build(m):
    ver = m["version"]
    os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
    out = os.path.join(ROOT, "dist", f"dharma-{ver}.zip")
    r = run(["git", "archive", "--format=zip", "--prefix=dharma/", "-o", out, "HEAD"])
    if r.returncode:
        sys.exit(r.stderr)
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
    for need in ("dharma/metadata.txt", "dharma/__init__.py", "dharma/LICENSE"):
        if need not in names:
            sys.exit(f"ZIP sem {need}")
    bad = [n for n in names if "__pycache__" in n or "/." in n or n.endswith((".pyc", ".zip", ".so", ".dll", ".exe"))]
    if bad:
        sys.exit(f"ZIP com arquivos proibidos: {bad[:5]}")
    mb = os.path.getsize(out) / 1e6
    if mb > MAX_MB:
        sys.exit(f"ZIP com {mb:.1f} MB (limite {MAX_MB} MB)")
    import datetime
    import hashlib
    h = hashlib.sha256(open(out, "rb").read()).hexdigest()
    rec = os.path.join(ROOT, "dist", f"dharma-{ver}.registro.txt")
    commit = run(["git", "rev-parse", "HEAD"]).stdout.strip()
    with open(rec, "w", encoding="utf-8") as fh:
        fh.write(f"DHARMA {ver}\nArquivo: {os.path.basename(out)}\nSHA-256: {h}\nTamanho: {os.path.getsize(out)} bytes\n"
                 f"Commit: {commit}\nGerado em: {datetime.datetime.now():%d/%m/%Y %H:%M}\n"
                 "Uso: guarde este arquivo; o SHA-256 identifica exatamente o pacote publicado "
                 "(é o hash pedido no registro de programa de computador do INPI).\n")
    print(f"OK: {out} ({mb:.2f} MB, {len(names)} arquivos)")
    print(f"SHA-256: {h}  (registro em {os.path.basename(rec)})")
    print(f"Depois do upload aprovado: git tag release-{ver} && git push origin release-{ver}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--github")
    ap.add_argument("--email")
    a = ap.parse_args()
    if a.github or a.email:
        if not (a.github and a.email):
            sys.exit("informe --github e --email juntos")
        fill(a.github.strip().lstrip("@"), a.email.strip())
        print("Agora faça o commit (git add -A && git commit) e rode de novo sem argumentos.")
        return
    m, errors, warns = check()
    for w in warns:
        print("aviso:", w)
    if errors:
        print("\nNão está pronto:")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    build(m)


if __name__ == "__main__":
    main()
