import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import asyncio
import csv
import math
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
            await until(lambda: window.graphs.history)
            assert window.values["amps"].text().startswith("-")
            assert window.graphs.traces[0].curve.getData()[0].size
            window.send.click()
            await until(lambda: "> *IDN?" in window.output.toPlainText())
            window.read_settings.click()
            await until(lambda: window.options["SENS:SAMP:RATE"][1].isEnabled())
            select, apply = window.options["DISP:HOME"]
            select.setCurrentText("MINMAX")
            assert window.meter.session.link.settings["DISP:HOME"] == "HERO"
            apply.click()
            await until(lambda: ui.W.QApplication.activeModalWidget())
            ui.W.QApplication.activeModalWidget().button(ui.W.QMessageBox.Yes).click()
            await until(lambda: window.message.text().startswith("Verified"))
            assert window.meter.session.link.settings["DISP:HOME"] == "MINMAX"

            window.group.setCurrentText("Microphone")
            window.read_settings.click()
            await until(lambda: window.options["SENS:MIC:STATE"][1].isEnabled())
            mic, enable = window.options["SENS:MIC:STATE"]
            mic.setCurrentIndex(1)
            enable.click()
            await until(lambda: ui.W.QApplication.activeModalWidget())
            ui.W.QApplication.activeModalWidget().button(
                ui.W.QMessageBox.Cancel
            ).click()
            await asyncio.sleep(0.05)
            assert window.meter.session.link.settings["SENS:MIC:STATE"] == "0"
            window.group.setCurrentText("Meter")
            times, apply_times = window.options["SENS:AVER:CTIM"]
            times.fields[0].setCurrentText("332")
            apply_times.click()
            await until(lambda: ui.W.QApplication.activeModalWidget())
            ui.W.QApplication.activeModalWidget().button(ui.W.QMessageBox.Yes).click()
            await until(lambda: window.loaded["SENS:AVER:CTIM"] == "332,1100")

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
            graphs = window.graphs
            graphs.pause.click()
            held = graphs.times.copy()
            await until(lambda: window.rows >= 2)
            assert held == graphs.times and len(graphs.history) > len(held)
            window.record.click()
            graphs.traces[1].channel.setCurrentIndex(6)
            assert graphs.traces[1].values[-1] == graphs.points[-1][1].amp_hours
            graphs.zero.click()
            assert graphs.master.viewRange()[1][0] < 0
            graphs.grid.click()
            graphs.window.setCurrentText("10 s")
            graphs.fit.click()
            graphs.count.setCurrentIndex(8)
            await asyncio.sleep(0.05)
            assert len(graphs.traces) == 9
            assert graphs.traces[-1].values[-1] == graphs.points[-1][1].dm_volts
            assert graphs.panel.height() > graphs.height()
            for kind in ("png", "csv"):
                graphs.save.menu().actions()[0 if kind == "png" else 1].trigger()
                await save_as("view." + kind)
                await until(lambda k=kind: (tmp_path / ("view." + k)).exists())
            assert (tmp_path / "view.png").read_bytes().startswith(b"\x89PNG")
            with (tmp_path / "view.csv").open() as f:
                assert len(list(csv.DictReader(f))) == len(held)
            from PySide6.QtGui import QImage

            assert QImage(str(tmp_path / "view.png")).height() >= graphs.panel.height()
            graphs.traces[-1].view.setXRange(20, 30, padding=0)
            assert all(t.view.viewRange()[0] == [20, 30] for t in graphs.traces)
            graphs.count.setCurrentIndex(0)
            assert len(graphs.traces) == 1
            graphs.count.setCurrentIndex(1)
            assert graphs.traces[1].channel.currentIndex() == 6
            assert graphs.master.viewRange()[0] == [20, 30]
            assert not graphs.points[graphs.visible()]
            graphs.fit.click()
            graphs.pause.click()
            assert len(graphs.times) > len(held)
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
            await until(lambda: window.meter and window.graphs.history)
            # Insert a single bad snapshot through the live polling loop.
            window.rate.setCurrentIndex(0)
            sample = graphs.history[-1][1]
            link = window.meter.session.link
            original_reply = link.reply
            readings = iter(
                ["5,1,5,0,0,0,0,20", "", "5,3,15,0,0,0,0,20", "5,3,15,0,0,0,0,20"]
            )
            link.reply = lambda cmd: next(readings, original_reply(cmd))
            await until(lambda: len(graphs.history) >= 5)
            graphs.pause.click()
            link.reply = original_reply
            assert graphs.points[2][1] is None
            graphs.traces[1].channel.setCurrentIndex(1)
            for trace in graphs.traces:
                assert math.isnan(trace.curve.getData()[1][2])
                path = trace.curve.curve.getPath()
                assert (
                    sum(
                        path.elementAt(i).isMoveTo() for i in range(path.elementCount())
                    )
                    == 2
                )
            graphs.master.setXRange(graphs.times[1], graphs.times[3], padding=0)
            assert "Mean  2.000000" in graphs.traces[1].stats.text()
            graphs.export.emit("csv")
            await save_as("gap.csv")
            await until(lambda: (tmp_path / "gap.csv").exists())
            with (tmp_path / "gap.csv").open() as f:
                assert [row["amps"] for row in csv.DictReader(f)] == ["1.0", "", "3.0"]
            graphs.pause.click()
            graphs.traces[1].channel.setCurrentIndex(6)
            graphs.history.clear()
            graphs.history.extend((t, sample._replace(amps=-t)) for t in range(31))
            graphs.traces[1].channel.setCurrentIndex(1)
            assert graphs.times[graphs.visible()] == list(range(20, 31))
            assert "Mean  -25.000000" in graphs.traces[1].stats.text()
            graphs.traces[1].view.sigRangeChangedManually.emit([True, True])
            assert graphs.pause.isChecked()
            graphs.window.setCurrentText("All")
            assert graphs.times[graphs.visible()] == list(range(31))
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
