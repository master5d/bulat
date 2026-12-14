import json
from dataclasses import dataclass, field
from pathlib import Path


class MapFileError(ValueError):
    def __init__(self) -> None:
        super().__init__("map_invalid")


def _normalize(spelling: str) -> str:
    return spelling.strip().casefold()


@dataclass(frozen=True)
class OwnerMap:
    owners: dict[str, str | None] = field(default_factory=dict)
    extra_order_types: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        normalized = {}
        for spelling, login in self.owners.items():
            key = _normalize(spelling)
            if not key or key in normalized:
                raise MapFileError()
            normalized[key] = login
        object.__setattr__(self, "owners", normalized)

    def resolve(self, spelling: str) -> str | None:
        return self.owners.get(_normalize(spelling))


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise MapFileError()
    return result


def load_map(path: str | Path) -> OwnerMap:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
    except (OSError, ValueError, RecursionError):
        raise MapFileError() from None

    if not isinstance(data, dict) or data.keys() != {"owners", "extra_order_types"}:
        raise MapFileError()
    owners = data["owners"]
    order_types = data["extra_order_types"]
    if not isinstance(owners, dict) or any(
        login is not None and (not isinstance(login, str) or not login.strip())
        for login in owners.values()
    ):
        raise MapFileError()
    if not isinstance(order_types, list) or any(
        not isinstance(name, str) or not name.strip() for name in order_types
    ):
        raise MapFileError()
    return OwnerMap(owners, tuple(order_types))
