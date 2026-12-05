import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from book.common import request_json, running_server
from book.edition.http import serve_edition
from book.proof.http import serve_proof
from tests.helpers import _SAMPLE_PATH
import json


class SwapTests(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(_SAMPLE_PATH.read_text(encoding='utf-8'))
        temporary = TemporaryDirectory(prefix='handout-swap-tests-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.formal_server = running_server(serve_edition(self.root / 'formal.sqlite'))
        self.formal = self.formal_server.__enter__()
        self.addCleanup(lambda: self.formal_server.__exit__(None, None, None))
        self.ports = {}
        self.desks = []
        for name, station in (('a.sqlite', 'a'), ('b.sqlite', 'b')):
            manager = running_server(serve_proof(self.root / name, self.formal))
            url = manager.__enter__()
            self.ports[name] = int(url.rsplit(':', 1)[1])
            self.desks.append([manager, url, station, name])
        self.addCleanup(self._stop_desks)
        self.a, self.b = self.desks[0][1], self.desks[1][1]

    def _stop_desks(self):
        for manager, _url, _station, _name in self.desks:
            if manager is not None:
                manager.__exit__(None, None, None)

    def _restart_desk(self, index):
        manager, _url, _station, name = self.desks[index]
        if manager is not None:
            manager.__exit__(None, None, None)
        manager = running_server(serve_proof(self.root / name, self.formal, self.ports[name]))
        url = manager.__enter__()
        self.desks[index][0] = manager
        self.desks[index][1] = url
        return url

    def _seed(self):
        request_json(self.formal, '/submissions', 'POST', self.sample['submission'])
        layout = {**self.sample['layout'], 'round': 'R'}
        request_json(self.formal, '/rounds', 'POST', layout)
        request_json(self.a, '/proofs', 'POST', {'round': 'R', 'proof': 'PA', 'station': 'a'})
        request_json(self.b, '/proofs', 'POST', {'round': 'R', 'proof': 'PB', 'station': 'b'})

    def _edit(self, base, proof, op, text, entry='X'):
        status, packet = request_json(base, '/operations', 'POST',
                                      {'proof': proof, 'op': op, 'kind': 'edit',
                                       'entry': entry, 'text': text})
        self.assertEqual(status, 200, packet)
        return packet

    def _draft(self, base, proof, entry='X'):
        status, view = request_json(base, f'/proofs/{proof}')
        self.assertEqual(status, 200, view)
        return next(row for row in view['draft'] if row['entry'] == entry)

    def _swap(self, entry='X'):
        return {'swap': 'W', 'round': 'R', 'entry': entry, 'desks': [
            {'proof': 'PA', 'url': self.a}, {'proof': 'PB', 'url': self.b}]}

    def test_swap_exchanges_drafts_and_keeps_formal_text(self):
        self._seed()
        first = self._edit(self.a, 'PA', 'EA', '甲稿')
        second = self._edit(self.b, 'PB', 'EB', '乙稿')
        accepted = request_json(self.formal, '/intake', 'POST', second)
        self.assertEqual(accepted[1]['status'], 'accepted')
        self._edit(self.b, 'PB', 'EB2', '乙稿')

        status, reply = request_json(self.formal, '/swaps', 'POST', self._swap())
        self.assertEqual((status, reply), (200, {'swap': 'W', 'status': 'swapped'}))

        self.assertEqual(self._draft(self.a, 'PA')['text'], '乙稿')
        self.assertEqual(self._draft(self.b, 'PB')['text'], '甲稿')
        self.assertEqual(self._draft(self.a, 'PA')['handoff'],
                         {'swap': 'W', 'from_proof': 'PB', 'from_op': 'EB2'})
        self.assertEqual(self._draft(self.b, 'PB')['handoff'],
                         {'swap': 'W', 'from_proof': 'PA', 'from_op': 'EA'})
        # Original operation packets remain retrievable; formal text is untouched.
        self.assertEqual(request_json(self.a, '/operations/EA')[1], first)
        preview = request_json(self.formal, '/previews/R')[1]
        self.assertEqual(next(e for p in preview['pages'] for c in p['columns']
                              for e in c['entries'] if e['entry'] == 'X')['text'], '乙稿')

    def test_stale_edit_refused_and_accepted_op_replays(self):
        self._seed()
        first = self._edit(self.a, 'PA', 'EA', '甲稿')
        second = self._edit(self.b, 'PB', 'EB', '乙稿')
        original = request_json(self.formal, '/intake', 'POST', second)[1]
        request_json(self.formal, '/swaps', 'POST', self._swap())

        status, reply = request_json(self.formal, '/intake', 'POST', first)
        self.assertEqual(status, 409, reply)
        # Repeating the stale piece stays a 409; the accepted one replays its receipt.
        self.assertEqual(request_json(self.formal, '/intake', 'POST', first)[0], 409)
        self.assertEqual(request_json(self.formal, '/intake', 'POST', second)[1], original)

        fresh = self._edit(self.a, 'PA', 'NA', '乙稿续校')
        status, receipt = request_json(self.formal, '/intake', 'POST', fresh)
        self.assertEqual(status, 200)
        self.assertEqual(receipt['handoff'], {'swap': 'W', 'from_proof': 'PB', 'from_op': 'EB'})
        self.assertEqual(receipt['status'], 'accepted')

    def test_conflict_and_unknown_reference_statuses(self):
        self._seed()
        self._edit(self.a, 'PA', 'EA', '甲稿')
        self._edit(self.b, 'PB', 'EB', '乙稿')
        request_json(self.formal, '/swaps', 'POST', self._swap())

        status, _ = request_json(self.formal, '/swaps', 'POST', {**self._swap(), 'entry': 'Y'})
        self.assertEqual(status, 409)
        status, _ = request_json(self.formal, '/swaps', 'POST', {**self._swap(), 'swap': 'W2'})
        self.assertEqual(status, 409)
        # Identical replay returns the original terminal receipt.
        status, reply = request_json(self.formal, '/swaps', 'POST', self._swap())
        self.assertEqual((status, reply), (200, {'swap': 'W', 'status': 'swapped'}))
        self.assertEqual(request_json(self.formal, '/swaps/unknown')[0], 404)

        bad_url = {**self._swap(), 'swap': 'W3',
                   'desks': [{'proof': 'PA', 'url': 'http://10.0.0.1'},
                             {'proof': 'PB', 'url': self.b}]}
        self.assertEqual(request_json(self.formal, '/swaps', 'POST', bad_url)[0], 400)
        ghost = {**self._swap(), 'swap': 'W4',
                 'desks': [{'proof': 'NOPE', 'url': self.a}, {'proof': 'PB', 'url': self.b}]}
        self.assertEqual(request_json(self.formal, '/swaps', 'POST', ghost)[0], 404)

    def test_pending_swap_blocks_affected_intake_and_seal(self):
        self._seed()
        first = self._edit(self.a, 'PA', 'EA', '甲稿')
        self._edit(self.b, 'PB', 'EB', '乙稿')
        manager = self.desks[1][0]
        manager.__exit__(None, None, None)
        self.desks[1][0] = None

        status, reply = request_json(self.formal, '/swaps', 'POST', self._swap())
        self.assertEqual((status, reply['status']), (202, 'pending'))
        self.assertEqual(request_json(self.formal, '/swaps/W'), (202, reply))

        status, pending = request_json(self.formal, '/intake', 'POST', first)
        self.assertEqual((status, pending['status']), (202, 'pending'))
        status, seal = request_json(self.formal, '/seals', 'POST',
                                    {'round': 'R', 'request': 'press'})
        self.assertEqual((status, seal['status']), (202, 'pending'))

        # Bring the desk back on the same loopback port and resume with identical parameters.
        new_b = self._restart_desk(1)
        self.assertEqual(new_b, self.b)
        status, reply = request_json(self.formal, '/swaps', 'POST', self._swap())
        self.assertEqual((status, reply), (200, {'swap': 'W', 'status': 'swapped'}))
        self.assertEqual(self._draft(self.a, 'PA')['text'], '乙稿')
        status, sealed = request_json(self.formal, '/seals', 'POST',
                                      {'round': 'R', 'request': 'press'})
        self.assertEqual((status, sealed['status']), (200, 'sealed'))


if __name__ == '__main__':
    unittest.main()
