import json
from pathlib import Path
from tempfile import TemporaryDirectory

from book.common import request_json, running_server
from book.edition.http import serve_edition
from book.proof.http import serve_proof


def call(base, path, method='GET', body=None):
    status, result = request_json(base, path, method, body)
    if status != 200:
        raise RuntimeError((path, status, result))
    return result


def summarize(preview):
    return [{'column': col['column'], 'used': col['used'],
             'entries': [[item['entry'], item['text'], item['source']] for item in col['entries']]}
            for page in preview['pages'] for col in page['columns']]


def run(formal, proof, sample):
    call(formal, '/submissions', 'POST', sample['submission'])
    initial = call(formal, '/rounds', 'POST', sample['layout'])
    opening = call(proof, '/proofs', 'POST', sample['opening'])
    assert opening['fixed'] == initial
    cut = {'proof': 'P', 'op': 'M', 'kind': 'cut', 'entry': 'X', 'column': 'west'}
    edit = {'proof': 'P', 'op': 'E', 'kind': 'edit', 'entry': 'X', 'text': '陶罐'}
    withdrawal = {'changes': [{'column': 'west', 'remove': True}]}
    cut_packet = call(proof, '/operations', 'POST', cut)
    edit_packet = call(proof, '/operations', 'POST', edit)
    edit_receipt = call(formal, '/intake', 'POST', edit_packet)
    before_withdrawal = call(formal, '/previews/R')
    call(formal, '/rounds/R/columns', 'PATCH', withdrawal)
    cut_receipt = call(formal, '/intake', 'POST', cut_packet)
    after_cut = call(formal, '/previews/R')
    seal = call(formal, '/seals', 'POST', {'round': 'R', 'request': 'press'})
    handoff = call(formal, f"/editions/{seal['edition']}")

    first_east = {'column': 'east', 'used': 2,
                  'entries': [['X', '陶瓶', '藏品登记 A-17'], ['Y', '陶瓶', '藏品登记 B-24']]}
    edited_east = {'column': 'east', 'used': 2,
                   'entries': [['X', '陶罐', '藏品登记 A-17'], ['Y', '陶瓶', '藏品登记 B-24']]}
    empty_west = {'column': 'west', 'used': 0, 'entries': []}
    expected = {'initial': [first_east, empty_west], 'edit': 'accepted',
                'before_withdrawal': [edited_east, empty_west],
                'cut': 'rejected', 'reason': 'unknown_column', 'after_cut': [edited_east]}
    actual = {'initial': summarize(initial), 'edit': edit_receipt['status'],
              'before_withdrawal': summarize(before_withdrawal),
              'cut': cut_receipt['status'], 'reason': cut_receipt['reason'], 'after_cut': summarize(after_cut)}
    downstream_expected = {'edition': 'print-R', 'seal_status': 'sealed', 'columns': [edited_east]}
    downstream_actual = {'edition': handoff['edition'], 'seal_status': handoff['seal']['status'],
                         'columns': summarize(handoff['preview'])}
    assert actual == expected, (expected, actual)
    assert downstream_actual == downstream_expected, (downstream_expected, downstream_actual)
    assert handoff['preview'] == after_cut
    assert handoff['seal'] == seal
    scenario = {
        'case_id': 'T5',
        'input': {'sample': sample, 'cut': cut, 'edit': edit, 'withdrawal': withdrawal,
                  'submit_order': ['E', 'withdrawal', 'M', 'press']},
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': ['book/proof/dispatch.py', 'book/merge/intake.py', 'book/merge/text.py',
                       'book/merge/placement.py', 'book/layout/fit.py', 'book/edition/seal.py',
                       'book/edition/readback.py'],
        'oracle': '手算每条两码点正文在宽四的栏各占一行。按选中的 X 核对改字，撤空西栏后剪贴退回，按原有东栏顺序与独立出处核对印前册。',
    }
    print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, sort_keys=True))


def main():
    sample_path = Path(__file__).with_name('samples') / 'handout.json'
    sample = json.loads(sample_path.read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='handout-demo-') as temporary:
        root = Path(temporary)
        with running_server(serve_edition(root / 'formal.sqlite')) as formal:
            with running_server(serve_proof(root / 'proof.sqlite', formal)) as proof:
                run(formal, proof, sample)


if __name__ == '__main__':
    main()
