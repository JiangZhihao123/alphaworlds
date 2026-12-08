import numpy as np
from scipy.ndimage import correlate1d


def rolling(x, window):
    if window == 1:
        return x
    sums = np.vstack((np.zeros((1, x.shape[1])), np.cumsum(x, axis=0)))
    end = np.arange(1, len(x) + 1)
    start = np.maximum(0, end - window)
    return (sums[end] - sums[start]) / (end - start)[:, None]


def fit(x, y):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    median = np.median(y)
    residual = y - median
    scale = max(np.median(abs(residual)) / .6745, 1e-10)
    kernel = np.ones(41)
    kernel[20] = 0
    local_scale = correlate1d(np.minimum(abs(residual), 3 * scale), kernel / 40)
    sigma = np.maximum(.5 * scale, 1.15 * local_scale)
    u = residual / sigma
    score = u / ((1 + u * u / 5) * sigma)
    deriv = (1 - u * u / 5) / ((1 + u * u / 5) ** 2 * sigma ** 2)
    score -= score.mean()
    scale_x = np.maximum(x.std(axis=0), 1e-8)
    center = x.mean(axis=0)
    z = (x - center) / scale_x
    n, d = z.shape
    ts = np.tanh(z)
    choices = []

    def offer(v, spec, threshold, ids):
        m = v.mean()
        h = v - m
        stat = np.dot(h, score) / np.sqrt(max(np.dot(h*h, score*score), 1e-20))
        b = np.dot(h, score) / max(np.dot(h*h, deriv), 1e-20)
        choices.append((stat*stat - threshold**2, spec, m, b, stat, sorted(ids)))

    for i in range(d):
        offer(z[:, i], ('raw', i), 3.35, [i])
        offer(ts[:, i], ('tanh', i), 3.35, [i])

    def shortlist(a, g, symmetric=False):
        s = (a.T @ (score[:, None] * g)) / np.sqrt(np.maximum(
            (a*a).T @ ((score*score)[:, None] * g*g), 1e-20))
        np.fill_diagonal(s, 0)
        if symmetric:
            s = np.triu(s, 1)
        return [np.unravel_index(k, s.shape) for k in np.argsort(abs(s).ravel())[-4:]]

    for i, j in shortlist(ts, ts, True):
        offer(np.tanh(z[:, i]*z[:, j]), ('product', i, j), 4.15, [i, j])
    for w in (1, 4, 12):
        state = rolling(z, w)
        for cutoff in (0., .3):
            mask = (state > cutoff).astype(float)
            for mode in ('sign', 'gate'):
                g = 2*mask-1 if mode == 'sign' else mask
                for i, j in shortlist(z, g):
                    v = z[:, i]*g[:, j]
                    offer(v, (mode, i, j, w, cutoff), 4.40 if w == 1 else 4.85, [i,j])

    evidence, spec, mean, beta, stat, ids = max(choices, key=lambda v: v[0])
    factor = 1 / (1 + np.exp(-np.clip(evidence / 2, -40, 40)))
    extra = None
    claimed = []
    if evidence >= 4.0:
        for feature in ids:
            if len(ids) == 2:
                alternative = max((item[0] for item in choices if feature not in item[-1]), default=0.0)
                if evidence - max(0.0, alternative) < 2.0:
                    continue
            claimed.append(int(feature))
    if spec[0] == 'raw' and evidence > 1.5:
        i = spec[1]
        sr = score - deriv * beta * (z[:, i] - mean)
        cor = (z.T @ sr) / np.sqrt(np.maximum((z*z).T @ (sr*sr), 1e-20))
        cor[i] = 0
        j = int(np.argmax(abs(cor)))
        if abs(cor[j]) > 2.85:
            b = np.dot(z[:,j], sr) / max(np.dot(z[:,j]**2, deriv),1e-20)
            extra = (j, b * (1 - 1 / cor[j]**2))
            if claimed and abs(cor[j]) > 3.5:
                claimed = sorted(claimed + [j])

    def predict(path):
        a = (np.asarray(path) - center) / scale_x
        kind, i = spec[:2]
        v = a[:, i]
        if kind == 'tanh':
            v = np.tanh(v)
        elif kind == 'product':
            v = np.tanh(v * a[:, spec[2]])
        elif kind in ('gate', 'sign'):
            _, _, j, w, cutoff = spec
            gate = rolling(a[:, j:j+1], w)[:, 0] > cutoff
            v = v * (2*gate-1 if kind == 'sign' else gate)
        out = factor * beta * (v - mean)
        if extra is not None:
            out += extra[1] * a[:, extra[0]]
        return out

    return predict, claimed
