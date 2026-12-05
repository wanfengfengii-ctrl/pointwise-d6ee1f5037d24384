from dataclasses import dataclass

from book.catalog.copies import read_copy
from book.catalog.freeze import read_frozen_entry
from book.common import Problem
from book.layout.columns import read_column
from book.layout.fit import require_column_fit
from book.layout.placement import list_positions, read_position
from book.layout.rounds import read_round


@dataclass(frozen=True)
class CurrentText:
    entry: str
    text: str


def read_current_text(db, round_id, entry):
    row = db.execute('SELECT text FROM current_texts WHERE round_id = ? AND entry = ?',
                     (round_id, entry)).fetchone()
    if row:
        return CurrentText(entry, row['text'])
    copy = read_copy(db, round_id, entry)
    if copy:
        return CurrentText(entry, copy.initial_text)
    layout = read_round(db, round_id)
    original = read_frozen_entry(db, layout.submission, entry)
    if original is None:
        raise Problem('unknown_entry', 404, entry=entry)
    return CurrentText(entry, original.text)


def accept_text_edit(db, round_id, entry, text):
    position = read_position(db, round_id, entry)
    if position is None:
        raise Problem('unknown_formal_entry', entry=entry)
    column = read_column(db, round_id, position.column)
    texts = (text if item.entry == entry else read_current_text(db, round_id, item.entry).text
             for item in list_positions(db, round_id, position.column))
    used = require_column_fit(column, texts)
    db.execute('''INSERT INTO current_texts VALUES (?, ?, ?)
                  ON CONFLICT(round_id, entry) DO UPDATE SET text = excluded.text''',
               (round_id, entry, text))
    return {'entry': entry, 'column': position.column, 'used': used}


def init_current_text_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS current_texts (
        round_id TEXT NOT NULL,
        entry TEXT NOT NULL,
        text TEXT NOT NULL,
        PRIMARY KEY (round_id, entry),
        FOREIGN KEY (round_id, entry) REFERENCES positions(round_id, entry)
    )''')
