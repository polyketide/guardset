"""Sample kinetic assay unit tests inspected by guardset."""

def michaelis_menten(s: float, vmax: float, km: float) -> float:
    return (vmax * s) / (km + s)


def test_half_maximal_velocity_at_km():
    rate = michaelis_menten(250.0, vmax=12.0, km=250.0)
    assert abs(rate - 6.0) < 1e-9


def test_saturation_approaches_vmax():
    rate = michaelis_menten(50000.0, vmax=12.0, km=250.0)
    assert 11.9 < rate < 12.0
