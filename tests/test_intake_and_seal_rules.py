from tests.helpers import BookTestCase, by_column, labels


class IntakeAndSealRuleTests(BookTestCase):
    def test_copy_rejected(self):
        self.prepare()
        copy = self.operation('copy', 'M', 'X', copy='C', column='west')
        edit = self.operation('edit', 'E', 'C', text='陶罐')
        edit2 = self.operation('edit', 'E2', 'C', text='陶盏')
        late = self.operation('edit', 'E3', 'C', text='陶杯')
        other_copy = self.operation('copy', 'N-copy', 'Y', copy='D', column='west')
        other_edit = self.operation('edit', 'N-edit', 'D', text='陶罐')
        for packet in (edit, edit2, other_edit):
            self.assertEqual(self.receive(packet)['status'], 'pending')
        self.revise([{'column': 'west', 'remove': True}])
        self.assertEqual(self.receive(copy)['reason'], 'unknown_column')
        for packet in (edit, edit2):
            receipt = self.receipt(packet['op'])
            self.assertEqual((receipt['status'], receipt['reason']), ('rejected', 'copy_rejected'))
            self.assertEqual(self.receive(packet), receipt)
        self.assertEqual(self.receive(late)['reason'], 'copy_rejected')
        self.assertEqual(self.receipt('N-edit')['status'], 'pending')
        self.assertEqual(labels(self.preview()), [('east', 'X', '陶瓶'), ('east', 'Y', '陶瓶')])
        self.assertEqual(self.receive(other_copy)['status'], 'rejected')
        self.assertEqual(self.receipt('N-edit')['reason'], 'copy_rejected')
        self.assertEqual(self.seal()['status'], 'sealed')

    def test_copy_origin(self):
        self.prepare()
        local_only = self.operation('edit', 'local', 'X', text='陶盏')
        self.assertEqual(local_only['data']['text'], '陶盏')
        copy = self.operation('copy', 'M', 'X', copy='C', column='west')
        edit = self.operation('edit', 'E', 'C', text='陶罐')
        self.assertEqual(self.receive(edit)['status'], 'pending')
        self.assertEqual(self.receive(copy)['entry'], 'C')
        west = by_column(self.preview())['west']
        self.assertEqual(west['entries'], [{'entry': 'C', 'root': 'X', 'origin': 'X', 'revision': 'v1',
                                            'source': '藏品登记 A-17', 'text': '陶盏', 'lines': 1}])
        self.assertEqual(self.receive(edit)['status'], 'accepted')
        result = self.preview()
        self.assertEqual(labels(result), [('east', 'X', '陶瓶'), ('east', 'Y', '陶瓶'), ('west', 'C', '陶罐')])
        expected = {**west['entries'][0], 'text': '陶罐'}
        self.assertEqual(by_column(result)['west']['entries'], [expected])

    def test_round_scope(self):
        self.prepare()
        self.prepare('R2', 'P2')
        copy1 = self.operation('copy', 'M1', 'X', copy='C', column='west')
        edit1 = self.operation('edit', 'E1', 'C', text='陶罐')
        copy2 = self.operation('copy', 'M2', 'Y', proof='P2', copy='C', column='west')
        edit2 = self.operation('edit', 'E2', 'C', proof='P2', text='陶杯')
        for packet in (edit1, edit2):
            self.assertEqual(self.receive(packet)['status'], 'pending')
        self.assertEqual(self.seal('one')['open'], ['E1'])
        self.assertEqual(self.seal('two', 'R2')['open'], ['E2'])
        self.assertEqual(self.receive(copy1)['status'], 'accepted')
        self.assertEqual(self.receive(edit1)['status'], 'accepted')
        self.assertEqual(self.seal('one')['edition'], 'print-R')
        self.assertEqual(self.receipt('E2')['status'], 'pending')
        self.assertEqual(self.seal('two', 'R2')['open'], ['E2'])
        self.assertEqual(self.receive(copy2)['status'], 'accepted')
        self.assertEqual(self.receive(edit2)['status'], 'accepted')
        self.assertEqual(self.seal('two', 'R2')['edition'], 'print-R2')
        first = self.call('/editions/print-R')['preview']
        second = self.call('/editions/print-R2')['preview']
        self.assertEqual((labels(first)[-1], labels(second)[-1]), (('west', 'C', '陶罐'), ('west', 'C', '陶杯')))

    def test_intake_checks_grant_and_new_copy_binding(self):
        self.prepare()
        self.open_proof(proof='Other', station='other-desk')
        copy = self.operation('copy', 'M', 'X', copy='C', column='west')
        edit = self.operation('edit', 'E', 'C', text='陶罐')
        no_opening = {**edit, 'op': 'absent', 'proof': 'Unknown'}
        self.assertEqual(self.receive(no_opening, status=404)['reason'], 'unknown_proof')
        wrong_station = {**edit, 'op': 'wrong', 'proof': 'Other'}
        self.assertEqual(self.receive(wrong_station, status=409)['reason'], 'proof_conflict')
        other_opening = {**edit, 'op': 'foreign', 'proof': 'Other', 'station': 'other-desk'}
        self.assertEqual(self.receive(other_opening)['status'], 'pending')
        self.assertEqual(self.receive(edit)['status'], 'pending')
        self.assertEqual(self.receive(copy)['status'], 'accepted')
        self.assertEqual(self.receipt('foreign')['reason'], 'invalid_birth')
        self.assertEqual(self.receipt('E')['status'], 'pending')
        self.assertEqual(self.receive(edit)['status'], 'accepted')
        self.assertEqual(labels(self.preview())[-1], ('west', 'C', '陶罐'))
