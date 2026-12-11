from datetime import date

import pytest

from piloto.aportes import simulate


def test_aportes_constantes_no_inflan_retorno():
    observations = [(date(2026, month, 2), {"VT": 25.0, "SGOV": 10.0}) for month in (1, 2, 3)]
    result = simulate(observations, {"VT": .6, "SGOV": .4}, fee=0, band=None)
    assert result.deposited == result.value == 300
    assert result.twr == result.drawdown == 0


def test_costos_se_cargan_al_presupuesto_y_miden_en_twr():
    result = simulate([(date(2026, 1, 2), {"SPY": 25.0})], {"SPY": 1.0},
                      fee=.004, band=None, slippage=.0005)
    assert result.deposited == 100
    assert result.value + result.costs == pytest.approx(100)
    assert result.twr < 0 and result.drawdown < 0
