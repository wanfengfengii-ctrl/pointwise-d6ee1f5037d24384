from dataclasses import dataclass

from book.catalog.freeze import read_frozen_entry
from book.common import Problem


@dataclass(frozen=True)
class CopyRecord:
    round_id: str
    entry: str
    origin: str
    root: str
    revision: str
    source: str
    initial_text: str
    birth_op: str


@dataclass(frozen=True)
class EntrySource:
    root: str
    revision: str
    source: str
    origin: str | None = None


def record_copy(db, record):
    db.execute('''INSERT INTO copies (round_id, entry, origin, root, revision, source,
                                      initial_text, birth_op) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
               (record.round_id, record.entry, record.origin, record.root, record.revision,
                record.source, record.initial_text, record.birth_op))


def read_copy(db, round_id, entry):
    row = db.execute('SELECT * FROM copies WHERE round_id = ? AND entry = ?', (round_id, entry)).fetchone()
    return CopyRecord(**row) if row else None


def read_entry_source(db, round_id, submission, entry):
    copy = read_copy(db, round_id, entry)
    if copy:
        return EntrySource(copy.root, copy.revision, copy.source, copy.origin)
    original = read_frozen_entry(db, submission, entry)
    if original is None:
        raise Problem('unknown_entry', 404, entry=entry)
    return EntrySource(original.entry, original.revision, original.source)


def init_copy_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS copies (
        round_id TEXT NOT NULL REFERENCES layout_rounds(round_id),
        entry TEXT NOT NULL,
        origin TEXT NOT NULL,
        root TEXT NOT NULL,
        revision TEXT NOT NULL,
        source TEXT NOT NULL,
        initial_text TEXT NOT NULL,
        birth_op TEXT NOT NULL UNIQUE,
        PRIMARY KEY (round_id, entry),
        FOREIGN KEY (root, revision) REFERENCES original_sources(entry, revision)
    )''')
