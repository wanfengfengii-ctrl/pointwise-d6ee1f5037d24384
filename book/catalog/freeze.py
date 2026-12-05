from dataclasses import asdict, dataclass

from book.catalog.entries import CatalogEntry, init_entry_schema, insert_entry, validate_entry
from book.catalog.revisions import OriginalRevision, init_revision_schema, save_original_revision
from book.catalog.sources import SourceRecord, init_source_schema, save_source, validate_source
from book.common import Problem, encode, fields, identifier, sequence


@dataclass(frozen=True)
class FrozenSubmission:
    submission: str
    entries: list[CatalogEntry]


_ENTRY_QUERY = '''SELECT item.entry, item.revision, original.text, source.source
    FROM submission_items AS item
    JOIN original_revisions AS original USING (entry, revision)
    JOIN original_sources AS source USING (entry, revision)
    WHERE item.submission = ?'''


def read_submission(db, submission):
    exists = db.execute('SELECT 1 FROM submissions WHERE submission = ?', (submission,)).fetchone()
    if exists is None:
        raise Problem('unknown_submission', 404)
    rows = db.execute(_ENTRY_QUERY + ' ORDER BY item.rank', (submission,))
    return FrozenSubmission(submission, [CatalogEntry(**row) for row in rows])


def read_frozen_entry(db, submission, entry):
    row = db.execute(_ENTRY_QUERY + ' AND item.entry = ?', (submission, entry)).fetchone()
    return CatalogEntry(**row) if row else None


def freeze_submission(db, raw):
    fields(raw, ('submission', 'entries'))
    submission = identifier(raw['submission'], 'submission')
    entries = [validate_entry(entry) for entry in sequence(raw['entries'])]
    if not entries:
        raise Problem('empty_submission')
    if len({entry.entry for entry in entries}) != len(entries):
        raise Problem('duplicate_entry')
    records = [validate_source(SourceRecord(entry.entry, entry.revision, entry.source)) for entry in entries]
    frozen = FrozenSubmission(submission, entries)
    request = encode(asdict(frozen))
    existing = db.execute('SELECT request FROM submissions WHERE submission = ?', (submission,)).fetchone()
    if existing:
        if existing['request'] != request:
            raise Problem('submission_conflict', 409)
        return read_submission(db, submission)

    db.execute('INSERT INTO submissions VALUES (?, ?)', (submission, request))
    for rank, (entry, source) in enumerate(zip(entries, records)):
        insert_entry(db, entry.entry)
        save_original_revision(db, OriginalRevision(entry.entry, entry.revision, entry.text))
        save_source(db, source)
        db.execute('INSERT INTO submission_items VALUES (?, ?, ?, ?)',
                   (submission, rank, entry.entry, entry.revision))
    return frozen


def init_submission_schema(db):
    init_entry_schema(db)
    init_revision_schema(db)
    init_source_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS submissions (
        submission TEXT PRIMARY KEY,
        request TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS submission_items (
        submission TEXT NOT NULL REFERENCES submissions(submission),
        rank INTEGER NOT NULL,
        entry TEXT NOT NULL,
        revision TEXT NOT NULL,
        PRIMARY KEY (submission, entry),
        UNIQUE (submission, rank),
        FOREIGN KEY (entry, revision) REFERENCES original_sources(entry, revision)
    )''')
