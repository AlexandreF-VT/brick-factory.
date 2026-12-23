"""Clé des validations d'impression, enfermée par un code que seul Alexandre connaît.

Une validation d'impression est signée (Ed25519). La clé qui signe est chiffrée par le
code ; la clé qui vérifie est en clair. Un programme du Mac peut donc contrôler une
validation, mais pas en fabriquer une : ni en appelant l'API, ni en écrivant dans la base.

Le code n'est enregistré nulle part. Limite : un programme lancé avec les droits
d'Alexandre pourrait remplacer le fichier de clé par le sien. Toutes les validations
deviennent alors invalides, et la visionneuse montre une autre date de création du code.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from brick_factory.errors import ApprovalError, BrickFactoryError

MIN_CODE = 6
_COST = 2**16
"""Coût de scrypt : environ 0,2 s et 64 Mo par essai, pour freiner une recherche du code."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _wrapping_key(code: str, salt: bytes, cost: int) -> AESGCM:
    return AESGCM(Scrypt(salt=salt, length=32, n=cost, r=8, p=1).derive(code.encode("utf-8")))


def canonical(payload: dict[str, Any]) -> bytes:
    """Écriture unique d'une validation : c'est elle qui est signée."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


@dataclass(frozen=True, slots=True)
class ApprovalKey:
    path: Path

    def _read(self) -> dict[str, Any] | None:
        try:
            data: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise BrickFactoryError(f"clé de validation illisible : {self.path}") from error
        return data

    @property
    def created_at(self) -> str | None:
        """Date de création du code, ou ``None`` s'il n'est pas encore choisi."""
        data = self._read()
        return str(data["created_at"]) if data else None

    def create(self, code: str) -> None:
        """Choisit le code. Refusé s'il en existe déjà un."""
        if len(code) < MIN_CODE:
            raise BrickFactoryError(f"le code doit avoir au moins {MIN_CODE} caractères")
        private = Ed25519PrivateKey.generate()
        salt, nonce = os.urandom(16), os.urandom(12)
        sealed = _wrapping_key(code, salt, _COST).encrypt(nonce, private.private_bytes_raw(), None)
        data = {
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "public": _b64(private.public_key().public_bytes_raw()),
            "salt": _b64(salt),
            "nonce": _b64(nonce),
            "cost": _COST,
            "private": _b64(sealed),
        }
        draft = self.path.with_name(f".{self.path.name}.{os.getpid()}")
        draft.touch(mode=0o600)
        draft.write_text(json.dumps(data, indent=1), encoding="utf-8")
        try:
            os.link(draft, self.path)  # échoue si un code existe : jamais d'écrasement
        except FileExistsError as error:
            raise BrickFactoryError("un code de validation existe déjà") from error
        finally:
            draft.unlink()

    def sign(self, code: str, payload: dict[str, Any]) -> str:
        data = self._read()
        if data is None:
            raise ApprovalError("choisir d'abord un code de validation dans la visionneuse")
        unwrap = _wrapping_key(code, base64.b64decode(data["salt"]), int(data["cost"]))
        try:
            raw = unwrap.decrypt(
                base64.b64decode(data["nonce"]), base64.b64decode(data["private"]), None
            )
        except InvalidTag as error:
            raise WrongCodeError("code incorrect") from error
        return _b64(Ed25519PrivateKey.from_private_bytes(raw).sign(canonical(payload)))

    def verify(self, payload: dict[str, Any], signature: str) -> bool:
        data = self._read()
        if data is None:
            return False
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(data["public"]))
        try:
            public.verify(base64.b64decode(signature), canonical(payload))
        except (InvalidSignature, ValueError):
            return False
        return True


class WrongCodeError(ApprovalError):
    """Le code tapé n'est pas le bon."""
