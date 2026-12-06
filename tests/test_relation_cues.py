"""Relationship cue check (part of G1). Every quote below is real text from a deployed run on
2026-12-06 (run 36679073, "If TSMC's Arizona fab goes down..."). keep=False rows were mislabeled by the
extractor; the check must drop them. keep=True rows are correct and must survive."""

from __future__ import annotations

import pytest

from scout.agent.verify import RELATION_CUES, canon

CASES = [
    (
        "INTEL CORP",
        "customer",
        "In such event, we would expect, over time, to shift manufacturing to third-party foundries, particularly TSMC, as we develop products for nodes beyond Intel 18A and its derivative node, Intel 18A-P.",
        False,
    ),
    (
        "NXP Semiconductors N.V.",
        "partner",
        "European Semiconductor Manufacturing Company (ESMC) GmbH will build and operate a new 300mm semiconductor wafer manufacturing facility in Dresden, Germany. ESMC is 70% owned by TSMC, with Bosch, Infineon, and NXP each owning 10%.",
        True,
    ),
    (
        "Butterfly Network, Inc.",
        "customer",
        "We entered into a Foundry Service Agreement (the “FSA”) with Taiwan Semiconductor Manufacturing Company Limited (“TSMC”) in March 2019, as amended on October 1, 2020, under which TSMC agreed to manufacture integrated circuits used for the semiconductor chips in our probes.",
        False,
    ),
    (
        "Astera Labs, Inc.",
        "supplier",
        "We currently partner with TSMC to manufacture our integrated circuits. TSMC is our sole manufacturing partner for our integrated circuits and we currently have not qualified another source.",
        True,
    ),
    (
        "PINNACLE WEST CAPITAL CORP",
        "customer",
        "Pursuant to the DPC, APS has agreed to provide service ramping to approximately 1.88 gigawatts to power TSMC Arizona’s semiconductor fabs/advanced packaging facilities for an initial term of 25 years.",
        True,
    ),
    (
        "ADVANCED MICRO DEVICES INC",
        "supplier",
        "We utilize Taiwan Semiconductor Manufacturing Company Limited (TSMC) for the production of wafers for our HPC, FPGA and adaptive SoC products and GLOBALFOUNDRIES Inc. (GF), with respect to wafer purchases for our HPC products at the 12 nm and 14 nm technology nodes.",
        True,
    ),
    (
        "NXP Semiconductors N.V.",
        "competitor",
        "Our SSMC wafer fab facility, which produces 8 inch wafers, is jointly owned by TSMC and ourselves.",
        False,
    ),
    (
        "ASE Technology Holding Co., Ltd.",
        "partner",
        "Since 1997, we have maintained a strategic alliance with Taiwan Semiconductor Manufacturing Company Limited, or TSMC, one of the largest dedicated semiconductor foundries in the world.",
        True,
    ),
]


@pytest.mark.parametrize(("company", "role", "quote", "keep"), CASES)
def test_relation_cues_on_real_run(company: str, role: str, quote: str, keep: bool) -> None:
    assert bool(RELATION_CUES[role].search(canon(quote))) is keep, (company, role)


def test_known_limit_ase_direction() -> None:
    """Documented limit: ASE provides services TO TSMC (TSMC is ASE's customer), but the quote also says
    'manufactured by TSMC', so a supplier label passes the cue check. The cue check only catches labels
    the quote has no language for."""
    q = "TSMC designates us as its non-exclusive preferred provider of packaging and testing services for semiconductors manufactured by TSMC."
    assert RELATION_CUES["supplier"].search(canon(q)) and RELATION_CUES["customer"].search(canon(q))
