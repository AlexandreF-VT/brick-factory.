# App Mac, mises à jour et sauvegardes (P8)

## L'app

```bash
uv run bf app install
```

La commande construit « Brick Factory » et la range dans le dossier Applications de ton
compte (`~/Applications`), ou dans celui du Mac (`/Applications`) si le premier est
verrouillé. La première fois, elle installe Rust si besoin (installateur
officiel, sans mot de passe administrateur) et prend plusieurs minutes. Ensuite, l'app n'est
reconstruite que si son propre code change. Ouvrir : Cmd+Espace, puis « Brick Factory ».

La fenêtre montre les mêmes pages que le navigateur ([mode d'emploi](app-guidee.md)) :

- elle démarre le moteur toute seule, et le relance s'il s'arrête ;
- quand Claude affiche un modèle, il s'affiche dans l'app, qui s'ouvre si elle était fermée ;
- le PDF d'une notice s'ouvre dans le navigateur ;
- menu **Atelier** : sauvegarder, ouvrir les dossiers, passer au navigateur.

Valider une impression demande le même code qu'avant. Sans l'app, tout continue de marcher
dans le navigateur. Pour la retirer, la mettre à la corbeille. Si le dossier du dépôt change
de place, relancer `uv run bf app install`.

Rust occupe environ 1 Go, et les fichiers de construction à peu près autant dans
`desktop/src-tauri/target` (ce dossier peut être effacé).

## Mettre à jour

```bash
uv run bf update
```

La commande sauvegarde les projets, récupère le nouveau code, puis met à jour les
bibliothèques, la visionneuse et l'app. Ensuite, quitter Claude avec Cmd+Q et le rouvrir. Si
un fichier du dépôt a été modifié à la main, elle s'arrête avant de changer quoi que ce soit.

## Sauvegarder

```bash
uv run bf backup create        # ou « Sauvegarde mes projets » à Claude, ou le menu Atelier
uv run bf backup list
uv run bf backup restore "~/Sauvegardes Brick Factory/brick-factory-….zip"
```

Une sauvegarde est un seul fichier zip, dans `~/Sauvegardes Brick Factory`. Pour un autre
dossier (Dropbox, disque externe), régler `BRICK_FACTORY_BACKUP_DIR` dans `.env`. L'app en
fait une par semaine, et `bf update` une avant chaque mise à jour ; les 5 dernières
automatiques sont gardées. Celles que tu demandes ne sont jamais effacées.

| Dans la sauvegarde | Pas dans la sauvegarde |
|---|---|
| projets, versions, notices, plateaux, photos | clés du fichier `.env` |
| historique d'impression et stock | code de validation des impressions |
| profils calibrés | bibliothèque LDraw, catalogue (se retéléchargent) |

Restaurer **remplace tous les projets**. L'état d'avant est d'abord sauvegardé, et rien ne
change si le fichier est abîmé. Les validations sont à refaire : une ancienne validation ne
peut donc pas relancer une impression. Claude ne peut pas restaurer avec ses outils Brick
Factory, c'est une commande à taper.

## Changer de Mac

1. Ancien Mac : `uv run bf backup create`, puis copier le fichier zip et `.env`.
2. Nouveau Mac : l'installation du [README](../README.md), puis remettre `.env`.
3. `uv run bf backup restore <fichier>` : les chemins sont adaptés au nouveau Mac.
4. Choisir un nouveau code de validation à la première impression.

## Dépannage

| Message | Que faire |
|---|---|
| « outils de développement Apple absents » | `xcode-select --install`, accepter, recommencer |
| « Le moteur ne démarre pas » | suivre le texte affiché ; l'app réessaie toutes les 5 secondes |
| « une restauration interrompue a laissé… » | les projets d'avant sont dans son sous-dossier `old` : demander à Claude |
