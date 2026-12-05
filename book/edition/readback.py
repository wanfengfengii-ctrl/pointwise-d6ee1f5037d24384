from dataclasses import dataclass

from book.common import Problem
from book.edition.seal import read_sealed_record


@dataclass(frozen=True)
class PrintHandoff:
    edition: str
    seal: dict
    preview: dict


def read_print_handoff(db, edition):
    record = read_sealed_record(db, edition)
    if record is None:
        raise Problem('unknown_edition', 404)
    return PrintHandoff(record.edition, record.seal, record.preview)
