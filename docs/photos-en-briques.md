# Photos et descriptions en briques (P7)

Brick Factory transforme les photos d'un objet en modèle 3D, puis en briques. Il sait aussi
construire un objet à partir d'une simple description. Rien n'est imprimé.

## Demander à Claude

- « Transforme les photos ~/Pictures/tasse en briques, 30 tenons de haut. »
- « Il est trop plat : 20 % plus haut, et enlève le socle. »
- « En rouge et blanc seulement. » « Avec plus de détail. »
- « Construis-moi un phare rayé rouge et blanc, 25 cm de haut » (sans photo)

Ou dans le Terminal :

```bash
uv run bf photo check ~/Pictures/tasse/*.jpg              # n'envoie rien
uv run bf photo model tasse ~/Pictures/tasse/*.jpg        # photos → objet 3D
uv run bf model generate tasse --photos tasse --size 30   # objet 3D → briques
```

## Réussir ses photos

- L'objet entier, net, seul, sur un fond uni qui tranche avec sa couleur.
- La photo principale de trois quarts, un peu au-dessus : on voit la face, un côté, le dessus.
- 4 à 8 vues autour de l'objet permettent de choisir, et servent au service à plusieurs vues.
- Difficiles : verre, métal brillant, objets très fins, fourrure.

JPEG, PNG, WebP et HEIC (iPhone, sur Mac seulement) sont lus.

## Services

| Nom | Ce qu'il fait | Coût |
|---|---|---|
| `trellis2` | [TRELLIS.2](https://huggingface.co/spaces/microsoft/TRELLIS.2) de Microsoft : une photo, le dos est deviné | gratuit |
| `trellis` | [TRELLIS](https://huggingface.co/spaces/trellis-community/TRELLIS), version précédente : 1 à 6 vues | gratuit |
| `tripo` | [Tripo](https://developers.tripo3d.ai) : une photo, ou face, gauche, dos, droite dans cet ordre | crédits, dont une part offerte |

Sans précision, ils sont essayés dans cet ordre jusqu'à ce que l'un réponde. Tripo n'est
employé que si sa clé est rangée dans `.env`.

**Quota de Hugging Face** ([règles](https://huggingface.co/docs/hub/spaces-zerogpu)) :
2 minutes de calcul par jour sans compte, 5 minutes avec un compte gratuit. TRELLIS.2 en
réserve 4 par objet : il faut donc un jeton. Le créer sur
[huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) (type *Read*), puis
l'ajouter soi-même à `.env`, jamais dans une conversation :

```
HF_TOKEN=hf_...
TRIPO_API_KEY=...      # facultatif
```

**Quota épuisé ?** On peut aussi déposer la photo à la main sur la page d'un service,
télécharger le fichier `.glb`, puis demander « Transforme ~/Downloads/objet.glb en briques ».

## Vie privée

Les photos employées partent chez Hugging Face ou Tripo. Brick Factory envoie des copies
réduites, sans lieu, date ni nom d'appareil ; les originaux ne sont pas touchés. Ces services
sont publics : ne pas y envoyer de photo où l'on reconnaît quelqu'un, ni d'intérieur privé.
`crop` ne garde qu'une zone de la photo principale.

## Corriger le résultat

| Réglage | Effet |
|---|---|
| `seed` | autre variante de l'objet 3D ; chaque essai est gardé |
| `turn` | rotation sur place, en degrés ; `auto` (par défaut) suit la grille |
| `stretch` | largeur, profondeur, hauteur : `1 1 1.2` = 20 % plus haut |
| `trim` | part retirée en bas : `0.05` enlève un socle mince |
| `size`, `colors`, `finish`… | voir [formes-en-briques.md](formes-en-briques.md) |

Chaque essai est rangé dans `projects/_photos/<nom>/essai-NNN/` : l'objet (`modele.glb`),
l'aperçu sous quatre angles (`apercu.png`) et les copies envoyées.

## Sans photo : quelques volumes

Claude peut décrire l'objet par des volumes simples (boîte, cylindre, ellipsoïde, cône, toit,
pente), avec couleur et position. C'est gratuit, sans Internet, et souvent plus net qu'une
photo pour un objet géométrique : maison, phare, véhicule, meuble.

## Limites

- Un détail plus petit qu'un tenon (8 mm) disparaît : augmenter `size`.
- Avec une seule photo, le dos est inventé. Le regarder sur l'aperçu.
- Les teintes suivent la lumière de la photo : imposer `colors` si une couleur est fausse.
- Les services sont des démonstrations : ils peuvent changer, faire attendre ou s'arrêter.
