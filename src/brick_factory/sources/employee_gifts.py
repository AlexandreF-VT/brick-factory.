"""Cadeaux de Noël que LEGO offre chaque année à ses employés, jamais vendus.

Rebrickable les range avec les sets d'usine et de visite (« LEGO Exclusive »), ou ailleurs : rien
n'y dit qu'ils forment une série. Liste recoupée avec Brick Fanatics et BrickEconomy ; aucune de
ces listes ne remonte avant 2008. Un numéro à ajouter ici chaque année.
"""

from __future__ import annotations

from brick_factory.sources.rebrickable_catalog import SetInfo

NAME = "Cadeaux aux employés LEGO"
#: Mots qui les trouvent dans la recherche, sans accents ni majuscules.
WORDS = "cadeau cadeaux noel employe employes employee gift christmas"

GIFTS = frozenset(
    {
        "2008-1",  # cœur, en sachet
        "2009-2",  # le même, en boîte
        "2010-2",
        "2011-2",
        "4000007-1",
        "4000013-1",
        *(f"40020{year}-1" for year in range(14, 27)),
    }
)

#: Ni LEGO ni Internet Archive n'ont leurs notices. Pages ouvertes et vérifiées une par une :
#: numéro de boîte, site, adresse.
NOTICES = {
    "4000007": ("Manuall", "https://manuall.co.uk/lego-set-4000007-architecture-ole-kirks-house/"),
    "4002015": (
        "Manuall",
        "https://manuall.co.uk/lego-set-4002015-miscellaneous-borkum-riffgrund-1/",
    ),
    "4002017": ("Manuall", "https://manuall.co.uk/lego-set-4002017-miscellaneous-nutcracker/"),
    "4002018": (
        "Manuall",
        "https://manuall.co.uk/lego-set-4002018-miscellaneous-employee-christmas-gift/",
    ),
    "4002019": (
        "New Elementary",
        "https://www.newelementary.com/2020/01/lego-x-wing-instructions-download-christmas-4002019.html",
    ),
    "4002020": ("modèle 3D LDraw", "https://library.ldraw.org/library/omr/4002020-1.mpd"),
}


def is_gift(info: SetInfo) -> bool:
    return info.number in GIFTS
