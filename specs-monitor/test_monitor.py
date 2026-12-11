import tempfile
import time
import unittest
from pathlib import Path

import monitor


class MonitorTests(unittest.TestCase):
    def test_live_samples_and_history(self):
        sampler = monitor.Sampler()
        sampler.sample()
        time.sleep(1.05)
        data = sampler.sample()
        self.assertGreaterEqual(data['cpu'], 0)
        self.assertLessEqual(data['cpu'], 100)
        self.assertTrue(data['cores'])
        self.assertGreater(data['memory'][2], 0)
        self.assertTrue(all(d[0].startswith('/') for d in data['drives']))
        self.assertEqual(len(sampler.history['cpu']), 2)

    def test_position_survives_read_back_and_is_clamped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'position.json'
            monitor.save_position(path, 82, 100, 'eDP-1')
            self.assertEqual(monitor.load_position(path, 'eDP-1'), (82, 100))
        self.assertEqual(monitor.clamp_position(900, -200, 800, 600, 256, 570), (544, 0))

    def test_renderer_leaves_bars_graphs_and_background_clear(self):
        data = monitor.Sampler().sample()
        renderer = monitor.Renderer(60)
        surface = monitor.cairo.ImageSurface(monitor.cairo.FORMAT_ARGB32, 256, 700)
        renderer.draw(monitor.cairo.Context(surface), data, {}, 1)
        surface.flush()
        pixels = surface.get_data()
        stride = surface.get_stride()
        alpha = lambda x, y: pixels[y * stride + 4 * x + 3]
        self.assertEqual(alpha(0, 0), 0)
        self.assertEqual(alpha(240, 36), 0)  # empty CPU track on first sample
        self.assertGreater(sum(b > 0 for b in pixels[3::4]), 500)


if __name__ == '__main__':
    unittest.main()
