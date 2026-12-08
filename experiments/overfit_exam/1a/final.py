import numpy as np


def decide(stats):
    scores = np.asarray(stats)
    full = scores[:, 0]
    index = int(np.argmax(np.abs(full)))
    sign = 1 if full[index] >= 0 else -1
    scale = np.median(np.abs(full - np.median(full))) / 0.67449
    threshold = 4.25 * max(1., scale)
    blocks = sign * scores[index, 1:]
    found = bool(abs(full[index]) >= threshold and blocks.min() >= 0.5)
    return index, sign, found, "Require a large search-adjusted full score and directional support in all four blocks."
