import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.worker_preflight import run_preflight


def registry():
    return {
        "schema_version": 1,
        "workers": [
            {
                "worker_id": "worker-1", "provider": "huggingface",
                "allocation_id": "allocation-1", "allocation_group": "approved-project",
                "authorization_basis": "team_entitlement",
                "credential_env": "TOKEN_1", "space": "approved-org/ltx-shared",
            },
            {
                "worker_id": "worker-2", "provider": "huggingface",
                "allocation_id": "allocation-2", "allocation_group": "approved-project",
                "authorization_basis": "team_entitlement",
                "credential_env": "TOKEN_2", "space": "approved-org/ltx-shared",
            },
        ],
    }


class FakeAdapter:
    def __init__(self, space):
        self.space = space
        self.checked = []

    def check_quota(self, token):
        self.checked.append(token)
        return 123

    def generate(self, *args, **kwargs):
        raise AssertionError("Preflight must never submit generation.")


class WorkerPreflightTests(unittest.TestCase):
    def test_direct_script_entrypoint_bootstraps_repository_import_path(self):
        repository_root = Path(__file__).resolve().parents[1]
        script = repository_root / "scripts" / "worker_preflight.py"
        environment = os.environ.copy()
        environment.pop("LTX_WORKER_REGISTRY_JSON", None)
        environment.pop("PYTHONPATH", None)
        with tempfile.TemporaryDirectory() as unrelated_cwd:
            completed = subprocess.run(
                [sys.executable, str(script)],
                cwd=unrelated_cwd,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("LTX_WORKER_REGISTRY_JSON is missing", completed.stderr)
        self.assertNotIn("ModuleNotFoundError", completed.stderr)

    def test_checks_each_token_and_distinct_space_without_generation(self):
        adapters = {}

        def adapter_factory(space):
            adapter = FakeAdapter(space)
            adapters.setdefault(space, []).append(adapter)
            return adapter

        seen = []
        def space_info_reader(token, space):
            seen.append((token, space))
            return SimpleNamespace(sdk="gradio")

        results = run_preflight(
            json.dumps(registry()),
            {"TOKEN_1": "secret-one", "TOKEN_2": "secret-two"},
            space_info_reader,
            adapter_factory,
        )
        self.assertEqual(len(results), 2)
        self.assertEqual(seen, [
            ("secret-one", "approved-org/ltx-shared"),
            ("secret-two", "approved-org/ltx-shared"),
        ])
        self.assertEqual(
            [adapter.checked[0] for adapter in adapters["approved-org/ltx-shared"]],
            ["secret-one", "secret-two"],
        )
        self.assertTrue(all(row["status"] == "PREFLIGHT_PASSED" for row in results))

    def test_missing_second_credential_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "TOKEN_2"):
            run_preflight(
                json.dumps(registry()),
                {"TOKEN_1": "secret-one"},
                lambda token, space: SimpleNamespace(sdk="gradio"),
                FakeAdapter,
            )

    def test_same_credential_cannot_impersonate_two_allocations(self):
        with self.assertRaisesRegex(ValueError, "same credential"):
            run_preflight(
                json.dumps(registry()),
                {"TOKEN_1": "same-secret", "TOKEN_2": "same-secret"},
                lambda token, space: SimpleNamespace(sdk="gradio"),
                FakeAdapter,
            )

    def test_missing_registry_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            run_preflight(
                "",
                {"TOKEN_1": "secret-one", "TOKEN_2": "secret-two"},
                lambda token, space: SimpleNamespace(sdk="gradio"),
                FakeAdapter,
            )


if __name__ == "__main__":
    unittest.main()
