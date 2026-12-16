"""Plain data shapes shared by every step."""
from dataclasses import dataclass, field


@dataclass
class PartLine:
    part_no: str          # as printed
    description: str
    qty: int
    item: str = ""        # balloon / item number on the drawing
    source: str = ""      # "drawing" or "bom"
    total_qty: int | None = None   # quantity per top assembly, when the list gives one

    @property
    def key(self) -> str:
        from .normalize import part_key
        return part_key(self.part_no)


@dataclass
class Drawing:
    drawing_no: str
    title: str
    revision: str
    material: str
    parts: list = field(default_factory=list)   # list[PartLine]
    file: str = ""
    page: int = 0         # first page (sheet) of this drawing in its PDF


@dataclass
class Flag:
    drawing_no: str
    kind: str             # stale_revision, missing_in_bom, missing_on_drawing, qty_mismatch, description_conflict, total_mismatch
    part_key: str | None
    message: str
    drawing_value: str = ""
    bom_value: str = ""
