import json
import tempfile
import unittest
from pathlib import Path

from scripts.audio_contract_qc import load_authorization


class AuthorizationManifestTests(unittest.TestCase):
    def write_manifest(self, payload):
        temp = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
        json.dump(payload, temp)
        temp.close()
        self.addCleanup(Path(temp.name).unlink, missing_ok=True)
        return Path(temp.name)

    def test_accepts_complete_human_performance_permissions(self):
        payload = {
            "asset_id": "test-asset",
            "source_type": "human_performance",
            "source_speaker_recording": True,
            "voice_conversion": True,
            "target_voice_use": True,
            "publication": True,
        }
        self.assertEqual(load_authorization(self.write_manifest(payload))["asset_id"], "test-asset")

    def test_rejects_synthetic_or_tts_source(self):
        payload = {
            "asset_id": "test-asset",
            "source_type": "synthetic",
            "source_speaker_recording": True,
            "voice_conversion": True,
            "target_voice_use": True,
            "publication": True,
        }
        with self.assertRaisesRegex(ValueError, "human_performance"):
            load_authorization(self.write_manifest(payload))

    def test_rejects_missing_permission(self):
        payload = {
            "asset_id": "test-asset",
            "source_type": "human_performance",
            "source_speaker_recording": True,
            "voice_conversion": True,
            "target_voice_use": True,
            "publication": False,
        }
        with self.assertRaisesRegex(ValueError, "publication"):
            load_authorization(self.write_manifest(payload))


if __name__ == "__main__":
    unittest.main()
