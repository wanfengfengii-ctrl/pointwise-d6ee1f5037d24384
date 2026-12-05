from dataclasses import dataclass

from book.catalog.copies import CopyRecord, read_entry_source, record_copy
from book.catalog.freeze import read_frozen_entry
from book.common import Problem
from book.layout.columns import read_column
from book.layout.fit import require_column_fit
from book.layout.placement import insert_position, list_positions, move_position, read_position
from book.merge.text import read_current_text


@dataclass(frozen=True)
class PlacementDecision:
    entry: str
    column: str
    used: int


def _require_destination_fit(db, round_id, column_id, incoming_text, moving_entry=None):
    column = read_column(db, round_id, column_id)
    if column is None:
        raise Problem('unknown_column', column=column_id)
    texts = [read_current_text(db, round_id, item.entry).text
             for item in list_positions(db, round_id, column_id) if item.entry != moving_entry]
    return require_column_fit(column, [*texts, incoming_text])


def accept_move(db, layout, entry, column):
    current = read_current_text(db, layout.round_id, entry)
    used = _require_destination_fit(db, layout.round_id, column, current.text, moving_entry=entry)
    move_position(db, layout.round_id, entry, column)
    return PlacementDecision(entry, column, used)


def accept_copy(db, layout, origin, entry, column, text, op):
    if (read_position(db, layout.round_id, entry) is not None
            or read_frozen_entry(db, layout.submission, entry) is not None):
        raise Problem('copy_entry_conflict', entry=entry)
    source = read_entry_source(db, layout.round_id, layout.submission, origin)
    used = _require_destination_fit(db, layout.round_id, column, text)
    record_copy(db, CopyRecord(layout.round_id, entry, origin, source.root,
                               source.revision, source.source, text, op))
    insert_position(db, layout.round_id, entry, column)
    return PlacementDecision(entry, column, used)
