import numpy as np


def transformed(z, kind, lag=0):
    if kind == 'linear':
        return z
    if kind == 'bounded':
        return np.tanh(z)
    if kind == 'square':
        return z * z
    if kind == 'lag':
        result = np.zeros_like(z)
        if len(z) > lag:
            result[lag:] = z[:-lag]
        return result
    cumulative = np.vstack((np.zeros((1, z.shape[1])), np.cumsum(z, axis=0)))
    end = np.arange(1, len(z) + 1)
    start = np.maximum(end - lag, 0)
    return (cumulative[end] - cumulative[start]) / (end - start)[:, None]


def term(z, kind, k, i, j):
    if kind == 'pair':
        return z[:, i] * z[:, j]
    if kind == 'softpair':
        return np.tanh(z[:, i]) * np.tanh(z[:, j])
    return transformed(z[:, [i]], kind, k)[:, 0]


def fit(x, y):
    y = np.asarray(y).ravel()
    mean, scale = x.mean(0), np.maximum(1e-10, x.std(0))
    z = (x - mean) / scale
    n = len(y)
    target = y - y.mean()
    specs = [('linear', 0, 3.35), ('bounded', 0, 3.65), ('square', 0, 3.85)]
    specs += [('lag', k, 4.25) for k in (1, 2, 3, 4, 5, 8, 12, 16)]
    specs += [('roll', k, 3.95) for k in (3, 8, 24)]
    banks = []
    for kind, k, penalty in specs:
        a = transformed(z, kind, k)
        a = a - a.mean(0)
        a /= np.maximum(np.linalg.norm(a, axis=0), 1e-10)
        banks.append((kind, k, penalty, a))
    pairs = []
    for name, v, penalty in [('pair', z, 4.40), ('softpair', np.tanh(z), 4.55)]:
        second = v * v
        first = v.T @ v / n
        norm = np.sqrt(np.maximum(second.T @ second - n * first**2, 1e-12))
        pairs.append((name, v, norm, penalty))
    beta = np.empty(0)
    residual = target.copy()
    selected, design, declared = [], [], set()
    for _ in range(6):
        noise = max(residual.std(), 1e-12)
        best = 0.
        winner = None
        for kind, k, penalty, a in banks:
            scores = np.abs(a.T @ residual) / noise
            j = int(np.argmax(scores))
            margin = scores[j] - penalty
            if margin > best:
                best = margin
                winner = (kind, k, j, -1)
        for name, v, norm, penalty in pairs:
            scores = np.triu(np.abs((v.T * residual) @ v) / (norm * noise), 1)
            i, j = np.unravel_index(scores.argmax(), scores.shape)
            margin = scores[i, j] - penalty
            if margin > best:
                best, winner = margin, (name, 0, int(i), int(j))
        if winner is None:
            break
        kind, k, i, j = winner
        cols = {i, j} if j >= 0 else {i}
        if best > .65 and len(declared | cols) <= 5:
            declared.update(cols)
        raw = term(z, kind, k, i, j)
        center, sd = raw.mean(), max(raw.std(), 1e-10)
        design.append((raw - center) / sd)
        selected.append((winner, center, sd, min(1., .4 + best * .22)))
        matrix = np.column_stack(design)
        beta = np.linalg.lstsq(matrix, target, rcond=1e-9)[0]
        residual = target - matrix @ beta

    def predict(path):
        v = (path - mean) / scale
        result = np.full(len(v), y.mean())
        for b, ((kind, k, i, j), center, sd, shrink) in zip(beta, selected):
            raw = term(v, kind, k, i, j)
            result += (raw - center) * (b * shrink / sd)
        return result

    return predict, sorted(declared)
