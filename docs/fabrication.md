# Des briques aux plateaux imprimés

Brick Factory range les pièces d'un modèle sur des plateaux, les fait découper par Bambu
Studio, te les montre, puis les imprime une fois que tu les as validés. Tant que la X2D
n'est pas là, l'imprimante est **simulée** : tout se passe pareil, mais rien ne chauffe.

## Avec Claude

1. « Prépare les plateaux du set 889 et découpe-les. »
2. « Montre-moi le plateau 1. » La visionneuse l'ouvre, avec sa durée et son poids.
3. Tu tapes ton **code** dans la visionneuse et tu cliques sur « Valider l'impression ».
4. « Imprime-le. » Claude te demande si le plateau de l'imprimante est vide, puis l'envoie.
5. « Où en est l'impression ? »

## Sans Claude

```bash
cd ~/brick-factory && uv run bf plates 889
cd ~/brick-factory && uv run bf printer status
```

`bf plates` accepte `--layer 0.16`, `--max-pieces 20`, `--no-spares`, `--no-slice`, et
`--plate 3` avec `--keep` pour ne redécouper qu'un plateau. Un plateau se valide toujours dans la visionneuse. Ensuite :
`uv run bf printer send 889-1-radar-truck 1 --bed-is-clear`.

## Le code de validation

La première fois, la visionneuse te fait choisir un code d'au moins 6 caractères.

- Il n'est enregistré nulle part. **Ne le donne à personne, pas même à Claude**, qui n'en a
  jamais besoin.
- Une validation vaut pour un plateau précis, une seule impression, pendant 24 h. Si le
  fichier change, elle tombe.
- La date où le code a été choisi est affichée sous le bouton. Si elle t'étonne, ne valide
  pas : un programme a pu remplacer ta clé.
- Après 5 codes faux, il faut attendre 5 minutes.

**Code oublié ?** Il ne peut pas être retrouvé. Supprime la clé, puis choisis un nouveau
code ; les validations en cours ne valent plus rien. Sur le Mac, la clé est
`~/Library/Application Support/brick-factory/approval_key.json` (`uv run bf doctor` indique
le dossier de données s'il est ailleurs).

## Comment les plateaux sont faits

- **Une couleur par plateau**, dans l'ordre de la notice si elle existe : le premier plateau
  imprimé sert aux premières étapes.
- **Rechanges** : 5 % de pièces en plus pour celles de moins de 17 mm, et au moins une pour
  les minuscules (9 mm).
- **Sens d'impression** : tenons vers le haut pour les pièces du catalogue, comme les
  éprouvettes. Les autres sont essayées sur leurs six faces. Celles qui demandent des
  supports ont leurs propres plateaux.
- **Réglages** : profils « X2D 0.4 nozzle » et « Bambu ABS » livrés avec Bambu Studio, lus
  dans l'application, avec 3 parois et 40 % de remplissage. Le retrait de l'ABS et la patte
  d'éléphant sont déjà corrigés dans nos pièces, donc désactivés dans la découpe.
- Durée, poids et avertissements viennent du fichier découpé, pas d'une estimation.
- **Rien n'est découpé deux fois** : si tu refais les plateaux, ceux qui n'ont pas changé (mêmes
  pièces, mêmes réglages, même version de Bambu Studio) reprennent leur découpe. Elles sont gardées
  dans le cache, 1 Go au plus. La découpe passe après l'app et tes autres logiciels.

Tout est dans `projects/<projet>/fabrication/vNNN/` : un 3MF par plateau, que tu peux ouvrir
dans Bambu Studio, le même découpé (`.gcode.3mf`), et `liste-pieces.csv`.

## Filament à acheter

Dès que les plateaux sont prêts, et avant toute validation, tu as la liste d'achat : dans la page
du modèle (« Filament à prévoir »), à la fin de `bf plates`, et dans la réponse de Claude. La page
« Imprimante » propose le même achat pour les bobines qui manquent.

- **Quantité** : poids des plateaux pas encore vraiment imprimés, plus 10 % pour les ratés et les
  purges, moins ton stock. Avant la découpe, c'est une estimation haute.
- **Filament conseillé** : la teinte la plus proche de LEGO, puis une qualité équivalente à l'ABS
  de Bambu Lab, puis le total le plus bas une fois livré. Le prix en Bambu Lab est donné à côté.
- **Qualité équivalente** : ABS non chargé d'une marque connue, diamètre à ±0,03 mm ou mieux, buse
  jusqu'à 270 °C (celle de notre découpe). Ce sont les chiffres des fabricants, pas des essais :
  refais la plaque M1 quand tu changes de marque. « Qualité non vérifiée » : aucun ABS équivalent
  n'est connu dans cette couleur.
- **Prix** : Claude les cherche sur le web avant de te donner la liste, puis de nouveau si la
  recherche a plus de 7 jours. L'app montre ce qu'il a trouvé, avec la date, et dit quand il faut
  chercher. Une offre de plus de 14 jours n'est plus proposée. Point de départ :
  `profiles/shop/abs.toml`.
- **Livraison** : vers la France, une fois par boutique. Certaines ne donnent leurs frais que dans
  le panier : le total est alors annoncé « au moins ».
- Le stock est commun à tous tes projets : deux sets de la même couleur comptent chacun dessus.
- Rien n'est commandé pour toi.

## Stock

« J'ai 850 g d'ABS rouge et douze 2×4 rouges. » Claude le note (`inventory_update`), et peut
ensuite ne pas réimprimer ce que tu as déjà. Une vraie impression réussie met le stock à
jour ; une impression simulée n'y touche pas.

La page « Imprimante » de l'app montre la file, l'ABS manquant et ce qu'il reste pour finir
chaque set : voir [calibration-et-imprimante.md](calibration-et-imprimante.md).

## Limites

- Les réglages d'emboîtement sont des valeurs de départ. **Imprime d'abord la plaque M1**
  avant un set entier.
- Les pneus sortent en ABS rigide, les pièces souples sont écartées.
- Les assemblages vendus montés (roues sur leur essieu, volant) sortent d'un seul bloc, d'une
  seule couleur, sans bouger.
- Les décors (torses, visages, autocollants) ne sont pas imprimés.
- Tout utilise la buse de 0,4 mm ; la buse de 0,2 mm pour les minifigs sera jugée sur la vraie
  machine. Les pointes Technic converties de LDraw sont posées debout : à juger avec M2.
- Bambu Studio doit connaître la X2D : sinon, Brick Factory demande de le mettre à jour.
- La liaison avec la vraie X2D (`BRICK_FACTORY_PRINTER_ADAPTER=bambu_lan`) sera écrite et
  essayée à son arrivée, en phase H1.

`BRICK_FACTORY_SIMULATED_SPEED` règle la vitesse de l'imprimante simulée (600 par défaut :
dix heures durent une minute).
