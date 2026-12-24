# shizuku-social

Publication automatique des comptes Instagram de Shizuku Editions. Dépôt public : il ne contient que le code.
Les contenus (images, vidéos, légendes) restent dans des dépôts privés et n'apparaissent pas dans les journaux.

| Workflow | Rôle | Réveils |
|---|---|---|
| `himeshi.yml` | comptes Himeshi (fr, en, it, es) : publie ce qui est dû dans la file `himeshi-social` | toutes les 30 min |
| `yokutai_daily.yml` | Yokutai : carrousels question et solution du jour | 4 par jour, si `YOKUTAI_ACTIF = oui` |
| `yokutai_reel.yml` | Yokutai : Reel du jour | 4 par jour, si `YOKUTAI_ACTIF = oui` |
| `yokutai_essai.yml` | Yokutai : répétition sans publier (extraction, prochaines publications, QA, jeton) | à la demande |
| `himeshi_verifier.yml` | Himeshi : vérifie jetons, file et dépôt temporaire, sans publier | à la demande |
| `jetons.yml` | renouvelle les jetons Instagram de tous les comptes et réécrit les secrets ; contrôle leur âge | le 2 et le 16 du mois |

## Secrets

| Secret | Contenu |
|---|---|
| `HIMESHI_CONTENU` | jeton GitHub à grain fin, lecture et écriture du contenu de `himeshi-social` |
| `YOKUTAI_CONTENU` | jeton GitHub à grain fin sur le dépôt Yokutai : contenu en lecture et écriture, secrets en lecture et écriture (copie de `IG_TOKEN`) |
| `SECRETS_SOCIAL` | jeton GitHub à grain fin sur ce dépôt : secrets en lecture et écriture (renouvellement des jetons Instagram) |
| `IG_TOKEN_HIMESHI_FR`, `_EN`, `_IT`, `_ES` | jeton Instagram longue durée de chaque compte Himeshi (60 jours) |
| `IG_TOKEN` | jeton Instagram longue durée du compte Yokutai |
| `SUPABASE_SERVICE_KEY` | hébergement temporaire des fichiers le temps de la publication (seau `social-tmp`) |

Variables : `YOKUTAI_DEPOT` (dépôt du contenu Yokutai), `YOKUTAI_ACTIF` (`oui` une fois la bascule faite).

## Garanties

- Une publication ne part qu'une fois : verrou recommité dans le dépôt du contenu ; avant de publier, le publieur
  Himeshi cherche sur le compte un média de même légende publié après l'heure prévue (run interrompu) et le reprend.
- Une solution ne part qu'après sa question, et jamais le même jour (heure de Paris).
- L'API n'épingle pas : les publications d'accueil marquées « à épingler » s'épinglent à la main dans l'application.

## Jetons Instagram

Un jeton longue durée vit 60 jours. `jetons.yml` le rafraîchit le 2 et le 16 du mois : l'ancien doit ouvrir le bon
profil, le nouveau doit ouvrir le profil et le quota de publication avant d'être écrit. L'ancien reste accepté après
un rafraîchissement : un échec ne coupe pas la publication, il fait échouer le run (courriel de GitHub). Un secret
de plus de 40 jours fait aussi échouer le run : il reste alors 20 jours pour réagir. Un jeton expiré ne se
rafraîchit plus : le régénérer dans le tableau de bord Meta (app « Yokutai RS ») et le poser par `gh secret set`.

## Stock de contenus

La fin de chaque file est connue (dernière date de la vague poussée) : une tâche planifiée est posée 7 jours avant, pour préparer et faire valider la vague suivante (Arnaud 22/12/2026). `stock.yml`, lancé à la main, compte ce qui reste : Yokutai par famille (question, solution, Reel ; règles de `next_post.py`), Himeshi par langue (dernière publication programmée sans verrou) ; il échoue sous 7 jours.

## Bascule de Yokutai

Faite le 22/12/2026 (étapes 1 à 3) ; procédure gardée pour mémoire.

1. Première copie de `IG_TOKEN` : `social/ig_token_renouveler.py` du dépôt Yokutai (sur le Mac) renouvelle le jeton
   et l'écrit dans les deux dépôts. Ensuite `jetons.yml` prend le relais.
2. `yokutai_essai.yml` : extraction, prochaines publications, QA et jeton, sans publier.
3. Le même jour : retirer les réveils planifiés de `publish_daily.yml` et `publish_reel.yml` dans le dépôt Yokutai
   (le lancement manuel y reste), puis `YOKUTAI_ACTIF = oui` ici. Jamais les deux actifs en même temps.
4. Surveiller la première journée (carrousels et Reel).

## Commentaires Himeshi

`himeshi/commentaires.py`, workflow `himeshi_commentaires.yml` : relevé en lecture seule chaque matin (commentaires des 60 derniers
jours), rangé dans la file privée (`commentaires/<langue>.json`). Aucune réponse automatique : une réponse part une par une,
lancée à la main, et seulement si son texte exact a été approuvé dans la file privée (`reponses/<langue>/<id>.json`,
empreinte du commentaire et du texte). Un verrou poussé avant l'envoi empêche un double envoi. Le journal public ne montre
que des nombres.
