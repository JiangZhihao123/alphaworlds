import numpy as np


def decide(stats):
    whole = stats[:, 0]
    direction = np.where(whole >= 0, 1, -1)
    blocks = stats[:, 1:] * direction[:, None]
    rest = (blocks.sum(axis=1) - blocks.max(axis=1)) / np.sqrt(3)
    # Keep evidence on its original scale while discounting single-block peaks.
    strength = np.minimum(np.abs(whole) / 4.2, rest / 2.5)
    best = int(np.argmax(strength))
    return best, int(direction[best]), bool(strength[best] >= 1), "Require a strong whole-sample score and directional evidence after omitting the strongest block."
