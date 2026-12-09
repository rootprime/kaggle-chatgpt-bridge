import ast
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Wan22PipelineStaticTests(unittest.TestCase):
    def test_runtime_helpers_parse(self):
        ast.parse((ROOT / "scripts/wan22_runtime.py").read_text())

    def test_generation_script_parses(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        ast.parse(source.replace("__CHARACTER_IMAGE_BASE64__", "ZmFrZQ=="))

    def test_wan22_ti2v_uses_native_48_channel_image_latent_path(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        self.assertIn('"class_type": "Wan22ImageToVideoLatent"', source)
        self.assertIn('"start_image": ["7", 0]', source)
        self.assertIn('/object_info/Wan22ImageToVideoLatent', source)
        self.assertNotIn('"class_type": "WanImageToVideo"', source)
        self.assertNotIn('"ref_pad_image"', source)
        self.assertIn('previous_final = final_frame', source)
        self.assertIn('WAN22_SIX_SHOT_SUCCESS', source)
        self.assertIn('SHOT_LIMIT = int(os.environ.get("WAN22_SHOT_LIMIT", "6"))', source)
        self.assertIn('for shot in SHOTS[:SHOT_LIMIT]', source)
        self.assertIn('"-vf", "reverse", "-frames:v", "1"', source)

    def test_runtime_uses_dataset_cache_and_no_weight_download_calls(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        self.assertIn("mount_model_cache(model_base)", source)
        self.assertNotIn('download(base+"diffusion_models/', source)
        self.assertNotIn('download(base+"vae/', source)
        self.assertNotIn('download(base+"text_encoders/', source)

    def test_shot_and_final_mp4_require_full_decode_and_codec_qc(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        self.assertIn('def inspect_mp4(path: Path, expected_fps: int, duration_range:', source)
        self.assertIn('"codec_name"', source)
        self.assertIn('"r_frame_rate"', source)
        self.assertIn('"full_decode": True', source)
        self.assertIn('"ffmpeg", "-v", "error", "-i", str(path)', source)
        self.assertIn('final_qc = inspect_mp4(final, 24, final_duration_range)', source)
        self.assertIn('"final_mp4_qc": final_qc', source)
        self.assertIn('inspect_mp4(video_path, FPS, (3.5, 4.6))', source)

    def test_colab_and_kaggle_runtime_paths_preserve_cuda_torch(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        helper = (ROOT / "scripts/wan22_runtime.py").read_text()
        self.assertIn('"/content/wan22_working"', source)
        self.assertIn('WAN22_COMFYUI_DIR', source)
        self.assertIn('comfyui-requirements-preserve-torch.txt', source)
        self.assertIn('if package in {"torch", "torchvision"}:', source)
        self.assertIn('kagglehub.dataset_download("hrootwe/wan22-model-cache")', helper)
        self.assertIn('WAN22_MODEL_CACHE_DIR', helper)
        self.assertIn('KAGGLE_USERNAME', helper)
        self.assertIn('KAGGLE_KEY', helper)

    def test_colab_uses_content_directory_and_colab_secrets_for_private_cache(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        helper = (ROOT / "scripts/wan22_runtime.py").read_text()
        self.assertIn('Path("/kaggle/input").exists()', source)
        self.assertIn('"/content/wan22_working"', source)
        self.assertIn('from google.colab import userdata', helper)
        self.assertIn('userdata.get("KAGGLE_USERNAME")', helper)
        self.assertIn('userdata.get("KAGGLE_KEY")', helper)
        self.assertIn('_configure_kaggle_cli()', helper)

    def test_watchdog_is_notification_only(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        helper = (ROOT / "scripts/wan22_runtime.py").read_text()
        self.assertIn("POSSIBLE_GENERATION_STALL", source)
        self.assertIn("notification_only; generation continues", source)
        self.assertIn("WATCHDOG_WEBHOOK_URL", helper)
        self.assertNotIn("proc.kill(", source)
        self.assertNotIn("proc.terminate()", source.split("POSSIBLE_GENERATION_STALL", 1)[1].split("if prompt_id in data", 1)[0])

    def test_six_shot_manual_default_and_explicit_dispatch_are_wired(self):
        workflow = (ROOT / ".github/workflows/kaggle-wan22-founder-i2v.yml").read_text()
        self.assertIn("WAN22_SHOT_LIMIT: '6'", workflow)
        self.assertNotIn("shot_count:", workflow)
        self.assertNotIn("wan22_2shot_continuity_test.mp4", workflow)
        self.assertIn('requested_ids.issubset(successful)', workflow)
        self.assertIn('WAN22_SHOT_LIMIT', workflow)
        self.assertIn("if: github.event_name == 'workflow_dispatch'", workflow)
        self.assertNotIn("  issues:", workflow)
        self.assertNotIn("  pull_request:", workflow)

    def test_kaggle_execution_rejects_stale_complete_without_fresh_active_state(self):
        workflow = (ROOT / ".github/workflows/kaggle-wan22-founder-i2v.yml").read_text()
        self.assertIn("saw_fresh_active_state=false", workflow)
        self.assertIn("KAGGLE_FRESH_EXECUTION_OBSERVED=true", workflow)
        self.assertIn("Ignoring COMPLETE: no QUEUED/RUNNING/COMPILING state observed", workflow)
        self.assertIn('if [ "$saw_fresh_active_state" = "true" ]; then', workflow)

    def test_kaggle_kernel_attaches_cache_dataset_and_helper(self):
        workflow = (ROOT / ".github/workflows/kaggle-wan22-founder-i2v.yml").read_text()
        self.assertIn('"dataset_sources":["hrootwe/wan22-model-cache"]', workflow)
        self.assertIn('wan22_runtime.py', workflow)

    def test_kaggle_publisher_writes_bootstrap_diagnostics_before_helper_import(self):
        workflow = (ROOT / ".github/workflows/kaggle-wan22-publish-version.yml").read_text()
        self.assertIn("NOTEBOOK_CELL_STARTED", workflow)
        self.assertIn("RUNTIME_HELPER_IMPORT_FAILED", workflow)
        self.assertIn("wan22_bootstrap_diagnostic.json", workflow)
        self.assertIn('"id":"wan22-production-main"', workflow)

    def test_checkpoint_resume_requires_exact_predecessor_frame_hash(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        self.assertIn('existing.get("start_frame_sha256")', source)
        self.assertIn('existing.get("start_frame_sha256") == current_start_sha256', source)
        self.assertIn('"final_frame_sha256": hashlib.sha256(final_frame.read_bytes()).hexdigest()', source)
        self.assertIn('RESUME_INVALIDATE shot=', source)
        self.assertIn('RESUME_SKIP shot={number}; predecessor SHA-256 and checkpoint files validated', source)

    def test_restored_receipt_is_captured_before_startup_save(self):
        source = (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text()
        restore = source.index("checkpoint_restore = restore_checkpoint_dataset(OUT, REPORT)")
        capture = source.index('restored_receipt = json.loads(REPORT.read_text())', restore)
        startup_save = source.index('receipt["notification_delivery"] = {"startup": startup_notice}', restore)
        merge = source.index("for candidate in (restored_receipt, local_receipt_snapshot):", restore)
        self.assertLess(restore, capture)
        self.assertLess(capture, startup_save)
        self.assertLess(startup_save, merge)

    def test_dataset_manifest_contract(self):
        helper = (ROOT / "scripts/wan22_runtime.py").read_text()
        self.assertIn('manifest.json', helper)
        self.assertIn('sha256', helper)
        self.assertIn('kagglehub.dataset_download', helper)
        self.assertIn('No alternate or unverified weights will be used', helper)
        cache_workflow = (ROOT / ".github/workflows/kaggle-wan22-cache-bootstrap.yml").read_text()
        self.assertIn('"name": "apache-2.0"', cache_workflow)
        self.assertNotIn('"name": "Apache 2.0"', cache_workflow)
        self.assertIn('restore_checkpoint_dataset', helper)
        self.assertIn('publish_checkpoint_dataset', helper)
        self.assertIn('KAGGLE_USERNAME', helper)
        self.assertIn('KAGGLE_KEY', helper)
        self.assertIn('checkpoint-manifest.json', helper)
        self.assertIn('"kaggle", "datasets", "create"', helper)
        self.assertNotIn('"--public"', helper)
        self.assertIn('publish_checkpoint_dataset(OUT, REPORT, number)', (ROOT / "scripts/kaggle_wan22_six_shot_pipeline.py").read_text())


if __name__ == "__main__":
    unittest.main()
