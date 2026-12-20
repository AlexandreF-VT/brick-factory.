from pathlib import Path

import pytest

from brick_factory.printer import PrinterAdapter, PrinterState, SimulatedPrinter


def test_simulated_printer_is_an_adapter() -> None:
    assert isinstance(SimulatedPrinter(), PrinterAdapter)


def test_start_requires_token(tmp_path: Path) -> None:
    printer = SimulatedPrinter()
    remote = printer.upload(tmp_path / "plate_1.3mf")
    with pytest.raises(PermissionError):
        printer.start(remote, approval_token="")
    assert printer.status().state is PrinterState.IDLE


def test_print_cycle(tmp_path: Path) -> None:
    printer = SimulatedPrinter()
    remote = printer.upload(tmp_path / "plate_1.3mf")
    printer.start(remote, approval_token="jeton-de-test")
    assert printer.status().state is PrinterState.PRINTING
    assert printer.status().job == "plate_1.3mf"
    printer.stop()
    assert printer.status().state is PrinterState.IDLE


def test_upload_rejects_non_3mf(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        SimulatedPrinter().upload(tmp_path / "plate.stl")
