# Avancement des specs

Mis à jour le 31/12/2026. L'avancement vient des `✅` posés sur les titres des specs.

**Ordre validé le 31/12/2026.**

## Ordre et raisons

| Ordre | Spec | Items faits | Pourquoi à cette place |
|---|---|---|---|
| 1 | [20 : `version_option` et `--time`](20-version-option-and-timer-defects.md) | 1 / 2 | Un seul item restant, indépendant des autres specs. |
| 2 | [18 : montée des dépendances](18-dependency-upgrade-click-extra-10.md) | 0 / 6 | Rend click-extra 10 installable, ce que la spec 19 demande pour ses tests. |
| 3 | [19 : erreurs de fichiers de configuration](19-config-file-errors.md) | 0 / 7 | Doit donner le même résultat sur les deux lignes de click-extra, donc après la 18. Couvre aussi le JSONC que la 18 ajoute. |
| 4 | [09 : chargement paresseux](09-lazy-command-loading.md) | 1 / 9 | Fonctionnalité nouvelle, après les défauts. Modifie comme la 19 la lecture de configuration (`CustomConfigOption`). |
| 5 | [10 : configuration chiffrée interactive](10-interactive-encrypted-configuration.md) | 0 / 12 | Ordre convenu le 02/11/2026. Aucune dépendance technique avec la 09 n'a été relevée. |
| 6 | [17 : initialisation du logging](17-logging-init-at-runtime.md) (brouillon) | 0 / 3 | Écrit dans la spec : après 09 et 10, qui modifient les mêmes classes de groupe, pour rejouer la suite d'intégration une seule fois. |

## Non planifiées

Specs 02 à 08 : idées plus anciennes. La spec 19 renvoie à la spec 03 pour les clés inconnues et les types de valeur.

## Tenue à jour

Mettre ce fichier à jour dans le même commit que chaque item terminé, et quand une spec est créée, archivée ou changée de
place. Chaque position a une raison écrite.
