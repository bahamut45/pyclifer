# Spec 19 : erreurs sur les fichiers de configuration

**Statut : prête à implémenter.** Décisions prises le 31/12/2026.

## Problème

Un fichier de configuration que pyclifer ne peut pas exploiter provoque soit une traceback, soit
rien du tout : la commande s'exécute sans la configuration et rend le code 0.

C'est contraire à deux principes du projet : une erreur explicite et actionnable, jamais une
exception interne ; une sortie JSON ou YAML valide même en cas d'échec.

Le problème ne vient pas de la montée de dépendances (spec 18). La fragilité vient de click-extra,
et la fusion système + utilisateur (0.9.0) l'élargit : pyclifer lit tous les fichiers, là où
click-extra s'arrête au premier valide.

## Mesures

31/12/2026, Linux, Python 3.13, un processus par cas, application avec `add_config_option=True`,
click-extra 9.5.1 et 10.6.1.

### Découverte par défaut : un bon `a.toml`, un fichier abîmé à côté

| Fichier abîmé | 9.5.1 | 10.6.1 |
|---|---|---|
| vide | ignoré | ignoré |
| TOML ou YAML mal écrit | ignoré sans message | ignoré sans message |
| racine JSON en liste, racine YAML en chaîne | ignoré sans message | ignoré sans message |
| section `probe.hello` qui est une chaîne | la bonne valeur est perdue, sans message | idem |
| `probe` qui est une liste | la bonne valeur est perdue, sans message | idem |
| sans droit de lecture | traceback, code 1 | ignoré sans message |
| dossier nommé `z.toml` | ignoré | ignoré |
| latin-1 | traceback, code 1 | ignoré sans message |

Un fichier binaire `._a.toml` (métadonnées macOS) est lu lui aussi : traceback en 9.5.1.

### Fichier abîmé seul, avec `-o json`

| Fichier | Découverte | `--config` |
|---|---|---|
| TOML mal écrit | code 0, silencieux | code 2, stdout vide |
| latin-1 | 9.5.1 : traceback, stdout vide. 10.6.1 : code 0, silencieux | 9.5.1 : traceback. 10.6.1 : code 2, `No configuration file found.`, stdout vide |
| section qui est une chaîne | code 0, silencieux | code 0, silencieux |
| clé inconnue, nom d'application erroné | code 0, silencieux | code 0, silencieux |

`--config` a été passé avant `-o json`. L'ordre inverse n'est pas mesuré.

## Pourquoi les tests ne l'ont pas vu

La couverture à 100 % montre que les lignes sont exécutées, pas que de mauvaises entrées leur ont
été données. Les tests de `CustomConfigOption` couvrent le fichier vide
(`test_blank_files_are_ignored`), pas les autres cas ci-dessus.

## Décisions

### D1 : erreur ou avertissement, au choix du développeur

**Décidé :** le développeur choisit, par un champ de `GroupConfig` (nom proposé : `config_errors`).

| Valeur | Effet sur un fichier découvert inexploitable | Pour quel outil |
|---|---|---|
| `"error"` | la commande s'arrête et nomme le fichier | une configuration partielle est dangereuse |
| `"warn"` | avertissement sur stderr, le fichier est écarté | la configuration est un confort |

- Un fichier passé à `--config` arrête toujours la commande : l'utilisateur l'a désigné.
- Aucune valeur ne permet de l'ignorer en silence.
- Une autre valeur est refusée avec un message qui donne les valeurs attendues.

**Décidé, la valeur par défaut est `"error"`.** Changement cassant : une application qui tourne
aujourd'hui malgré un fichier abîmé s'arrêtera ; le développeur peut revenir à `"warn"`.

### D2 : quels fichiers du dossier comptent

**Décidé :** la découverte ignore les fichiers cachés (nom commençant par `.`), sans message, quel
que soit le réglage de D1. Un fichier caché désigné par `--config` reste lu.

Tous les autres fichiers qui correspondent au motif (`toml, yaml, yml, json, ini, xml, plist,
sqlite, sqlite3, conf`, et `jsonc` en 10.x) sont traités comme de la configuration et suivent D1,
y compris un `*.conf` destiné à un autre outil.

Changement de comportement : un fichier caché valide, lu aujourd'hui, ne le sera plus.

### D3 : un motif `--config` qui désigne plusieurs fichiers (décidé)

Aujourd'hui seul le premier, par ordre alphabétique, est appliqué : les autres sont ignorés sans message. Mesuré le
31/12/2026 avec deux fichiers, en 9.5.1 et 10.6.1 ; même chose pour un dossier en 10.6.1. click-extra lit un `--config`
explicite par `_read_explicit_conf`, pas par la fusion de `CustomConfigOption`.

**Décidé :** les fusionner comme la découverte (listes concaténées, le dernier l'emporte). Faisabilité **non testée**.
Comparaison avec d'autres frameworks non faite.

## Hors périmètre

- Clés inconnues et valeurs du mauvais type : voir la spec 03 (validation de schéma). Exception : la
  valeur unique donnée à une option multiple (item 4).
- Section d'un autre nom d'application : un fichier partagé entre outils est légitime.

## Contraintes de conception (lecture du code, non testées)

- En 9.5.1, `UnicodeDecodeError` sort du générateur `search_and_read_file` : on ne peut pas sauter
  le fichier fautif et reprendre, et l'exception ne porte pas son nom.
- En 10.6.1, le fichier illisible est écarté en amont : pyclifer doit le détecter pour le signaler.
- Le code concerné est `CustomConfigOption` (`core/classes.py`).
- Les deux lignes de click-extra doivent donner le même résultat (voir spec 18).

---

## Items

Un item = une branche, test en échec d'abord, un commit, docs à jour.

## Item 1 : matrice de fichiers abîmés

- `tests/integration/` : les cas des tableaux ci-dessus, chacun dans un vrai processus, en
  découverte et avec `--config`, en `table` et en `json`.
- Règle vérifiée pour tous, avec `"error"` comme avec `"warn"` : jamais de traceback, un message
  qui contient le chemin du fichier.
- Les tests échouent tant que les items suivants ne sont pas faits : les livrer avec eux.

## Item 2 : fichier illisible

Encodage et droits de lecture. Le message nomme le fichier et la cause, par exemple « not valid
UTF-8 ».

## Item 3 : fichier mal écrit

Syntaxe invalide, racine qui n'est pas une table.

## Item 4 : section de la mauvaise forme

Une section de l'application ou d'une commande qui n'est pas une table. Le message nomme la clé et
la forme attendue.

Une valeur unique donnée à une option multiple suit la même règle :

| Cas | 9.5.1 | 10.6.1 |
|---|---|---|
| TOML `tag = "solo"` | refusé | refusé |
| XML avec un seul `<tag>` | refusé | lu |
| liste dans un INI | refusée | lue |

Le message actuel, `Invalid value for '--tag': Value must be an iterable.`, accuse une option que
l'utilisateur n'a pas tapée et ne nomme ni le fichier ni la forme attendue. Message visé : le chemin
du fichier, la clé, et « attend une liste ». La valeur n'est pas convertie. YAML, JSON et `nargs`
ne sont pas mesurés.

## Item 5 : sortie structurée

Avec `-o json` ou `-o yaml`, stdout reste un document valide pour chacune de ces erreurs. Vérifier
aussi que `--help` et `--version` restent utilisables avec un fichier abîmé.

Même règle pour un `--config` introuvable, dossier ou invalide : mesuré le 31/12/2026, `-o json` laisse alors stdout
vide.

## Item 6 : fichiers cachés

Test en échec : un `.local.toml` valide et un `._a.toml` binaire dans le dossier de configuration ne
sont ni appliqués ni signalés ; le même `.local.toml` passé à `--config` est lu.

## Item 7 : `--config` sur plusieurs fichiers (D3)

Test en échec : `a.toml` et `b.toml` désignés par un motif, les deux sont appliqués. Vérifier aussi le dossier en
10.6.1, et retirer de `docs/configuration.md` la phrase qui décrit le premier fichier seul.

## Item 8 : documentation

`docs/configuration.md` : quels fichiers sont lus, ce qui arrête la commande, ce qui est ignoré.
`docs/api/classes.md` : le champ de `GroupConfig`. Signaler les deux changements de comportement
dans la note de version.
