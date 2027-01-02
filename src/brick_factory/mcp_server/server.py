"""Serveur MCP de Brick Factory, sur le SDK officiel (``mcp`` v2, ``MCPServer``).

Outils livrés : diagnostic, pièces, calibration, projets et versions, affichage
dans la visionneuse, lecture des validations, import de sets existants, décomposition
d'une forme en briques, forme lisse, photos → objet 3D, contrôle et
modification d'un modèle, variantes, couleurs, modèle fait avec le stock, mécanismes,
mosaïque, minifig, set géant et sa solidité, notice de montage, plateaux, découpe,
impression d'un plateau validé, file, stock,
calibration notée,
sauvegarde.

Règles pour tous les outils :
- renvoyer un résumé court (chiffres, avertissements, lien), jamais de gros fichiers ;
- aucun outil ne peut créer une validation d'impression, ni recevoir le code d'Alexandre.
"""

from __future__ import annotations

import functools
import os
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from brick_factory import __version__, doctor, giants
from brick_factory.calibration.assist import Rating
from brick_factory.config import REPO_ROOT, get_settings
from brick_factory.engine.minifig import Minifig
from brick_factory.engine.mosaic import Mosaic
from brick_factory.engine.sketch import Volume
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication.profiles import list_profiles, load_filament, load_printer
from brick_factory.fabrication.shopping import Offer
from brick_factory.instructions.plan import Adjustment
from brick_factory.parts.nominal import NOMINAL
from brick_factory.project.edit import Edit
from brick_factory.project.model import Brick, BrickModel
from brick_factory.project.quality import Defect, Fit
from brick_factory.sources.inventory import Difference, Equivalence, InventoryCheck
from brick_factory.sources.ldraw_geometry import LDrawLibrary, open_library

INSTRUCTIONS = """\
Brick Factory fabrique des briques compatibles LEGO en ABS sur une Bambu Lab X2D
et produit leurs notices de montage. Usage strictement personnel.
Commence par system_status pour savoir ce qui est installé.

Notice d'un set LEGO (« fais la notice du set 889 ») : appelle tout de suite
set_instructions(set_number="889"), sans set_search ni recherche web avant : le numéro suffit,
même sans catalogue. L'outil ne refait pas le livret LEGO. Pour la plupart des sets, il
télécharge sur le Mac le PDF que LEGO offre sur son site, ou un scan d'Internet Archive. Si la
communauté LDraw a publié un modèle 3D du set, il calcule des étapes à partir de ce modèle.
Alexandre veut les fichiers sur son Mac, pas seulement un lien vers LEGO. S'il répond
« not_found », ne t'arrête pas là : poursuis la recherche sur le web comme il l'indique.
Ne dessine jamais les étapes toi-même.

Montrer une pièce : preview_open(part="brick_2x4", color="rouge").
Construire un modèle : project_create, puis model_build avec la liste complète des
briques (chaque appel crée une version, l'ancienne reste), puis preview_open(project=…).
Repère : x vers la droite et y vers le fond en tenons (coin avant gauche de la pièce),
z = dessous en plaques. Une brique fait 3 plaques de haut : la rangée suivante est à z + 3.
La taille d'une pièce AxB est A selon x et B selon y ; rot=90 les échange.

Forme 3D vers briques : model_generate(project, file="…/modele.glb") pour un fichier STL,
OBJ, PLY, GLB ou 3MF du Mac, ou example="maison" pour essayer. size est la plus grande
dimension en tenons (1 tenon = 8 mm) : plus grand = plus fidèle, mais plus de pièces.

Photos vers briques : photos_check montre les photos numérotées. Regarde-les, choisis la
principale (objet entier, net, vu de trois quarts, fond simple), puis source_from_photos.
Les photos partent vers un service en ligne : à la première utilisation, dis-le à Alexandre,
et n'envoie pas de photo où l'on reconnaît quelqu'un sans son accord. Si status vaut
« running », rappelle photos_status. Compare l'aperçu aux photos avant de continuer, puis
model_generate(project, photos="nom"). Corrige ce qui cloche : turn (l'objet doit regarder
vers l'avant), stretch (proportions), trim (socle ou table en trop), size, colors. Si l'objet
est faux, essaie un autre seed, une autre photo ou service="trellis" avec plusieurs vues.

Idée décrite en mots : ne dessine pas tout de suite. Pose d'abord des questions, trois ou
quatre à la fois, avec une proposition pour chacune, et seulement celles dont la réponse change
l'objet : à quoi il sert ; en briques ou imprimé tel quel ; dimensions (en cm ou mm, et celles
des pièces qu'il doit accueillir) ; proportions ; couleurs ; détails qui comptent, et ceux à
laisser de côté ; style (réaliste, simplifié) ; base et stabilité. Quand tout est clair, résume
l'objet avec ses cotes et attends son accord. S'il dit de faire au mieux, annonce tes choix.
Puis shape_build dessine la forme lisse, sans briques. Compare l'aperçu au résumé, corrige
(chaque appel crée une version), montre avec preview_open et demande si c'est bien ça. Ensuite,
selon son choix :
- en briques : model_generate(project="Phare", shape="Phare") ;
- telle quelle, sans briques : fabrication_plan("forme-phare", size_mm=…, color=…), puis
  slice_plates et la validation habituelle. Une seule couleur par forme.
L'app a un onglet « Formes 3D » qui les réunit.

Création directe en briques, sans forme : model_generate(project, volumes=[…]). À employer
quand le service photo est épuisé, ou pour un objet aux formes simples vu en photo.

Modifier : model_edit change, déplace, remplace, retire ou ajoute des pièces sans renvoyer
toute la liste. Après chaque construction, lis « check » : une erreur (collision, pièce
flottante, modèle qui se déboîte ou bascule) se corrige avant de montrer le résultat, ou
se dit clairement à Alexandre. preview_open(mode="defects") montre les pièces en cause.

Refaire un modèle autrement (chaque demande crée une version, l'ancienne reste) :
- « propose-moi plusieurs versions » : model_variants donne une version compacte, une détaillée
  et une économe en pièces, à comparer ;
- « essaie d'autres couleurs » : model_recolor, avec une palette ou des couleurs précises ;
- « avec les pièces que j'ai » : model_from_stock, sans rien imprimer de plus ;
- « que ça bouge » : model_animate pose des roues, une tourelle, un couvercle ou une hélice.
Les trois qui refont le modèle demandent une forme d'origine (model_generate), pas un set
importé. Si status vaut « running », rappelle model_progress. L'app fait la même chose sur la
page Modèle, avec un curseur pour voir bouger le mécanisme.

Mosaïque d'une photo : mosaic_create(project="Portrait", photo="…/photo.jpg"). La photo reste
sur le Mac, aucun service n'est appelé. Minifig à son goût : minifig_create ; elle s'imprime
avec la buse de 0,2 mm, que fabrication_plan choisit d'office. Le relief du visage sort dans la
couleur de la pièce : à peindre au feutre, dis-le.

Set géant (« un arbre de 6 m ») : giant_create(name="Arbre géant", height_m=6), de 0,5 à 10 m.
Sans autre précision, l'outil dessine un arbre ; sinon donne project (une forme 3D confirmée),
volumes ou file. Il creuse la forme, calcule si elle tient debout une fois montée, choisit
l'armature, et la coupe en sections. Si status vaut « running », rappelle giant_status. Annonce
toujours ensemble le verdict, le poids, le nombre de pièces, le coût, la durée d'impression et
les avertissements : c'est une estimation, qu'un ingénieur structure doit vérifier avant de
monter quelque chose de plus haut qu'une personne. giant_section met une section en briques ; elle
suit ensuite le chemin habituel (notice, plateaux, validation).

Set LEGO existant : set_search pour trouver son numéro, puis set_import, qui récupère le
modèle LDraw, compare ses pièces à l'inventaire officiel et crée une version. Dis à
Alexandre ce que le contrôle a trouvé (pièces manquantes, en trop, équivalences).

Notice d'un autre projet : instructions_build(project) produit le PDF. Un grand modèle prend
quelques minutes : si status vaut « running », rappelle instructions_status. Donne ensuite à
Alexandre le chemin du fichier, le nombre d'étapes, et ce que « to_check » signale. Il la
feuillette en 3D avec preview_open(project, mode="instructions", step="12"). S'il trouve une
étape confuse, rappelle instructions_build avec adjustments (couper, réunir, tourner) : les
autres étapes ne changent pas, mais leurs numéros peuvent se décaler.

Imprimer : fabrication_plan range les pièces, une couleur par plateau ; slice_plates découpe
avec Bambu Studio et donne durée et poids ; preview_open(project, mode="plates", plate=1)
montre le plateau.

Filament, avant toute validation : donne toujours à Alexandre la liste d'achat, que renvoie
« filament » (fabrication_status). Si search_needed n'est pas vide, cherche d'abord sur le web le
meilleur prix de ces couleurs, sans attendre qu'il le demande : ABS 1,75 mm, qualité équivalente
à Bambu Lab ABS (diamètre à ±0,03 mm ou mieux, buse jusqu'à 270 °C, marque connue, pas d'ABS
chargé), livré en France, port compris. Compare plusieurs boutiques et un comparateur
(filamentradar.eu), puis ouvre la page du produit : prix TTC (des comparateurs donnent le hors
taxe, par exemple pour Atome3D), stock, teinte, port. Note le résultat avec filament_offers, qui
renvoie la liste à jour. N'invente aucune valeur : une donnée introuvable écarte l'offre. Sans
accès au web, dis que les prix ne sont pas à jour.

Donne ensuite, par couleur : grammes, bobines, filament, prix et lien, et l'écart avec Bambu Lab
(bambu) ; puis le port par boutique et le total livré. Signale un total minimum
(total_is_minimum), un poids estimé (estimated), une teinte approchée (close_color faux), une
qualité non vérifiée (equivalent faux) et les couleurs de not_found. N'achète rien toi-même.

Alexandre valide chaque plateau avec son code, dans la visionneuse. Ensuite seulement,
demande-lui si le plateau de l'imprimante est vide, puis print_send. Suis avec
printer_status. Si status vaut « running », rappelle fabrication_status. Tant que l'imprimante
s'appelle « simulated », dis clairement que rien n'est réellement imprimé.

File d'impression : print_queue(add="889-1-radar-truck") y met les plateaux qui restent à
imprimer, et dit pour chacun ce qui manque, l'ABS à racheter et ce qu'il reste pour finir chaque
set. La file ne lance rien : chaque plateau se valide, puis se lance un par un. « night » propose
le long plateau de la nuit ; seul Alexandre programme ce départ, dans l'app, après sa validation.
« costs_eur » estime filament et électricité. Après une impression réelle, demande-lui une note
et enregistre-la avec print_rate : les réglages suivants s'affinent.

Calibration (« les briques serrent trop ») : calibration_start("M1", color="rouge") prépare une
plaque d'éprouvettes gravées, à valider et imprimer comme un plateau. Alexandre essaie chacune
avec une vraie LEGO et te dicte ses notes : calibration_rate les enregistre et recalcule les
réglages. Ne devine jamais une note. calibration_apply met les réglages en service, seulement
s'il confirme avoir vraiment imprimé et essayé ces éprouvettes. Ordre conseillé : M1, M1 fine, M4,
puis M2 (Technic) et M3 (clips, barres, retrait) selon ses besoins.

Ranger et partager : project_tags pose des étiquettes, project_showcase écrit le résumé de la
fiche « vitrine » et en fait une image, project_export donne le modèle à BrickLink Studio ou sa
liste de pièces à Rebrickable et BrickLink, statistics compte ce qui a été imprimé (« simulated »
n'a rien fabriqué : ne le présente jamais comme réel).

Sauvegarde : backup_create met tous les projets dans un fichier zip.

Validation : seul Alexandre valide, dans la visionneuse. Ne valide jamais à sa place, par
aucun moyen ; lis l'état avec approval_status ou fabrication_status. Ne lui demande jamais son
code de validation et, s'il l'écrit dans la conversation, ne l'utilise pas : dis-lui d'en
changer. Aucune impression ne part sans validation explicite d'Alexandre.
"""


class StockLine(BaseModel):
    """Quantité comptée : pièces d'un type, ou grammes de filament."""

    part: str | None = Field(None, description="Numéro LDraw ou identifiant (pièces)")
    color: str | int = Field(description="Nom français ou code LDraw")
    quantity: float = Field(ge=0)


mcp = MCPServer(
    name="brick-factory",
    title="Brick Factory",
    version=__version__,
    instructions=INSTRUCTIONS,
)


def tool[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """Déclare un outil dont les erreurs prévues arrivent en clair à Claude."""
    return _declare(function)


def picture_tool[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """Outil qui joint une image à son résumé : pas de réponse structurée possible."""
    return _declare(function, structured_output=False)


def _disk_version() -> str | None:
    """Version du code présent dans le dépôt, qui change pendant ``bf update``."""
    try:
        text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        return str(tomllib.loads(text)["project"]["version"])
    except (OSError, ValueError, KeyError):
        return None


_STARTED_VERSION = _disk_version()


def _require_current_code() -> None:
    """Refuse de travailler si le dépôt a été mis à jour depuis le démarrage du serveur.

    Claude garde le serveur ouvert, et les outils importent leurs modules au premier appel :
    l'ancien code en mémoire se mélangerait au nouveau (ImportError, ou résultat faux).
    """
    current = _disk_version()
    if _STARTED_VERSION and current and current != _STARTED_VERSION:
        raise ToolError(
            f"Brick Factory a été mis à jour ({_STARTED_VERSION} → {current}) pendant que Claude "
            "était ouvert. Rien n'est cassé : demander à Alexandre de quitter complètement "
            "Claude (Cmd+Q), de le rouvrir, puis de refaire la demande."
        )


def _declare[**P, R](
    function: Callable[P, R], structured_output: bool | None = None
) -> Callable[P, R]:
    """Enveloppe l'outil et l'enregistre.

    Le SDK masque le texte des autres exceptions : Claude ne verrait que
    « Error executing tool », sans pouvoir se corriger.
    """

    @functools.wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        _require_current_code()
        try:
            return function(*args, **kwargs)
        except (BrickFactoryError, KeyError, ValueError) as error:
            raise ToolError(str(error.args[0] if error.args else error)) from error

    mcp.tool(structured_output=structured_output)(wrapper)
    return wrapper


def _library() -> LDrawLibrary | None:
    root = doctor.ldraw_root()
    return open_library(root) if root else None


def _store() -> Any:
    from brick_factory.project.store import Store

    return Store(get_settings())


@tool
def system_status() -> dict[str, Any]:
    """État de l'installation : version, plateforme, outils présents ou manquants."""
    checks = doctor.run_checks()
    report = doctor.summary(checks)
    # Résumé court pour Claude : seuls les éléments manquants sont détaillés.
    report["checks"] = [c.as_dict() for c in checks if c.status is not doctor.Status.OK]
    return report


@tool
def backup_create() -> dict[str, Any]:
    """Sauvegarde tous les projets dans un fichier zip du Mac.

    Restaurer remplace tout : c'est à Alexandre de le faire, dans le Terminal, avec
    ``uv run bf backup restore <fichier>``.
    """
    from brick_factory.project import backup

    settings = get_settings()
    done = backup.create(settings)
    return {
        "file": str(done.path),
        "size_mb": round(done.size / 1e6, 1),
        "backups": len(backup.listing(settings)),
    }


@tool
def nominal_dimensions() -> dict[str, float]:
    """Cotes nominales du système de briques, en millimètres (plan v3, section 6.1)."""
    return NOMINAL.as_dict()


@tool
def profiles_list() -> dict[str, Any]:
    """Profils machine et filament disponibles, avec leurs valeurs principales."""
    printers = [load_printer(p).model_dump(mode="json") for p in list_profiles("printers")]
    filaments = [load_filament(f).model_dump(mode="json") for f in list_profiles("filaments")]
    return {"printers": printers, "filaments": filaments}


@tool
def parts_catalog(family: str | None = None) -> dict[str, Any]:
    """Pièces paramétriques disponibles (identifiant, numéro LDraw, nom), filtrables par famille."""
    from brick_factory.parts.catalog import catalog

    specs = [s for s in catalog() if family is None or s.family.value == family]
    return {
        "count": len(specs),
        "families": sorted({s.family.value for s in catalog()}),
        "parts": [
            {"id": s.part_id, "ldraw": s.ldraw_id, "name": s.display_name, "wave": s.wave}
            for s in specs
        ],
    }


@tool
def part_build(part: str, nominal: bool = False, filament: str = "abs_generic") -> dict[str, Any]:
    """Génère le STL d'une pièce (identifiant ``brick_2x4`` ou numéro LDraw ``3001``).

    Pièce paramétrique si elle est au catalogue, sinon conversion de la pièce
    LDraw avec connecteurs calibrés. Renvoie le chemin du fichier et les contrôles.
    """
    from brick_factory.checks.mesh import check_mesh
    from brick_factory.geometry.fabrication import resolve
    from brick_factory.parts.builder import build_part
    from brick_factory.parts.mesh import export_stl

    fab = resolve(nominal=nominal, filament=filament)
    built = build_part(part, fab, _library())
    path = export_stl(built.mesh, get_settings().projects_dir / "parts" / f"{built.part_id}.stl")
    return {
        "part": built.part_id,
        "name": built.name,
        "method": built.method,
        "file": str(path),
        "fabrication": fab.source,
        "warnings": built.warnings,
        "checks": check_mesh(built.mesh).as_dict(),
    }


@tool
def calibration_generate(model: str = "M1", filament: str = "abs_generic") -> dict[str, Any]:
    """Fichiers d'une plaque d'éprouvettes (M1 à M4), pour l'imprimer soi-même.

    Pour la calibration notée, avec plateau découpé et réglages corrigés : calibration_start.

    Écrit STL, 3MF par plateau, manifeste et fiche de mesures dans
    ``projects/calibration/<modèle>/``. N'imprime rien.
    """
    from brick_factory.calibration.plates import generate
    from brick_factory.geometry.fabrication import resolve

    fab = resolve(filament=filament)
    result = generate(model, get_settings().projects_dir / "calibration", fab)
    return result.summary()


@tool
def project_list() -> dict[str, Any]:
    """Projets existants, le plus récent d'abord, avec leur dernière version."""
    from brick_factory.guide.tags import all_tags

    store = _store()
    tags = all_tags(store)
    return {
        "projects": [
            {
                "project": p.id,
                "name": p.name,
                "latest_version": p.latest,
                **({"tags": tags[p.id]} if p.id in tags else {}),
            }
            for p in store.projects()
        ]
    }


@tool
def project_tags(
    project: str, add: list[str] | None = None, remove: list[str] | None = None
) -> dict[str, Any]:
    """Ajoute ou retire des étiquettes (mots libres) à un projet. Sans rien : les lit."""
    from brick_factory.guide.tags import all_tags, alphabetical, change_tags

    store = _store()
    found = store.project(project)
    if add or remove:
        change_tags(store, found.id, add or (), remove or ())
    tags = all_tags(store)
    used = sorted({t for p in store.projects() for t in tags.get(p.id, [])}, key=alphabetical)
    return {"project": found.id, "tags": tags.get(found.id, []), "used_elsewhere": used}


@tool
def project_showcase(project: str, text: str | None = None) -> dict[str, Any]:
    """Fiche « vitrine » d'un projet : image PNG avec le modèle, son résumé et ses chiffres.

    ``text`` : remplace le résumé (610 caractères au plus, une ou deux phrases suffisent ; vide
    pour l'effacer). N'écrase pas un résumé écrit par Alexandre sans son accord : appelle
    d'abord sans ``text`` pour le lire.
    """
    from brick_factory.guide import showcase

    store = _store()
    if text is not None:
        showcase.set_story(store, project, text)
    library = _library()
    card = showcase.describe(store, project, library)
    return {
        "project": card["id"],
        "story": card["story"],
        "facts": {fact["label"]: fact["value"] for fact in card["facts"]},
        "tags": card["tags"],
        "file": str(showcase.poster(store, project, library)),
    }


@tool
def project_export(
    project: str,
    format: Literal["studio", "rebrickable", "bricklink"],
    version: int | None = None,
) -> dict[str, Any]:
    """Fichier d'un modèle pour un autre outil, écrit sur le Mac.

    ``studio`` : modèle LDraw complet (dans BrickLink Studio : File > Import) ;
    ``rebrickable`` : liste CSV (sur Rebrickable : « Import/Delete Parts » d'une liste) ;
    ``bricklink`` : liste de recherche XML, pour connaître le prix des vraies pièces.
    ``notes`` signale les pièces ou couleurs sans équivalent sûr : dis-les à Alexandre.
    """
    from brick_factory.sources import exchange

    store = _store()
    path, made = exchange.save(store, store.version(project, version), format)
    return {"file": str(path), "pieces": made.pieces, "notes": made.notes}


@tool
def statistics() -> dict[str, Any]:
    """Pièces imprimées, filament (g) et heures : au total, par couleur, projet et mois.

    ``simulated`` : impressions de l'imprimante simulée, qui n'ont rien fabriqué.
    """
    from brick_factory.guide.statistics import statistics as compute

    result = compute(_store())
    for part in ("real", "simulated"):
        for name in ("colors", "projects"):
            result[part][name] = result[part][name][:10]
    return result


@tool
def project_create(name: str) -> dict[str, Any]:
    """Crée un projet vide. Renvoie son identifiant, à donner aux autres outils."""
    project = _store().create_project(name)
    return {"project": project.id, "name": project.name, "next": "model_build"}


@tool
def project_open(
    project: str, version: int | None = None, include_bricks: bool = False
) -> dict[str, Any]:
    """Résumé d'un projet : versions, liste de pièces, validation.

    Pour une forme 3D (forme-…) : ses volumes, à reprendre dans shape_build pour la corriger.
    ``include_bricks`` ajoute la liste des briques posées, dans l'ordre de leurs numéros
    (1, 2, 3…). Elle est longue pour un grand modèle : model_edit évite de la renvoyer.
    """
    from brick_factory import shapes
    from brick_factory.sources.set_import import load_check

    store = _store()
    found = store.project(project)
    if found.latest == 0:
        return {"project": found.id, "name": found.name, "versions": [], "next": "model_build"}
    shown = store.version(found.id, version)
    if shapes.is_shape(store, shown):
        about = shapes.recipe(store, shown).model_dump(mode="json", exclude_defaults=True)
        versions = [{"version": v.number, "note": v.note} for v in store.versions(found.id)]
        return {"project": found.id, "version": shown.number, "versions": versions, "shape": about}
    model: BrickModel = store.load_model(shown)
    check = load_check(store, shown)
    result: dict[str, Any] = {
        "project": found.id,
        "name": found.name,
        "version": shown.number,
        "versions": [{"version": v.number, "note": v.note} for v in store.versions(found.id)],
        "bricks_count": shown.bricks,
        "steps": model.steps,
        "bom": [{"part": r["part"], "color": r["color"], "count": r["count"]} for r in model.bom()],
        "approval": store.approval_status(shown).status,
    }
    if check is not None:
        result["inventory"] = _check_summary(check)
    if include_bricks:
        # Le numéro LDraw est accepté tel quel par model_build, y compris hors catalogue.
        result["bricks"] = [
            {
                "part": b.ldraw_id,
                "color": b.color_code,
                "x": b.x,
                "y": b.y,
                "z": b.z,
                "rot": b.rot,
                "step": b.step,
                **({"transform": b.transform} if b.transform else {}),
            }
            for b in model.bricks
        ]
    return result


@tool
def model_build(project: str, bricks: list[Brick], note: str = "") -> dict[str, Any]:
    """Enregistre une nouvelle version du modèle à partir de la liste complète des briques.

    x, y : coin avant gauche en tenons ; z : dessous en plaques (brique = 3) ;
    rot : 0, 90, 180 ou 270 ; step : étape de montage. ``check`` dit si le modèle se
    monte et tient. N'imprime rien.
    """
    from brick_factory import shapes
    from brick_factory.project.model import place

    store = _store()
    found = store.project(project)
    if found.latest:
        shapes.require_bricks(store, store.version(found.id))
    library = _library()
    # Un set importé apporte parfois ses propres pièces : la version suivante les reprend.
    embedded = store.load_model(store.version(found.id)).embedded if found.latest else {}
    model = place(found.name, bricks, library, library.root if library else None, embedded)
    version = store.add_version(found.id, model, model.to_ldraw(library), note)
    top = max(b.z for b in model.bricks)
    return {
        "project": found.id,
        "version": version.number,
        "bricks_count": version.bricks,
        "steps": model.steps,
        "footprint_studs": [
            max(b.x + b.size[0] for b in model.bricks) - min(b.x for b in model.bricks),
            max(b.y + b.size[1] for b in model.bricks) - min(b.y for b in model.bricks),
        ],
        "top_layer_z": top,
        "check": _check_result(store, version, library),
        "approval": "none",
        "next": "preview_open",
    }


def _check_result(store: Any, version: Any, library: LDrawLibrary | None) -> dict[str, Any]:
    """Bilan des contrôles. La version est déjà enregistrée : un échec ne doit pas la cacher."""
    from brick_factory.checks.report import check_version

    try:
        return check_version(store, version, library).summary()
    except BrickFactoryError as error:
        return {"status": "unknown", "problems": [{"text": str(error)}]}


@tool
def model_generate(
    project: str,
    file: str | None = None,
    example: str | None = None,
    photos: str | None = None,
    volumes: list[Volume] | None = None,
    shape: str | None = None,
    size: int = 24,
    color: str | None = None,
    colors: list[str] | None = None,
    max_colors: int = 6,
    slopes: bool = True,
    finish: Literal["studs", "smooth"] = "studs",
    hollow: bool = True,
    up: Literal["auto", "y", "z"] = "auto",
    turn: float | Literal["auto"] | None = None,
    stretch: tuple[float, float, float] = (1.0, 1.0, 1.0),
    trim: float = 0.0,
    attempt: int | None = None,
) -> dict[str, Any]:
    """Transforme une forme 3D en modèle en briques, et l'enregistre comme nouvelle version.

    ``project`` : projet existant, ou nom d'un projet à créer. Une seule source :
    ``file`` : chemin sur le Mac (.stl, .obj, .ply, .glb, .gltf, .off, .3mf) ;
    ``example`` : maison, voiture, arbre, boule, pyramide, tour, anneau, pont, table,
    champignon ; ``photos`` : nom d'un objet obtenu par source_from_photos (``attempt`` : un
    essai précis, le dernier par défaut) ; ``shape`` : forme dessinée par shape_build ;
    ``volumes`` : objet décrit par des volumes simples.
    Volumes : unité libre, x vers la droite, y vers le fond, z vers le haut, avant vers −y ;
    ``at`` est le centre du dessous. Exemple, un arbre : [{"shape": "cylinder",
    "size": [2, 2, 5], "color": "marron"}, {"shape": "ellipsoid", "size": [8, 8, 8],
    "at": [0, 0, 4], "color": "vert"}]. Les faire se toucher ou se chevaucher.
    ``hollow`` ouvre une boîte ou un cylindre (0.8 = paroi mince : tasse, vase, tour).
    ``size`` : plus grande dimension en tenons, de 4 à 100 (24 = 19 cm). ``color`` : une seule
    couleur (utile pour un STL, qui n'en a pas) ; ``colors`` : teintes autorisées ;
    ``max_colors`` : nombre maximal de teintes. ``slopes`` : pentes là où elles suivent mieux
    la forme. ``finish`` : « smooth » couvre le dessus de tuiles (plus de pièces).
    ``hollow`` : intérieur creux. ``up`` : axe vertical du fichier, si le modèle sort couché.
    ``turn`` : rotation sur place en degrés, ou « auto » (par défaut pour des photos) pour
    suivre la grille. ``stretch`` : proportions [largeur, profondeur, hauteur], après rotation.
    ``trim`` : part de la hauteur retirée en bas (0.05 enlève un socle mince).
    ``fidelity`` : 1 = même volume que la forme. N'imprime rien.
    """
    from brick_factory.engine.generate import Options, generate_version

    path, label = Path(file) if file else None, None
    if photos is not None:
        from brick_factory.sources import photo3d

        if file is not None:
            raise BrickFactoryError("donner une seule source : file ou photos")
        found, root = photo3d.load(get_settings(), photos, attempt)
        path, label = root / photo3d.MODEL, f"photos « {found.name} », essai {found.attempt}"
    options = Options(
        size=size,
        color=color,
        colors=colors,
        max_colors=max_colors,
        slopes=slopes,
        finish=finish,
        hollow=hollow,
        up=up,
        turn=turn if turn is not None else ("auto" if photos else 0.0),
        stretch=stretch,
        trim=trim,
        seal=photos is not None,
    )
    from brick_factory import shapes

    store, library = _store(), _library()
    version, made = generate_version(
        store,
        project,
        options,
        file=path,
        example=example,
        volumes=volumes,
        shape=shapes.find(store, shape) if shape else None,
        label=label,
        library=library,
    )
    return {
        "project": version.project_id,
        "version": version.number,
        "bricks_count": version.bricks,
        "size_mm": made.size_mm,
        "fidelity": made.fidelity,
        "colors": made.colors,
        "warnings": made.warnings,
        "check": _check_result(store, version, library),
        "approval": "none",
        "next": "preview_open",
    }


@picture_tool
def shape_build(
    name: str,
    volumes: list[Volume] | None = None,
    file: str | None = None,
    photos: str | None = None,
    size_mm: float = 100.0,
    color: str | None = None,
    description: str = "",
    up: Literal["auto", "y", "z"] = "auto",
) -> list[Any]:
    """Dessine une forme 3D lisse, sans briques, et en joint l'aperçu sous quatre angles.

    Pour une idée, poser d'abord les questions utiles et faire valider le résumé.
    ``name`` : nom de la forme ; le même nom crée la version suivante. Une seule source :
    ``volumes``, ``file`` (chemin sur le Mac : STL, OBJ, PLY, GLB, 3MF ; axe vertical ``up``)
    ou ``photos`` (nom d'un objet obtenu par source_from_photos).
    Volumes : comme dans model_generate, de préférence en millimètres. x vers la droite, y vers
    le fond, z vers le haut, l'avant vers −y ; ``at`` est le centre du dessous. ``cut`` retire
    le volume de tous ceux donnés avant lui (trou, encoche, logement) : le faire dépasser un peu
    de la surface percée. ``tilt`` incline autour de x puis de y. ``top`` rétrécit le dessus.
    Les volumes doivent se chevaucher un peu pour ne former qu'un bloc, posé sur une base plate.
    ``size_mm`` : plus grande dimension finale ; elle met tout le dessin à l'échelle, donc la
    donner égale à celle des volumes pour garder leurs cotes. ``color`` : filament proposé.
    ``description`` : résumé validé par Alexandre. N'imprime rien.
    """
    from brick_factory import shapes

    path, origin = Path(file) if file else None, None
    if photos is not None:
        from brick_factory.sources import photo3d

        if file is not None:
            raise BrickFactoryError("donner une seule source : file ou photos")
        found, root = photo3d.load(get_settings(), photos)
        path, origin = root / photo3d.MODEL, f"photos « {found.name} », essai {found.attempt}"
    store = _store()
    version = shapes.create(
        store,
        name,
        volumes=volumes,
        file=path,
        up=up,
        size_mm=size_mm,
        color=color,
        description=description,
        origin=origin,
        scan=photos is not None,
    )
    report = shapes.describe(store, version)
    del report["colors"], report["description"]
    report["next"] = (
        f"comparer l'aperçu à la demande, preview_open(project={version.project_id!r}), puis "
        f"demander l'accord d'Alexandre avant model_generate(project, shape={report['name']!r}) "
        f"ou fabrication_plan({version.project_id!r}, size_mm=…, color=…)"
    )
    return [report, _picture(shapes.preview(store, version))]


def _picture(image: Any) -> Image:
    """Petite image jointe à la réponse, pour que Claude voie ce dont il parle."""
    import io

    data = io.BytesIO()
    image.convert("RGB").save(data, "JPEG", quality=80)
    return Image(data=data.getvalue(), format="jpeg")


@picture_tool
def photos_check(photos: list[str]) -> list[Any]:
    """Montre des photos du Mac sur une planche numérotée et contrôle leur qualité.

    ``photos`` : 1 à 12 chemins (JPEG, PNG, WebP, HEIC d'iPhone). N'envoie rien sur Internet.
    ``best`` : la plus nette ; c'est à toi de juger l'angle, le cadrage et le fond sur la
    planche. Ensuite : source_from_photos.
    """
    from brick_factory.sources.photos import best_photo, check_photos

    checks, sheet = check_photos([Path(p) for p in photos])
    report = {
        "photos": [
            {"number": c.number, "name": c.name, "score": c.score, "notes": c.notes} for c in checks
        ],
        "best": best_photo(checks).number,
        "next": "source_from_photos",
    }
    return [report, _picture(sheet)]


@picture_tool
def source_from_photos(
    name: str,
    photos: list[str],
    main: int | None = None,
    service: Literal["auto", "trellis2", "trellis", "tripo"] = "auto",
    crop: tuple[float, float, float, float] | None = None,
    seed: int = 0,
) -> list[Any]:
    """Transforme des photos d'un objet en objet 3D, par un service en ligne gratuit.

    Envoie des copies des photos employées, sans lieu ni date, à Hugging Face ou à Tripo.
    ``name`` : nom court de l'objet, à redonner à photos_status et model_generate.
    ``main`` : numéro de la photo principale (la plus nette sinon). ``crop`` : zone de cette
    photo à garder, [gauche, haut, droite, bas] entre 0 et 1, s'il y a d'autres objets.
    ``service`` : « trellis2 » (le meilleur, une photo), « trellis » (jusqu'à 6 vues du même
    objet), « tripo » (avec sa clé ; plusieurs photos : face, gauche, dos, droite, dans cet
    ordre), ou « auto », qui passe au suivant si l'un refuse. ``seed`` : un autre nombre
    donne une autre variante ; chaque essai est gardé.

    status : « ready » (aperçu joint, à comparer aux photos), « running » (appeler
    photos_status) ou « failed », avec la raison.
    """
    from brick_factory.sources import photo3d

    request = photo3d.Request(
        photos=[Path(p) for p in photos], main=main, service=service, crop=crop, seed=seed
    )
    photo3d.start(get_settings(), name, request)
    return _photo_status(name, _NOTICE_WAIT_S)


@picture_tool
def photos_status(name: str) -> list[Any]:
    """Avancement d'une reconstruction, puis aperçu de l'objet 3D sous quatre angles."""
    return _photo_status(name, _NOTICE_WAIT_S)


def _photo_status(name: str, wait_s: float) -> list[Any]:
    from PIL import Image as Pictures

    from brick_factory.sources import photo3d

    settings = get_settings()
    report = photo3d.status(settings, name, wait_s)
    if report["status"] == "running":
        report["next"] = "photos_status"
    if report["status"] == "failed":
        report["next"] = (
            "sans attendre : model_generate(volumes=…) d'après ce que tu vois sur les photos, ou "
            "Alexandre dépose la photo sur huggingface.co/spaces/microsoft/TRELLIS.2, télécharge "
            "le .glb, puis model_generate(file=…)"
        )
    if report["status"] != "ready":
        return [report]
    done, root = photo3d.load(settings, name)
    report |= {
        "name": done.name,
        "attempt": done.attempt,
        "service": done.service,
        "photos_used": done.photos,
        "file": str(root / photo3d.MODEL),
        "warnings": done.warnings,
        "next": f"model_generate(project, photos={done.name!r})",
    }
    with Pictures.open(root / photo3d.PREVIEW) as image:
        return [report, _picture(image)]


@tool
def model_check(project: str, version: int | None = None) -> dict[str, Any]:
    """Contrôle un modèle : collisions, pièces flottantes, liaisons faibles, stabilité.

    status : ok, warning, error, ou loose (planche de pièces non assemblée). Les pièces
    sont citées par leur numéro (à partir de 1), utilisable dans model_edit.
    ``max_stud_load`` : effort du tenon le plus chargé, 1 = il lâche.
    """
    from brick_factory.checks.report import check_version

    store = _store()
    target = store.version(project, version)
    found = check_version(store, target, _library()).summary(limit=20)
    return {"project": target.project_id, "version": target.number, **found}


@tool
def model_edit(
    project: str, edits: list[Edit], version: int | None = None, note: str = ""
) -> dict[str, Any]:
    """Modifie un modèle et crée une nouvelle version ; l'ancienne reste.

    Chaque modification : ``action`` (recolor, move, delete, replace, add) et ``select``
    pour viser des pièces par numéros, type, couleur, étape ou zone (conditions cumulées).
    Exemples : {"action": "recolor", "select": {"color": "rouge"}, "color": "gris foncé"} ;
    {"action": "move", "select": {"pieces": [12]}, "dx": 1}. Les sélections portent
    toujours sur la version de départ (``version``, la dernière par défaut). N'imprime rien.
    """
    from brick_factory.project.edit import apply_edits
    from brick_factory.project.model import place

    store, library = _store(), _library()
    start = store.version(project, version)
    model: BrickModel = store.load_model(start)
    bricks, report = apply_edits(model, edits, library)
    root = library.root if library else None
    changed = place(model.title, bricks, library, root, model.embedded)
    text = note or f"Depuis la version {start.number} : {', '.join(report)}"
    done = store.add_version(start.project_id, changed, changed.to_ldraw(library), text)
    return {
        "project": done.project_id,
        "version": done.number,
        "changes": report,
        "bricks_count": done.bricks,
        "check": _check_result(store, done, library),
        "approval": "none",
        "next": "preview_open",
    }


#: Attente avant de rendre la main à Claude, qui coupe un appel trop long.
_NOTICE_WAIT_S = 40.0


def _remade(store: Any, project: str, wait_s: float = _NOTICE_WAIT_S) -> dict[str, Any]:
    """Résultat du calcul lancé pour ce projet, ou « running » s'il dure."""
    import time

    from brick_factory import remix
    from brick_factory.engine import variants

    end = time.monotonic() + wait_s
    while (state := remix.state(store, project))["status"] == "running":
        if time.monotonic() > end:
            return {"project": project, **state, "next": "model_progress"}
        time.sleep(0.3)
    if state["status"] == "failed":
        raise BrickFactoryError(state["error"])
    if state["status"] == "idle":
        return {"project": project, "status": "idle"}
    version = store.version(project, state["version"])
    result = {
        "project": version.project_id,
        "version": version.number,
        "status": "done",
        "bricks_count": version.bricks,
        "notes": state["notes"],
    }
    if state["action"] == "variants":
        result["variants"] = variants.listing(store, version.project_id)
        return {**result, "next": "preview_open(project, version=…)"}
    if state["action"] == "motion":
        from brick_factory.engine import motion

        if moving := motion.load(store, version):
            result["joints"] = [{"name": j.name, "range_degrees": j.range} for j in moving.joints]
            result["to_buy"] = moving.to_buy
    return {**result, "check": _check_result(store, version, _library()), "next": "preview_open"}


@tool
def model_variants(project: str, version: int | None = None) -> dict[str, Any]:
    """Propose trois versions d'un modèle : compacte, détaillée, économe en pièces.

    Chacune est une nouvelle version ; ``variants`` les compare au modèle de départ (pièces,
    grammes, taille, fidélité à la forme). Montre-les, puis laisse Alexandre choisir. N'imprime
    rien.
    """
    from brick_factory import remix

    store = _store()
    start = store.version(project, version)
    remix.start(store, start.project_id, remix.Wish(action="variants", version=start.number))
    return _remade(store, start.project_id)


@tool
def model_from_stock(
    project: str, version: int | None = None, size: int | None = None, take_apart: bool = False
) -> dict[str, Any]:
    """Refait un modèle avec les seules pièces déjà imprimées, sans rien imprimer.

    Plus petit que demandé si le stock ne suffit pas, et dans les couleurs disponibles.
    ``size`` : plus grand côté en tenons. ``take_apart`` : compter aussi les pièces des modèles
    montés, à demander d'abord à Alexandre. Le stock se corrige avec inventory_update.
    """
    from brick_factory import remix

    store = _store()
    start = store.version(project, version)
    wish = remix.Wish(action="stock", version=start.number, size=size, take_apart=take_apart)
    remix.start(store, start.project_id, wish)
    return _remade(store, start.project_id)


@tool
def model_animate(
    project: str,
    kind: Literal["roues", "tourelle", "couvercle", "hélice"],
    version: int | None = None,
    level: float | None = None,
    motor: bool = False,
    size: int | None = None,
) -> dict[str, Any]:
    """Refait un modèle avec un mécanisme : roues, tourelle, couvercle ou hélice.

    ``level`` : hauteur de la coupure (tourelle, couvercle) ou de l'axe (hélice), de 0,05 à
    0,95 ; vide : trouvée toute seule. ``motor`` (hélice) : garde la place d'un moteur du
    commerce, cité dans ``to_buy``. ``size`` : plus grand côté en tenons. Le jeu des pièces
    mobiles n'a jamais été essayé en vrai : dis-le avant une impression.
    """
    from brick_factory import remix
    from brick_factory.engine.motion import Mechanism

    store = _store()
    start = store.version(project, version)
    motion = Mechanism(kind=kind, level=level, motor=motor)
    wish = remix.Wish(action="motion", version=start.number, size=size, motion=motion)
    remix.start(store, start.project_id, wish)
    return _remade(store, start.project_id)


@tool
def model_progress(project: str) -> dict[str, Any]:
    """Suite de model_variants, model_from_stock ou model_animate quand ils durent."""
    store = _store()
    return _remade(store, store.project(project).id)


@tool
def model_recolor(
    project: str,
    palette: str | None = None,
    changes: dict[str, str] | None = None,
    version: int | None = None,
) -> dict[str, Any]:
    """Change les couleurs d'un modèle sans le recalculer, dans une nouvelle version.

    ``palette`` : Océan, Forêt, Automne, Bonbon, Désert, Espace, Couleurs vives ou Noir et
    blanc. Ou ``changes`` : {"rouge": "bleu foncé"}. Mêmes pièces, mêmes places. N'imprime rien.
    """
    from brick_factory.project import palettes

    store = _store()
    wanted: dict[int | str, int | str] = {o: n for o, n in (changes or {}).items()}
    done, report = palettes.recolor_version(
        store, store.version(project, version), _library(), palette=palette, changes=wanted
    )
    return {
        "project": done.project_id,
        "version": done.number,
        "changes": report,
        "next": "preview_open",
    }


@picture_tool
def mosaic_create(project: str, photo: str, options: Mosaic | None = None) -> list[Any]:
    """Transforme une photo du Mac en mosaïque de plots ronds sur une plaque.

    Tout se passe sur le Mac : la photo n'est envoyée nulle part ni gardée. ``options`` :
    width et height (16, 32, 48 ou 64 tenons ; 32 = 26 cm), tones (gris, couleurs, sépia),
    max_colors (une bobine chacune), dither, contrast, brightness, zoom, et x, y pour cadrer
    (0 à 1). Un visage de près, bien éclairé, sur fond simple. Regarde l'aperçu avant de le
    montrer, et refais-la au besoin : chaque appel crée une version.
    """
    from brick_factory.engine import mosaic

    made, grid = mosaic.create(_store(), project, Path(photo), options or Mosaic(), _library())
    facts = {
        "project": made.project_id,
        "version": made.number,
        **mosaic.facts(grid),
        "next": "preview_open",
    }
    return [facts, Image(data=mosaic.picture(grid), format="png")]


@tool
def minifig_create(project: str, minifig: Minifig) -> dict[str, Any]:
    """Crée une minifig à son goût : visage, coiffure, couleurs, motif, accessoire.

    Champs : skin, hair, hair_color, face, extra, torso_color, arms_color, motif, text (3
    lettres au plus sur le torse), hips_color, legs_color, tool, tool_color. Un choix inconnu
    est refusé avec la liste des choix possibles. Buse de 0,2 mm conseillée : fabrication_plan
    la choisit d'office. Le relief s'imprime dans la couleur de la pièce, à peindre ensuite.
    """
    from brick_factory.engine import minifig as figures

    store, library = _store(), _library()
    made = figures.create(store, project, minifig, library)
    return {
        "project": made.project_id,
        "version": made.number,
        "bricks_count": made.bricks,
        "check": _check_result(store, made, library),
        "next": "preview_open",
    }


def _giant_summary(found: dict[str, Any]) -> dict[str, Any]:
    """L'essentiel d'un set géant : la liste des sections et des bras reste dans l'app."""
    if found["status"] != "done":
        return {k: found[k] for k in ("id", "status", "progress", "error") if k in found}
    solid = found["solidity"]
    frame = solid["frame"]
    return {
        "id": found["id"],
        "status": "done",
        "holds": solid["holds"],
        "structure": found["about"],
        "problems": solid["problems"],
        "warnings": [*solid["warnings"], *found["warnings"]],
        "size_m": found["size_m"],
        "kg": found["kg"],
        "pieces": found["pieces"],
        "storeys": found["storeys"],
        "sections": len(found["sections"]),
        "sections_made": len(found["made"]),
        "cost_eur": found["cost"],
        "print_days": found["print_days"],
        "stud_load": solid["load"],
        "tipping": solid["tipping"],
        "base_m": solid["base_m"],
        "ballast_kg": solid["ballast_kg"],
        "frame": frame and {k: v for k, v in frame.items() if k != "cuts"},
        "app_page": f"#geant/{found['id']}",
    }


@tool
def giant_create(
    name: str,
    height_m: float,
    tree: giants.Tree | None = None,
    project: str | None = None,
    volumes: list[Volume] | None = None,
    file: str | None = None,
    place: Literal["intérieur", "extérieur"] = "intérieur",
    structure: Literal["auto", "briques", "colle", "armature", "armature et colle"] = "auto",
    wall: int = 2,
    color: str | None = None,
) -> dict[str, Any]:
    """Calcule un set géant (0,5 à 10 m) et sa solidité une fois construit.

    Une seule forme : ``tree`` (spread, trunk, leaves, accent ; d'office si rien n'est donné),
    ``project`` (forme 3D ou modèle né d'une forme), ``volumes`` (comme shape_build, agrandis à
    la hauteur voulue) ou ``file``. ``structure`` « auto » garde le montage le plus simple qui
    tient, avec une armature en acier au-dessus de 2 m. ``wall`` : parois, 2 à 6 tenons. Le même
    nom remplace le calcul précédent. Une à cinq minutes : si status vaut « running », appeler
    giant_status.
    """
    store = _store()
    wish = giants.Wish(
        name=name,
        height_m=height_m,
        tree=tree,
        project=project,
        volumes=volumes,
        file=file,
        place=place,
        structure=structure,
        wall=wall,
        color=color,
    )
    begun = giants.start(store, wish)
    return _giant_summary(giants.wait(store, begun["id"], _NOTICE_WAIT_S))


@tool
def giant_status(name: str | None = None) -> dict[str, Any]:
    """Suit le calcul d'un set géant et redonne son bilan. Sans nom : la liste."""
    store = _store()
    if name is None:
        return {"giants": giants.listing(store.settings)}
    return _giant_summary(giants.wait(store, name, _NOTICE_WAIT_S))


@tool
def giant_section(name: str, number: int) -> dict[str, Any]:
    """Met une section d'un set géant en briques (numérotées de bas en haut, à partir de 1).

    Elle devient une version du projet « <nom> sections ». Déjà faite, elle est redonnée.
    Posée seule, elle peut se déboîter (model_check le dit) : elle compte sur ses voisines et
    sur l'armature. La caler par-dessous pendant le montage.
    """
    made, notes = giants.make_section(_store(), name, number, _library())
    return {
        "project": made.project_id,
        "version": made.number,
        "bricks_count": made.bricks,
        "notes": notes,
        "next": "preview_open",
    }


@tool
def instructions_build(
    project: str,
    version: int | None = None,
    page_format: Literal["A4", "A5", "screen"] | None = None,
    max_pieces: int | None = None,
    adjustments: list[Adjustment] | None = None,
    restart: bool = False,
) -> dict[str, Any]:
    """Produit ou retouche la notice de montage d'un projet : PDF, et fichier LDraw à étapes.

    Pour un set LEGO par son numéro, préférer set_instructions.

    Ordre de montage, sous-ensembles et vues sont calculés, puis la notice est rejouée pour
    vérifier que chaque pièce est posable, reliée et visible. status « running » : le calcul
    continue, appeler instructions_status.

    Les mêmes étapes s'assemblent en 3D dans la visionneuse, qui donne aussi les pièces par
    sachet. Pour l'iPhone ou l'iPad, Alexandre ouvre lui-même le lien : page Modèle, « Suivre
    sur iPhone ou iPad ».

    ``page_format`` : A4 par défaut, ou celui de la notice déjà faite.
    ``max_pieces`` : pièces par étape (6 par défaut ; 3 ou 4 pour un enfant).
    ``adjustments`` : retouches d'une notice déjà faite, visées par leur numéro actuel, par
    exemple [{"step": "12", "action": "split"}, {"step": "A3", "action": "turn",
    "azimuth": 128}]. Les retouches restent d'un appel à l'autre ; ``restart`` les oublie.
    ``to_check`` : étapes à regarder (unsure : pose non vérifiable sur une pièce mesurée).
    """
    from brick_factory.instructions import build as notices

    store = _store()
    return _build_notice(
        store,
        notices.find_version(store, project, version, _library()),
        page_format,
        max_pieces,
        adjustments=adjustments or [],
        restart=restart,
    )


@tool
def set_instructions(
    set_number: str,
    file: str | None = None,
    urls: list[str] | None = None,
    page_format: Literal["A4", "A5", "screen"] | None = None,
    max_pieces: int | None = None,
) -> dict[str, Any]:
    """Télécharge sur le Mac la notice d'un set LEGO, à partir de son seul numéro.

    À utiliser dès qu'Alexandre demande la notice, le plan ou les étapes d'un set, sans
    set_search ni recherche web avant. L'outil prend le PDF officiel que LEGO met en
    téléchargement gratuit, sinon un scan d'Internet Archive. Si la communauté LDraw a publié
    un modèle 3D du set, il calcule plutôt un PDF illustré à partir de ce modèle.

    status :
    - « ready » : notice calculée. Retouches : instructions_build(project, adjustments=…).
    - « running » : calcul en cours, appeler instructions_status avec le ``project`` rendu.
    - « found » : notice d'origine trouvée. Donner ``files`` et ``page`` ; vérifier que
      ``title`` est bien le set demandé.
    - « downloading » : rappeler set_instructions avec le même numéro.
    - « not_found » : continuer sur le web en suivant ``next``, puis rappeler avec ``urls``.

    ``urls`` : adresses directes trouvées sur le web. Soit des PDF, soit les images des pages
    dans l'ordre (réunies en un PDF), soit un modèle 3D .io, .ldr ou .mpd.
    ``file`` : modèle 3D .io, .ldr ou .mpd déjà sur le Mac.
    """
    from brick_factory.errors import NoModelError
    from brick_factory.instructions.build import check_ready
    from brick_factory.sources import manuals
    from brick_factory.sources.rebrickable_catalog import set_number as full_number
    from brick_factory.sources.set_import import load_check, set_version

    settings, number = get_settings(), full_number(set_number)
    if urls:
        manuals.start(settings, number, urls)
        if not manuals.wait(settings, number, _NOTICE_WAIT_S):
            return _downloading(number)
        given = manuals.saved(settings, number)
        if given is not None and given.page == urls[0]:
            return _manual_summary(given)
        if "Modèle 3D importé" not in manuals.last_words(settings, number):
            raise BrickFactoryError(manuals.last_words(settings, number) or "échec inconnu")
    library = _library()
    if library is None:
        raise BrickFactoryError("bibliothèque LDraw absente : lancer uv run bf setup ldraw")
    store = _store()
    try:
        target = set_version(number, store, library, Path(file) if file else None)
        check_ready(store, target, library)
    except NoModelError:
        return _original_manual(number)
    result = _build_notice(store, target, page_format, max_pieces)
    check = load_check(store, target)
    if check is not None and check.status == "different":
        result["inventory"] = _check_summary(check)
    return result


def _original_manual(number: str) -> dict[str, Any]:
    """Notice d'origine : trouvée ici, sinon la marche à suivre pour que Claude continue."""
    from brick_factory.errors import NotFoundError
    from brick_factory.sources import manuals

    settings = get_settings()
    if not manuals.wait(settings, number, _NOTICE_WAIT_S):
        return _downloading(number)
    try:
        manual = manuals.find(settings, number)
    except NotFoundError as error:
        return {"status": "not_found", "set": number, "searched": str(error), "next": _KEEP_GOING}
    if not manuals.is_complete(settings, manual):
        manuals.start(settings, number)
        if not manuals.wait(settings, number, _NOTICE_WAIT_S):
            return _downloading(number)
        if not manuals.is_complete(settings, manual):
            reason = manuals.last_words(settings, number)
            return {
                "status": "not_found",
                "set": number,
                "searched": f"trouvée sur {manual.page}, mais non téléchargée : {reason}",
                "next": _KEEP_GOING,
            }
    return _manual_summary(manual)


def _manual_summary(manual: Any) -> dict[str, Any]:
    from brick_factory.sources import manuals

    result = {
        "status": "found",
        "set": manual.set_number,
        "source": manual.source,
        "page": manual.page,
        "files": [str(path) for path in manuals.files(get_settings(), manual)],
    }
    if manual.title:
        result["title"] = manual.title
    if manual.warnings:
        result["warnings"] = manual.warnings
    return result


def _downloading(number: str) -> dict[str, Any]:
    return {"status": "downloading", "set": number, "next": "rappeler set_instructions sans urls"}


#: Suite de la recherche, quand nos sources n'ont rien.
_KEEP_GOING = """\
Continue sur le web sans attendre Alexandre, jusqu'à avoir essayé toutes ces pistes :
1. le numéro et le nom du set avec « instructions », « building instructions pdf »,
   « notice », « Bauanleitung », « scan » ;
2. les sites de collectionneurs : worldbricks.com, brickinstructions.com,
   letsbuilditagain.com, peeron.com, bricks.argz.com, et archive.org ;
3. l'autre numéro du même set : beaucoup d'anciens sets en ont un différent en Europe et aux
   États-Unis (497 et 928, par exemple). S'il existe, rappelle set_instructions avec lui ;
4. un modèle 3D : le numéro avec « .io », « Studio », « LDraw », « .mpd », et l'index
   Eurobricks « Official LEGO sets made in LDD / LDraw ».
Ouvre les pages, vérifie que c'est le bon set, relève les adresses directes des fichiers et
rappelle set_instructions(set_number, urls=[…]). Si un site refuse le téléchargement, donne sa
page à Alexandre et garde-la avec set_library(set_number, page). Ne contourne ni paiement,
ni compte, ni protection. Si rien ne convient, dis ce que tu as essayé, sans inventer d'étapes."""


def _build_notice(
    store: Any, target: Any, page_format: str | None, max_pieces: int | None, **options: Any
) -> dict[str, Any]:
    from brick_factory.instructions import build as notices

    if max_pieces is not None and not 1 <= max_pieces <= 20:
        raise BrickFactoryError("max_pieces va de 1 à 20")
    # Une demande répétée pendant le calcul attend la suite, au lieu d'une erreur.
    if options.get("adjustments") or notices.status(store, target)["status"] != "running":
        notices.start(
            store, target, _library(), page_format=page_format, max_pieces=max_pieces, **options
        )
    return notices.status(store, target, wait_s=_NOTICE_WAIT_S)


@tool
def instructions_status(project: str, version: int | None = None) -> dict[str, Any]:
    """Avancement ou résultat de la notice : none, running, ready ou failed."""
    from brick_factory.instructions import build as notices

    store = _store()
    return notices.status(store, store.version(project, version), wait_s=_NOTICE_WAIT_S)


#: Lignes montrées par liste dans un résumé ; le reste est compté.
_SUMMARY_LINES = 12


def _check_summary(check: InventoryCheck) -> dict[str, Any]:
    """Contrôle d'inventaire, listes courtes."""

    def short(lines: list[str]) -> list[str]:
        more = len(lines) - _SUMMARY_LINES
        return lines if more <= 0 else [*lines[:_SUMMARY_LINES], f"… et {more} autres lignes"]

    def pieces(rows: list[Difference]) -> list[str]:
        return short([f"{r.count}× {r.part} {r.name}, {r.color}" for r in rows])

    def pairs(rows: list[Equivalence]) -> list[str]:
        return short([f"{r.count}× {r.official} = {r.model} ({r.reason})" for r in rows])

    summary: dict[str, Any] = {
        "set": check.set_number,
        "layout": check.layout,
        "status": check.status,
        "official_parts": check.official,
        "matched": check.matched,
        "missing": pieces(check.missing),
        "extra": pieces(check.extra),
        "other_color": pairs(check.colors),
        "equivalents": pairs(check.equivalents),
        "stickers_not_modelled": check.stickers,
    }
    return {key: value for key, value in summary.items() if value or value == 0}


@tool
def set_library(
    limit: int = 10,
    missing: Literal["notice", "photo"] = "notice",
    set_number: str | None = None,
    page: str | None = None,
    photo: str | None = None,
) -> dict[str, Any]:
    """Bibliothèque de tous les sets LEGO : ce qui reste introuvable, à chercher sur le web.

    Sans ``set_number`` : les ``limit`` premiers sets sans notice (avec le nombre de sets dans
    chaque état : found, pending, waiting, claude), ou sans photo avec ``missing="photo"``.
    Pour une notice, chercher sur le web puis donner les fichiers à
    ``set_instructions(set_number, urls=[…])``.

    Avec ``set_number`` : garde ``page``, page web qui montre la notice quand le site ne permet
    pas de télécharger le fichier, ou ``photo``, adresse directe d'une image du set (JPEG, PNG,
    WebP). Ouvrir d'abord la page et vérifier le numéro et le nom : jamais un set voisin, une
    image générée ou une création de fan. Dans le doute, ne rien enregistrer.
    """
    from brick_factory.guide import catalog
    from brick_factory.sources import notice_links

    settings = get_settings()
    if (set_number is None) != (page is None and photo is None):
        raise BrickFactoryError("donner set_number avec page ou photo, ou aucun des trois")
    if set_number is not None:
        info = catalog.one(settings, set_number)
        if photo is not None:
            catalog.add_photo(settings, info.number, photo)
        if page is not None:
            notice_links.record(settings, info.number, page)
        saved = {"page": page, "photo": photo}
        kept = {key: value for key, value in saved.items() if value is not None}
        return {"status": "saved", "set": info.number, "name": info.name, **kept}
    limit = max(1, min(limit, 50))
    if missing == "photo":
        return catalog.without_photo(settings, limit)
    return catalog.for_claude(settings, limit)


@tool
def set_search(
    query: str,
    min_parts: int | None = None,
    max_parts: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Cherche un set LEGO existant par numéro ou par nom (anglais), hors ligne.

    Inutile pour une notice quand le numéro est connu : appeler set_instructions.

    ``min_parts`` et ``max_parts`` limitent la taille. Le résultat ne dit pas si un
    modèle LDraw existe : set_import le vérifie.
    """
    from brick_factory.sources.rebrickable_catalog import Catalog

    found = Catalog().search(
        query,
        min_parts=min_parts,
        max_parts=max_parts,
        year_from=year_from,
        year_to=year_to,
        limit=max(1, min(limit, 50)),
    )
    return {
        "total": found.total,
        "sets": [
            {"set": s.number, "name": s.name, "year": s.year, "theme": s.theme, "parts": s.parts}
            for s in found.sets
        ],
    }


@tool
def set_import(
    set_number: str, file: str | None = None, model: str | None = None
) -> dict[str, Any]:
    """Importe un set existant : modèle LDraw de l'OMR, contrôle de l'inventaire, projet.

    Sans modèle dans l'OMR, ``layout`` vaut « parts » : le projet contient les pièces du
    set, rangées par couleur et **non assemblées**. Le dire clairement, donner le lien de
    la notice et proposer ``file`` si Alexandre a un modèle.

    ``file`` : fichier Studio .io, .ldr ou .mpd du Mac à la place de l'OMR ; ``model`` : nom d'un
    modèle secondaire du set (library.ldraw.org/omr/sets), sinon le principal. Le
    contrôle vaut « exact » (mêmes numéros), « equivalent » (tout y est, avec les
    rapprochements listés) ou « different ». Usage strictement personnel. N'imprime rien.
    Pour une partie du set seulement (le vaisseau, une figurine) : set_part ensuite.
    """
    from brick_factory.sources.set_import import import_set, instructions_url

    library = _library()
    if library is None:
        raise BrickFactoryError("bibliothèque LDraw absente : lancer uv run bf setup ldraw")
    path = Path(file) if file else None
    done = import_set(set_number, _store(), library, file=path, model_name=model)
    result: dict[str, Any] = {
        "project": done.version.project_id,
        "version": done.version.number,
        "bricks_count": done.version.bricks,
        "steps": done.model.steps,
        "source": done.version.note,
    }
    if done.info is not None:
        result["set"] = {"name": done.info.name, "year": done.info.year, "url": done.info.url}
    if done.check is not None:
        result["inventory"] = _check_summary(done.check)
        if done.check.layout == "parts":
            result["instructions"] = instructions_url(done.check.set_number)
    return {**result, "warnings": done.warnings, "next": "preview_open"}


#: Parties montrées dans un résumé ; les autres restent accessibles par leur nom ou numéro.
_SHOWN_SECTIONS = 40


@tool
def set_part(project: str, part: str | None = None, version: int | None = None) -> dict[str, Any]:
    """Isole une partie d'un set importé par set_import : le vaisseau, une aile, une figurine.

    Sans ``part`` : liste les parties du modèle 3D (numéro, nom, pièces, couleurs ; ``inside`` :
    numéro de la partie qui la contient). Avec ``part``, nom ou numéro de la liste : crée un
    projet à part, à passer à instructions_build et fabrication_plan ; le set entier ne change
    pas. Les noms viennent de l'auteur du modèle, souvent en anglais : traduire la demande. S'ils
    ne disent rien (subModel-3), montrer la liste à Alexandre et le laisser choisir.
    N'imprime rien.
    """
    from brick_factory.sources.set_sections import list_sections, make_part

    store, library = _store(), _library()
    if library is None:
        raise BrickFactoryError("bibliothèque LDraw absente : lancer uv run bf setup ldraw")
    if part is None:
        listed = list_sections(store, library, project, version)
        # Les plus grandes d'abord quand il faut choisir, puis dans l'ordre du modèle.
        largest = sorted(listed.sections, key=lambda s: -s.pieces)[:_SHOWN_SECTIONS]
        result: dict[str, Any] = {
            "project": listed.project,
            "version": listed.version,
            "parts_count": len(listed.sections),
            "parts": [
                {
                    "number": s.number,
                    "name": s.name,
                    "pieces": s.pieces,
                    "colors": s.colors,
                    **({"copies": s.copies} if s.copies > 1 else {}),
                    **({"inside": s.inside} if s.inside else {}),
                }
                for s in sorted(largest, key=lambda s: s.number)
            ],
            "warnings": listed.warnings,
        }
        if not listed.sections:
            result["next"] = "modèle non divisé : model_edit, par étapes ou par couleur"
        return result
    done = make_part(store, library, project, part, version)
    return {
        "project": done.version.project_id,
        "version": done.version.number,
        "part": done.section.name,
        "bricks_count": done.version.bricks,
        "steps": done.model.steps,
        "check": _check_result(store, done.version, library),
        "warnings": done.warnings,
        "next": "preview_open",
    }


@tool
def preview_open(
    part: str | None = None,
    color: str = "rouge",
    project: str | None = None,
    version: int | None = None,
    mode: Literal["model", "exploded", "defects", "instructions", "plates"] = "model",
    step: str | None = None,
    plate: int = 1,
) -> dict[str, Any]:
    """Montre une pièce ou un projet dans la visionneuse 3D, et ouvre le navigateur si besoin.

    Donner soit ``part`` (``brick_2x4``, ``3001``) avec ``color`` (nom français ou
    code LDraw), soit ``project`` avec ``version`` (la dernière par défaut).
    ``mode="exploded"`` écarte les pièces ; ``mode="defects"`` met en avant celles que
    model_check signale ; ``mode="instructions"`` feuillette la notice, à l'étape ``step``
    (« 12 », ou « A3 » dans le sous-ensemble A) ; ``mode="plates"`` montre le plateau
    d'impression ``plate``, avec sa durée et sa validation.
    """
    from brick_factory.api.launcher import show
    from brick_factory.parts.colors import resolve_color
    from brick_factory.parts.placement import resolve_part

    if (part is None) == (project is None):
        raise BrickFactoryError("donner soit part, soit project")
    store = _store()
    view: dict[str, Any]
    if part is not None:
        library = _library()
        found = resolve_part(part, library)
        tint = resolve_color(color, library.root if library else None)
        shown = {"showing": f"{found.name}, {tint.name}"}
        view = {"kind": "part", "part": found.ldraw_id, "color": str(tint.code)}
    else:
        target = store.version(project, version)
        shown = {"showing": f"{target.project_id}, version {target.number}"}
        view = {"kind": "project", "project": target.project_id, "version": target.number}
        if mode == "instructions":
            from brick_factory.instructions import build as notices

            plan = notices.load_plan(store, target)
            if plan is None or notices.load(store, target) is None:
                raise BrickFactoryError("pas encore de notice : appeler instructions_build")
            view["step"] = plan.label(*(plan.find(step) if step else plan.flow[0]))
        if mode == "plates":
            from brick_factory.fabrication import build as fabrication

            view["plate"] = fabrication.require(store, target).plate(plate).number
            shown["showing"] += f", plateau {plate}"
    opened = show(get_settings())
    store.set_view(**view, mode=mode)
    return {**shown, **opened}


@tool
def approval_status(project: str, version: int | None = None) -> dict[str, Any]:
    """Lit la validation faite par Alexandre dans la visionneuse (lecture seule).

    status : none (pas validé), valid, expired, revoked, modified (fichiers changés
    depuis). Une validation de modèle n'autorise pas une impression : celles des plateaux
    sont dans fabrication_status.
    """
    store = _store()
    target = store.version(project, version)
    status = store.approval_status(target)
    return {
        "project": target.project_id,
        "version": target.number,
        "latest_version": store.project(target.project_id).latest,
        "kind": "model",
        "status": status.status,
        "approved_at": status.approved_at,
        "expires_at": status.expires_at,
    }


# --- Fabrication (P6) --------------------------------------------------------------------


def _fabrication_status(store: Any, target: Any) -> dict[str, Any]:
    from brick_factory.fabrication import build as fabrication

    return fabrication.status(store, target, wait_s=_NOTICE_WAIT_S)


@tool
def fabrication_plan(
    project: str,
    version: int | None = None,
    layer_height: float | None = None,
    spares: bool = True,
    use_stock: bool | None = None,
    max_pieces: int | None = None,
    calibration: str | None = None,
    size_mm: float | None = None,
    color: str | None = None,
    infill: int | None = None,
    nozzle: float | None = None,
) -> dict[str, Any]:
    """Range les pièces d'un projet sur des plateaux : une couleur par plateau. N'imprime rien.

    Les plateaux suivent l'ordre de la notice : le premier sert aux premières étapes.
    ``spares`` : 5 % de petites pièces en plus. ``use_stock`` : ne pas réimprimer ce qui est
    en stock (d'office pour un modèle fait par model_from_stock). ``max_pieces`` : pièces par
    plateau, au plus (utile pour un premier essai). ``layer_height`` : 0.08, 0.12 (briques),
    0.16 ou 0.20 mm (formes). ``infill`` : remplissage en %, 40 pour des briques, 15 pour une
    forme. ``nozzle`` : 0.4 ou 0.2 mm (d'office 0.2, couche 0.08, pour une minifig).
    ``calibration`` : profil calibré. Forme 3D (forme-…) : imprimée d'un bloc ;
    ``size_mm``, plus grand côté, et ``color``, son filament ; donner à Alexandre les
    ``warnings``. Refaire un plan efface la découpe et les validations. ``not_printable`` :
    pièces écartées, à dire à Alexandre.
    Poids estimés tant que slice_plates n'est pas passé.
    """
    from brick_factory import shapes
    from brick_factory.fabrication import build as fabrication
    from brick_factory.fabrication.planning import Options
    from brick_factory.fabrication.presets import process_name

    store = _store()
    target = store.version(project, version)
    if shapes.is_shape(store, target):
        options = shapes.print_options(size_mm, color, layer_height)
        options.calibration = calibration
        options.infill = options.infill if infill is None else infill
    elif size_mm is not None or color is not None:
        raise BrickFactoryError("size_mm et color ne servent qu'à une forme 3D, sans briques")
    else:
        usual = fabrication.default_options(store, target)
        options = usual.model_copy(
            update={
                "nozzle": nozzle or usual.nozzle,
                "spares": spares,
                "use_stock": usual.use_stock if use_stock is None else use_stock,
                "max_pieces": max_pieces,
                "calibration": calibration,
                "infill": infill,
            }
        )
        fine = options.nozzle < 0.4
        options.layer_height = layer_height or (fabrication.FINE_LAYER_MM if fine else 0.12)
        options = Options.model_validate(options.model_dump())
    process_name(
        load_printer("bambu_x2d"), options.layer_height, options.nozzle
    )  # refus si non prévue
    fabrication.start(store, target, options=options)
    return _fabrication_status(store, target)


@tool
def slice_plates(
    project: str, version: int | None = None, plates: list[int] | None = None
) -> dict[str, Any]:
    """Découpe les plateaux avec Bambu Studio : durée, grammes, avertissements. N'imprime rien.

    ``plates`` : numéros à découper ; sans rien, tous ceux qui ne le sont pas encore.
    status « running » : la découpe continue, appeler fabrication_status.
    """
    from brick_factory.fabrication import build as fabrication

    store = _store()
    target = store.version(project, version)
    if fabrication.status(store, target)["status"] != "running":
        fabrication.start(store, target, slice_plates=plates)
    return _fabrication_status(store, target)


@tool
def fabrication_status(project: str, version: int | None = None) -> dict[str, Any]:
    """Plateaux d'un projet : pièces, durée, poids, ABS à acheter, validation, impressions faites.

    status : none, running, ready ou failed. ``approval`` d'un plateau : none, valid, used
    (a déjà servi), expired, revoked, modified, ou forged (validation que le code
    d'Alexandre n'a pas signée : le lui dire).
    """
    store = _store()
    return _fabrication_status(store, store.version(project, version))


@tool
def print_send(
    project: str, plate: int, bed_is_clear: bool, version: int | None = None
) -> dict[str, Any]:
    """Imprime un plateau qu'Alexandre a validé avec son code dans la visionneuse.

    Refusé sans validation en cours. Une validation sert une seule fois.
    ``bed_is_clear`` : true seulement si Alexandre vient de dire que le plateau de
    l'imprimante est vide ; sinon, le lui demander.
    """
    from brick_factory.fabrication import build as fabrication
    from brick_factory.project.prints import PrintDesk

    store = _store()
    plan = fabrication.require(store, store.version(project, version))
    sent = PrintDesk(store).send(plan, plate, bed_is_clear)
    result = {
        "status": "started",
        "job": sent["job"],
        "printer": sent["printer"],
        "duration": fabrication.duration(sent["seconds"]),
        "next": "printer_status",
    }
    if sent["printer"] == "simulated":
        result["note"] = "imprimante simulée, en accéléré : rien n'est réellement imprimé"
    return result


@tool
def printer_status(stop: bool = False) -> dict[str, Any]:
    """État de l'imprimante : progression, températures, erreurs, dernières impressions.

    state : idle, preparing (chauffe), printing, paused, finished (pièces encore sur le
    plateau), error ou offline. ``stop=true`` arrête l'impression en cours, sans retour
    possible : seulement si Alexandre le demande.
    """
    from brick_factory.fabrication.build import duration
    from brick_factory.project.prints import PrintDesk

    desk = PrintDesk(_store())
    if stop:
        desk.stop()
    status = desk.sync()
    result: dict[str, Any] = {
        "state": status.state.value,
        "printer": status.adapter,
        "job": status.job,
        "progress": f"{status.progress:.0%}",
        "temperatures_c": {
            "nozzle": status.nozzle_temp_c,
            "bed": status.bed_temp_c,
            "chamber": status.chamber_temp_c,
        },
        "history": desk.history(),
    }
    if status.remaining_s:
        result["remaining"] = duration(status.remaining_s)
    if status.errors:
        result["errors"] = status.errors
    return result


@tool
def inventory_update(
    parts: list[StockLine] | None = None, filaments: list[StockLine] | None = None
) -> dict[str, Any]:
    """Fixe le stock compté par Alexandre, et le renvoie. Sans rien : le montre.

    ``parts`` : [{"part": "3001", "color": "rouge", "quantity": 12}] ; ``filaments`` :
    [{"color": "rouge", "quantity": 850}], en grammes. La quantité remplace l'ancienne.
    Une impression réelle réussie met le stock à jour toute seule ; une simulée n'y touche
    pas.
    """
    from brick_factory.parts.colors import resolve_color
    from brick_factory.parts.placement import resolve_part
    from brick_factory.project.prints import filament_stock, set_stock, stock_of

    store, library = _store(), _library()
    root = library.root if library else None
    lines = []
    for line in parts or []:
        if line.part is None:
            raise BrickFactoryError("donner part pour chaque ligne de parts")
        found = resolve_part(line.part, library)
        lines.append(("part", found.ldraw_id, resolve_color(line.color, root).code, line.quantity))
    for line in filaments or []:
        lines.append(("filament", "", resolve_color(line.color, root).code, line.quantity))
    for kind, part, color, quantity in lines:
        set_stock(store, kind, part, color, quantity)
    pieces = sorted(stock_of(store).items())
    return {
        "parts_count": sum(count for _, count in pieces),
        "parts": [
            {"part": part, "color": resolve_color(color, root).name, "quantity": count}
            for (part, color), count in pieces[:50]
        ],
        "filaments_g": {
            resolve_color(color, root).name: round(grams)
            for color, grams in sorted(filament_stock(store).items())
        },
    }


@tool
def filament_offers(
    offers: list[Offer],
    searched_colors: list[str | int] | None = None,
    project: str | None = None,
    version: int | None = None,
) -> dict[str, Any]:
    """Note les meilleurs prix d'ABS que tu viens de trouver sur le web. N'achète rien.

    Seulement des offres lues sur la page de la boutique : prix TTC, en stock, livrées en France,
    de qualité équivalente à Bambu Lab ABS. Refusé si la tolérance dépasse ±0,03 mm ou si la buse
    est limitée sous 270 °C. ``searched_colors`` : toutes les couleurs cherchées, même sans rien
    trouver de mieux ; les offres remplacent celles déjà notées pour ces couleurs. Avec
    ``project``, renvoie sa liste d'achat à jour. Une offre sert 14 jours.
    """
    from brick_factory.fabrication import build as fabrication
    from brick_factory.fabrication import shopping
    from brick_factory.parts.colors import resolve_color

    store, library = _store(), _library()
    root = library.root if library else None
    plan = None
    if project is not None:
        plan = fabrication.require(store, store.version(project, version))
    codes = [resolve_color(color, root).code for color in searched_colors or []]
    shopping.record_offers(store, offers, codes)
    result: dict[str, Any] = {"offers_saved": len(offers)}
    if plan is not None:
        result["filament"] = shopping.for_plan(store, plan)
    return result


def _run_summary(report: dict[str, Any]) -> dict[str, Any]:
    """Une plaque de calibration, sans le détail de chaque éprouvette."""
    unrated = [
        c["code"]
        for s in report["series"]
        for c in s["coupons"]
        if c["feel"] is None and c["length_mm"] is None and c["width_mm"] is None
    ]
    return {
        **{k: report[k] for k in ("project", "version", "model", "color", "fine", "work")},
        "plates": report["plates"],
        "printed": report["printed"],
        "series": [
            {
                "series": s["label"],
                "codes": f"{s['coupons'][0]['code']} à {s['coupons'][-1]['code']}",
                "how_to_test": s["test"],
                "rated": f"{s['rated']}/{s['total']}",
                "result": s["told"],
            }
            for s in report["series"]
        ],
        "unrated": unrated,
        "profile": report["profile"],
        "next": report["next"],
    }


@tool
def calibration_start(
    model: Literal["M1", "M2", "M3", "M4"] = "M1",
    color: str = "gris clair",
    fine: bool = False,
) -> dict[str, Any]:
    """Prépare une plaque d'éprouvettes à noter, avec son plateau découpé. N'imprime rien.

    M1 : tenons, tubes, plots. M2 : Technic. M3 : barres, clips, retrait. M4 : répétabilité.
    ``color`` : couleur de l'ABS employé, car chaque ABS a son profil. ``fine`` : série au
    centième de mm autour des réglages trouvés. work.status « running » : appeler
    calibration_status. Ensuite Alexandre valide le plateau (preview_open, mode="plates").
    """
    from brick_factory.calibration import assist

    store = _store()
    version = assist.start(store, model, color, fine=fine)
    return _run_summary(assist.describe(store, version))


@tool
def calibration_status(project: str | None = None, version: int | None = None) -> dict[str, Any]:
    """Plaques de calibration et réglages en service ; avec ``project``, le détail d'une plaque.

    ``project`` : calibration-m1 à calibration-m4 (dernière version par défaut).
    """
    from brick_factory.calibration import assist

    store = _store()
    if project is None:
        return assist.summary(store)
    return _run_summary(assist.describe(store, store.version(project, version)))


@tool
def calibration_rate(
    project: str, ratings: list[Rating], version: int | None = None
) -> dict[str, Any]:
    """Enregistre les notes d'Alexandre et recalcule les réglages d'emboîtement.

    [{"code": "S3", "feel": "un_peu_lache"}, {"code": "S5", "feel": "parfait"}]. Une nouvelle
    note remplace l'ancienne ; une note vide l'efface. Pour les plaques L de M3 : length_mm et
    width_mm, au pied à coulisse. Seulement ce qu'Alexandre a dit : ne jamais compléter ni
    deviner. ``result`` dit le réglage trouvé et les éprouvettes à réessayer.
    """
    from brick_factory.calibration import assist

    store = _store()
    return _run_summary(assist.rate(store, store.version(project, version), ratings))


@tool
def calibration_apply(
    project: str, really_printed: bool, version: int | None = None
) -> dict[str, Any]:
    """Met les réglages calculés en service pour les prochains plateaux.

    ``really_printed`` : true seulement si Alexandre vient de confirmer que ces éprouvettes ont
    été réellement imprimées (pas en simulation) et essayées avec de vraies LEGO. Les plateaux
    déjà préparés gardent leurs anciens réglages : refaire fabrication_plan.
    """
    from brick_factory.calibration import assist

    store = _store()
    target = store.version(project, version)
    return _run_summary(assist.apply(store, target, really_printed=really_printed))


@tool
def print_queue(
    add: str | None = None,
    version: int | None = None,
    plates: list[int] | None = None,
    remove: list[int] | None = None,
    order: list[int] | None = None,
    group_by_color: bool = False,
) -> dict[str, Any]:
    """File d'impression, ABS manquant et plateaux restants par set. Ne lance aucune impression.

    ``add`` : projet dont ajouter les plateaux pas encore imprimés, ou seulement ``plates``.
    ``remove`` et ``order`` : identifiants (id) de la file. ``group_by_color`` : moins de
    changements de bobine. state d'un plateau : printing, ready (validé), to_approve (Alexandre
    doit le valider), unsliced (slice_plates), changed (refait : le retirer puis le rajouter).
    Un plateau prêt se lance avec print_send.
    """
    from brick_factory.fabrication.build import duration
    from brick_factory.project.queue import PrintQueue, overview

    store = _store()
    queue = PrintQueue(store)
    if add is not None:
        queue.add(add, version, plates or ())
    if remove:
        queue.remove(remove)
    if order:
        queue.reorder(order)
    if group_by_color:
        queue.group_by_color()
    state = overview(store)
    shown = ("id", "project", "version", "plate", "color", "grams", "state", "failed")
    return {
        "printer": state["printer"]["state"],
        "adapter": state["printer"]["adapter"],
        "queue_count": len(state["queue"]),
        "queue": [
            {
                **{key: line[key] for key in shown},
                "duration": duration(line["seconds"]) if line["seconds"] else None,
            }
            for line in state["queue"][:40]
        ],
        "spool_changes": state["spool_changes"],
        "costs_eur": {one["project"]: one["cost"] for one in state["projects"] if one["left"]},
        "night": {key: state["night"][key] for key in ("plan", "scheduled", "last")},
        "queue_duration": duration(state["queue_seconds"]) if state["queue"] else None,
        "filament_missing_g": {
            line["color"]: line["missing_queue"]
            for line in state["filament"]
            if line["missing_queue"]
        },
        "projects_unfinished": [
            {
                "project": one["project"],
                "plates_done": f"{one['done']}/{one['plates']}",
                "plates_left": [p["number"] for p in one["left"]][:40],
                "grams_left": one["grams_left"],
                "made_before_last_calibration": one["outdated"],
            }
            for one in state["projects"]
            if one["left"]
        ],
    }


@tool
def print_rate(
    print_id: int,
    score: int,
    defects: list[Defect] | None = None,
    fit: Fit | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Note une impression terminée, avec les mots d'Alexandre, et affine les réglages.

    N'invente jamais une note : demande-lui son avis. ``print_id`` : « id » de history
    (printer_status). ``score`` : 1 (ratée) à 5 (parfaite). ``defects`` : decolle (coins
    relevés), fendu (couches fendues), fils, fragile. ``fit`` : seulement s'il a essayé une
    pièce avec une vraie LEGO. Deux impressions avec le même défaut, ou une ratée, corrigent
    le réglage des prochains plateaux. Une impression simulée ne change aucun réglage.
    """
    from brick_factory.project import quality

    store = _store()
    rating = quality.PrintRating(score=score, defects=defects or [], fit=fit, note=note)
    quality.rate(store, print_id, rating)
    result = quality.summary(store)
    del result["defects"]
    return result


def main() -> None:
    """Point d'entrée ``brick-factory-mcp`` (transport stdio, pour Claude Desktop)."""
    os.chdir(REPO_ROOT)  # Claude Desktop démarre ailleurs : .env est lu dans le dépôt
    mcp.run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
