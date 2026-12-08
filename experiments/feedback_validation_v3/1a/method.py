import numpy as np
from scipy.signal import lfilter


def series(x, feature, lag, window):
    values = x[:, feature]
    if window > 1:
        values = lfilter(np.ones(window) / window, [1.0], values)
    if lag:
        padded = np.zeros_like(values)
        padded[lag:] = values[:-lag]
        values = padded
    return values


def fit(x, y):
    x, y = np.asarray(x), np.asarray(y)
    n, p = x.shape
    reference = np.median(y)
    mad = np.median(np.abs(y-reference)) * 1.4826 + 1e-12
    past = lfilter([0] + [1/20]*20, [1.0], np.minimum(abs(y-reference), 4*mad))
    scale = np.clip(0.35*mad + 0.85*past, 0.5*mad, 3*mad)
    weight = (mad/scale)**2
    target = np.clip(y-reference, -2.1*scale, 2.1*scale)
    # Weighted, bounded influence scores protect against volatility bursts.
    target -= np.average(target, weights=weight)
    response = target * weight
    normalization = np.sqrt(np.mean(response**2) / np.mean(weight))
    best = (-np.inf, (), None, 0., 0., 0.)
    marginal = {}
    def consider(a, cols, fn, penalty):
        nonlocal best
        center = np.average(a, weights=weight)
        centered = a-center
        var = weight @ (centered**2)
        cov = response @ centered
        z = cov / (np.sqrt(max(var, 1e-16))*normalization)
        merit = z*z-penalty
        if len(cols) == 1:
            j = cols[0]
            if j not in marginal or merit > marginal[j][0]:
                marginal[j] = (merit, tuple(cols), fn, center, cov/max(var,1e-16), z)
        if merit > best[0]:
            best = (merit, tuple(cols), fn, center, cov/max(var,1e-16), z)

    for window, lags in [(1, range(17)), (3, (0,1)), (5,(0,1)),(10,(0,1)),(20,(0,1))]:
        for lag in lags:
            for j in range(p):
                fn = lambda path, j=j, l=lag, w=window: series(path,j,l,w)
                a = fn(x)
                penalty = 7.0 + (4 if window>1 or lag else 0)
                consider(a, [j], fn, penalty)
                if window==1 and not lag:
                    consider(np.tanh(a), [j], lambda path,f=fn: np.tanh(f(path)), penalty+.5)

    # Add one conditional main effect to the best marginal candidate.
    first = best
    _, cols, fn, center, slope, _ = first
    a = fn(x)-center
    wa = weight*a
    va = wa@a
    for j in range(p):
        if j in cols:
            continue
        b = x[:,j]-np.average(x[:,j],weights=weight)
        b = b-a*(wa@b/max(va,1e-12))
        gain = response@b/max(weight@(b*b),1e-12)
        z = gain*np.sqrt(weight@(b*b))/normalization
        if z*z>12:
            # Regress the original extra predictor jointly with the first.
            adj = (wa@x[:,j])/max(va,1e-12)
            f = lambda path, g=fn, j=j, s=slope-gain*adj, k=gain: s*g(path)+k*path[:,j]
            consider(f(x), [*cols,j], f, 19.0)

    # Screen current-row feature pairs by normalized products. Refine only
    # leading pairs, evaluating oriented threshold, gate, and saturating shapes.
    smooth = np.tanh(x)
    left = smooth*smooth
    num = smooth.T @ (response[:,None]*smooth)
    moment = smooth.T @ (weight[:,None]*smooth)
    den = left.T @ (weight[:,None]*left) - moment**2 / weight.sum()
    cross = np.abs(num)/np.sqrt(np.maximum(den,1e-10))
    i,j = np.triu_indices(p,1)
    selected = np.argsort(cross[i,j])[-10:]
    for index in selected:
        h,k = int(i[index]),int(j[index])
        f=lambda path,h=h,k=k: np.tanh(path[:,h]*path[:,k])
        consider(f(x), [h,k],f,14.)
        for u,v in [(h,k),(k,h)]:
            for t in (-.4,0.,.4):
                for low in (-1.,0.):
                    f=lambda path,u=u,v=v,t=t,low=low: path[:,u]*np.where(path[:,v]>t,1.,low)
                    consider(f(x),[h,k],f,17.)
    # A smaller delayed-interaction search allows transfer to a changed
    # time structure. A stronger penalty accounts for the added search.
    for lag in (1, 2, 4, 8):
        shifted = np.zeros_like(smooth)
        shifted[lag:] = smooth[:-lag]
        num = smooth.T @ (response[:,None]*shifted)
        moment = smooth.T @ (weight[:,None]*shifted)
        den = left.T @ (weight[:,None]*(shifted**2)) - moment**2/weight.sum()
        score = abs(num)/np.sqrt(np.maximum(den,1e-10))
        for index in np.argsort(score,axis=None)[-3:]:
            h,k = map(int,np.unravel_index(index, score.shape))
            columns = sorted({h,k})
            f=lambda path,h=h,k=k,l=lag: np.tanh(path[:,h]*series(path,k,l,1))
            consider(f(x),columns,f,23.)
            for low in (-1.,0.):
                f=lambda path,h=h,k=k,l=lag,low=low: path[:,h]*np.where(series(path,k,l,1)>0,1.,low)
                consider(f(x),columns,f,25.)
    if len(best[1]) == 2:
        h, k = best[1]
        for u, v in ((h, k), (k, h)):
            for threshold in (-0.6, -0.2, 0.2, 0.6):
                for low in (-1., 0.):
                    def gate(path, u=u, v=v, threshold=threshold, low=low):
                        return path[:, u] * np.where(path[:, v] > threshold, 1., low)
                    consider(gate(x), [h, k], gate, 19.)
    # Require a four-to-one relative evidence margin before choosing an
    # extra driver over the best one-feature explanation of the same pair.
    if len(best[1]) == 2:
        simpler = max((marginal[j] for j in best[1]), key=lambda model: model[0])
        if best[0] - simpler[0] < 2*np.log(4):
            best = simpler
    merit, cols, fn, center, slope, z = best
    shrink = np.clip((merit-3.)/max(z*z,1e-10),0.,1.)
    declared = sorted(map(int,cols)) if merit>9.0 else []
    return lambda path: reference*0.15 + shrink*slope*(fn(path)-center), declared
