from dataclasses import dataclass

from book.common import fields, identifier, nonempty_text


@dataclass(frozen=True)
class CatalogEntry:
    entry: str
    revision: str
    text: str
    source: str


def validate_entry(raw):
    fields(raw, ('entry', 'text', 'source'), ('revision',))
    return CatalogEntry(
        identifier(raw['entry'], 'entry'),
        identifier(raw.get('revision', 'v1'), 'revision'),
        nonempty_text(raw['text'], 'text'),
        nonempty_text(raw['source'], 'source'),
    )


def insert_entry(db, entry):
    db.execute('INSERT INTO catalog_entries(entry) VALUES (?) ON CONFLICT(entry) DO NOTHING', (entry,))


def init_entry_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS catalog_entries (
        entry TEXT PRIMARY KEY
    )''')
