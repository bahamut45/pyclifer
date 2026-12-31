# Spec 18 : montée des dépendances et ouverture à click-extra 10

**Statut : prête à implémenter.** La plage de click-extra et les décisions D1 à D3 sont prises.

## Objectif

Monter les dépendances sans régression et accepter click-extra 10, **en gardant Python 3.10**.

`click-extra>=9.5.1,<11.0.0` : Python 3.10 installe 9.5.1, Python 3.11 et suivants installent 10.6.1.
click-extra 10 exige Python 3.11 ; suivre l'amont aurait retiré 3.10 (dont Ubuntu 22.04). Aucune
Debian ne livre 3.10 : bookworm (3.11) et trixie (3.13) reçoivent la 10.

Sujets liés, traités à part :

- fichiers de configuration illisibles ou mal écrits : spec 19 ;
- `version_option` sur une commande et `--time` imbriqué : spec 20.

## Mesures

31/12/2026, Linux, copies de `main` hors du dépôt, sans modification du code.

| Résolution | Python | click-extra | Résultat |
|---|---|---|---|
| plage `>=9.5.1,<11`, `uv lock --upgrade` | 3.10 | 9.5.1 | 1727 passent, 2 ignorés (fonctions de Python 3.11) |
| plage `>=9.5.1,<11`, `uv lock --upgrade` | 3.13 | 10.6.1 | 1729 passent |
| 10.6.1 seul | 3.11, 3.12, 3.13, 3.14 | 10.6.1 | 1729 passent |
| 10.6.1 seul, conteneur `debian:bookworm` | 3.11.2 | 10.6.1 | 1729 passent |
| `uv.lock` actuel | 3.13 | 9.5.1 | 1729 passent |

La suite verte ne suffit pas : **aucun des écarts ci-dessous ne la fait échouer.**

## Écarts de comportement entre les deux lignes

| Cas | 9.5.1 (Python 3.10) | 10.6.1 (Python 3.11+) | Traité par |
|---|---|---|---|
| commande avec `version_option` | plante | fonctionne | spec 20 |
| fichier de config illisible (encodage, droits) | plante | ignoré sans message | spec 19 |
| XML avec un seul élément pour une option multiple | `Value must be an iterable.` | liste d'un élément | D3, documenté |
| liste dans un fichier INI (`tag = ["a", "b"]`) | `Value must be an iterable.` | lue | D3, documenté |
| `*.jsonc` dans le dossier de config | ignoré, sauf avec `json-with-comments` | chargé | D1 |
| `-o json` avec `é`, `PYTHONIOENCODING=ascii`, aide plain | échec | réussit | D2 |
| idem avec l'aide Rich (défaut) | échec | échec | D2 |
| couleur du nom de commande dans l'aide plain | blanc vif | couleur du terminal | note de version |
| `--config <dossier>` contenant des fichiers | refusé | lu, premier fichier seul | documenté |
| `{env_info}` dans le message de `version_option` | affiche un dictionnaire | `AttributeError` | note de version |

Les autres cas mesurés (`--version`, `-o yaml`, TOML, YAML, JSON, XML en liste, `--config` absent,
invalide ou dossier vide) sont fonctionnellement identiques.

`CustomConfigOption` garde sa propre fusion : les listes restent concaténées avec les deux lignes,
alors que la cascade de click-extra 10 retient le fichier le plus local.

## Décisions

### D1 : JSONC sur les deux lignes (décidé)

click-extra 9.5.1 lit JSONC quand le paquet `json-with-comments` est installé (extra `jsonc`) ; la
10 l'intègre. Mesuré en 3.10 avec `json-with-comments` 1.3.0, en découverte et avec `--config` :
commentaires, virgules finales, `//` dans une chaîne et fichier invalide donnent les mêmes résultats
qu'en 10.6.1. La suite passe (1727, 2 ignorés), sans modification du code.

**Décidé :** déclarer `json-with-comments>=1.2.10` (MIT), sans marqueur de version de Python, pour
couvrir aussi un utilisateur en 3.11+ resté sur la 9.x. La 10 ne l'utilise pas. Le plancher 1.2.10
n'est **pas testé**.

### D2 : encodage de la sortie

**Décidé :** un paramètre d'application règle le comportement (nom proposé :
`GroupConfig.force_utf8_output`), identique en aide Rich et plain, sur les deux lignes.

**Décidé, l'ordre de priorité et la valeur par défaut**, du plus fort au plus faible :

1. l'utilisateur : `PYTHONIOENCODING`, s'il est défini, est respecté ;
2. le développeur : `False` respecte l'environnement, `True` bascule en UTF-8 un flux qui ne le
   parle pas ;
3. le défaut de pyclifer : `True`.

Conséquence : les seuls échecs mesurés (`PYTHONIOENCODING=ascii` ou `latin-1`) restent des échecs,
par choix de l'utilisateur, avec le message actuel et une sortie JSON valide. La bascule sert une
locale non UTF-8 ou Windows, **non testés**. En 3.10, cron sans locale, `LANG=C` et `LC_ALL=POSIX`
fonctionnent déjà.

click-extra 10 force l'UTF-8 en aide plain, y compris contre `PYTHONIOENCODING` : pyclifer doit
rétablir l'encodage d'origine. Mesuré comme faisable en surchargeant `make_context` ; la forme
définitive n'est pas écrite. `force_unicode_output` n'existe pas en 9.5.1.

### D3 : XML à élément unique et liste INI en 3.10

**Décidé :** pas de correction, les écarts sont documentés. Une parade a été essayée et fonctionne,
mais elle surcharge une méthode privée de click-extra pour des cas rares, que l'utilisateur résout en
écrivant son fichier en TOML. Le message d'erreur est traité par la spec 19.

## Versions

| Paquet | Verrouillé | Contrainte actuelle | Contrainte proposée |
|---|---|---|---|
| click-extra | 9.5.1 | `>=9.5.1,<10.0.0` | `>=9.5.1,<11.0.0` |
| pyyaml | 6.0.3 | `>=6.0.3,<7.0.0` | `>=6.0.5,<7.0.0` |
| rich-click | 1.9.9 | `>=1.9.8,<2.0.0` | `>=1.9.9,<2.0.0` |
| extra-platforms | 14.0.1 | `>=13.4` | `>=13.4,<16` (3.10 s'arrête à 13.13.0) |
| xmltodict | 1.0.4 | `>=1.0.0,<2.0.0` | inchangée (utile à la ligne 9.x) |
| json-with-comments | absent | | `>=1.2.10` (D1) |
| deepmerge, boltons, rich, pydantic, jinja2 | | | inchangées |

- `pyyaml` 6.0.5 corrige CVE-2026-142207 selon le changelog de click-extra 10.6.1 (non vérifié
  ailleurs).
- `rich-click` 1.9.8 émet 3 `DeprecationWarning` avec click 8.5.1.

## Non mesuré

Windows, macOS, configuration distante par URL, `--params`, complétion shell, planchers
(`lowest-direct`) avec click-extra 9.5.1.

Hors périmètre : ajout de Python 3.14 à la CI, versions des actions GitHub.

---

## Items

Un item = une branche, test en échec d'abord quand le comportement change, un commit, docs à jour.

## ✅ Item 1 : monter les dépendances sans toucher à click-extra

`uv lock --upgrade`, planchers `pyyaml` et `rich-click`. `tox` 3.10 à 3.13.

Fait le 31/12/2026. click-extra reste en 9.5.1. `tox` 3.10 à 3.13, `ruff` et `mkdocs build --strict` passent.

66 `DeprecationWarning` : click-extra 9.5.1 importe `extra_platforms._utils._remove_blanks`, dont le message annonce la
suppression dans extra-platforms 16.0.0 (dernière version publiée : 15.2.0). pyclifer n'a pas de borne haute. Effet
d'une 16.0.0 **non testé**. Python 3.10 reste en 13.13.0.

Borne `extra-platforms<16` ajoutée (décidé le 31/12/2026), gardée par `tests/test_dependencies.py`. L'usage de la
fonction par click-extra 10.6.1 n'est pas vérifié.

## ✅ Item 2 : filet de non-régression

Tests dans `tests/integration/`, écrits et verts sur 9.5.1, qui doivent passer sur les deux lignes.
Vérifier d'abord l'existant : fusion de deux fichiers avec la même liste, XML (liste, élément vide,
attribut), `--config` absent, invalide ou dossier.

Fait le 31/12/2026 : `tests/integration/test_config_files.py`, 13 tests verts en 9.5.1 et 10.6.1. Seul écart trouvé en
plus : `--config <dossier>` contenant des fichiers, ajouté au tableau. Le motif `dossier/*.toml` se comporte de la même
façon sur les deux lignes. Les motifs à plusieurs fichiers relèvent de la spec 19 (D3).

## ✅ Item 3 : ouvrir la plage

- `click-extra>=9.5.1,<11.0.0`, `uv lock`.
- `CustomConfigOption` : les annotations acceptent `str` en plus de `URL` (les URL sont des `str` en
  10.x, où `boltons` n'est plus une dépendance amont).
- Vérifier que la CI teste bien 9.5.1 en 3.10 et 10.x en 3.11+.
- `docs/configuration.md` et note de version : les écarts du tableau.

Fait le 31/12/2026 : `uv.lock` résout 9.5.1 sous Python 3.11 et 10.6.1 à partir de 3.11. La CI installe depuis ce
lock ; vérifié avec `tox` (3.10 en 9.5.1, 3.11 à 3.13 en 10.6.1), la CI elle-même n'a pas tourné. La ligne
`-o json` avec `PYTHONIOENCODING` sera documentée par l'item 5, qui la modifie.

## ✅ Item 4 : JSONC (D1)

- Test en échec sur 9.5.1 : un `.jsonc` avec commentaires et virgule finale, en découverte et avec
  `--config`.
- Dépendance `json-with-comments`, `docs/configuration.md`, note de version (les `*.jsonc` des
  dossiers de configuration sont désormais lus).

Fait le 31/12/2026. `tox` 3.10 passe avec `json-with-comments` 1.3.0 (lock) et avec le plancher 1.2.10, qui n'était
pas testé.

## ✅ Item 5 : encodage (D2)

Tests en échec d'abord, `-o json` et `-o yaml`, aide Rich et plain, sur les deux lignes :

- `PYTHONIOENCODING` défini : respecté, quelle que soit la valeur du paramètre ;
- flux non UTF-8 sans `PYTHONIOENCODING` : UTF-8 avec `True`, inchangé avec `False`.

Docs : `docs/api/classes.md` et `docs/output-formatting.md`.

Fait le 31/12/2026 : `GroupConfig.force_utf8_output`, `core/mixins/encoding.py`, mêmes résultats sur les deux lignes.

Mesuré à cette occasion, avant et après, identique sur les deux lignes : sur un flux ASCII laissé tel quel
(`PYTHONIOENCODING=ascii` ou `False`), `--help` échoue avec `UnicodeEncodeError` en aide Rich et sort en UTF-8 en aide
simple. Les tableaux et `-o rich` échouaient de la même façon.

Corrigé ensuite, décision du mainteneur : une erreur claire, ni remplacement du caractère ni trace brute. Le message
nomme l'encodage de stdout et le code du caractère. L'aide simple en ASCII reste écrite en UTF-8 par Click.

Trouvé en route : Rich garde le texte qu'il n'a pas pu écrire et le renvoie à l'impression suivante. Le tampon est vidé
avant d'imprimer la réponse d'échec.

## Item 6 : vérification finale

- `tox` 3.10 à 3.13, `ruff check`, `ruff format`, `mkdocs build --strict`.
- Planchers : `uv pip install --resolution lowest-direct -e .`, puis pytest, en 3.10 et 3.11.
- `pyclifer project init`, puis installation et test du projet généré.
- Rejouer les écarts mesurés et comparer avec `main`.
