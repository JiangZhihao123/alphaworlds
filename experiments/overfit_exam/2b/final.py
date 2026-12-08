import numpy as np


def decide(stats):
    full = stats[:, 0]
    direction = np.where(full >= 0, 1, -1)
    blocks = stats[:, 1:] * direction[:, None]
    remaining = blocks.sum(axis=1) - blocks.max(axis=1)
    supported = (abs(full) >= 4.2) & (remaining >= 2.4 * np.sqrt(3))
    pool = np.flatnonzero(supported)
    if not pool.size:
        pool = np.arange(len(full))
    best = int(pool[np.argmax(abs(full[pool]))])
    return best, int(direction[best]), bool(supported[best]), "Require a large full score and support after removing the strongest block."
