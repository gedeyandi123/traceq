"""Brings the demo to a known state, and resets it when run again (spec #105, ticket #115).

    uv run python scripts/demo.py CORPUS_DIR --recordings DIR [--no-compose] [--runs DIR]
        [--review-package PACKAGE_DIR --package-recordings DIR]

The Equipment is fixed here: demo data is TP-201 (dev) only and the held-out Equipment is
never loaded. System code names no Equipment, so the choice lives in this script.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from traceq.app.demo import DemoSettings, SeedEquipment, run_demo

EQUIPMENT = "TP-201"


def default_seed_equipment(today: date | None = None) -> tuple[SeedEquipment, ...]:
    """Synthetic OSD plant Equipment Registry catalog (per docs/design/synthetic-dataset.md §4).

    Dates are computed relative to ``today`` (demo reset day T0) so due-soon and overdue states
    stay accurate on every reset at $0 live API spend and without held-out references.
    """
    t0 = today if today is not None else date.today()

    def _rel(days: int) -> str:
        return (t0 + timedelta(days=days)).isoformat()

    return (
        SeedEquipment(
            tag="HSMG-101",
            name="High-Shear Mixer Granulator",
            category="Granulation",
            notes=f"Qualified; requalification due soon ({_rel(30)}).",
        ),
        SeedEquipment(
            tag="FBD-101",
            name="Fluid Bed Dryer",
            category="Drying",
            notes=f"Qualified; requalification overdue ({_rel(-20)}); SAT report missing.",
        ),
        SeedEquipment(
            tag="CP-301",
            name="Coating Pan",
            category="Coating",
            notes=(
                "Qualified; open Change Control (motor replacement; requalification triggered by "
                f"change); next scheduled {_rel(180)}."
            ),
        ),
        SeedEquipment(
            tag="BAL-101",
            name="Analytical Balance 0.1 mg",
            category="Weighing",
            notes=f"Qualified; requalification due {_rel(120)}.",
        ),
        SeedEquipment(
            tag="BAL-102",
            name="Floor Platform Scale 150 kg",
            category="Weighing",
            notes=f"Qualified; requalification due {_rel(45)}.",
        ),
        SeedEquipment(
            tag="SV-101",
            name="Vibratory Sifter",
            category="Sieving & Milling",
            notes=f"Qualified; requalification due {_rel(210)}.",
        ),
        SeedEquipment(
            tag="CM-101",
            name="Conical Mill",
            category="Sieving & Milling",
            notes=f"Qualified; requalification due {_rel(150)}.",
        ),
        SeedEquipment(
            tag="MD-201",
            name="Tablet Metal Detector",
            category="Compression Support",
            notes=f"Qualified; requalification due soon ({_rel(15)}).",
        ),
        SeedEquipment(
            tag="DD-201",
            name="Tablet Deduster",
            category="Compression Support",
            notes=f"Qualified; requalification due {_rel(270)}.",
        ),
        SeedEquipment(
            tag="BL-401",
            name="Blister Packaging Line",
            category="Packaging",
            notes=f"Qualified; requalification overdue ({_rel(-5)}).",
        ),
    )


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    p.add_argument("corpus", type=Path, help="the extracted corpus release")
    # Unset options keep DemoSettings' defaults, so they are written in one place.
    p.add_argument(
        "--recordings",
        type=Path,
        required=True,
        help="the recordings set made on that corpus release (checked as a pair)",
    )
    p.add_argument(
        "--review-package",
        type=Path,
        help="a released Review Package for the corpus: the run reads its Protocol Draft",
    )
    p.add_argument(
        "--package-recordings",
        type=Path,
        help="the recordings of the package's draft calls (only read)",
    )
    p.add_argument(
        "--upload-drafts",
        action="store_true",
        help=(
            "enable replay-only draft uploads with --package-recordings"
            " without pre-loading a draft at start"
        ),
    )
    p.add_argument(
        "--empty",
        action="store_true",
        help="start with zero Equipment and zero runs, enabling multi-equipment Vault & presets",
    )
    p.add_argument("--runs", type=Path)
    p.add_argument("--issuer-port", type=int)
    p.add_argument("--api-port", type=int)
    p.add_argument("--ready-file", type=Path, help="write JSON readiness info once imported")
    p.add_argument(
        "--idp",
        choices=("demo", "keycloak"),
        default="demo",
        help="identity provider mode (default: demo)",
    )
    p.add_argument("--no-compose", action="store_true", help="Postgres already runs")
    a = p.parse_args()
    given = {
        "runs": a.runs,
        "issuer_port": a.issuer_port,
        "api_port": a.api_port,
        "review_package": a.review_package,
        "package_recordings": a.package_recordings,
        "upload_drafts": a.upload_drafts,
        "empty": a.empty,
        "ready_file": a.ready_file,
        "idp": a.idp,
    }
    return run_demo(
        DemoSettings(
            corpus=a.corpus,
            equipment=EQUIPMENT,
            recordings=a.recordings,
            compose=not a.no_compose,
            seed_equipment=() if a.empty else default_seed_equipment(),
            **{k: v for k, v in given.items() if v is not None},
        )
    )


if __name__ == "__main__":
    sys.exit(main())
