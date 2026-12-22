# shizuku-social

Publication automatique des comptes Instagram de Shizuku Editions. Dépôt public : il ne contient que le code.
Les contenus (images, vidéos, légendes) restent dans des dépôts privés et n'apparaissent pas dans les journaux.

| Workflow | Rôle | Réveils |
|---|---|---|
| `himeshi.yml` | comptes Himeshi (fr, en, it, es) : publie ce qui est dû dans la file `himeshi-social` | toutes les 30 min |
| `yokutai_daily.yml` | Yokutai : carrousels question et solution du jour | 4 par jour, si `YOKUTAI_ACTIF = oui` |
| `yokutai_reel.yml` | Yokutai : Reel du jour | 4 par jour, si `YOKUTAI_ACTIF = oui` |
| `yokutai_essai.yml` | Yokutai : répétition sans publier (extraction, prochaines publications, QA, jeton) | à la demande |

## Secrets

| Secret | Contenu |
|---|---|
| `HIMESHI_CONTENU` | jeton GitHub à grain fin, lecture et écriture du contenu de `himeshi-social` |
| `YOKUTAI_CONTENU` | jeton GitHub à grain fin, lecture et écriture du contenu du dépôt Yokutai |
| `IG_TOKEN_HIMESHI_FR`, `_EN`, `_IT`, `_ES` | jeton Instagram longue durée de chaque compte Himeshi (60 jours) |
| `IG_TOKEN` | jeton Instagram longue durée du compte Yokutai |
| `SUPABASE_SERVICE_KEY` | hébergement temporaire des fichiers le temps de la publication (seau `social-tmp`) |

Variables : `YOKUTAI_DEPOT` (dépôt du contenu Yokutai), `YOKUTAI_ACTIF` (`oui` une fois la bascule faite).

## Garanties

- Une publication ne part qu'une fois : verrou recommité dans le dépôt du contenu ; avant de publier, le publieur
  Himeshi cherche sur le compte un média de même légende publié après l'heure prévue (run interrompu) et le reprend.
- Une solution ne part qu'après sa question, et jamais le même jour (heure de Paris).
- L'API n'épingle pas : les publications d'accueil marquées « à épingler » s'épinglent à la main dans l'application.
