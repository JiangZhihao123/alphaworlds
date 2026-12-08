import numpy as np


def design(z):
    lag = np.vstack([np.zeros_like(z[:1]), z[:-1]])
    avg = np.cumsum(z, axis=0)
    avg[5:] -= avg[:-5].copy()
    avg /= np.minimum(np.arange(len(z)) + 1, 5)[:, None]
    return [z, np.tanh(z), np.sign(z), z*z, lag, z-lag, avg]


def fit(x, y):
    center = x.mean(0)
    spread = np.maximum(x.std(0), 1e-10)
    banks = design((x-center)/spread)
    n, p = x.shape
    scales = [np.maximum(b.std(0), 1e-10) for b in banks]
    products = []
    for k in (0, 1, 2):
        b = banks[k]
        second = b*b
        mean = b.T @ b / n
        sd = np.sqrt(np.maximum(second.T @ second / n - mean*mean, 1e-10))
        products.append((k, mean, sd))
    specs = []
    claimed = set()
    target = np.asarray(y, dtype=float)
    intercept = np.median(target)
    delta = max(1e-12, 1.6*np.median(abs(target-intercept)))
    deviations = abs(target-intercept)
    typical = max(1e-12, deviations.mean())
    history = np.r_[np.full(16, typical), deviations[:-1]]
    local_scale = np.convolve(history, np.ones(16)/16, mode="valid")
    local_scale = np.clip(local_scale/typical, 0.45, 2.5)
    residual = target-intercept
    columns = [np.ones(n)]
    beta = np.array([intercept])
    for _ in range(5):
        r = np.clip(residual/local_scale, -delta, delta)/local_scale
        r -= r.mean()
        norm = max(np.linalg.norm(r), 1e-12)
        best = (-np.inf, None)
        for k, b in enumerate(banks):
            s = abs(b.T @ r) / (norm*scales[k])
            j = int(s.argmax())
            rating = s[j] - (0 if k == 0 else 0.35)
            if rating > best[0]:
                best = rating, (k, j, -1)
        for k, mean, sd in products:
            b = banks[k]
            s = abs(b.T @ (b*r[:,None])) / (norm*sd)
            s = np.triu(s, 1)
            i, j = np.unravel_index(s.argmax(), s.shape)
            rating = s[i,j] - (0.95 if k == 1 else 1.15)
            if rating > best[0]:
                best = rating, (k, int(i), int(j))
        rating, spec = best
        if rating < 3.45 or spec in specs:
            break
        k, i, j = spec
        v = banks[k][:,i]
        if j >= 0:
            v = v*banks[k][:,j]
        columns.append(v)
        specs.append(spec)
        evidence = {i} if j < 0 else {i, j}
        if rating >= 4.05 and len(claimed | evidence) <= 5:
            claimed.update(evidence)
        a = np.column_stack(columns)
        for _ in range(8):
            weights = np.minimum(1., delta*local_scale/np.maximum(abs(residual), 1e-14))/local_scale**2
            atw = a.T * weights
            beta = np.linalg.lstsq(atw@a, atw@target, rcond=1e-10)[0]
            residual = target - a@beta
    coefficients = beta.copy()
    coefficients[1:] *= 0.92

    def predict(path):
        basis = design((path-center)/spread)
        out = np.full(len(path), coefficients[0])
        for (k, i, j), weight in zip(specs, coefficients[1:]):
            v = basis[k][:,i]
            out += weight*(v if j < 0 else v*basis[k][:,j])
        return out

    return predict, sorted(claimed)
