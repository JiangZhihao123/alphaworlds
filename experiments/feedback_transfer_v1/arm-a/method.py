import numpy as np


def fit(x, y):
    center = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 1e-12)
    y_center = y.mean()
    target = y - y_center
    n, width = x.shape
    left, right = np.triu_indices(width)
    z = (x - center) / scale
    # Mild saturation keeps the features sensitive to magnitude near the center.
    smooth = np.tanh(0.65 * z) / 0.65
    terms = np.column_stack((0.5 * (smooth + z), smooth[:, left] * smooth[:, right]))
    means = terms.mean(axis=0)
    terms -= means
    norms = np.maximum(np.linalg.norm(terms, axis=0), 1e-12)
    terms /= norms
    cutoff = np.r_[np.full(width, 3.3), np.full(len(left), 4.35)]
    residual = target.copy()
    selected = []
    coefficients = np.empty(0)
    for _ in range(8):
        score = np.abs(terms.T @ residual) / (cutoff * max(residual.std(), 1e-12))
        score[selected] = 0.0
        best = int(np.argmax(score))
        if score[best] < 1.0:
            break
        selected.append(best)
        design = terms[:, selected]
        coefficients = np.linalg.lstsq(design, target, rcond=None)[0]
        residual = target - design @ coefficients

    def predict(rows):
        normalized = (rows - center) / scale
        bounded = np.tanh(0.65 * normalized) / 0.65
        result = np.full(len(rows), y_center)
        for idx, coefficient in zip(selected, coefficients):
            if idx < width:
                term = 0.5 * (normalized[:, idx] + bounded[:, idx])
            else:
                j = idx - width
                term = bounded[:, left[j]] * bounded[:, right[j]]
            result += coefficient * (term - means[idx]) / norms[idx]
        return result

    return predict
