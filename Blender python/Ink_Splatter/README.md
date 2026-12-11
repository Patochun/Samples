# Ink Splatter — Geometry Nodes + shader

[English](#english) · [Français](#français)

---

## English

The standalone script [Ink_Splatter_GN.py](./Ink_Splatter_GN.py) creates ink
blots that land one after the other, spread out, then freeze, with radial
spikes and droplets. When two blots are close, they **merge through
capillarity**: a bridge of ink joins them.

The render is the same in **Eevee** and in **Cycles**. Cycles is just slower.

### How it works

To keep the per-frame cost low, the blot shapes exist only in the shader:

- **Geometry Nodes** places one 4-vertex plane per blot. It computes its
  position, size, timing and progress. A loop (Repeat Zone) finds, for each
  blot, the **3 neighbours** whose outlines are closest. They are picked from
  the blots' final sizes, so they stay the same for the whole animation.
  Everything is passed to the plane as instance attributes.
- **The "Ink" material** computes, from the world position, the signed
  distance to the outline of the blot and of its neighbours. Several noises
  distort it: a 4D noise for the outline, a noise read along the direction
  for the spikes. The distances are then joined with a **smooth minimum**,
  which creates the capillary bridges. The fine grain of the edge is read in
  world space, so it is continuous from one blot to the next. A Voronoi adds
  the droplets.

Since each plane computes exactly the same ink where it overlaps its
neighbours, the stacked planes leave no seams.

There is no simulation, no cache and no dense geometry. Once the shader is
compiled, a 960×540 frame renders in under 2 s in Eevee. The viewport plays
in real time.

### Identical in Eevee and Cycles

- Only nodes that both engines compute the same way are used: noise,
  Voronoi, Math and Principled BSDF.
- The ink object is visible to the camera only. It casts no shadow or
  occlusion, like ink absorbed by the paper. Otherwise Cycles darkens the
  underlying ink layers at the plane edges.
- The script sets up Cycles: 128 samples, denoising and 128 transparent
  bounces for the stacked planes.

To render with Cycles, just switch the render engine. The test checks that
the ink covers the same pixels to more than 98 % in both engines. The current
measurement gives 99.6 % overlap and a 1.6 % mean luminance difference.

### Lighting

The scene is lit only by **Ink Light**, a rectangular area light placed
above the paper like the camera, facing down. It is twice as large as the
camera's field of view, for soft and even lighting: the paper loses less than
10 % of its brightness in the corners.

- Its power is computed to reach a target irradiance on the paper
  (`PAPER_IRRADIANCE`), whatever its size or height (`LIGHT_HEIGHT`,
  `LIGHT_MARGIN`).
- It is invisible to the camera, so it does not block the view.
- The background is black and the world lights nothing. Any other light in
  the scene is hidden from the render and the viewport.

### Usage

1. In Blender 5.3, open the text editor, load **Ink_Splatter_GN.py** and run
   it.
2. The script creates the `Ink_Splatter_GN` collection with four objects:
   **Ink Splatter** (the blots), **Paper**, **Ink Camera** (orthographic,
   top view) and **Ink Light**. It also selects Eevee and sets the frame
   range.
3. Play the animation. The settings are in the **Ink Splatter** modifier of
   the object of the same name.

Each run rebuilds the node tree and resets its settings to their defaults,
but the objects are not duplicated. Objects created by a former version of
the script, with French names, are reused and renamed. The first display can
take a few tens of seconds while Eevee compiles the shader.

### Settings

| Setting | French | Description |
|---|---|---|
| Splat Count | Nombre de taches | Number of blots. |
| Seed | Graine | Random draw of positions, sizes and shapes. |
| Area Width | Largeur de zone | Width of the rectangle where the blots land. |
| Area Height | Hauteur de zone | Height of that rectangle. |
| Min Size | Taille min | Minimum diameter of the main blot. |
| Max Size | Taille max | Maximum diameter of the main blot. |
| Start Frame | Image de départ | Frame at which the first blot lands. |
| Interval | Intervalle | Frames between two blots landing. |
| Irregularity | Irrégularité | Random variation of the interval. |
| Spread Duration | Durée d'étalement | Frames for a blot to reach its final size (cubic ease-out). |
| Evolution | Évolution | Shape change while spreading; the shape freezes afterwards. |
| Deformation | Déformation | Irregularity of the outline. |
| Spikes | Pointes | Length of the radial spikes. |
| Droplets | Gouttelettes | Density of the droplets around the blot. |
| Capillarity | Capillarité | Distance (world units) at which two blots join. 0: plain overlap. |
| Color | Couleur | Ink colour (the rim is automatically darker). |
| Material | Matériau | Material of the blots (**Ink** by default). |

The noise scales (spike size, edge grain) are set in the nodes of the
**Ink** material. The number of neighbours (`NEIGHBOURS`) is a script
constant: each one adds about a quarter to the shader cost.

### Test

```
blender --background --factory-startup --python-exit-code 1 --python tests/test_ink_splatter_gn.py
```

The test checks the timing, the stability of the random values and the choice
of neighbours. It also checks that capillarity joins the blots, that Eevee
and Cycles give the same render, and the lighting setup. Set
`INK_RENDER_DIR` to an existing folder to keep the check renders.

---

## Français

Le script autonome [Ink_Splatter_GN.py](./Ink_Splatter_GN.py) crée des
taches d'encre qui tombent l'une après l'autre, s'étalent puis se figent, avec
des pointes radiales et des gouttelettes. Quand deux taches sont proches,
elles **fusionnent par capillarité** : un pont d'encre les relie.

Le rendu est le même dans **Eevee** et dans **Cycles**. Cycles est simplement
plus lent.

### Principe

Pour limiter le calcul par image, la forme des taches n'existe que dans le shader :

- **Geometry Nodes** place un plan de 4 sommets par tache. Il calcule sa
  position, sa taille, son timing et sa progression. Une boucle (Repeat Zone)
  trouve pour chaque tache ses **3 voisines** dont le bord est le plus proche.
  Elles sont choisies d'après la taille finale des taches, et restent donc les
  mêmes pendant toute l'animation. Tout est transmis au plan en attributs
  d'instance.
- **Le matériau « Ink »** calcule, à partir de la position monde, la distance
  signée au bord de la tache et de ses voisines. Plusieurs bruits la déforment :
  un bruit 4D pour le contour, un bruit lu sur la direction pour les pointes.
  Les distances sont ensuite réunies par un **minimum lisse**
  (*smooth minimum*) : c'est lui qui crée les ponts de capillarité. Le grain
  fin du bord est lu dans le monde, il est donc continu d'une tache à l'autre.
  Un Voronoi ajoute les gouttelettes.

Comme chaque plan calcule exactement la même encre là où il recouvre ses
voisines, les plans superposés ne laissent aucune couture.

Il n'y a ni simulation, ni cache, ni géométrie dense. Une fois le shader
compilé, une image 960×540 se rend en moins de 2 s dans Eevee. Le viewport
est en temps réel.

### Identique dans Eevee et Cycles

- Seuls des nœuds que les deux moteurs calculent de la même façon sont
  utilisés : bruit, Voronoi, Math et Principled BSDF.
- L'objet d'encre n'est visible que par la caméra. Il ne projette ni ombre ni
  occlusion, comme une encre absorbée par le papier. Sinon, Cycles assombrit
  les couches d'encre sous-jacentes au bord des plans.
- Le script règle Cycles : 128 échantillons, débruitage et 128 rebonds de
  transparence pour les plans superposés.

Pour rendre avec Cycles, il suffit de changer le moteur de rendu. Le test
vérifie que l'encre couvre les mêmes pixels à plus de 98 % dans les deux
moteurs. La mesure actuelle donne 99,6 % de recouvrement et 1,6 % d'écart
moyen de luminance.

### Éclairage

La scène n'est éclairée que par **Ink Light**. C'est une lumière de surface
rectangulaire, placée au-dessus du papier comme la caméra et orientée vers le
bas. Elle est deux fois plus grande que le champ de la caméra, pour un
éclairage doux et régulier : le papier perd moins de 10 % de luminosité dans
les coins.

- Sa puissance est calculée pour obtenir un éclairement voulu sur le papier
  (`PAPER_IRRADIANCE`), quelle que soit sa taille ou sa hauteur
  (`LIGHT_HEIGHT`, `LIGHT_MARGIN`).
- Elle est invisible pour la caméra, qu'elle ne masque donc pas.
- Le fond est noir et le monde n'éclaire rien. Les autres lumières de la
  scène sont masquées au rendu et dans le viewport.

### Utilisation

1. Dans Blender 5.3, ouvrir l'éditeur de texte, charger
   **Ink_Splatter_GN.py** et l'exécuter.
2. Le script crée la collection `Ink_Splatter_GN` avec quatre objets :
   **Ink Splatter** (les taches), **Paper**, **Ink Camera** (orthographique,
   vue du dessus) et **Ink Light**. Il choisit aussi Eevee et règle la plage
   d'images.
3. Lire l'animation. Les réglages sont dans le modificateur **Ink Splatter**
   de l'objet du même nom.

À chaque exécution, le réseau et ses réglages sont recréés avec les valeurs
par défaut, mais les objets ne sont pas dupliqués. Les objets créés par une
version précédente du script, avec leurs noms français, sont repris et
renommés. Le premier affichage peut prendre quelques dizaines de secondes, le
temps qu'Eevee compile le shader.

### Réglages

| Réglage | Traduction | Explication |
|---|---|---|
| Splat Count | Nombre de taches | Nombre de taches. |
| Seed | Graine | Tirage aléatoire des positions, tailles et formes. |
| Area Width | Largeur de zone | Largeur du rectangle dans lequel tombent les taches. |
| Area Height | Hauteur de zone | Hauteur de ce rectangle. |
| Min Size | Taille min | Diamètre minimal de la tache principale. |
| Max Size | Taille max | Diamètre maximal de la tache principale. |
| Start Frame | Image de départ | Image à laquelle tombe la première tache. |
| Interval | Intervalle | Nombre d'images entre deux taches. |
| Irregularity | Irrégularité | Variation aléatoire de l'intervalle. |
| Spread Duration | Durée d'étalement | Nombre d'images pour atteindre la taille finale (ease-out cubique). |
| Evolution | Évolution | Changement de forme pendant l'étalement ; la forme se fige ensuite. |
| Deformation | Déformation | Irrégularité du contour. |
| Spikes | Pointes | Longueur des projections radiales. |
| Droplets | Gouttelettes | Densité des gouttes autour de la tache. |
| Capillarity | Capillarité | Distance (unités du monde) à laquelle deux taches se relient. 0 : simple superposition. |
| Color | Couleur | Couleur de l'encre (le contour est automatiquement plus foncé). |
| Material | Matériau | Matériau des taches (**Ink** par défaut). |

L'échelle des bruits (taille des pointes, finesse des bords) se règle dans les
nœuds du matériau **Ink**. Le nombre de voisines (`NEIGHBOURS`) est une
constante du script : chacune ajoute environ un quart au coût du shader.

### Test

```
blender --background --factory-startup --python-exit-code 1 --python tests/test_ink_splatter_gn.py
```

Le test vérifie le timing, la stabilité des tirages et le choix des voisines.
Il vérifie aussi que la capillarité relie les taches, qu'Eevee et Cycles
donnent le même rendu, et le réglage de l'éclairage. Définir
`INK_RENDER_DIR` sur un dossier existant pour conserver les images de
contrôle.
