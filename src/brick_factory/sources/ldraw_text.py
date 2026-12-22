"""Découpage d'un texte LDraw : blocs ``0 FILE`` et sous-fichiers cités."""

from __future__ import annotations

import re

#: Type d'un fichier : Part, Subpart, Primitive, Shortcut…
ORG_HEADER = re.compile(r"^0\s+!?(?:LDRAW_ORG|UNOFFICIAL)\s*(.*)$", re.IGNORECASE | re.MULTILINE)


def decode(data: bytes) -> str:
    """Texte d'un fichier LDraw, en UTF-8 ou dans l'ancien codage de Windows."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def normalize(name: str) -> str:
    """Nom de fichier comparable : minuscules, barres obliques."""
    return name.strip().replace("\\", "/").lower()


def references(text: str) -> list[str]:
    """Noms normalisés des sous-fichiers cités (lignes de type 1), dans l'ordre."""
    found = []
    for line in text.splitlines():
        fields = line.split(maxsplit=14)
        if len(fields) == 15 and fields[0] == "1":
            found.append(normalize(fields[14]))
    return found


def split_sections(text: str) -> dict[str, str]:
    """Blocs d'un fichier MPD, par nom normalisé ; le premier est le modèle principal.

    Un simple ``.ldr`` donne un seul bloc, de nom vide. Ce qui suit ``0 NOFILE``
    est ignoré, comme un second bloc du même nom.
    """
    blocks: list[tuple[str, list[str]]] = [("", [])]
    skipping = False
    for line in text.removeprefix("\ufeff").splitlines():
        fields = line.split(maxsplit=2)
        command = fields[1].upper() if len(fields) > 1 and fields[0] == "0" else ""
        if command == "FILE" and len(fields) == 3:
            blocks.append((normalize(fields[2]), []))
            skipping = False
        elif command == "NOFILE":
            skipping = True
        elif not skipping:
            blocks[-1][1].append(line)
    if len(blocks) > 1 and not references("\n".join(blocks[0][1])):
        blocks.pop(0)  # commentaires placés avant le premier bloc
    sections: dict[str, str] = {}
    for name, lines in blocks:
        sections.setdefault(name, "\n".join(lines))
    return sections


def as_part(text: str) -> str:
    """Le même fichier, déclaré comme une pièce : la visionneuse en fait un seul objet."""
    kind = "0 !LDRAW_ORG Unofficial_Part"
    return ORG_HEADER.sub(kind, text, count=1) if ORG_HEADER.search(text) else f"{kind}\n{text}"
