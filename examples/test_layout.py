"""Check production presets without Blender. Run with a standard Python interpreter."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import layout
import rules


class LayoutTests(unittest.TestCase):
    def test_presets(self):
        self.assertEqual(len(rules.variants()), 60)
        for item in rules.variants():
            dims = (item['unit_width'], item['depth'], item['height'])
            with self.subTest(size=dims):
                r = layout.build_layout(*dims)
                self.assertTrue(r['ok'], r['errors'])
                self.assertEqual(tuple(r[k] for k in ('w','d','h')), dims)
                ids = {part['id'] for part in r['parts']}
                self.assertEqual(len(ids), len(r['parts']))
                for joint in r['joints']:
                    child = joint['child']
                    # Drawer pivots own a face, box and handle. Doors have their own panel.
                    if joint['type'] == 'prismatic':
                        child += '_Face'
                    self.assertIn(child, ids)

    def test_demo_and_default(self):
        for w,h,ratio,hinges,slides,windows in [
            (0.8,1.8,None,2,4,0), (1.0,2.0,None,4,0,2),
            (1.0,1.8,0.69,2,4,2), (1.0,1.8,None,2,8,2)
        ]:
            r = layout.build_layout(w,0.60,h,door_ratio=ratio)
            self.assertTrue(r['ok'])
            self.assertEqual(sum(j['type']=='revolute' for j in r['joints']), hinges)
            self.assertEqual(sum(j['type']=='prismatic' for j in r['joints']), slides)
            self.assertEqual(sum(p['kind']=='window' for p in r['parts']), windows)

    def test_invalid(self):
        for dims in [(0.59,0.60,1.8), (0.8,0.71,1.8), (1.0,0.60,2.1)]:
            self.assertFalse(layout.build_layout(*dims)['ok'])
        for ratio in [0,1,-0.3,float('nan')]:
            self.assertFalse(layout.build_layout(1,0.6,1.8,door_ratio=ratio)['ok'])


if __name__ == '__main__':
    unittest.main()
