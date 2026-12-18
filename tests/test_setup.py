"""Use synthetic frames, throwaway DPAPI files and a private pipe. No camera or login required."""
from pathlib import Path
from unittest import TestCase, mock
import io
import json
import sys
import tempfile
import threading
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import win32file
import win32pipe
from Desktop import camera, prepare
from engine import storage
from service import face_service, presence_config


class SetupTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        state = mock.patch.multiple(storage, PROFILE_DIR=directory.name,
                                    CREDS_FILE=str(self.root / "credentials.enc"),
                                    PROFILE_FILE=str(self.root / "face_profile.enc"))
        state.start()
        self.addCleanup(state.stop)

    def test_ready_components_skip_pip(self):
        with mock.patch.object(prepare, "repair", side_effect=AssertionError("unexpected pip call")):
            self.assertIsNone(prepare.prepare())

    def test_missing_packages_report_the_failure(self):
        with mock.patch.object(prepare, "check", return_value="numpy is missing."), \
                mock.patch.object(prepare, "repair", return_value="No space left on device"):
            self.assertEqual(prepare.prepare(), "numpy is missing. No space left on device")

    def test_damaged_pip_uses_bundled_wheel(self):
        failure = mock.Mock(returncode=1)
        with mock.patch.object(prepare, "run", side_effect=[failure, mock.Mock(returncode=0)]) as run:
            self.assertIsNone(prepare.repair())
            self.assertIn("ensurepip", run.call_args.args[1])

    def test_pin_storage_and_failed_replacement(self):
        pin = "00981234"
        path = Path(storage.save_desktop_pin(pin))
        self.assertNotIn(pin.encode(), path.read_bytes())
        self.assertEqual(storage.load_credentials()["pin"], pin)
        for invalid in ("", "12", "1234\n", "a bcd", "1" * 64, "12\x003"):
            with self.assertRaises(ValueError):
                storage.save_desktop_pin(invalid)
        with mock.patch("os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                storage.save_desktop_pin("9876")
        self.assertEqual(storage.load_credentials()["pin"], pin)
        self.assertEqual(list(self.root.glob("*.pending")), [])

    def test_enrollment(self):
        from engine.face_engine import FaceEngine
        engine = mock.Mock()
        engine.detect_face.return_value = ([1, 2, 3, 4], "")
        engine.check_liveness.return_value = False, 0, "too small"
        engine.extract_features.return_value = np.ones((1, 128), dtype=np.float32)
        with mock.patch("engine.face_engine.FaceEngine", return_value=engine):
            capture = camera.Analysis("enroll")
            capture.analyze(None)
            self.assertEqual(len(capture.samples), 0)
            engine.check_liveness.return_value = True, 1, "ok"
            for i in range(26):
                self.assertFalse(storage.profile_exists())
                capture.next_sample = 0
                capture.analyze(None)
            self.assertEqual(capture.index, 7)
            self.assertEqual(storage.load_profile()["count"], 26)
            engine.match_face.return_value = True, .7
            self.assertEqual(camera.Analysis("test").analyze(None), "Face matched")

    def test_mirrored_cues_and_tracking(self):
        guide = camera.FaceGuide()
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        face = [230, 100, 180, 280, 280, 210, 360, 210]
        for step, axis, sign in [(1, 0, -1), (2, 0, 1), (3, 1, -1), (4, 1, 1)]:
            guide.update(step, face, frame.shape, 0)
            curve, = guide.curves(0)
            self.assertGreater(sign * (curve[-1, axis] - curve[0, axis]), .25)
            self.assertFalse(np.allclose(curve, guide.curves(.2)[0]))
            self.assertLess(np.linalg.norm(curve, axis=1).max(), .46)
        guide.update(5, face, frame.shape, 0)
        left, right = guide.curves(0)
        self.assertLess(left[-1, 0], left[0, 0])
        self.assertGreater(right[-1, 0], right[0, 0])
        face[7] += 25
        guide.update(5, face, frame.shape, .1)
        self.assertLess(guide.pose[3], 0)
        stream = io.StringIO()
        with mock.patch.object(camera, "output", stream):
            camera.send("Smile", frame, guide=guide)
        self.assertTrue(json.loads(stream.getvalue())["image"])
        self.assertFalse(frame.any())
        guide.update(5, None, frame.shape, 1)
        self.assertFalse(guide.curves(1))
        for step in (0, 6, 7):
            guide.update(step, face, frame.shape, 1)
            self.assertFalse(guide.curves(1))

    def test_preview_size_and_camera_selection(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertEqual(camera.display_frame(frame).shape, (450, 800, 3))
        config = self.root / "config.json"
        with mock.patch.object(presence_config, "CONFIG_FILE", config):
            for val, expected in [(5, 5), (16, 0), (-1, 0), ("unknown", 0)]:
                config.write_text(json.dumps({"camera_index": val}))
                self.assertEqual(presence_config.camera_index(), expected)

    def test_local_status_and_restricted_verification(self):
        daemon = object.__new__(face_service.FaceDaemon)
        daemon.profile = None
        daemon.verify_current_face = mock.Mock()
        for request, status in [(b"STATUS", "unconfigured"), (b"VERIFY", "access_denied")]:
            name = r"\\.\pipe\HazeTest-" + uuid.uuid4().hex
            pipe = win32pipe.CreateNamedPipe(name, win32pipe.PIPE_ACCESS_DUPLEX,
                win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | 8, 1,
                4096, 4096, 0, face_service.get_pipe_security_attributes())
            def serve():
                try:
                    win32pipe.ConnectNamedPipe(pipe, None)
                except win32pipe.error as exc:
                    if exc.winerror != 535:
                        raise
                daemon.handle_client(pipe)
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            client = win32file.CreateFile(name, win32file.GENERIC_READ | win32file.GENERIC_WRITE, 0,
                                          None, win32file.OPEN_EXISTING, 0, None)
            try:
                win32file.WriteFile(client, request)
                reply = win32file.ReadFile(client, 4096)[1]
                self.assertEqual(json.loads(reply)["status"], status)
            finally:
                client.Close()
            thread.join(2)
            self.assertFalse(thread.is_alive())
        daemon.verify_current_face.assert_not_called()
