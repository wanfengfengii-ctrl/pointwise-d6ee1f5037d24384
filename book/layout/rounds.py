from dataclasses import dataclass, replace

from book.catalog.freeze import read_submission
from book.common import Problem, fields, identifier, sequence
from book.layout.columns import (ColumnSpec, init_column_schema, list_columns, remove_column,
                                 save_column, validate_dimensions)
from book.layout.fit import require_column_fit
from book.layout.pages import PageSpec, init_page_schema, save_pages
from book.layout.placement import Placement, init_placement_schema, list_positions, save_positions


@dataclass(frozen=True)
class LayoutRound:
    round_id: str
    submission: str


def read_round(db, round_id):
    row = db.execute('SELECT round_id, submission FROM layout_rounds WHERE round_id = ?', (round_id,)).fetchone()
    if row is None:
        raise Problem('unknown_round', 404)
    return LayoutRound(**row)


def _parse_pages(raw_pages):
    pages = []
    page_ids = set()
    columns = {}
    for page_rank, raw in enumerate(sequence(raw_pages)):
        fields(raw, ('page', 'columns'))
        page = identifier(raw['page'], 'page')
        if page in page_ids:
            raise Problem('duplicate_page', page=page)
        page_ids.add(page)
        pages.append(PageSpec(page, page_rank))
        for rank, item in enumerate(sequence(raw['columns'])):
            fields(item, ('column', 'width', 'height'))
            column = identifier(item['column'], 'column')
            if column in columns:
                raise Problem('duplicate_column', column=column)
            width, height = validate_dimensions(item['width'], item['height'])
            columns[column] = ColumnSpec(column, page, rank, width, height)
    if not pages or not columns:
        raise Problem('empty_layout')
    return pages, columns


def _stage_positions(raw, columns, positions, originals, text_by_entry):
    existing = {position.entry for position in positions}
    next_rank = {column: 0 for column in columns}
    for position in positions:
        next_rank[position.column] = max(next_rank[position.column], position.rank + 1)
    additions = []
    for item in sequence(raw):
        fields(item, ('entry', 'column'))
        entry = identifier(item['entry'], 'entry')
        column = identifier(item['column'], 'column')
        if entry in existing:
            raise Problem('duplicate_position', entry=entry)
        if entry not in originals:
            raise Problem('entry_not_in_submission', entry=entry)
        if column not in columns:
            raise Problem('unknown_column', column=column)
        existing.add(entry)
        text_by_entry[entry] = originals[entry]
        additions.append(Placement(entry, column, next_rank[column]))
        next_rank[column] += 1
    return additions


def _check_layout(columns, positions, text_by_entry):
    texts = {column: [] for column in columns}
    for placement in positions:
        texts[placement.column].append(text_by_entry[placement.entry])
    for column, spec in columns.items():
        require_column_fit(spec, texts[column])


def create_round(db, raw):
    fields(raw, ('round', 'submission', 'pages', 'placements'))
    round_id = identifier(raw['round'], 'round')
    submission = identifier(raw['submission'], 'submission')
    if db.execute('SELECT 1 FROM layout_rounds WHERE round_id = ?', (round_id,)).fetchone():
        raise Problem('round_conflict', 409)
    originals = {entry.entry: entry.text for entry in read_submission(db, submission).entries}
    pages, columns = _parse_pages(raw['pages'])
    text_by_entry = {}
    placements = _stage_positions(raw['placements'], columns, [], originals, text_by_entry)
    _check_layout(columns, placements, text_by_entry)
    db.execute('INSERT INTO layout_rounds VALUES (?, ?)', (round_id, submission))
    save_pages(db, round_id, pages)
    for column in columns.values():
        save_column(db, round_id, column)
    save_positions(db, round_id, placements)
    return LayoutRound(round_id, submission)


def revise_columns(db, round_id, raw, read_text):
    layout = read_round(db, round_id)
    fields(raw, (), ('changes', 'placements'))
    changes = sequence(raw.get('changes', []))
    proposed = sequence(raw.get('placements', []))
    if not changes and not proposed:
        raise Problem('empty_layout_change')
    columns = {spec.column: spec for spec in list_columns(db, round_id)}
    positions = list_positions(db, round_id)
    occupied = {position.column for position in positions}
    seen = set()
    removed = []
    updated = []
    for change in changes:
        fields(change, ('column',), ('remove', 'width', 'height'))
        column = identifier(change['column'], 'column')
        if column in seen:
            raise Problem('duplicate_column_change', column=column)
        seen.add(column)
        if column not in columns:
            raise Problem('unknown_column', column=column)
        if 'remove' in change:
            fields(change, ('column', 'remove'))
            if change['remove'] is not True:
                raise Problem('invalid_removal', column=column)
            if column in occupied:
                raise Problem('occupied_column', column=column)
            removed.append(column)
            del columns[column]
        else:
            fields(change, ('column', 'width', 'height'))
            width, height = validate_dimensions(change['width'], change['height'])
            columns[column] = replace(columns[column], width=width, height=height)
            updated.append(columns[column])
    text_by_entry = {position.entry: read_text(position.entry) for position in positions}
    originals = ({entry.entry: entry.text for entry in read_submission(db, layout.submission).entries}
                 if proposed else {})
    additions = _stage_positions(proposed, columns, positions, originals, text_by_entry)
    _check_layout(columns, positions + additions, text_by_entry)
    for column in removed:
        remove_column(db, round_id, column)
    for spec in updated:
        save_column(db, round_id, spec)
    save_positions(db, round_id, additions)
    return layout


def init_layout_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS layout_rounds (
        round_id TEXT PRIMARY KEY,
        submission TEXT NOT NULL REFERENCES submissions(submission)
    )''')
    init_page_schema(db)
    init_column_schema(db)
    init_placement_schema(db)
