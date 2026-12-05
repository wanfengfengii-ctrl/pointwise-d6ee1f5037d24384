from dataclasses import replace

from book.common import Problem, fields, identifier, nonempty_text
from book.proof.dispatch import build_operation, match_operation_request, read_operation, record_operation
from book.proof.draft import DraftEntry, read_draft, write_draft_entry
from book.proof.opening import read_opening


_EXTRA_FIELDS = {'cut': ('column',), 'copy': ('column', 'copy'), 'edit': ('text',)}


def _apply(db, raw, kind):
    fields(raw, ('proof', 'op', 'kind', 'entry', *_EXTRA_FIELDS[kind]))
    if raw['kind'] != kind:
        raise Problem('unknown_operation_kind')
    proof = identifier(raw['proof'], 'proof')
    op = identifier(raw['op'], 'op')
    entry_id = identifier(raw['entry'], 'entry')
    existing = read_operation(db, op)
    if existing:
        return match_operation_request(existing, raw)

    opening = read_opening(db, proof)
    draft = {item.entry: item for item in read_draft(db, proof)}
    if entry_id not in draft:
        raise Problem('unknown_draft_entry', 404, entry=entry_id)
    entry = draft[entry_id]
    if kind == 'edit':
        text = nonempty_text(raw['text'], 'text')
        updated = replace(entry, text=text)
        data = {'text': text, 'column': entry.column, 'layout_op': entry.layout_op}
    else:
        column = identifier(raw['column'], 'column')
        allowed = {item['column'] for page in opening.fixed['pages'] for item in page['columns']}
        if column not in allowed:
            raise Problem('unknown_draft_column', column=column)
        rank = max((item.rank for item in draft.values() if item.column == column), default=-1) + 1
        if kind == 'copy':
            new_entry = identifier(raw['copy'], 'copy')
            if new_entry in draft:
                raise Problem('copy_entry_conflict', 409, entry=new_entry)
            updated = DraftEntry(new_entry, column, rank, entry.text, entry.source,
                                 entry.root, entry.revision, entry.entry, op, op)
            data = {'column': column, 'entry': new_entry, 'text': entry.text}
        else:
            updated = replace(entry, column=column, rank=rank, layout_op=op)
            data = {'column': column, 'text_at_cut': entry.text}

    operation = build_operation(opening, raw, entry, data)
    write_draft_entry(db, proof, updated)
    record_operation(db, operation)
    return operation


def cut_entry(db, raw):
    return _apply(db, raw, 'cut')


def copy_entry(db, raw):
    return _apply(db, raw, 'copy')


def edit_text(db, raw):
    return _apply(db, raw, 'edit')
