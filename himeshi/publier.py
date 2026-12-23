#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Publieur Instagram Himeshi : publie ce qui est dû dans la file (dépôt privé himeshi-social, extrait dans FILE_DIR).

Pour chaque compte dont le jeton est fourni (IG_TOKEN_HIMESHI_<LANGUE>) :
  · prend les publications de file/<langue>/ dont l'heure (heure de Paris) est passée et qui n'ont pas de verrou ;
  · une solution ne part qu'après sa question, et jamais le même jour qu'elle (heure de Paris) ;
  · avant chaque publication, cherche sur le compte un média déjà en ligne avec la même légende, publié après l'heure
    prévue et non réclamé par un autre verrou : c'est une publication partie lors d'un run interrompu ; on la reprend
    au lieu de la republier ;
  · héberge les fichiers le temps de la publication (Supabase, seau public social-tmp), publie, écrit le verrou
    (verrous/<langue>/<id>.json), poste le premier commentaire, puis retire les fichiers hébergés.

Journal : aucun texte de légende, de commentaire ni d'adresse de fichier n'est imprimé (le dépôt du publieur est public).
Sans réseau ni jeton : --essai liste ce qui partirait, sans rien appeler.

Env : FILE_DIR, IG_TOKEN_HIMESHI_FR|EN|IT|ES, SUPABASE_URL, SUPABASE_SERVICE_KEY, SUPABASE_BUCKET (social-tmp),
      MAX_PAR_COMPTE (5), MAINTENANT (essais : heure de Paris AAAA-MM-JJTHH:MM).
"""
import argparse, datetime, json, os, re, subprocess, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request, uuid
from zoneinfo import ZoneInfo

GRAPH = "https://graph.instagram.com/v21.0"
PARIS = ZoneInfo("Europe/Paris")
LANGUES = ["fr", "en", "it", "es"]
FILE_DIR = os.environ.get("FILE_DIR", "file_himeshi")


class ErreurAPI(Exception):
    pass


def journal(msg):
    print(msg, flush=True)


def resume(e):
    """Erreur montrable dans un journal public : nos messages ErreurAPI, sinon le seul type d'exception."""
    return str(e) if isinstance(e, ErreurAPI) else type(e).__name__


# ── HTTP ──────────────────────────────────────────────────────────────────────────────────────────
def _req(url, data=None, method=None, headers=None, timeout=90):
    body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
    req = urllib.request.Request(url, data=body, method=method or ("POST" if body is not None else "GET"),
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = r.read().decode() or "{}"
            return json.loads(txt) if txt.strip().startswith(("{", "[")) else {}
    except urllib.error.HTTPError as e:
        # journal public : seulement le code HTTP et les codes d'erreur Meta, jamais le corps de la réponse
        champs = ""
        try:
            err = json.loads(e.read().decode(errors="replace")).get("error", {})
            champs = " ".join("%s=%s" % (k, err[k]) for k in ("type", "code", "error_subcode") if k in err)
        except Exception:
            pass
        raise ErreurAPI("HTTP %s %s %s" % (e.code, "instagram" if GRAPH in url else "hebergement", champs))


def ig_get(chemin, token, **params):
    params["access_token"] = token
    return _req("%s/%s?%s" % (GRAPH, chemin, urllib.parse.urlencode(params)))


def ig_post(chemin, token, **data):
    data["access_token"] = token
    return _req("%s/%s" % (GRAPH, chemin), data)


# ── Hébergement temporaire (Supabase) ────────────────────────────────────────────────────────────
def heberger(chemin, mime):
    base = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_KEY"]
    bucket = os.environ.get("SUPABASE_BUCKET", "social-tmp")
    nom = "himeshi/%s/%s%s" % (time.strftime("%Y%m%d"), uuid.uuid4().hex, os.path.splitext(chemin)[1])
    _req("%s/storage/v1/object/%s/%s" % (base, bucket, nom), open(chemin, "rb").read(), "POST",
         {"Authorization": "Bearer " + key, "Content-Type": mime, "x-upsert": "true"}, timeout=300)
    return nom, "%s/storage/v1/object/public/%s/%s" % (base, bucket, nom)


def retirer(noms):
    if not noms:
        return
    base = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_KEY"]
    bucket = os.environ.get("SUPABASE_BUCKET", "social-tmp")
    try:
        _req("%s/storage/v1/object/%s" % (base, bucket), json.dumps({"prefixes": noms}).encode(), "DELETE",
             {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    except Exception as e:  # le seau est purgé par ailleurs ; un échec ici ne doit rien bloquer
        journal("  (fichiers hébergés non retirés : %s)" % resume(e))


# ── Instagram ─────────────────────────────────────────────────────────────────────────────────────
def attendre(cid, token, limite_s):
    debut = time.time()
    while True:
        st = ig_get(cid, token, fields="status_code").get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise ErreurAPI("conteneur %s" % st)
        if time.time() - debut > limite_s:
            raise ErreurAPI("conteneur non prêt après %d s (%s)" % (limite_s, st))
        time.sleep(5)


def normaliser(t):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", t or "")).strip()


def medias_depuis(uid, token, depuis_utc):
    """Tous les médias du compte publiés depuis depuis_utc (pages suivies jusqu'à dépasser cette date)."""
    out, url = [], None
    d = ig_get("%s/media" % uid, token, fields="id,caption,media_type,timestamp", limit=50)
    while True:
        plus_vieux = None
        for m in d.get("data", []):
            ts = datetime.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
            plus_vieux = ts
            if ts >= depuis_utc:
                out.append(m)
        url = (d.get("paging") or {}).get("next")
        if not url or (plus_vieux and plus_vieux < depuis_utc):
            return out
        d = _req(url)


class Ambigu(Exception):
    pass


def reprise(pub, uid, token, reclames, ancien):
    """Verrou « en_vol » : le conteneur (creation_id) a été créé et le verrou poussé avant media_publish.
    Renvoie ("publie", None) si le conteneur est publié (média non identifié : vérification à la main),
    ("a_publier", creation_id) s'il est prêt mais pas publié (on le publie, lui, sans rien recréer),
    ("a_refaire", None) s'il a expiré ou échoué (jamais publié). Tout autre cas : Ambigu (arrêt, vérification)."""
    cid = ancien.get("creation_id")
    if not cid:
        raise Ambigu("verrou en vol sans conteneur")
    try:
        st = ig_get(cid, token, fields="status_code").get("status_code")
    except ErreurAPI as e:
        raise Ambigu("conteneur illisible (%s)" % e)
    if st == "FINISHED":
        return "a_publier", cid
    if st in ("EXPIRED", "ERROR"):
        return "a_refaire", None
    if st != "PUBLISHED":
        raise Ambigu("conteneur dans l'état %s" % st)
    # l'API ne relie pas un conteneur publié à son média : on ne devine pas par la légende
    return "publie", None


def preparer(pub, dossier, uid, token):
    """Héberge les fichiers et crée le conteneur prêt à publier ; renvoie (creation_id, noms hébergés). Rien n'est publié."""
    noms = []
    try:
        if pub["type"] == "reel":
            nom, url = heberger(os.path.join(dossier, pub["fichiers"][0]), "video/mp4")
            noms.append(nom)
            cid = ig_post("%s/media" % uid, token, media_type="REELS", video_url=url, caption=pub["legende"],
                          share_to_feed="true")["id"]
            attendre(cid, token, 900)
        else:
            enfants = []
            for f in pub["fichiers"]:
                nom, url = heberger(os.path.join(dossier, f), "image/jpeg")
                noms.append(nom)
                c = ig_post("%s/media" % uid, token, image_url=url, is_carousel_item="true")["id"]
                attendre(c, token, 180)
                enfants.append(c)
                time.sleep(1)
            cid = ig_post("%s/media" % uid, token, media_type="CAROUSEL", children=",".join(enfants),
                          caption=pub["legende"])["id"]
            attendre(cid, token, 300)
        return cid, noms
    except Exception:
        retirer(noms)
        raise


def empreinte(pub):
    """Empreinte du contenu publié (publication.json + fichiers), gardée dans le verrou."""
    import hashlib
    h = hashlib.sha256()
    for f in ["publication.json"] + list(pub["fichiers"]):
        h.update(f.encode())
        h.update(open(os.path.join(pub["_dossier"], f), "rb").read())
    return h.hexdigest()


def ecrire_verrou(chemin, obj):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    tmp = chemin + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, chemin)


def pousser(message):
    """Commite et pousse les verrous dans le dépôt de la file ; échec = exception (on n'envoie rien sans état durable)."""
    if os.environ.get("SANS_PUSH") == "1":
        return
    g = lambda *a: subprocess.run(["git", "-C", FILE_DIR] + list(a), capture_output=True, text=True)
    g("add", "verrous")
    if g("diff", "--cached", "--quiet").returncode == 0:
        return
    if g("commit", "-q", "-m", message).returncode != 0:
        raise ErreurAPI("commit du verrou impossible")
    for _ in range(5):
        if g("pull", "-q", "--rebase").returncode == 0 and g("push", "-q").returncode == 0:
            return
        time.sleep(5)
    raise ErreurAPI("push du verrou impossible")


# ── File ──────────────────────────────────────────────────────────────────────────────────────────
def charger(lg):
    racine = os.path.join(FILE_DIR, "file", lg)
    pubs = []
    if os.path.isdir(racine):
        for x in sorted(os.listdir(racine)):
            p = os.path.join(racine, x, "publication.json")
            if os.path.isfile(p):
                pub = json.load(open(p, encoding="utf-8"))
                pub["_dossier"] = os.path.join(racine, x)
                pubs.append(pub)
    return sorted(pubs, key=lambda p: (p["quand"], p.get("ordre", 0), p["id"]))


def lire_verrous(lg):
    d = os.path.join(FILE_DIR, "verrous", lg)
    out = {}
    if os.path.isdir(d):
        for x in os.listdir(d):
            if x.endswith(".json"):
                out[x[:-5]] = json.load(open(os.path.join(d, x), encoding="utf-8"))
    return out


def paris(s):
    return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M").replace(tzinfo=PARIS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--essai", action="store_true", help="liste ce qui partirait ; aucun appel réseau")
    ap.add_argument("--langue", choices=LANGUES, help="un seul compte")
    a = ap.parse_args()
    maintenant = paris(os.environ["MAINTENANT"]) if os.environ.get("MAINTENANT") else datetime.datetime.now(PARIS)
    plafond = int(os.environ.get("MAX_PAR_COMPTE", "5"))
    journal("Heure de Paris : %s" % maintenant.strftime("%Y-%m-%d %H:%M"))
    echecs = publies = 0
    for lg in ([a.langue] if a.langue else LANGUES):
        token = (os.environ.get("IG_TOKEN_HIMESHI_" + lg.upper()) or "").strip()
        pubs = charger(lg)
        tous = lire_verrous(lg)
        verrous = {k: v for k, v in tous.items() if v.get("etat") != "en_vol"}
        verrous_en_vol = {k: v for k, v in tous.items() if v.get("etat") == "en_vol"}
        dues = [p for p in pubs if p["id"] not in verrous and paris(p["quand"]) <= maintenant]
        attente = [p for p in pubs if p["id"] not in verrous and paris(p["quand"]) > maintenant]
        for k in verrous_en_vol:
            journal("  %s : envoi interrompu, issue à établir avant tout nouvel envoi" % k)
        journal("[%s] %d en file, %d publiée(s), %d due(s), %d à venir%s" % (
            lg, len(pubs), len(verrous), len(dues), len(attente), "" if token or a.essai else " — pas de jeton : compte ignoré"))
        if not dues or (not token and not a.essai):
            continue
        uid = None
        reclames = {v.get("media_id") for v in verrous.values()}
        n = 0
        for pub in dues:
            if n >= plafond:
                journal("  plafond de %d publications atteint pour ce run" % plafond)
                break
            if pub.get("apres"):
                q = verrous.get(pub["apres"])
                if not q:
                    journal("  %s : attend sa question (%s)" % (pub["id"], pub["apres"]))
                    continue
                jour_q = datetime.datetime.fromisoformat(q["publie_le"]).astimezone(PARIS).date()
                if jour_q >= maintenant.date():
                    journal("  %s : question publiée aujourd'hui ; solution demain" % pub["id"])
                    continue
                prevu = paris(pub["quand"])
                if prevu.date() <= jour_q and maintenant.time() < prevu.time():
                    # solution retenue (sa question est partie en retard) : elle attend son heure prévue, ici le lendemain
                    # de la question, au lieu de partir au premier passage de la nuit (Arnaud 23/12/2026)
                    journal("  %s : solution retenue ; part à %s" % (pub["id"], prevu.strftime("%H:%M")))
                    continue
            if a.essai:
                journal("  partirait : %s (%s, %d fichier(s))" % (pub["id"], pub["type"], len(pub["fichiers"])))
                n += 1
                continue
            try:
                if uid is None:
                    me = ig_get("me", token, fields="user_id,username")
                    uid = str(me.get("user_id") or me.get("id"))
                    journal("  compte : @%s" % me.get("username"))
                chemin = os.path.join(FILE_DIR, "verrous", lg, pub["id"] + ".json")
                verrou = {"id": pub["id"], "langue": lg, "type": pub["type"], "quand": pub["quand"],
                          "run": os.environ.get("GITHUB_RUN_ID", "local")}
                ancien = verrous_en_vol.get(pub["id"])
                cid = noms = None
                if ancien:
                    issue, val = reprise(pub, uid, token, reclames, ancien)
                    if issue == "publie":
                        # heure réelle inconnue : on prend l'heure du constat (prudent pour la solution du lendemain)
                        verrou.update(media_id=None, publie_le=datetime.datetime.now(datetime.timezone.utc).isoformat(), commentaire="inconnu",
                                      repris=True, a_verifier=True, creation_id=ancien["creation_id"],
                                      empreinte=ancien.get("empreinte"))
                        ecrire_verrou(chemin, verrou)
                        pousser("Verrou repris : %s" % pub["id"])
                        verrous[pub["id"]] = verrou
                        journal("  ↺ %s : publié lors d'un envoi interrompu ; premier commentaire à poster à la main" % pub["id"])
                        continue
                    if issue == "a_publier":
                        cid, noms = val, []
                        journal("  %s : conteneur prêt d'un envoi interrompu ; publication de ce conteneur" % pub["id"])
                    else:
                        journal("  %s : envoi précédent jamais publié (conteneur expiré) ; nouvel envoi" % pub["id"])
                emp = ancien.get("empreinte") if ancien else empreinte(pub)   # contenu lu avant toute synchronisation
                if cid is None:
                    emp = empreinte(pub)
                    cid, noms = preparer(pub, pub["_dossier"], uid, token)
                    # ⛔ état durable AVANT media_publish, avec le conteneur : le run suivant saura s'il est parti
                    ecrire_verrou(chemin, dict(verrou, etat="en_vol", creation_id=cid, empreinte=emp,
                                               envoi_le=datetime.datetime.now(datetime.timezone.utc).isoformat()))
                    try:
                        pousser("En vol : %s" % pub["id"])
                    except Exception:
                        retirer(noms)
                        raise
                mid = ig_post("%s/media_publish" % uid, token, creation_id=cid)["id"]
                verrou.update(creation_id=cid, empreinte=emp)   # légende et commentaire : ceux chargés en mémoire
                verrou.update(media_id=mid, publie_le=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                              commentaire="a_poster")
                ecrire_verrou(chemin, verrou)          # d'abord le verrou : plus rien ne doit republier
                pousser("Publié : %s" % pub["id"])
                verrous[pub["id"]] = verrou
                reclames.add(mid)
                if pub.get("commentaire"):
                    try:
                        ig_post("%s/comments" % mid, token, message=pub["commentaire"])
                        verrou["commentaire"] = "poste"
                    except Exception as e:
                        verrou["commentaire"] = "echec"
                        journal("  ! %s : premier commentaire non posté (%s)" % (pub["id"], resume(e)))
                    ecrire_verrou(chemin, verrou)
                    pousser("Commentaire : %s" % pub["id"])
                retirer(noms)
                publies += 1
                n += 1
                journal("  ✓ %s publié (%s)%s" % (pub["id"], pub["type"], " — à épingler à la main" if pub.get("epingle") else ""))
            except Ambigu as e:
                echecs += 1
                journal("  ✗ %s : envoi interrompu, issue incertaine (%s) ; vérifier le compte à la main, puis écrire le verrou" % (pub["id"], e))
                break
            except Exception as e:
                echecs += 1
                journal("  ✗ %s : %s" % (pub["id"], resume(e)))
                break   # on n'enchaîne pas sur un compte en erreur (jeton, limite) ; le run suivant reprendra
    journal("Bilan : %d publication(s), %d échec(s)." % (publies, echecs))
    if os.environ.get("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write("publies=%d\nechecs=%d\n" % (publies, echecs))
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
