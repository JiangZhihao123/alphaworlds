import numpy as np
from scipy.ndimage import uniform_filter1d


def signal(x, key):
    kind, i, *params = key
    a = x[:, i]
    if kind == 'linear':
        return a
    if kind == 'tanh':
        return np.tanh(a)
    if kind == 'lag':
        lag = params[0]
        out = np.zeros_like(a)
        out[lag:] = a[:-lag]
        return out
    if kind == 'roll':
        width = params[0]
        total = np.r_[0., np.cumsum(a)]
        end = np.arange(1, len(a) + 1)
        start = np.maximum(end - width, 0)
        return (total[end] - total[start]) / (end - start)
    j = params[0]
    if kind == 'product':
        return np.tanh(a * x[:, j])
    return a * (x[:, j] > params[1])


def fit(x, y):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    n, p = x.shape
    # Adjacent training residual magnitudes estimate local noise, excluding the current response.
    center = np.median(y)
    mag = np.abs(y - center)
    scale = (41 * uniform_filter1d(mag, 41, mode='reflect') - mag) / 40
    scale = np.maximum(scale, np.median(scale) * .35)
    u = (y - center) / scale
    w = 1 / (scale**2 * (1 + (u / 2.8)**2))
    w /= np.mean(w)
    target = y - np.average(y, weights=w)
    wy = target * w
    noise = np.mean(wy**2)
    # Frozen model comparison, with a search penalty for the effective size of each family.
    pool = [(0., [], [])]
    alternatives = {frozenset(): 0.}

    def consider(keys, penalty):
        design = np.column_stack([signal(x, k) for k in keys])
        design -= np.average(design, axis=0, weights=w)
        gram = design.T @ (w[:, None] * design)
        cov = design.T @ wy
        coef = np.linalg.lstsq(gram, cov, rcond=1e-9)[0]
        score = float(cov @ coef / noise - penalty)
        drivers = frozenset([int(k[1]) for k in keys] + [int(k[2]) for k in keys if k[0] in ("product", "gate")])
        alternatives[drivers] = max(score, alternatives.get(drivers, -np.inf))
        if score > pool[0][0]:
            pool[0] = (score, keys, coef)

    for i in range(p):
        for kind, penalty in [('linear', 10), ('tanh', 10.4)]:
            consider([(kind, i)], penalty)
        for step in [1, 2, 4, 8]:
            consider([('lag', i, step)], 16)
        for width in [4, 12]:
            consider([('roll', i, width)], 15)

    # Residual screening avoids including a correlated proxy for a linear driver.
    for i in np.argsort(np.abs(x.T @ wy))[-3:]:
        xi = x[:, i] - np.average(x[:, i], weights=w)
        resid = target - xi * (xi @ wy) / (xi @ (xi*w))
        for j in np.argsort(np.abs(x.T @ (resid*w)))[-3:]:
            if i != j:
                consider([('linear', i), ('linear', j)], 19)

    a = np.tanh(x)
    product_scores = np.abs(a.T @ (wy[:, None] * a))
    pairs = np.triu_indices(p, 1)
    for index in np.argsort(product_scores[pairs])[-16:]:
        i,j = pairs[0][index], pairs[1][index]
        consider([('product', i, j)], 17)

    # A sign-switch score screens directed pairs before threshold refinement.
    for threshold in [-.35, 0., .35]:
        gate = (x > threshold).astype(float)
        gate -= np.mean(gate, axis=0)
        score = np.abs(x.T @ (wy[:, None] * gate))
        np.fill_diagonal(score, 0)
        for index in np.argsort(score, axis=None)[-12:]:
            i, j = np.unravel_index(index, score.shape)
            for t in [threshold-.1, threshold, threshold+.1]:
                term = ('gate', i, j, t)
                consider([term], 19)
                consider([('linear', i), term], 24)

    evidence, keys, _ = pool[0]
    if not keys:
        return lambda path: np.zeros(len(path)), []
    design = np.column_stack([signal(x, k) for k in keys])
    design = np.column_stack([np.ones(n), design])
    coef = np.zeros(design.shape[1])
    for _ in range(5):
        resid = (y - design @ coef) / scale
        ww = 1 / (scale**2 * (1 + (resid / 2.8)**2))
        coef = np.linalg.lstsq(design.T @ (ww[:,None]*design), design.T @ (ww*y), rcond=1e-9)[0]
    features = {int(k[1]) for k in keys}
    features.update(int(k[2]) for k in keys if k[0] in ['gate', 'product'])
    shrink = np.clip(.55 + .04 * evidence, .55, .98)

    def predict(path):
        result = np.zeros(len(path))
        for k, slope in zip(keys, coef[1:]):
            result += slope * signal(path, k)
        return shrink * (result + coef[0])
    supported = []
    for feature in sorted(features):
        alternative = max(value for drivers, value in alternatives.items() if feature not in drivers)
        minimum = 4.0 if len(features) == 1 else 5.0
        if evidence > minimum and evidence - alternative > 2.5:
            supported.append(feature)
    return predict, supported
