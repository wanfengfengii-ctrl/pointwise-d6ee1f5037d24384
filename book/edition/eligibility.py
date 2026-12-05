from dataclasses import dataclass

from book.common import Problem
from book.edition.preview import EditionPreview, build_preview
from book.merge.receipts import list_open_receipts


@dataclass(frozen=True)
class SealEligibility:
    open_operations: list[str]
    preview: EditionPreview | None


def assess_seal_eligibility(db, round_id):
    open_operations = list_open_receipts(db, round_id)
    if open_operations:
        return SealEligibility(open_operations, None)
    preview = build_preview(db, round_id)
    for page in preview.pages:
        for column in page['columns']:
            if column['used'] > column['height']:
                raise Problem('column_overflow', column=column['column'],
                              used=column['used'], height=column['height'])
    return SealEligibility([], preview)
