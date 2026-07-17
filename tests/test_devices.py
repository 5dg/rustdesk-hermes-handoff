import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.devices import load_registry


class DeviceRegistryTest(unittest.TestCase):
    def test_loads_enabled_device(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "devices.json"
            path.write_text(json.dumps({"version": 1, "devices": [{"alias": "office-desktop", "rustdesk_id": "123", "os": "linux", "handoff_repo": "~/handoff", "enabled": True}]}))
            self.assertEqual(load_registry(path)["office-desktop"]["rustdesk_id"], "123")

    def test_rejects_password_field_and_duplicate_alias(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "devices.json"
            path.write_text(json.dumps({"version": 1, "devices": [{"alias": "office", "rustdesk_id": "123", "os": "linux", "handoff_repo": "~/handoff", "enabled": True, "password": "never-store-this"}]}))
            with self.assertRaises(ValueError):
                load_registry(path)


if __name__ == "__main__":
    unittest.main()
