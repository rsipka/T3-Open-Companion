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
    monkeypatch.setattr(sys, "argv", ["companion", "--usb-scpi"])
    checks = []
    scans = []
    release_scan = asyncio.Event()
    discovery_events = []

    async def discover():
        scans.append(True)
        if len(scans) == 2:
            raise OSError("Bluetooth unavailable")
        if len(scans) == 3:
            discovery_events.append("StartDiscovery")
            try:
                await release_scan.wait()
                await asyncio.sleep(0.03)
            except asyncio.CancelledError:
                discovery_events.append("cancelled")
                raise
            discovery_events.append("StopDiscovery")
            return [("Stale", "old")]
        if len(scans) == 4:
            discovery_events.append("next scan")
        return [("B50_MTR", "test")]

    monkeypatch.setattr(ui, "discover", discover)

    async def until(predicate):
        async with asyncio.timeout(4):
            while not predicate():
                await asyncio.sleep(0.025)

    async def exercise(window):
        try:
            await until(lambda: scans and window.scan.isEnabled())
            assert len(scans) == 1 and window.devices.currentText() == "B50_MTR"
            assert window.connect_button.x() < window.scan.x()
            assert window.meter is None
            window.scan.click()
            await until(lambda: window.scan.isEnabled())
            assert "Bluetooth unavailable" in window.message.text()
            window.mode.setCurrentIndex(1)
            window.mode.setCurrentIndex(0)
            await until(lambda: len(scans) == 3)
            assert not window.connect_button.isEnabled() and window.mode.isEnabled()
            window.mode.setCurrentIndex(2)
            await asyncio.sleep(0.05)
            assert not window.devices.count() and window.connect_button.isEnabled()
            window.mode.setCurrentIndex(0)
            await asyncio.sleep(0.05)
            window.mode.setCurrentIndex(1)
            window.mode.setCurrentIndex(0)
            await asyncio.sleep(0.05)
            assert len(scans) == 3 and discovery_events == ["StartDiscovery"]
            release_scan.set()
            await until(lambda: window.scan.isEnabled())
            assert discovery_events == ["StartDiscovery", "StopDiscovery", "next scan"]
            assert len(scans) == 4 and window.devices.count() == 1
            assert window.devices.currentText() == "B50_MTR"
            window.mode.setCurrentIndex(2)
            window.connect_button.click()
            await until(lambda: window.graphs.history)
            from companion import __version__

            assert ui.W.QApplication.applicationVersion() == __version__
            assert __version__ in window.windowTitle()
            assert ui.W.QApplication.applicationName() == "T3 Open Companion"
            assert window.windowTitle().startswith("T3 Open Companion ")
            assert window.badge.text().endswith("Simulator")
            window.version.click()
            await until(ui.W.QApplication.activeModalWidget)
            info = ui.W.QApplication.activeModalWidget()
            assert info.windowTitle() == "About T3 Open Companion"
            copy = next(
                b
                for b in info.findChildren(ui.W.QPushButton)
                if b.text() == "Copy version info"
            )
            copy.click()
            text = ui.W.QApplication.clipboard().text()
            assert __version__ in text and "SIMULATOR" not in text
            assert "AGPL-3.0-or-later" in text
            info.reject()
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

            assert select.findText("BIG") >= 0
            window.group.setCurrentText("Locks")
            window.read_settings.click()
            screen, change = window.options["SYST:LOCK:SCR"]
            await until(lambda: change.isEnabled())
            screen.setCurrentIndex(1)
            change.click()
            await until(lambda: ui.W.QApplication.activeModalWidget())
            dialog = ui.W.QApplication.activeModalWidget()
            assert "survives disconnect" in dialog.text()
            dialog.button(ui.W.QMessageBox.Yes).click()
            await until(lambda: "LOCAL" in window.lock_status.text())
            assert window.meter.session.link.settings["SYST:LOCK:SCR"] == "1"
            window.group.setCurrentText("Appearance")
            window.read_settings.click()
            theme, change = window.options["DISP:THEM"]
            await until(lambda: change.isEnabled())
            assert theme.findText("AMBER") >= 0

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
            # A local button on the meter changes state after the group read.
            device = window.meter.session.link
            mic.setCurrentIndex(0)
            device.settings["SENS:MIC:STATE"] = "1"
            enable.click()
            await until(
                lambda: (
                    ui.W.QApplication.activeModalWidget()
                    or window.message.text().startswith("No change")
                )
            )
            dialog = ui.W.QApplication.activeModalWidget()
            assert dialog and "1 · On → 0 · Off" in dialog.text()
            assert device.settings["SENS:MIC:STATE"] == "1"
            dialog.button(ui.W.QMessageBox.Yes).click()
            await until(lambda: window.message.text() == "Verified SENS:MIC:STATE 0")
            assert device.settings["SENS:MIC:STATE"] == "0"

            # A matching live value should skip the write, even if the cache differs.
            device.settings["SENS:MIC:STATE"] = "1"
            mic.setCurrentIndex(1)
            enable.click()
            await until(
                lambda: window.message.text().startswith("Meter already reports")
            )
            assert window.loaded["SENS:MIC:STATE"] == "1"
            assert not ui.W.QApplication.activeModalWidget()

            # An increased range makes 3000 mg valid. Reverting the range
            # during confirmation must prevent the now invalid write.
            window.group.setCurrentText("Vibration")
            await window.load_settings()
            device.settings["SENS:VIB:RANG"] = "4"
            threshold, apply_threshold = window.options["SENS:VIB:THR"]
            threshold.setValue(3000)
            apply_threshold.click()
            await until(lambda: ui.W.QApplication.activeModalWidget())
            assert window.loaded["SENS:VIB:RANG"] == "4"
            device.settings["SENS:VIB:RANG"] = "2"
            ui.W.QApplication.activeModalWidget().button(ui.W.QMessageBox.Yes).click()
            await until(lambda: window.message.text().startswith("Threshold exceeds"))
            assert device.settings["SENS:VIB:THR"] == "80"
            assert threshold.currentText() == "3000"

            window.group.setCurrentText("Sound zones")
            await window.load_settings()
            low, high = "SENS:MIC:LIM:LOW", "SENS:MIC:LIM:HIGH"
            device.settings[high] = "50"
            window.options[low][0].setValue(55)
            window.options[low][1].click()
            await until(lambda: window.message.text().startswith("Low boundary"))
            assert window.loaded[high] == "50"
            device.settings[low] = "48"
            window.options[high][0].setValue(45)
            window.options[high][1].click()
            await until(lambda: window.message.text().startswith("High boundary"))
            assert window.loaded[low] == "48"
            assert window.options[low][0].currentText() == "55"
            assert (device.settings[low], device.settings[high]) == ("48", "50")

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
            window.meter.session.link.polarity = "FALLBACK"
            await until(lambda: "FALLBACK" in window.polarity_warning.text())
            assert "FALLBACK" in window.polarity_warning.text()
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
                view = list(csv.DictReader(f))
                assert len(view) == len(held)
                assert view[-1]["current_polarity"] == "FALLBACK"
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
                row = next(csv.DictReader(f))
                assert float(row["amps"]) < 0
                assert row["current_polarity"] == "FALLBACK"
            # Switch AUTO to manual after the measurement, before the second check.
            simulator = window.meter.session.link
            reply = simulator.reply

            def change_after_fetch(cmd):
                result = reply(cmd)
                if cmd == "FETCH?":
                    simulator.polarity = "OK"
                    simulator.reply = reply
                return result

            simulator.reply = change_after_fetch
            await until(lambda: "uncertain" in window.polarity_warning.text())
            assert graphs.history[-1][1].current_polarity == "UNCERTAIN"
            await until(window.polarity_warning.isHidden)
            window.group.setCurrentText("Current direction")
            window.read_settings.click()
            direction, change = window.options[ui.DIRECTION]
            await until(lambda: change.isEnabled())
            window.record.click()
            await save_as("direction.csv")
            await until(lambda: window.recording and window.rows)
            direction.setCurrentText("REVERSED")
            for answer in (ui.W.QMessageBox.Cancel, ui.W.QMessageBox.Yes):
                change.click()
                await until(lambda: ui.W.QApplication.activeModalWidget())
                ui.W.QApplication.activeModalWidget().button(answer).click()
                await until(lambda: change.isEnabled())
            await until(lambda: (graphs.history[-1][1].amps or 0) > 0)
            change.click()
            await until(lambda: "already reports" in window.message.text())
            window.record.click()
            marker = "DIRECTION_REQUEST_REVERSED"
            with (tmp_path / "direction.csv").open() as f:
                rows = list(csv.DictReader(f))
            indices = [i for i, r in enumerate(rows) if r["current_polarity"] == marker]
            assert len(indices) == 1
            index = indices[0]
            assert 0 < index < len(rows) - 1
            assert rows[index]["amps"] == rows[index]["volts"] == ""
            assert float(rows[index - 1]["amps"]) < 0 < float(rows[index + 1]["amps"])
            gaps = [
                sample
                for _, sample in graphs.history
                if sample.current_polarity == marker
            ]
            assert len(gaps) == 1 and gaps[0].amps is None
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
            link.reply = lambda cmd: (
                next(readings, "") if cmd == "FETCH?" else original_reply(cmd)
            )
            await until(lambda: len(graphs.history) >= 5)
            graphs.pause.click()
            link.reply = original_reply
            assert graphs.points[2][1].volts is None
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
            graphs.history.clear()  # Discard the synthetic 0–30 s timeline.
            # Enable optional monitors only on the simulator, then exercise
            # acquisition, sensor views, a new trace and both CSV paths.
            link.settings.update({"SENS:MIC:STATE": "1", "SENS:VIB:STATE": "1"})
            window.tabs.setCurrentWidget(window.sensors)
            for check in window.sensors.checks.values():
                check.click()
            graphs.traces[0].channel.setCurrentIndex(
                graphs.traces[0].channel.findData("pressure_hpa")
            )
            graphs.pause.click()
            window.record.click()
            await save_as("sensors.csv")
            await until(
                lambda: (
                    window.recording
                    and window.rows
                    and graphs.points[-1][1].reading("band_32") is not None
                )
            )
            window.record.click()
            assert window.sensors.bars.isVisible()
            assert window.sensors.labels["orientation"].text() == "TRACK"
            assert "uptime" in window.sensors.labels["voltage_peak_ms"].text()
            assert graphs.traces[0].values[-1] > 900
            graphs.pause.click()
            window.tabs.setCurrentIndex(0)
            graphs.export.emit("csv")
            await save_as("measurements.csv")
            await until(lambda: (tmp_path / "measurements.csv").exists())
            for filename in ("sensors.csv", "measurements.csv"):
                with (tmp_path / filename).open() as f:
                    row = list(csv.DictReader(f))[-1]
                    assert (
                        row["band_32"]
                        and row["pressure_hpa"]
                        and row["vibration_rms_mg"]
                    )
                    assert (
                        0
                        < float(row["pressure_hpa_offset_s"])
                        < float(row["sound_hz_offset_s"])
                    )
                    assert row["band_01_offset_s"] == row["band_32_offset_s"]

            # A zoom window can contain a delayed sensor response but no FETCH.
            pressure, current = graphs.traces
            assert (
                pressure.curve.getData()[0][-1]
                == pressure.times[-1]
                > current.times[-1]
            )
            t = pressure.times[-1]
            graphs.master.setXRange(t - 0.001, t + 0.001, padding=0)
            assert "Mean" in pressure.stats.text()
            assert current.stats.text() == "No valid samples"
            graphs.export.emit("csv")
            await save_as("zoom.csv")
            await until(lambda: (tmp_path / "zoom.csv").exists())
            with (tmp_path / "zoom.csv").open() as f:
                (row,) = list(csv.DictReader(f))
                assert row["pressure_hpa"] and not row["amps"] and not row["sound_hz"]
                assert (
                    float(row["elapsed_s"]) + float(row["pressure_hpa_offset_s"]) == t
                )

            # Leave only the graph-driven pressure query. Invalid electrical
            # snapshots must not disconnect, stop recording or hide pressure.
            for check in window.sensors.checks.values():
                check.setChecked(False)
            link.reply = lambda cmd: "" if cmd == "FETCH?" else original_reply(cmd)
            graphs.pause.click()
            window.record.click()
            await save_as("fault.csv")
            await until(
                lambda: (
                    window.recording
                    and window.rows >= 5
                    and all(s.volts is None for _, s in list(graphs.history)[-4:])
                )
            )
            window.record.click()
            assert window.meter and window.values["volts"].text() == "—"
            assert all(math.isnan(v) for v in current.values[-4:])
            assert all(v > 900 for v in pressure.values[-4:])
            with (tmp_path / "fault.csv").open() as f:
                rows = list(csv.DictReader(f))
                assert all(not row["amps"] and row["pressure_hpa"] for row in rows[-4:])
            link.reply = original_reply
            await until(lambda: window.values["volts"].text() != "—")
            assert window.message.text() == "Electrical measurements resumed"
            tools = window.tools

            async def answer(button, choice=ui.W.QMessageBox.Yes):
                button.click()
                await until(
                    lambda: isinstance(
                        ui.W.QApplication.activeModalWidget(), ui.W.QMessageBox
                    )
                )
                ui.W.QApplication.activeModalWidget().button(choice).click()

            tools.info.click()
            await until(lambda: tools.details.rowCount() > 1)
            await answer(tools.sync, ui.W.QMessageBox.Cancel)
            await until(lambda: not tools.busy)
            assert link.clock is None
            await answer(tools.sync)
            await until(lambda: not tools.busy and link.clock is not None)
            assert tools.details.rowCount() > 1
            await answer(tools.watch)
            await until(lambda: len(tools.events) >= 2)
            tools.watch.click()
            await until(tools.watch.isEnabled)
            tools.export.click()
            await save_as("events-view.csv")
            await until(lambda: (tmp_path / "events-view.csv").exists())
            assert "BOOT" in (tmp_path / "events-view.csv").read_text()
            await answer(tools.start)
            await until(lambda: not tools.busy and link.logs.get("meas.bin"))
            await answer(tools.stop)
            await until(lambda: not tools.busy and not link.active)
            window.files.setCurrentRow(
                next(
                    i
                    for i in range(window.files.count())
                    if window.files.item(i).text().startswith("meas.bin")
                )
            )
            window.convert.setChecked(True)
            window.save.click()
            await save_as("converted.csv")
            await until(lambda: (tmp_path / "converted.csv").exists())
            with (tmp_path / "converted.csv").open() as f:
                assert float(next(csv.DictReader(f))["amps"]) < 0

            advanced = window.advanced
            window.tabs.setCurrentIndex(advanced.index)
            advanced.tabs.setCurrentIndex(2)
            advanced.diagnostic.click()
            await until(
                lambda: not advanced.busy and advanced.diag_table.rowCount() > 10
            )
            assert advanced.diag_table.item(0, 1).text().startswith("ATORCH,T3")
            advanced.tabs.setCurrentIndex(1)
            advanced.cal_read.click()
            await until(
                lambda: not advanced.busy and advanced.cal_table.rowCount() == 8
            )

            async def type_answer(button, word):
                button.click()
                await until(
                    lambda: isinstance(
                        ui.W.QApplication.activeModalWidget(), ui.W.QInputDialog
                    )
                )
                dialog = ui.W.QApplication.activeModalWidget()
                dialog.setTextValue(word)
                dialog.accept()
                await until(lambda: not advanced.busy)

            await type_answer(advanced.execute, "cancel")
            assert link.client.zero == "0,0"
            await type_answer(advanced.execute, "ZERO")
            assert link.client.zero != "0,0"
            advanced.tabs.setCurrentIndex(0)
            link.settings["SENS:MIC:STATE"] = "1"
            advanced.duration.setValue(500)
            window.record.click()
            await save_as("audio-gap.csv")
            await until(lambda: window.recording and window.rows)
            during_capture = []

            def monitor(cmd):
                if link.client.state in ("REC", "SENDING"):
                    during_capture.append(cmd)
                return original_reply(cmd)

            link.reply = monitor
            advanced.record.click()
            await save_as("capture.wav")
            await until(
                lambda: isinstance(
                    ui.W.QApplication.activeModalWidget(), ui.W.QMessageBox
                )
            )
            ui.W.QApplication.activeModalWidget().button(ui.W.QMessageBox.Yes).click()
            await until(lambda: not advanced.busy)
            link.reply = original_reply
            assert during_capture and set(during_capture) == {"AUD:CAP:STAT?"}
            assert any(
                s.current_polarity == "PAUSED" and s.amps is None
                for _, s in graphs.history
            )
            await until(lambda: graphs.history[-1][1].amps is not None)
            window.record.click()
            with (tmp_path / "audio-gap.csv").open() as f:
                rows = list(csv.DictReader(f))
                gaps = [r for r in rows if r["current_polarity"] == "PAUSED"]
                assert len(gaps) == 1 and not gaps[0]["amps"]
                assert rows[0]["amps"] and rows[-1]["amps"]
            assert (tmp_path / "capture.wav").read_bytes()[:4] == b"RIFF", (
                advanced.result.text()
            )
            from test_advanced import package

            path = tmp_path / "test.t3ota"
            path.write_bytes(package())
            advanced.tabs.setCurrentIndex(3)
            advanced.choose.click()
            await save_as("test.t3ota")
            await until(lambda: advanced.image is not None and not advanced.busy)
            during_stage = []

            def monitor_stage(cmd):
                if link.client.ota == 1 and advanced.busy:
                    during_stage.append(cmd)
                return original_reply(cmd)

            async def confirm_firmware(button, choice):
                button.click()
                await until(
                    lambda: isinstance(
                        ui.W.QApplication.activeModalWidget(), ui.W.QMessageBox
                    )
                )
                box = ui.W.QApplication.activeModalWidget()
                assert box.defaultButton() == box.button(ui.W.QMessageBox.Cancel)
                assert advanced.image.digest in box.text()
                assert window.status.text() in box.text()
                box.button(choice).click()
                await until(lambda: not advanced.busy)

            await confirm_firmware(advanced.stage, ui.W.QMessageBox.Cancel)
            assert link.client.ota == 0 and not link.client.stage
            link.reply = monitor_stage
            await confirm_firmware(advanced.stage, ui.W.QMessageBox.Yes)
            link.reply = original_reply
            assert link.client.ota == 1, advanced.result.text()
            assert during_stage == [
                "SYST:OTA:POS?",
                "SYST:OTA:POS?",
                "SYST:OTA:STAT?",
                "DIAG:OTA:LAST?",
            ]
            assert advanced.progress.value() == len(advanced.image.raw)
            await until(lambda: graphs.history[-1][1].volts is not None)
            advanced.verify.click()
            await until(lambda: link.client.ota == 2 and not advanced.busy)
            await confirm_firmware(advanced.install, ui.W.QMessageBox.Cancel)
            assert not link.client.installed
            await answer(advanced.discard)
            await until(lambda: not advanced.busy and link.client.ota == 0)
            window.tabs.setCurrentIndex(0)
            link.logs["events.csv"] = b"example event"
            for word in ("no", "ERASE"):
                tools.erase.click()
                await save_as(f"{word}.zip")
                await until(
                    lambda: isinstance(
                        ui.W.QApplication.activeModalWidget(), ui.W.QInputDialog
                    )
                )
                dialog = ui.W.QApplication.activeModalWidget()
                assert "New events" in dialog.labelText()
                assert window.write_lock.locked()
                try:
                    await window.apply_setting("DATA:LOG:EVEN")
                except ValueError as exc:
                    assert "in progress" in str(exc)
                else:
                    raise AssertionError("Concurrent settings allowed")
                dialog.setTextValue(word)
                dialog.accept()
                await until(lambda: not tools.busy)
                assert bool(link.logs) == (word != "ERASE")
            window.tabs.setCurrentIndex(advanced.index)
            await confirm_firmware(advanced.stage, ui.W.QMessageBox.Yes)
            advanced.verify.click()
            await until(lambda: link.client.ota == 2 and not advanced.busy)
            await confirm_firmware(advanced.install, ui.W.QMessageBox.Yes)
            assert link.client.installed and window.meter is None
            await until(window.mode.isEnabled)
            from unittest.mock import MagicMock

            from companion import usb

            selected = usb.Port("virtual", 1, 2, "demo", None)

            def ports():
                return [("test bridge", selected)]

            monkeypatch.setattr(ui, "candidates", ports)
            monkeypatch.setattr(usb, "candidates", ports)
            fake = MagicMock()
            from queue import SimpleQueue

            incoming = SimpleQueue()
            fake.read.side_effect = lambda size: (
                incoming.get() if not incoming.empty() else b""
            )

            def write(data):
                incoming.put(
                    (link.reply(data.decode().strip().upper()) + "\n").encode()
                )
                return len(data)

            fake.write.side_effect = write
            constructor = MagicMock(return_value=fake)
            monkeypatch.setattr(usb.serial, "Serial", constructor)
            window.mode.setCurrentIndex(3)
            window.scan.click()
            await until(lambda: window.devices.count() == 1)
            assert window.devices.currentIndex() == -1
            window.devices.setCurrentIndex(0)
            await answer(window.connect_button, ui.W.QMessageBox.Cancel)
            await until(window.mode.isEnabled)
            constructor.assert_not_called()
            await answer(window.connect_button)
            await until(lambda: window.meter and window.graphs.history)
            assert window.values["amps"].text().startswith("-")
            assert fake.write.call_args_list[0].args[0] == b"*IDN?\n"
            window.connect_button.click()
            await until(window.mode.isEnabled)
            fake.close.assert_called_once()
            window.mode.setCurrentIndex(0)
            assert not window.devices.count()
            window.mode.setCurrentIndex(2)
            channel = window.graphs.slots[0].channel
            dp = channel.findData("dp_volts")
            channel.setCurrentIndex(dp)
            for model in ("XT369P", "B50", "T3"):
                window.demo_model.setCurrentText(model)
                window.connect_button.click()
                await until(lambda: window.meter and window.graphs.history)
                assert window.meter.board.name == model
                assert not window.demo_model.isEnabled()
                assert channel.model().item(dp).isEnabled() == (model == "T3")
                assert window.values["amps"].text().startswith("-")
                assert window.tools.trace_panel.isHidden() == (model != "B50")
                assert ("Brightness (BR)" in window.notes["Locks"].text()) == (
                    model == "B50"
                )
                if model == "B50":
                    window.group.setCurrentText("Appearance")
                    window.read_settings.click()
                    await until(lambda: window.options["DISP:BRIG"][1].isEnabled())
                    assert not window.options["DISP:FONT"][1].isEnabled()
                    assert window.options["DISP:THEM"][0].findText("BLACK") >= 0
                    window.tools.trace_button.click()
                    await until(lambda: ui.W.QApplication.activeModalWidget())
                    box = ui.W.QApplication.activeModalWidget()
                    assert box.findChild(ui.W.QTableWidget).rowCount() == 12
                    box.accept()
                    await save_as("trace.csv")
                    await until(lambda: (tmp_path / "trace.csv").exists())
                    with (tmp_path / "trace.csv").open() as stream:
                        assert next(csv.DictReader(stream))["current_mA"] == "-420"
                if model != "T3":
                    assert not advanced.stage.isEnabled()
                    assert not advanced.install.isEnabled()
                    assert channel.currentIndex() != dp
                    import pytest

                    with pytest.raises(ValueError, match="cannot be used"):
                        advanced.selected()
                window.connect_button.click()
                await until(window.mode.isEnabled)
            await exercise_recovery(window, monkeypatch, tmp_path, until, save_as)
            checks.append(True)
        except Exception as exc:  # noqa: BLE001 - propagate through the Qt event loop
            checks.append(exc)
        finally:
            release_scan.set()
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


async def exercise_recovery(window, monkeypatch, tmp_path, until, save_as):
    from types import SimpleNamespace

    address = "01:02:03:04:05:06"
    stale = SimpleNamespace(address=address)
    scans = []
    links = []
    lost = False
    mismatch = False
    block = False
    scanning = asyncio.Event()

    async def find(target):
        assert target == address
        scans.append(target)
        if len(scans) == 2:
            raise ConnectionError("out of range")
        if block:
            scanning.set()
            await asyncio.Event().wait()
        return SimpleNamespace(address=address)

    class Link(ui.Demo):
        def __init__(self, device):
            assert device is not stale
            super().__init__()
            self.commands = []
            links.append(self)

        async def send(self, data):
            nonlocal lost
            self.commands.append(data)
            if lost:
                lost = False
                raise ConnectionError("radio lost")
            if mismatch and data == b"*IDN?\n":
                self.reader.feed_data(b"ATORCH,T3,OTHER,0.6.1-demo\n")
                return
            await super().send(data)

    monkeypatch.setattr(ui, "Nordic", Link)
    monkeypatch.setattr(ui, "rediscover", find)
    monkeypatch.setattr(ui, "RETRY_DELAYS", (0.01, 0.02))

    async def discover():
        return [("T3", stale)]

    monkeypatch.setattr(ui, "discover", discover)
    window.mode.setCurrentIndex(0)
    await until(lambda: window.devices.count() and window.connect_button.isEnabled())
    window.rate.setCurrentIndex(0)
    window.tabs.setCurrentIndex(0)
    window.connect_button.click()
    await until(lambda: window.meter and window.graphs.history)
    window.record.click()
    await save_as("recovery.csv")
    await until(lambda: window.recording and window.rows)
    start, recording = window.start, window.recording
    first = window.graphs.history[0]
    lost = True
    await until(lambda: len(links) == 2 and window.meter and window.rows >= 3)
    await until(lambda: window.graphs.history[-1][1].volts is not None)
    assert window.start == start and window.recording is recording
    assert window.graphs.history[0] == first
    assert len(scans) == 3
    assert "out of range" in window.output.toPlainText()
    assert "radio lost" in window.output.toPlainText()
    assert "Reconnected" in window.output.toPlainText()
    assert links[0].reader.at_eof()
    history = list(window.graphs.history)
    gap = next(
        i for i, (_, s) in enumerate(history) if s.current_polarity == "DISCONNECTED"
    )
    assert math.isnan(window.graphs.traces[0].values[gap])
    assert history[gap - 1][0] < history[gap][0] < history[gap + 1][0]
    assert links[1].commands[0] == b"*IDN?\n"
    assert all(b"?" in cmd for cmd in links[1].commands)
    mismatch = lost = True
    await until(window.mode.isEnabled)
    assert window.meter is None and recording.closed
    assert "Identity changed" in window.message.text()
    assert links[-1].commands == [b"*IDN?\n"] and links[-1].reader.at_eof()
    assert window.devices.currentIndex() == -1
    with (tmp_path / "recovery.csv").open() as stream:
        samples = list(csv.DictReader(stream))
    assert sum(s["current_polarity"] == "DISCONNECTED" for s in samples) == 2
    assert samples[0]["volts"] and samples[-2]["volts"]
    assert samples[-1]["volts"] == ""
    mismatch = False
    window.devices.setCurrentIndex(0)
    window.connect_button.click()
    await until(lambda: window.meter)
    block = lost = True
    await until(scanning.is_set)
    assert not window.send.isEnabled() and not window.mode.isEnabled()
    window.connect_button.click()
    await until(window.mode.isEnabled)
    assert window.meter is None and not window.recovery
    assert "cancelled" in window.message.text()
    block = False
    window.auto_reconnect.setChecked(False)
    window.connect_button.click()
    await until(lambda: window.meter)
    count = len(scans)
    lost = True
    await until(window.mode.isEnabled)
    assert len(scans) == count
