"""Renouvelle et contrôle les jetons Instagram longue durée des comptes de la maison.

Un jeton longue durée vit 60 jours ; Instagram le prolonge de 60 jours à chaque rafraîchissement
(il doit avoir au moins 24 h). L'ancien jeton reste accepté après le rafraîchissement (mesuré sur
Yokutai les 13/10 et 11/12/2026) : un échec d'écriture du secret ne coupe donc pas la publication.

    python3 jetons/renouveler.py --mode renouveler [--comptes himeshi_fr,yokutai]
    python3 jetons/renouveler.py --mode verifier

Pour chaque compte : l'ancien jeton doit ouvrir le bon profil ; en mode renouveler, le nouveau doit
ouvrir le bon profil ET le quota de publication avant d'être écrit dans le(s) secret(s). Le journal
étant public, il ne porte que des noms de compte, des nombres et des codes : jamais un jeton.
Code de sortie 1 si un compte a échoué ou si un secret a plus de AGE_MAX jours.
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://graph.instagram.com"
VERSION = "v21.0"
DEPOT = os.environ.get("GITHUB_REPOSITORY", "Shizuku-Editions/shizuku-social")
RENOUVELES = []      # renouvellements réussis, écrits dans --bilan (sans jeton)
AGE_MAX = 40          # jours : au-delà, deux renouvellements ont manqué ; il en reste 20 avant l'arrêt

# compte -> (secret, nom d'utilisateur attendu, dépôts dont le secret est réécrit, variable du jeton GitHub)
COMPTES = {
    "himeshi_fr": ("IG_TOKEN_HIMESHI_FR", "himeshi.fr", [(DEPOT, "GH_SOCIAL")]),
    "himeshi_en": ("IG_TOKEN_HIMESHI_EN", "himeshi.en", [(DEPOT, "GH_SOCIAL")]),
    "himeshi_it": ("IG_TOKEN_HIMESHI_IT", "himeshi.it", [(DEPOT, "GH_SOCIAL")]),
    "himeshi_es": ("IG_TOKEN_HIMESHI_ES", "himeshi.es", [(DEPOT, "GH_SOCIAL")]),
    # Yokutai : le dépôt du contenu garde aussi une copie (rapport quotidien, corrections à la main).
    "yokutai": ("IG_TOKEN", "yokutai.editions",
                [(DEPOT, "GH_SOCIAL"), (os.environ.get("YOKUTAI_DEPOT", ""), "GH_YOKUTAI")]),
}


def masquer(valeur):
    if valeur:
        print("::add-mask::" + valeur, flush=True)


def appel(chemin, params, essais=3):
    """GET sur l'API Instagram ; rend (code HTTP, corps JSON ou {})."""
    url = "%s/%s?%s" % (API, chemin, urllib.parse.urlencode(params))
    for i in range(essais):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                corps = json.loads(e.read() or b"{}")
            except ValueError:
                corps = {}
            if e.code < 500 or i == essais - 1:
                return e.code, corps
        except (urllib.error.URLError, TimeoutError, ValueError):
            if i == essais - 1:
                return 0, {}
        time.sleep(5 * (i + 1))
    return 0, {}


def controler(jeton, attendu):
    """Le jeton ouvre-t-il le bon profil et le quota de publication ? Rend (ok, motif)."""
    code, me = appel("%s/me" % VERSION, {"fields": "user_id,username,account_type", "access_token": jeton})
    if code != 200:
        return False, "profil HTTP %s" % code
    if me.get("username") != attendu:
        return False, "jeton d'un autre compte"
    code, _ = appel("%s/%s/content_publishing_limit" % (VERSION, me.get("user_id")),
                    {"fields": "quota_usage", "access_token": jeton})
    if code != 200:
        return False, "quota de publication HTTP %s" % code
    return True, "profil et publication ouverts (%s)" % me.get("account_type")


def ecrire_secret(nom, valeur, depot, var_jeton):
    jeton_gh = os.environ.get(var_jeton, "")
    if not depot or not jeton_gh:
        return False, "accès GitHub absent (%s)" % var_jeton
    env = dict(os.environ, GH_TOKEN=jeton_gh)
    for i in range(3):
        r = subprocess.run(["gh", "secret", "set", nom, "-R", depot], input=valeur.encode(),
                           capture_output=True, env=env)
        if r.returncode == 0:
            return True, "écrit"
        time.sleep(10)
    # Le message d'erreur de gh ne contient pas la valeur ; on n'en garde que le début.
    return False, "gh secret set : %s" % r.stderr.decode(errors="replace").strip()[:120]


def absent(compte, nom):
    """Un secret manquant est un échec, sauf IG_TOKEN tant que Yokutai n'a pas basculé ici."""
    if compte == "yokutai" and os.environ.get("YOKUTAI_ACTIF") != "oui":
        return None, "secret %s absent (Yokutai pas encore basculé)" % nom
    return False, "secret %s absent" % nom


def renouveler(compte):
    nom, attendu, cibles = COMPTES[compte]
    ancien = os.environ.get(nom, "")
    if not ancien:
        return absent(compte, nom)
    ok, motif = controler(ancien, attendu)
    if not ok:
        return False, "ancien jeton refusé (%s) : le régénérer dans le tableau de bord Meta" % motif
    code, r = appel("refresh_access_token", {"grant_type": "ig_refresh_token", "access_token": ancien})
    nouveau = r.get("access_token") or ""
    masquer(nouveau)
    if code != 200 or not nouveau:
        return False, "rafraîchissement refusé (HTTP %s) ; l'ancien jeton reste en place" % code
    ok, motif = controler(nouveau, attendu)
    if not ok:
        return False, "nouveau jeton refusé (%s) ; l'ancien reste en place" % motif
    ei = r.get("expires_in")
    jours = ei // 86400 if isinstance(ei, int) and not isinstance(ei, bool) else None
    # Même si Instagram rend le même jeton, on le réécrit : la date du secret sert de compte à rebours.
    bilans, tout_ok = [], True
    for depot, var in cibles:
        ok, motif = ecrire_secret(nom, nouveau, depot, var)
        bilans.append("%s : %s" % (depot or "dépôt non configuré", motif))
        tout_ok = tout_ok and ok
    duree = "valable %s j" % jours if jours else "durée non renvoyée"
    if tout_ok:
        RENOUVELES.append({"compte": compte, "secret": nom,
                           "rafraichi_le": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                           "expires_in_s": ei if isinstance(ei, int) else None,
                           "jeton_identique": nouveau == ancien})
    return tout_ok, "renouvelé%s, %s ; %s" % (" (même jeton)" if nouveau == ancien else "", duree,
                                              " ; ".join(bilans))


def ages():
    """Âge en jours de chaque secret de jeton Instagram de ce dépôt (date de dernière écriture)."""
    env = dict(os.environ, GH_TOKEN=os.environ.get("GH_SOCIAL", "") or os.environ.get("GITHUB_TOKEN", ""))
    r = subprocess.run(["gh", "api", "repos/%s/actions/secrets" % DEPOT, "--paginate",
                        "-q", ".secrets[] | [.name, .updated_at] | @tsv"], capture_output=True, env=env)
    if r.returncode != 0:
        return None
    maintenant = dt.datetime.now(dt.timezone.utc)
    out = {}
    for ligne in r.stdout.decode().splitlines():
        nom, quand = ligne.split("\t")
        if nom.startswith("IG_TOKEN"):
            q = dt.datetime.fromisoformat(quand.replace("Z", "+00:00"))
            out[nom] = (maintenant - q).days
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["renouveler", "verifier"], required=True)
    ap.add_argument("--comptes", default="", help="liste séparée par des virgules (défaut : tous)")
    ap.add_argument("--bilan", default="", help="fichier JSON des renouvellements réussis (sans jeton)")
    a = ap.parse_args()
    choisis = [c.strip() for c in a.comptes.split(",") if c.strip()] or list(COMPTES)
    inconnus = [c for c in choisis if c not in COMPTES]
    if inconnus:
        print("::error::comptes inconnus : %s" % ", ".join(inconnus))
        return 1
    echec = False
    for compte in choisis:
        nom, attendu, _ = COMPTES[compte]
        if a.mode == "verifier":
            jeton = os.environ.get(nom, "")
            if not jeton:
                ok, motif = absent(compte, nom)
            else:
                ok, motif = controler(jeton, attendu)
        else:
            ok, motif = renouveler(compte)
        marque = {True: "✓", False: "✗", None: "–"}[ok]
        print("%s @%s : %s" % (marque, attendu, motif))
        if ok is False:
            echec = True
            print("::error::@%s : %s" % (attendu, motif))
    if a.bilan:
        with open(a.bilan, "w") as f:
            json.dump(RENOUVELES, f, ensure_ascii=False, indent=1)
    ag = ages()
    if ag is None:
        print("::warning::âge des secrets illisible (accès GitHub)")
    else:
        for nom in sorted(ag):
            print("   %s : écrit il y a %d j" % (nom, ag[nom]))
            if ag[nom] > AGE_MAX:
                echec = True
                print("::error::%s n'a pas été renouvelé depuis %d j (expiration à 60 j)" % (nom, ag[nom]))
    return 1 if echec else 0


if __name__ == "__main__":
    sys.exit(main())
