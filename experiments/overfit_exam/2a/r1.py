import numpy as np


def decide(stats):
    full = stats[:, 0]
    signs = np.where(full >= 0, 1, -1)
    blocks = stats[:, 1:] * signs[:, None]
    after_drop = (blocks.sum(axis=1) - blocks.max(axis=1)) / np.sqrt(3)
    scale = max(1.0, float(np.median(np.abs(full))) / 0.67449)
    strength = np.minimum(np.abs(full) / (4.2 * scale), after_drop / 3.0)
    strength = np.where(np.min(blocks, axis=1) > 0, strength, np.minimum(strength, 0.99))
    best = int(np.argmax(strength))
    return best, int(signs[best]), bool(strength[best] >= 1), "Require a large search-adjusted score and persistence after dropping the strongest block."
