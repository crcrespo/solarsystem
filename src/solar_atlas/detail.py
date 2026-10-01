"""Feedback control from completed render times, independent of idle FPS and vsync."""
import math
from collections import deque

import numpy as np


class AdaptiveDetail:
    def __init__(self, maximum, initial=120000, target_fps=60, margin=.30):
        self.maximum = int(maximum)
        self.count = min(initial, self.maximum)
        self.target_fps = target_fps
        self.margin = margin
        self.budget_ms = 1000 / target_fps * (1-margin)
        self.samples = deque(maxlen=30)
        self.last_change = 0.
        self.last_measurement = 0.
        self.render_ms = None
        self.ceiling = self.maximum

    def set_maximum(self, maximum, now):
        self.maximum = int(maximum)
        self.count = min(self.count or 120000, self.maximum)
        self.ceiling = self.maximum
        self.reset(now)

    def reset(self, now):
        self.samples.clear()
        self.last_change = now

    def observe(self, milliseconds, now):
        # Exclude uploads/compilation immediately after changing the draw set.
        if not math.isfinite(milliseconds) or milliseconds <= 0 or now-self.last_change < .35:
            return
        self.samples.append(milliseconds)
        self.last_measurement = now

    def update(self, now):
        if len(self.samples) < 12 or now-self.last_change < 2 or now-self.last_measurement > .5:
            return False
        # One isolated spike in 30 samples must not change the object count.
        self.render_ms = float(np.percentile(self.samples, 90))
        old = self.count
        minimum = min(20000, self.maximum)
        # After temporary load disappears, ordinary headroom must permit recovery;
        # fixed scene overhead can make a 60%-of-budget threshold unreachable.
        if self.render_ms < self.budget_ms*.82 and now-self.last_change > 10:
            self.ceiling = self.maximum
        if self.render_ms > self.budget_ms:
            self.ceiling = min(self.ceiling, max(minimum, int(self.count*.95)))
            ratio = max(.5, min(.80, self.budget_ms/self.render_ms*.90))
            self.count = max(minimum, int(self.count*ratio))
        elif self.render_ms < self.budget_ms*.82 and self.count < self.ceiling:
            step = min(150000, max(20000, int(self.count*.20)))
            self.count = min(self.ceiling, self.count+step)
        if self.count != old:
            self.reset(now)
            return True
        return False
