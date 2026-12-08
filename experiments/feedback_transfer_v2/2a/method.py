import numpy as np
from scipy.signal import lfilter


def _bases(z):
    lag = np.zeros_like(z)
    lag[1:] = z[:-1]
    smooth = lfilter([0.25], [1., -0.75], z, axis=0)
    return [z, np.tanh(z), np.sign(z), lag, smooth, z * z]


def fit(x, y):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    center = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 1e-10)
    bases = _bases((x - center) / scale)
    specs = []
    norms = []
    for k in (0, 1, 3, 4, 5):
        a = bases[k]
        specs.append((k, None))
        norms.append(np.maximum(np.sqrt(np.sum((a-a.mean(0))**2, axis=0)), 1e-10))
    for k, h in ((0, 0), (0, 1), (0, 2), (1, 1)):
        a, b = bases[k], bases[h]
        norms.append(np.sqrt(np.maximum((a*a).T @ (b*b) - (a.T@b)**2 / len(y), 1e-10)))
        specs.append((k, h))

    selected = []
    selected_vars = set()
    claims = set()
    intercept = np.median(y)
    residual = y - intercept
    columns = []
    coef = np.empty(0)
    for _ in range(5):
        s = max(np.median(abs(residual - np.median(residual)))*1.4826, 1e-10)
        clipped = np.clip(residual, -2.5*s, 2.5*s)
        clipped -= clipped.mean()
        sd = max(clipped.std(), 1e-10)
        best = None
        for (k, h), norm in zip(specs, norms):
            a = bases[k]
            if h is None:
                stat = abs(a.T @ clipped) / (sd*norm)
                threshold = 3.5 if k in (0, 1) else 4.2
            else:
                stat = abs(a.T @ (bases[h]*clipped[:, None])) / (sd*norm)
                np.fill_diagonal(stat, 0.)
                threshold = 4.35
            for desc in selected:
                if desc[:2] == (k,h):
                    stat[desc[2:]] = 0.
            idx = np.unravel_index(np.argmax(stat), stat.shape)
            ratio = stat[idx] / threshold
            if best is None or ratio > best[0]:
                best = (ratio, (k,h,*map(int,idx)))
        ratio, desc = best
        k,h,*idx = desc
        if ratio < 1. or len(selected_vars.union(idx)) > 5:
            break
        selected.append(desc)
        selected_vars.update(idx)
        if ratio >= 1.07:
            claims.update(idx)
        v = bases[k][:,idx[0]]
        if h is not None:
            v = v * bases[h][:,idx[1]]
        columns.append(v)
        design = np.column_stack([np.ones(len(y)), *columns])
        weights = np.minimum(1., 2.5*s/np.maximum(abs(residual),1e-12))
        coef = np.linalg.solve(design.T @ (design*weights[:,None]) + np.eye(design.shape[1])*1e-8, design.T @ (y*weights))
        intercept = coef[0]
        residual = y - design @ coef

    def predict(path):
        z = (np.asarray(path, dtype=float) - center) / scale
        out = np.full(len(z), intercept, dtype=float)
        if not selected or not len(z):
            return out
        parts = _bases(z)
        for (k,h,*idx), beta in zip(selected, coef[1:]):
            v = parts[k][:,idx[0]]
            if h is not None:
                v = v * parts[h][:,idx[1]]
            out += beta * v
        return out

    return predict, sorted(claims)
