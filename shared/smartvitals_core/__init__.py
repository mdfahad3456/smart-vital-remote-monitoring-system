"""Shared domain logic for Smart Vitals.

This package is used by three components so that they behave identically:

* ``ml/`` (training): synthetic data generation, data-quality filtering, feature engineering.
* ``backend/`` (live inference): the same quality rules, features, risk scoring and alert policy.
* ``simulator/`` (edge gateway): the same generator and the same validation rules at the edge.

All data produced by this package is SYNTHETIC. Nothing here is clinically validated.
"""

__version__ = "1.0.0"
