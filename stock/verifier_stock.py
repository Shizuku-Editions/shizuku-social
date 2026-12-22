#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stock de contenus Instagram : alerte quand il reste moins de SEUIL_JOURS jours à publier.

Décision Arnaud 22/12/2026 : Yokutai n'a rien publié du 13 au 22/12 faute de contenu poussé. Ce contrôle passe chaque
jour et échoue (GitHub prévient par e-mail) dès qu'une file tient moins de SEUIL_JOURS jours (7 par défaut), pour
préparer et faire valider la vague suivante avant qu'elle ne soit vide.

  · Yokutai (dépôt extrait dans YOKUTAI_DIR) : on compte, par famille (question, solution, reel), les posts non publiés,
    non écartés et non rejetés, avec les fonctions de `social/next_post.py` (la file elle-même). Jours de stock =
    posts / (par_semaine / 7), cadence lue dans `social/cadence.json`.
  · Himeshi (file extraite dans HIMESHI_DIR) : par langue, date de la dernière publication programmée sans verrou ;
    jours de stock = cette date moins aujourd'hui (heure de Paris).

Journal public : seulement des nombres et des dates, aucun contenu.
Env : YOKUTAI_DIR, HIMESHI_DIR (vides = marque ignorée), SEUIL_JOURS (7), MAINTENANT (essais : AAAA-MM-JJ).
"""
import datetime
import json
import os
import sys
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
SEUIL = float(os.environ.get("SEUIL_JOURS", "7"))


def propre(x):
    """Valeur lue dans une file, rendue sûre pour une commande ::error:: et un tableau Markdown."""
    return "".join(c for c in str(x) if c.isalnum() or c in " -_:.()'éèàêç") or "?"


def aujourdhui():
    m = os.environ.get("MAINTENANT", "").strip()
    return datetime.date.fromisoformat(m[:10]) if m else datetime.datetime.now(PARIS).date()


def stock_yokutai(racine):
    sys.path.insert(0, os.path.join(racine, "social"))
    import next_post as np  # noqa: E402  (la file Yokutai elle-même : mêmes règles que la publication)
    val, ecartes = np._valides(), np._ecartes()
    lignes = []
    for slot, fam in np.FAMILLES.items():
        n = 0
        if fam["racine"].is_dir():
            for d in fam["racine"].iterdir():
                if not d.is_dir() or not d.name[:4].isdigit() or not d.name.endswith(fam["suffixe"]):
                    continue
                if np.est_publie(d, slot) or d.name in ecartes:
                    continue
                v = val.get(d.name) or {}
                if not np._accepte(v.get("statut")):
                    continue
                # même règle que en_attente() : une signature humaine dont l'empreinte ne correspond plus ne part pas
                humaine = not str(v.get("par", "")).lower().startswith("auto")
                if humaine and v.get("empreinte") and v["empreinte"] != np.empreinte(d):
                    continue
                n += 1      # la date n'est pas filtrée : un post daté de demain est du stock, pas un manque
        par_jour = np.quota_jour(slot)          # posts par jour, au moins 1 (règle de la file)
        lignes.append(("Yokutai", slot, n / par_jour, "%d post(s) en attente" % n))
    return lignes


def stock_himeshi(racine, jour):
    lignes = []
    for lg in sorted(os.listdir(os.path.join(racine, "file"))) if os.path.isdir(os.path.join(racine, "file")) else []:
        dossier = os.path.join(racine, "file", lg)
        verrous = os.path.join(racine, "verrous", lg)
        faits = {x[:-5] for x in os.listdir(verrous) if x.endswith(".json")} if os.path.isdir(verrous) else set()
        dernier = None
        for x in os.listdir(dossier):
            p = os.path.join(dossier, x, "publication.json")
            if not os.path.isfile(p):
                continue
            pub = json.load(open(p, encoding="utf-8"))
            if pub.get("id") in faits:
                continue
            d = datetime.date.fromisoformat(pub["quand"][:10])
            dernier = d if dernier is None or d > dernier else dernier
        jours = (dernier - jour).days if dernier else 0
        lignes.append(("Himeshi", propre(lg), float(jours), "dernière publication programmée : %s" % (dernier or "aucune")))
    return lignes


def main():
    jour = aujourdhui()
    lignes = []
    if os.environ.get("YOKUTAI_DIR"):
        lignes += stock_yokutai(os.environ["YOKUTAI_DIR"])
    if os.environ.get("HIMESHI_DIR"):
        lignes += stock_himeshi(os.environ["HIMESHI_DIR"], jour)
    if not lignes:
        print("::error::aucune file lue (YOKUTAI_DIR et HIMESHI_DIR vides ou illisibles)")
        return 1
    bas = 0
    print("Stock au %s (seuil : %g jours)" % (jour, SEUIL))
    for marque, file_, jours, detail in lignes:
        ok = jours >= SEUIL
        bas += not ok
        print("%s %s %-8s : %4.1f jour(s) — %s" % ("✓" if ok else "✗", marque, file_, jours, detail))
        if not ok:
            print("::error::%s %s : %.1f jour(s) de contenu, sous le seuil de %g : préparer la vague suivante"
                  % (marque, file_, jours, SEUIL))
    resume = os.environ.get("GITHUB_STEP_SUMMARY")
    if resume:
        with open(resume, "a", encoding="utf-8") as f:
            f.write("| Marque | File | Jours | Détail |\n|---|---|---|---|\n")
            for marque, file_, jours, detail in lignes:
                f.write("| %s | %s | %.1f | %s |\n" % (marque, file_, jours, detail))
    return 1 if bas else 0


if __name__ == "__main__":
    sys.exit(main())
