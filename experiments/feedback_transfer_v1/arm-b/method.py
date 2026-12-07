import numpy as np
from scipy.ndimage import convolve1d
from scipy.special import logsumexp


def fit(x, y):
    n, p = x.shape
    # Estimate local scale from nearby training returns, excluding the row itself.
    kernel = np.ones(33)
    kernel[16] = 0
    scale = convolve1d(y*y, kernel/kernel.sum(), mode="nearest")
    w = 1 / (0.85 * scale + 0.15 * np.mean(y*y))
    w /= w.mean()
    yc = y - np.average(y, weights=w)
    noise = np.average(yc*yc, weights=w)
    models = [(0.0, None, 0.0, 0.0)]

    def score(descriptors, sums, squares, products, count):
        centers = sums/n
        variances = np.maximum(squares - n*centers**2, 1e-12)
        z2 = products**2 / (variances*noise)
        prior_variance = n*0.10**2
        shrink = prior_variance/(1+prior_variance)
        evidence = 0.5*(shrink*z2 - np.log1p(prior_variance)) - np.log(count)
        for k in np.flatnonzero(evidence > -9):
            models.append((evidence[k], descriptors(k), centers[k], shrink*products[k]/variances[k]))

    def direct(a, descriptors, count):
        score(descriptors, w@a, w@(a*a), (w*yc)@a, count)

    direct(np.tanh(x), lambda k: ('tanh',k), p)
    sx, sy = w@x, (w*yc)@x
    gram = x.T@(w[:,None]*x)
    i,j = np.where(~np.eye(p,dtype=bool))
    for ratio in (-.48,.48):
        score(lambda k: ('linear',i[k],j[k],ratio),sx[i]+ratio*sx[j],
              gram.diagonal()[i]+ratio**2*gram.diagonal()[j]+2*ratio*gram[i,j],
              sy[i]+ratio*sy[j],2*len(i))
    for k in range(p-1):
        direct(np.tanh(x[:,k,None]*x[:,k+1:]), lambda m: ('interaction',k,k+1+m),p*(p-1)//2)
    for threshold in (-0.2,0.,0.2):
        gates = (x>threshold).astype(float)
        s = x.T@(w[:,None]*gates)
        q = (x*x).T@(w[:,None]*gates)
        c = x.T@((w*yc)[:,None]*gates)
        score(lambda k: ('gate',i[k],j[k],threshold),s[i,j],q[i,j],c[i,j],len(i)*3)
        score(lambda k: ('dynamic',i[k],j[k],threshold),2*s[i,j]-sx[i],
              gram.diagonal()[i],2*c[i,j]-sy[i],len(i)*3)

    logs = np.array([m[0] for m in models])
    probs = np.exp(logs-logsumexp(logs))
    chosen = [(d,center,slope*prob) for (_,d,center,slope),prob in zip(models,probs)
              if d is not None and prob>0.0001]

    def predict(rows):
        result = np.zeros(len(rows))
        for d,center,slope in chosen:
            a = rows[:,d[1]]
            if d[0]=='tanh':
                v = np.tanh(a)
            elif d[0]=='linear':
                v = a+d[3]*rows[:,d[2]]
            elif d[0]=='interaction':
                v = np.tanh(a*rows[:,d[2]])
            else:
                gate = rows[:,d[2]]>d[3]
                v = a*gate if d[0]=='gate' else a*(2*gate-1)
            result += slope*(v-center)
        return result
    return predict
