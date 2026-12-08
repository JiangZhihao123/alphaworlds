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


def search(x, y):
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
    def consider(a, cols, fn, penalty):
        nonlocal best
        center = np.average(a, weights=weight)
        centered = a-center
        var = weight @ (centered**2)
        cov = response @ centered
        z = cov / (np.sqrt(max(var, 1e-16))*normalization)
        merit = z*z-penalty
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

    marginal = best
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
    merit, cols, fn, center, slope, z = best
    shrink = np.clip((merit-3.)/max(z*z,1e-10),0.,1.)
    declared = sorted(map(int,cols)) if merit>7.0 else []
    return (lambda path: reference*0.15 + shrink*slope*(fn(path)-center)), declared, merit, marginal


def fit(x, y):
    x = np.asarray(x)
    y = np.asarray(y)
    full_predict, full_features, merit, marginal = search(x, y)
    if not full_features:
        return full_predict, []
    if len(full_features) == 1 and merit > 10:
        return full_predict, full_features
    if len(full_features) > 1 and merit > 12 and merit - marginal[0] > 12:
        return full_predict, full_features
    cut = int(0.66 * len(y))
    train_x, train_y = x[:cut-1], y[:cut-1]
    candidate, claimed, _, _ = search(train_x, train_y)
    common = sorted(set(full_features).intersection(claimed))
    if not common:
        return full_predict, []

    valid_x, valid_y = x[cut:], y[cut:]
    train_score = candidate(train_x)
    valid_score = candidate(valid_x)
    reference = np.median(train_y)
    scale = 1.4826 * np.median(np.abs(train_y-reference)) + 1e-12
    target = np.clip(valid_y-reference, -3*scale, 3*scale)
    train_target = np.clip(train_y-reference, -3*scale, 3*scale)
    # Test the signed contribution remaining after removing what the other
    # claimed column can explain by itself. Fit nuisance models before the gap.
    confirmed = []
    for j in common:
        others = [k for k in claimed if k != j]
        def nuisance(path):
            columns = [np.ones(len(path))]
            for k in others:
                values = path[:, k]
                columns.extend((values, np.tanh(values), values**2))
            return np.column_stack(columns)
        train_design = nuisance(train_x)
        valid_design = nuisance(valid_x)
        coefficients = np.linalg.lstsq(train_design, np.column_stack(
            (train_score, train_target)), rcond=None)[0]
        residual = np.column_stack((valid_score, target)) - valid_design @ coefficients
        signal, returns = residual.T
        actual = signal @ returns
        # Time-shift alignment controls preserve the order of the held-out
        # returns. Require a positive result beyond 98% of these controls.
        offsets = np.linspace(32, len(returns)-32, 127, dtype=int)
        controls = [signal @ np.roll(returns, offset) for offset in offsets]
        if actual > max(0., np.quantile(controls, .98)):
            confirmed.append(j)
    return full_predict, confirmed
