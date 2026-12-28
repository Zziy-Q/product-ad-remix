"""同一广告换技能、恢复、中途改稿及素材隔离的行为回归。"""
import base64
import json
import unittest

import production as p
import timeline
import test_scope


class Drafts(unittest.TestCase):
    def setUp(self):
        self.t = t = test_scope.ScopeTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.images()

    def export(self, attempt, route, **changes):
        t = self.t
        plan = dict(t.plan, prompt='合成样本A', rehearsal=False,
                    choice=t.choice(workflow=route, attempt_id=attempt))
        t.spec.write_text(json.dumps(dict(plan, **changes)))
        return t.export(attempt)

    def test_unbound_cannot_be_relabelled(self):
        self.t.shots('A')
        for route in ('chatcut-ugc', 'workbench'):
            with self.subTest(route=route), self.assertRaises(ValueError):
                self.export('v1', route)

    def test_switch_requires_distinct_execution_even_when_words_match(self):
        t = self.t
        draft = t.prepare('A','one','chatcut-ugc')
        first = self.export('one','chatcut-ugc')
        with self.assertRaises(ValueError):
            self.export('two','workbench')
        old = p.read_object(draft)
        with self.assertRaises(ValueError):
            t.prepare('A','two','workbench',run_id=old['run_id'])
        with self.assertRaises(ValueError):
            self.export('two','workbench')
        t.prepare('A','two','workbench')
        second = self.export('two','workbench')
        self.assertEqual(first['storyboard'],second['storyboard'])
        def receipt(plan):
            return json.loads(base64.b64decode(plan['replacement']['manifest']))['draft']
        self.assertNotEqual(receipt(first)['run_id'],receipt(second)['run_id'])
        self.assertEqual(receipt(first)['original'],receipt(second)['original'])
        self.assertNotIn(receipt(first)['original'], first['prompt'])
        self.assertEqual(first,self.export('one','chatcut-ugc'))

    def test_formal_draft_bound_to_inputs_and_prompt(self):
        t=self.t
        t.prepare('A','one','chatcut-ugc')
        for change in (dict(prompt='改写'),dict(images=['front','side']),dict(videos=['srcB'])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.export('one','chatcut-ugc',**change)
        t.prepare('A','one','chatcut-ugc')
        self.export('one','chatcut-ugc')

    def test_raw_record_cannot_be_reused_for_another_ad(self):
        t=self.t
        draft=t.prepare('A','one','chatcut-ugc')
        with self.assertRaises(ValueError):
            timeline.run(*t.args,'B','srcB','wrong',draft=draft,original=draft.with_suffix('.txt'))

    def test_no_selection_and_no_original(self):
        t=self.t
        draft=t.prepare('A','one','chatcut-ugc')
        with self.assertRaises(ValueError):
            timeline.run(*t.args,'A','srcA','other',draft=draft)
        data=p.read_json(draft)
        data['choice']['attempt_id']='other'
        draft.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            timeline.run(*t.args,'A','srcA','missing',draft=draft,original=draft.with_suffix('.txt'))

    def test_mixed_original_and_missing_image_rejected_before_record(self):
        t = self.t
        other = t.prepare('A', 'one', 'chatcut-ugc')
        path = t.prepare('B', 'two', 'workbench', collect=False)
        raw = path.with_suffix('.txt')
        draft = p.read_object(path)
        def submit(original):
            timeline.run(*t.args, 'B', 'srcB', 'bound-B-two', draft=path, original=original)
        with self.assertRaisesRegex(ValueError, '原稿'):
            submit(other.with_suffix('.txt'))
        path.write_text(json.dumps(dict(draft, images=['front'])))
        with self.assertRaisesRegex(ValueError, '参考图'):
            submit(raw)
        self.assertFalse(p.run_path(t.folder, draft).exists())
        self.assertFalse((t.folder / 'drafts/B/two.json').exists())
        path.write_text(json.dumps(draft))
        submit(raw)
        (t.folder / 'drafts/B/two.json').unlink()
        submit(raw)
        self.assertTrue((t.folder / 'drafts/B/two.json').is_file())

    def test_run_whitespace_and_reordered_selection(self):
        t = self.t
        record = p.read_object(t.prepare('A','one','chatcut-ugc'))
        with self.assertRaises(ValueError):
            t.prepare('B','two','workbench',run_id=record['run_id'] + ' ')
        t.spec.write_text(json.dumps(dict(videos=['srcA'],choice=dict(reversed(list(record['choice'].items()))))))
        self.assertEqual(p.select_video(*t.args, 'A', 'one', t.spec)['choice'], record['choice'])

    def test_rehearsal_is_separate_from_formal_shots(self):
        t = self.t
        t.shots('A')
        before = t.export('dry')
        t.prepare('A', 'one', 'workbench')
        self.assertEqual(before, t.export('dry'))
        t.spec.write_text(json.dumps(dict(t.plan,choice=t.choice(attempt_id='new'))))
        with self.assertRaises(ValueError):
            p.select_video(*t.args, 'A', 'new', t.spec)
        self.assertFalse((t.folder / 'choices/A/new.json').exists())
