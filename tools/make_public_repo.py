#!/usr/bin/env python3
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Monta (ou atualiza) o repositório PÚBLICO do DHARMA, separado do histórico de desenvolvimento.

O histórico local (~/Projetos) tem commits antigos que não devem ir a público. O repositório público é uma pasta
nova, ao lado (../dharma_publico), só com os arquivos do plugin versionados no git – sem PUBLICAR.md – e com
um commit por versão.

Primeira vez:
    python3 tools/make_public_repo.py --github USUARIO --email EMAIL_DO_METADATA
Versões seguintes (depois de commitar a versão nova no histórico local):
    python3 tools/make_public_repo.py --update

O e-mail do commit é o "noreply" do GitHub (USUARIO@users.noreply.github.com, ou --noreply), para o seu e-mail
pessoal não aparecer no histórico público. O e-mail do metadata.txt vai só no arquivo do plugin.
"""
import argparse
import os
import re
import shutil
import subprocess  # nosec B404 - só chama git com argumentos fixos
import sys

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(os.path.dirname(SRC), "dharma_publico")
LEAVE_OUT = {"PUBLICAR.md"}
CFG = ".dharma_public.cfg"          # dentro de DEST/.git (não publicado): usuário, e-mails


def git(args, cwd):
    r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True)  # nosec B603 B607
    if r.returncode:
        sys.exit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def tracked_files():
    if git(["status", "--porcelain", "--", "."], SRC).strip():
        sys.exit("Há alterações não commitadas na pasta do plugin: faça o commit antes.")
    out = []
    for f in git(["ls-files", "--", "."], SRC).splitlines():      # caminhos relativos à pasta do plugin
        if f in LEAVE_OUT or f.split("/")[0] == "__pycache__" or "/__pycache__/" in f:
            continue
        out.append(f)
    return out


def private_words():
    top = git(["rev-parse", "--show-toplevel"], SRC).strip()
    for base in (SRC, top):
        p = os.path.join(base, ".git", "info", "dharma_private_words")
        if os.path.isfile(p):
            return p, [w.strip() for w in open(p, encoding="utf-8") if w.strip() and not w.startswith("#")]
    return None, []


def copy_tree(files):
    for f in files:
        d = os.path.join(DEST, f)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(os.path.join(SRC, f), d)
    # arquivos que saíram do plugin também saem do público
    keep = set(files)
    for f in git(["ls-files"], DEST).splitlines() if os.path.isdir(os.path.join(DEST, ".git")) else []:
        if f not in keep:
            os.remove(os.path.join(DEST, f))


def fill(github, email):
    for name in ("metadata.txt", "README.md"):
        p = os.path.join(DEST, name)
        s = open(p, encoding="utf-8").read().replace("__GITHUB_USER__", github).replace("__EMAIL__", email)
        open(p, "w", encoding="utf-8").write(s)


def check_words(files):
    p, words = private_words()
    if not words:
        print("aviso: sem lista de palavras privadas – checagem pulada")
        return p
    bad = []
    for f in files:
        if not f.endswith((".py", ".md", ".txt", ".json", ".ui", ".svg", ".cfg")):
            continue
        text = open(os.path.join(DEST, f), encoding="utf-8", errors="ignore").read()
        for w in words:
            if re.search(rf"\b{re.escape(w)}\b", text):
                bad.append(f"'{w}' em {f}")
    if bad:
        sys.exit("Palavras privadas encontradas – nada foi commitado:\n  " + "\n  ".join(bad))
    return p


def version():
    for ln in open(os.path.join(DEST, "metadata.txt"), encoding="utf-8"):
        if ln.startswith("version="):
            return ln.split("=", 1)[1].strip()
    return "?"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--github")
    ap.add_argument("--email", help="e-mail de contato que vai no metadata.txt")
    ap.add_argument("--noreply", help="e-mail dos commits (padrão: USUARIO@users.noreply.github.com)")
    ap.add_argument("--update", action="store_true", help="atualiza o repositório público com a versão atual")
    a = ap.parse_args()
    cfg = os.path.join(DEST, ".git", CFG)
    if a.update:
        if not os.path.isfile(cfg):
            sys.exit("O repositório público ainda não existe: rode primeiro com --github e --email.")
        conf = dict(ln.strip().split("=", 1) for ln in open(cfg, encoding="utf-8") if "=" in ln)
        github, email, noreply = conf["github"], conf["email"], conf["noreply"]
    else:
        if not (a.github and a.email):
            sys.exit("Informe --github USUARIO e --email EMAIL (primeira vez) ou --update.")
        github = a.github.strip().lstrip("@")
        email = a.email.strip()
        noreply = (a.noreply or f"{github}@users.noreply.github.com").strip()
        if os.path.isdir(os.path.join(DEST, ".git")):
            sys.exit(f"{DEST} já existe: use --update.")
        os.makedirs(DEST, exist_ok=True)
        git(["init", "-q"], DEST)
        git(["symbolic-ref", "HEAD", "refs/heads/main"], DEST)
    files = tracked_files()
    copy_tree(files)
    fill(github, email)
    words_file = check_words(files)
    if not a.update:
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write(f"github={github}\nemail={email}\nnoreply={noreply}\n")
        if words_file:
            os.makedirs(os.path.join(DEST, ".git", "info"), exist_ok=True)
            shutil.copy2(words_file, os.path.join(DEST, ".git", "info", "dharma_private_words"))
        git(["remote", "add", "origin", f"https://github.com/{github}/dharma.git"], DEST)
    git(["add", "-A"], DEST)
    if not git(["status", "--porcelain"], DEST).strip():
        print("Nada mudou desde o último commit público.")
        return
    ver = version()
    msg = f"DHARMA {ver}" + (" – first public release" if not a.update else "")
    git(["-c", "user.name=Gustavo Kiefer", "-c", f"user.email={noreply}", "commit", "-q", "-m", msg], DEST)
    print(f"Repositório público pronto em {DEST} (commit: {msg}).")
    print("Próximos passos:")
    print(f"  cd {DEST}")
    print("  python3 tools/release.py          # confere e gera dist/dharma-%s.zip" % ver)
    print("  git push -u origin main           # envia o código para o GitHub")


if __name__ == "__main__":
    main()
