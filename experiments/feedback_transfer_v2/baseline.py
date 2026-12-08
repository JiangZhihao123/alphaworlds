import numpy as np

def fit(x,y):
    center=x.mean(axis=0)
    z=x-center
    cov=z.T@(y-y.mean())
    var=np.sum(z*z,axis=0)
    col=int(np.argmax(np.abs(cov)/np.sqrt(np.maximum(var,1e-12))))
    slope=cov[col]/var[col]
    return (lambda rows: y.mean()+(rows[:,col]-center[col])*slope), [col]
