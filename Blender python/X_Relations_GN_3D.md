# X Relations 3D — Geometry Nodes

Le script autonome [X_Relations_GN_3D.py](./X_Relations_GN_3D.py) crée des
répartitions de points, leur filtrage, des numéros et des points lumineux
animés, avec 13 relations possibles entre les points.

## Utilisation

1. Dans Blender 5.3, ouvrir une scène contenant un maillage nommé `Cube` et
   une caméra active. La scène par défaut convient.
2. Dans l'éditeur de texte, ouvrir **X_Relations_GN_3D.py** ou y coller son
   contenu, puis l'exécuter. Aucun autre fichier Python n'est nécessaire.
3. Sélectionner le cube, puis choisir **Relation** dans son modificateur
   **X Relations 3D**. Les autres réglages y sont également accessibles.
4. Enregistrer le `.blend` : le réseau Geometry Nodes et son animation y sont
   conservés, sans script à exécuter pour lire l'animation.

À chaque exécution, seul le modificateur X Relations créé précédemment est
remplacé et ses réglages reviennent aux valeurs initiales. Les autres
modificateurs, dont X Modulo, sont conservés. Si les deux modificateurs sont
présents, le dernier affiche son propre résultat.

Le script configure une lumière centrale, un World noir et un tour de caméra
sur 720 images à 24 images par seconde. La caméra doit être active et ne pas
avoir d'animation, de parent ou de contraintes externes incompatibles. La
lumière réutilisée ne doit pas avoir de parent, de contraintes ou d'animation.

## Relations

Les distances sont mesurées en unités locales, en ligne droite dans l'espace.
Un indice désigne le rang du point utilisé pour le calcul ; le point 0 peut
participer aux relations.

| Relation | Principe |
|---:|---|
| 0 | **Plus proches voisins** : les `k` points les plus proches de chaque point. |
| 1 | **Plus éloignés** : les `k` points les plus éloignés de chaque point. |
| 2 | **Distance cible** : écart à la distance cible inférieur ou égal à la tolérance. |
| 3 | **Même latitude** : écart entre les coordonnées Z inférieur ou égal à la tolérance de latitude. |
| 4 | **Même longitude** : écart angulaire autour de Z inférieur ou égal à la tolérance de longitude. |
| 5 | **Voisins dans l'ordre** : relie chaque indice aux `k` suivants, sans retour au début. |
| 6 | **Écarts de Fibonacci** : écarts de 1, 2, 3, 5, 8, 13, 21, 34, 55, 89 ou 144, sans retour au début. |
| 7 | **Somme première** : la somme des deux indices est un nombre premier. |
| 8 | **Divisibilité** : l'indice inférieur, non nul, divise l'indice supérieur. |
| 9 | **Symétrie des indices** : premier et dernier, deuxième et avant-dernier, etc. |
| 10 | **Aléatoire** : `k` destinations distinctes par point, reproductibles avec **Graine**. |
| 11 | **Arbre couvrant minimum** : tous les points sont reliés sans boucle, en minimisant la longueur totale. |
| 12 | **Triangulation sphérique** : arêtes de l'enveloppe convexe triangulée des points. |

`k` est le paramètre **Nombre de voisins**, dans la limite du nombre d'autres
points. Pour les relations 0, 1 et 10, chaque point choisit ses destinations :
deux choix réciproques donnent donc deux segments superposés et deux points
lumineux. Les autres relations produisent au plus un lien par paire.

La latitude et la longitude utilisent toujours l'axe Z, y compris pour les
répartitions dont l'axe polaire est Y. La longitude utilise `atan2(Y, X)` ;
sur l'axe Z, Blender utilise l'angle zéro. Des points confondus ou coplanaires
peuvent donner une enveloppe dégénérée, qui ne constitue pas forcément une
sphère triangulée. Les liens de longueur nulle ne portent pas de point lumineux.

## Filtrage et limites

**Filtre des nombres** sélectionne tous les indices, les non-premiers ou les
premiers, comme dans X Modulo.

- **Relations sur selection** activé : la relation est calculée sur les
  points retenus et leurs rangs dans la sélection.
- Désactivé : la relation est calculée avant filtrage, puis seuls les liens
  dont les deux extrémités sont retenues restent visibles. Par exemple,
  l'arbre filtré peut alors être une forêt.

Les étiquettes affichent toujours les indices d'origine. Pour l'enveloppe
convexe, la sélection est reportée depuis le point d'origine le plus proche ;
si des points sont exactement confondus, le choix entre eux est ambigu.

Pour limiter le coût des comparaisons entre paires, **toutes les relations**
utilisent au maximum 200 points. Pour l'icosphère, la subdivision est limitée
à 3, soit 162 points. Ces limites sont aussi appliquées dans le réseau si une
valeur plus élevée est fournie par animation ou par script. La valeur initiale
est de 100 points ; réduire ce nombre si le dessin est trop dense.

## Points lumineux

Un point émissif animé parcourt chaque lien visible non nul. Il revient au
départ à la fin de son trajet ; les départs sont décalés entre les liens.
**Afficher les points lumineux**, **Rayon des points lumineux** et **Duree du
trajet lumineux** permettent de régler l'effet. Masquer les liens masque
également leurs points lumineux.

Le matériau partagé **X Modulo - Points lumineux** permet de modifier la
couleur et l'intensité de l'émission. Pour ajouter un halo au rendu, utiliser
par exemple un nœud **Glare** dans le compositeur. La durée initiale de
2 secondes produit 15 trajets pendant le tour de caméra de 30 secondes.

## Vérification

Depuis ce dossier, avec Blender 5.3 accessible dans le terminal :

```text
blender --background --factory-startup --python-exit-code 1 --python tests\test_relations_gn_3d.py
```

Le test compare les relations à de petits exemples de référence, puis vérifie
notamment le filtrage, les limites, l'animation et la réexécution du script.
