import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import asyncio
import csv
import runpy
import sys

from companion import ui


def test_entry_point(monkeypatch, tmp_path):
    """Run the actual module with a Qt timer driving the visible window."""
    monkeypatch.setattr(sys, "argv", ["companion", "--demo"])
    checks = []

    async def until(predicate):
        async with asyncio.timeout(4):
            while not predicate():
                await asyncio.sleep(0.025)

    async def exercise(window):
        try:
            await until(lambda: window.history)
            assert window.values["amps"].text().startswith("-")
            assert window.curves[0].getData()[0].size
            window.send.click()
            await until(lambda: "> *IDN?" in window.output.toPlainText())
            window.read_settings.click()
            await until(lambda: window.options["DISP:ROT"][1].isEnabled())
            select, apply = window.options["DISP:HOME"]
            select.setCurrentText("MINMAX")
            assert window.meter.session.link.settings["DISP:HOME"] == "HERO"
            apply.click()
            await until(lambda: ui.W.QApplication.activeModalWidget())
            ui.W.QApplication.activeModalWidget().button(ui.W.QMessageBox.Yes).click()
            await until(lambda: window.message.text().startswith("Verified"))
            assert window.meter.session.link.settings["DISP:HOME"] == "MINMAX"

            async def save_as(name):
                await until(
                    lambda: isinstance(
                        ui.W.QApplication.activeModalWidget(), ui.W.QFileDialog
                    )
                )
                dialog = ui.W.QApplication.activeModalWidget()
                dialog.setDirectory(str(tmp_path))
                dialog.findChild(ui.W.QLineEdit, "fileNameEdit").setText(name)
                dialog.accept()

            window.record.click()
            await save_as("live.csv")
            await until(lambda: window.recording and window.rows)
            window.record.click()
            with (tmp_path / "live.csv").open() as f:
                assert float(next(csv.DictReader(f))["amps"]) < 0
            window.refresh.click()
            await until(lambda: window.save.isEnabled())
            window.save.click()
            await save_as("events.csv")
            await until(lambda: (tmp_path / "events.csv").exists())
            assert (
                tmp_path / "events.csv"
            ).read_bytes() == window.meter.session.link.logs["events.csv"]
            window.connect_button.click()
            await until(lambda: window.mode.isEnabled())
            assert window.values["amps"].text() == "—"
            window.connect_button.click()
            await until(lambda: window.meter and window.history)
            checks.append(True)
        except Exception as exc:  # noqa: BLE001 - propagate through the Qt event loop
            checks.append(exc)
        finally:
            window.close()

    original = ui.Window.show

    def show(window):
        original(window)
        ui.QTimer.singleShot(20, lambda: asyncio.create_task(exercise(window)))

    monkeypatch.setattr(ui.Window, "show", show)
    runpy.run_module("companion", run_name="__main__")
    if checks and isinstance(checks[0], Exception):
        raise checks[0]
    assert checks == [True]
