"""
Forward and inverse parameter solver for the Morphogenerator.

• Forward mode:  Given (N, Q) → compute all output metrics.
• Inverse mode:  Given (metric, target, N) → find Q that produces it
                 by solving the cubic polynomial analytically.
• Parametric sweep: Find all (Q, N) pairs whose output falls within
                    a tolerance band around a target value.
"""

import numpy as np
from . import correlations


def forward(N: int, Q: float) -> dict:
    """Compute every available metric for a given (N, Q) pair.

    Returns
    -------
    dict : {metric_name: {"value": float, "unit": str}} or
           {"error": str} if Q is out of range.
    """
    try:
        correlations.validate_Q(Q)
    except ValueError as exc:
        return {"error": str(exc)}

    results = {}
    for metric in correlations.get_all_metrics():
        avail = correlations.get_available_N(metric)
        if N in avail:
            results[metric] = {
                "value": round(correlations.evaluate(metric, N, Q), 6),
                "unit":  correlations.get_unit(metric),
            }
    return results


def inverse(metric: str, target: float, N: int) -> list:
    """Find Q values that produce *target* for a given (metric, N).

    Solves  a₃Q³ + a₂Q² + a₁Q + (a₀ − target) = 0  analytically,
    then keeps only real roots inside [Q_MIN, Q_MAX].

    Returns a sorted list of valid Q values (may be empty).
    """
    correlations.validate_N(metric, N)
    a3, a2, a1, a0 = correlations.COEFFICIENTS[metric][N]

    # Build polynomial coefficients: a3*Q^3 + a2*Q^2 + a1*Q + (a0 - target)
    poly = [a3, a2, a1, a0 - target]
    roots = np.roots(poly)

    valid = []
    for r in roots:
        if abs(np.imag(r)) < 1e-6:
            q = float(np.real(r))
            if correlations.Q_MIN <= q <= correlations.Q_MAX:
                valid.append(round(q, 6))

    return sorted(valid)


def parametric_sweep(
    metric: str,
    target: float,
    tolerance: float = 0.05,
    N_values: list = None,
    Q_step: float = 0.001,
) -> list:
    """Find all (Q, N) pairs whose output is within ±tolerance of *target*.

    Solves for exact roots of the cubic polynomial and local minima of absolute error
    within [Q_MIN, Q_MAX], returning all matching branches for each requested N.

    Parameters
    ----------
    metric : str
        The output metric to match.
    target : float
        Desired output value.
    tolerance : float, optional
        Acceptable absolute error (default 0.05).
    N_values : list[int], optional
        Which N values to sweep; defaults to all available.
    Q_step : float, optional
        Resolution parameter (kept for backward compatibility).

    Returns
    -------
    list[dict] : Each dict has keys "N", "Q", "value", "error".
                 Sorted by ascending absolute error, then N, then Q.
    """
    if N_values is None:
        N_values = correlations.get_available_N(metric)

    results = []
    for N in N_values:
        if N not in correlations.get_available_N(metric):
            continue

        a3, a2, a1, a0 = correlations.COEFFICIENTS[metric][N]
        candidates = []

        # 1. Exact roots of f(Q) = target
        poly = [a3, a2, a1, a0 - target]
        for r in np.roots(poly):
            if abs(np.imag(r)) < 1e-6:
                q = float(np.real(r))
                if correlations.Q_MIN <= q <= correlations.Q_MAX:
                    val = float(correlations.evaluate(metric, N, q))
                    err = abs(val - target)
                    if err <= tolerance:
                        candidates.append({
                            "N": int(N),
                            "Q": round(q, 4),
                            "value": round(val, 6),
                            "error": round(err, 6),
                        })

        # 2. Critical points (local extrema of f(Q)) that don't cross target but are within tolerance
        d_poly = [3 * a3, 2 * a2, a1]
        for r in np.roots(d_poly):
            if abs(np.imag(r)) < 1e-6:
                q = float(np.real(r))
                if correlations.Q_MIN <= q <= correlations.Q_MAX:
                    val = float(correlations.evaluate(metric, N, q))
                    err = abs(val - target)
                    if err <= tolerance:
                        f_double_prime = 6 * a3 * q + 2 * a2
                        is_err_min = (val > target and f_double_prime > 0) or (val < target and f_double_prime < 0)
                        if is_err_min:
                            if not any(abs(c["Q"] - q) < 0.005 for c in candidates):
                                candidates.append({
                                    "N": int(N),
                                    "Q": round(q, 4),
                                    "value": round(val, 6),
                                    "error": round(err, 6),
                                })

        # 3. Boundaries Q_MIN and Q_MAX if they are local minima of error within tolerance
        for q_b in [correlations.Q_MIN, correlations.Q_MAX]:
            val = float(correlations.evaluate(metric, N, q_b))
            err = abs(val - target)
            if err <= tolerance:
                dq = 0.001 if q_b == correlations.Q_MIN else -0.001
                val_in = float(correlations.evaluate(metric, N, q_b + dq))
                if abs(val_in - target) >= err:
                    if not any(abs(c["Q"] - q_b) < 0.005 for c in candidates):
                        candidates.append({
                            "N": int(N),
                            "Q": round(q_b, 4),
                            "value": round(val, 6),
                            "error": round(err, 6),
                        })

        # 4. Dense grid fallback if no candidate found via roots/extrema
        if not candidates:
            Q_range = np.arange(correlations.Q_MIN, correlations.Q_MAX + Q_step / 2, Q_step)
            values = correlations.evaluate_range(metric, N, Q_range)
            errors = np.abs(values - target)
            mask = errors <= tolerance
            if np.any(mask):
                best_idx = np.argmin(errors[mask])
                q = Q_range[mask][best_idx]
                v = values[mask][best_idx]
                e = errors[mask][best_idx]
                candidates.append({
                    "N": int(N),
                    "Q": round(float(q), 4),
                    "value": round(float(v), 6),
                    "error": round(float(e), 6),
                })

        # Add all unique candidates for this N
        for cand in candidates:
            if not any(r["N"] == cand["N"] and abs(r["Q"] - cand["Q"]) < 0.001 for r in results):
                results.append(cand)

    results.sort(key=lambda x: (x["error"], x["N"], x["Q"]))
    return results


def forward_sweep(
    N: int,
    metric: str,
    Q_start: float = None,
    Q_end: float = None,
    Q_step: float = 0.01,
) -> list:
    """Evaluate a single metric across a Q range for a fixed N.

    Returns a list of {"Q": float, "value": float} dicts.
    """
    if Q_start is None:
        Q_start = correlations.Q_MIN
    if Q_end is None:
        Q_end = correlations.Q_MAX

    Q_range = np.arange(Q_start, Q_end + Q_step / 2, Q_step)
    values = correlations.evaluate_range(metric, N, Q_range)

    return [
        {"Q": round(float(q), 4), "value": round(float(v), 6)}
        for q, v in zip(Q_range, values)
    ]
