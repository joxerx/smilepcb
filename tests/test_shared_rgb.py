import math
import unittest

from smilepcb.keyboard_routing.cross_bank import MM, Frame, banks, entry_paths
from smilepcb.keyboard_routing.rgb_templates import simple_chain, templates


class RGBTemplates(unittest.TestCase):
    def test_reflection_and_spacing(self):
        for sign in (-1, 1):
            a, b = (0, 0), (12*MM, sign*2*MM)
            windows = [(2*MM, 3*MM, sign*MM)]
            paths = list(templates(a, b, windows, 180000, 210000))
            self.assertGreater(len(paths), 1)
            for path in paths:
                self.assertEqual((path[0], path[-1]), (a,b))
                self.assertEqual(path[2][0], path[3][0])
                self.assertLessEqual(abs(path[2][0]-2500000), 200000)
                self.assertTrue(all(x[0]<=y[0] and sign*x[1]<=sign*y[1] for x,y in zip(path,path[1:])))
            self.assertEqual(paths[0][2][0], 2500000)
            self.assertEqual(list(templates(a,b,windows,180000,411000)), [])
            self.assertEqual(list(templates(a,b,[(2*MM,3*MM,-sign*MM)],180000,210000)), [])

    def test_no_guessing_at_branches(self):
        def track(a, b, side=0):
            return dict(start=(a,0),end=(b,0),layer=side,width=100,locked=False,
                        **{'class':'PCB_VIA' if a==b else 'PCB_TRACK'})

        def check(parts):
            return simple_chain(parts,(0,(0,0)),(0,(6,0)),(0,2))

        original = [track(0,1),track(1,1),track(1,5,2),track(5,5),track(5,6)]
        self.assertEqual(check(original[::-1]), (100,6,2))
        for extra in ([track(5,9)], [track(7,8)], [track(8,9),track(9,8)]):
            self.assertIsNone(check(original+extra))
        self.assertIsNone(check(original[:-1]))
        self.assertIsNone(check([dict(original[0],locked=True)]+original[1:]))
        self.assertIsNone(check([dict(original[0],width=200)]+original[1:]))


class AcrossBanks(unittest.TestCase):
    def group(self, sx, sy, count=4):
        f = Frame((50000000,80000000), sx, sy)
        rows, pins = [], {}
        for i in range(count):
            offset = 6*MM + round(i*420000*math.sqrt(2))
            y = MM-i*420000
            name = 'signal'+str(30-i)
            pins[name] = f.world((4*MM, y))
            rows.append({'class':'PCB_TRACK', 'layer':2, 'width':140000, 'net':name,
                         'start':f.world((offset+y,y)), 'end':f.world((offset+y+8*MM,y+8*MM))})
        return list(banks(f.center,pins,rows[::-1]))

    def test_signed_frames_and_equal_pitch(self):
        for sx in (-1,1):
            for sy in (-1,1):
                group, = self.group(sx,sy)
                self.assertEqual(group.pitch,420000)
                self.assertEqual(len(group.nets),4)
                for outside, start in [(False,(MM,4*MM)),(True,(2*MM,-6*MM))]:
                    candidates = list(entry_paths(group,start,outside))
                    self.assertTrue(candidates)
                    for path, end, common in candidates:
                        self.assertEqual(group.frame.local(group.frame.world(end)),end)
                        self.assertEqual(path[-1][0]-path[-1][1], end[0]-end[1])
                        q=(group.outer if outside else group.inner)[0]
                        self.assertAlmostEqual(abs(end[0]-end[1]-q)/math.sqrt(2),group.pitch,delta=1)
                        self.assertGreater(common,2*MM)

    def test_two_parallel_segments_are_not_a_bank(self):
        self.assertFalse(self.group(-1,1,2))
