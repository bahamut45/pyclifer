# Spec 20 : défauts de `version_option` et de `--time`

**Statut : terminée** le 31/12/2026.

Ces deux défauts existent dans la 0.9.1, sans aucune montée de dépendances (spec 18).

## Défaut 1 : `version_option` sur une commande fait planter l'application

Avec click-extra 9.5.1, une commande finale qui porte `@version_option(version="9.9")` échoue avec
`AttributeError: testing`, avec ou sans `--version`.

### Mesures (31/12/2026, un processus par cas)

| Cas | 9.5.1 | 10.6.1 |
|---|---|---|
| commande avec `@version_option`, lancée sans `--version` | `AttributeError: testing` | fonctionne |
| la même avec `--version` | `AttributeError: testing` | affiche la version |
| click-extra seul, sans pyclifer | `AttributeError: testing` | fonctionne |
| `@group(add_version_option=True, version="9.9")` sur un sous-groupe | fonctionne | non mesuré |

- L'aide Rich et l'aide plain se comportent pareil.
- Importer `click.testing` avant de lancer l'application corrige le cas 9.5.1 ; `click_extra.testing`
  aussi.
- Coût au démarrage, médiane de 15 lancements : 350 ms sans, 374 ms avec `click.testing`.
- La suite de tests ne voit pas le défaut : elle importe déjà ces modules.

Le générateur, la démo et la documentation n'utilisent pas ce cas. `version_option` est pourtant
exporté par `pyclifer`.

### Contrainte

La spec 18 garde Python 3.10, qui installe click-extra 9.5.1 : la parade reste nécessaire.

### ✅ Item 1 : parade au plantage

- Test en échec : lancer le cas dans un **vrai processus**, qui n'a chargé aucun module de test.
- Fait : `core/decorators.py` importe `click.testing` sans condition. Une condition sur la version
  de click-extra serait une branche morte tant que la contrainte est `<10` ; la spec 18 pourra
  l'ajouter. Le coût au démarrage (environ 20 ms) est accepté d'ici là.

## Défaut 2 : `--time` faux en invocation imbriquée

Une commande dort 0,3 s puis rappelle l'application avec `--time`. Les deux lignes affichent environ
0,01 s, en 9.5.1 comme en 10.6.1. `PycliferTimerOption.init_timer` écrase `self.start_time` sur
l'objet d'option partagé.

click-extra 10 a corrigé ce cas chez lui et changé la signature en `print_timer(start_time)`. La
redéfinition de pyclifer, sans argument, fonctionne avec les deux versions.

### D1 : corriger (décidé)

Le coût est faible ; le cas (une application qui se rappelle) est rare.

### ✅ Item 2 : timer par invocation

- Même cause pour `self._close_ctx`, qui donne le format de sortie. Deux autres défauts, mesurés sur les deux lignes
  avant correction (externe puis interne) :
  - `table` puis `json` : aucune ligne de durée, au lieu d'une ;
  - `json` puis `table` : deux lignes, dont une ajoutée à la sortie JSON.
- Fait : l'instant de départ et le contexte sont liés au callback de fermeture de chaque invocation, plus rien n'est posé
  sur l'objet d'option. `print_timer(start_time, ctx)` commence comme la signature de click-extra 10.
- Vérifié : suite complète avec click-extra 9.5.1 et 10.6.1.
