import asyncio
import copy
import importlib
import json
import math
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import torch

ROOT_DIR = Path(__file__).parents[1]
PACKAGE_NAME = "henjicc_ps_nodes_test"
if PACKAGE_NAME not in sys.modules:
    pkg = types.ModuleType(PACKAGE_NAME)
    pkg.__path__ = [str(ROOT_DIR)]
    sys.modules[PACKAGE_NAME] = pkg

media = importlib.import_module(f"{PACKAGE_NAME}.media.media")
media_nodes = importlib.import_module(f"{PACKAGE_NAME}.media.media_nodes")
protocol = importlib.import_module(f"{PACKAGE_NAME}.ps_bridge.protocol")
ps_nodes = importlib.import_module(f"{PACKAGE_NAME}.ps_bridge.ps_nodes")


class SuperLoaderUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_super_loader_schema_appends_primary_image_and_mask(self):
        self.assertEqual(
            media.SUPER_OUTPUT_NAMES,
            ("media", "prompt", "has_images", "first_last", "preset", "primary_image", "primary_mask", "has_mask"),
        )
        schema = media_nodes.HenjiccSuperLoader.GET_SCHEMA()
        info = media_nodes.HenjiccSuperLoader.GET_NODE_INFO_V1()
        json.dumps(info)
        self.assertEqual(len(schema.outputs), 8)
        self.assertEqual(info["output"][:5], ["HENJICC_MEDIA", "STRING", "BOOLEAN", "BOOLEAN", "HENJICC_PRESET"])
        self.assertEqual(info["output"][5:], ["IMAGE", "MASK", "BOOLEAN"])
        self.assertEqual(info["output_name"][5:], ["Primary image", "Primary mask", "Has mask"])

    def test_super_loader_empty_state_returns_valid_zero_tensors(self):
        value = media.EMPTY_MEDIA
        hidden = types.SimpleNamespace(prompt={}, unique_id="1")
        with patch.object(media_nodes.HenjiccSuperLoader, "hidden", hidden), \
                patch.object(media_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            result = media_nodes.HenjiccSuperLoader.execute(value).result
        self.assertEqual(len(result), 8)
        self.assertEqual(result[1], "")
        self.assertFalse(result[2])
        self.assertFalse(result[3])
        self.assertEqual(result[4], {"width": None, "height": None})
        self.assertEqual(result[5].shape, (1, 64, 64, 3))
        self.assertEqual(result[5].dtype, torch.float32)
        self.assertTrue(torch.equal(result[5], torch.zeros((1, 64, 64, 3), dtype=torch.float32)))
        self.assertEqual(result[6].shape, (1, 64, 64))
        self.assertEqual(result[6].dtype, torch.float32)
        self.assertTrue(torch.equal(result[6], torch.zeros((1, 64, 64), dtype=torch.float32)))
        self.assertFalse(result[7])

    def test_super_loader_primary_image_alpha_mask_and_invert(self):
        Image.new("RGBA", (40, 24), (255, 0, 0, 128)).save(self.root / "hero.png")
        state = {
            "version": 1,
            "profile": "general",
            "items": [{"id": "a", "path": "hero.png"}],
            "prompt": ["edit ", {"ref": "a"}],
        }
        hidden = types.SimpleNamespace(prompt={}, unique_id="1")
        with patch.object(media_nodes.HenjiccSuperLoader, "hidden", hidden), \
                patch.object(media_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            result = media_nodes.HenjiccSuperLoader.execute(json.dumps(state)).result
            self.assertEqual(result[5].shape, (1, 24, 40, 3))
            self.assertAlmostEqual(result[5][0, 0, 0, 0].item(), 1.0, places=5)
            self.assertEqual(result[6].shape, (1, 24, 40))
            self.assertAlmostEqual(result[6][0, 0, 0].item(), 1.0 - 128 / 255, places=5)

            state["invert_mask"] = True
            inv = media_nodes.HenjiccSuperLoader.execute(json.dumps(state)).result
            self.assertAlmostEqual(inv[6][0, 0, 0].item(), 128 / 255, places=5)

    def test_super_loader_mask_path_resize_invert_and_fingerprint(self):
        sub = self.root / "henjicc" / "ps"
        sub.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (48, 32), (10, 20, 30)).save(sub / "base.png")

        # Create a 24x16 grayscale mask: left half white (255=edit), right half black (0=keep)
        mask_arr = np.zeros((16, 24), dtype=np.uint8)
        mask_arr[:, :12] = 255
        Image.fromarray(mask_arr, mode="L").save(sub / "mask.png")

        state = {
            "version": 1,
            "profile": "general",
            "items": [{"id": "base", "path": "henjicc/ps/base.png"}],
            "prompt": ["repaint"],
            "mask_path": "henjicc/ps/mask.png",
            "invert_mask": False,
        }
        value = json.dumps(state)
        hidden = types.SimpleNamespace(prompt={}, unique_id="1")
        with patch.object(media_nodes.HenjiccSuperLoader, "hidden", hidden), \
                patch.object(media_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            result = media_nodes.HenjiccSuperLoader.execute(value).result
            self.assertEqual(result[5].shape, (1, 32, 48, 3))
            self.assertEqual(result[6].shape, (1, 32, 48))
            self.assertTrue(result[7])
            self.assertGreater(result[6][0, 16, 4].item(), 0.99)
            self.assertLess(result[6][0, 16, 44].item(), 0.01)

            before_fp = media.media_fingerprint(self.root, value)
            self.assertIsInstance(before_fp, str)

            # Mutating mask file bytes must invalidate media_fingerprint
            Image.fromarray(np.full((16, 24), 128, dtype=np.uint8), mode="L").save(sub / "mask.png")
            after_fp = media.media_fingerprint(self.root, value)
            self.assertNotEqual(before_fp, after_fp)

            # Toggling invert_mask flips mask values and changes fingerprint
            state["invert_mask"] = True
            inv_value = json.dumps(state)
            self.assertNotEqual(after_fp, media.media_fingerprint(self.root, inv_value))
            inv_result = media_nodes.HenjiccSuperLoader.execute(inv_value).result
            self.assertAlmostEqual(inv_result[6][0, 16, 16].item(), 1.0 - 128 / 255, places=3)

    def test_super_loader_rejects_invalid_mask_path_and_invert_flag(self):
        base = {"version": 1, "profile": "general", "items": [], "prompt": []}
        for bad in (
            {**base, "mask_path": 123},
            {**base, "mask_path": "clip.mp4"},
            {**base, "invert_mask": "yes"},
            {**base, "invert_mask": 1},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                media.parse_media(json.dumps(bad))

        traversal = json.dumps({**base, "mask_path": "../outside.png"})
        self.assertTrue(math.isnan(media.media_fingerprint(self.root, traversal)))
        hidden = types.SimpleNamespace(prompt={}, unique_id="1")
        with patch.object(media_nodes.HenjiccSuperLoader, "hidden", hidden), \
                patch.object(media_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            with self.assertRaises(ValueError):
                media_nodes.HenjiccSuperLoader.execute(traversal)

    def test_external_api_submission_and_compact_mapping_with_primary_ports(self):
        from comfy_execution.graph import DynamicPrompt
        import execution
        import nodes as host_nodes

        Image.new("RGB", (16, 16), "green").save(self.root / "src.png")
        Image.new("L", (16, 16), 255).save(self.root / "m.png")
        state = {
            "version": 1,
            "profile": "general",
            "items": [{"id": "0", "path": "src.png"}],
            "prompt": ["hello"],
            "mask_path": "m.png",
            "invert_mask": False,
        }
        graph = {
            "1": {"class_type": "HenjiccSuperLoader", "inputs": {"media": json.dumps(state)}},
            "out": {
                "class_type": "HenjiccOutput",
                "inputs": {
                    "images": ["1", 5],
                    "mask": ["1", 6],
                    "output_mode": "edit_result",
                },
            },
        }
        request = {"prompt": copy.deepcopy(graph)}
        media.prepare_media_prompt(request)
        prepared_state = json.loads(request["prompt"]["1"]["inputs"]["media"])
        self.assertEqual(prepared_state["mask_path"], "m.png")
        self.assertEqual(prepared_state["invert_mask"], False)
        self.assertEqual(request["prompt"]["out"]["inputs"]["images"], ["1", 5])
        self.assertEqual(request["prompt"]["out"]["inputs"]["mask"], ["1", 6])

        with patch.dict(host_nodes.NODE_CLASS_MAPPINGS, {"HenjiccSuperLoader": media_nodes.HenjiccSuperLoader}), \
                patch.object(media_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            cache = execution.IsChangedCache("ps-api-test", DynamicPrompt(request["prompt"]), None)
            fp = asyncio.run(cache.get("1"))
            self.assertIsInstance(fp[0], str)

        # Compact UI mapping with primary_image / primary_mask translates to slots 5 & 6
        compact_state = {**state, "_output_names": ["media", "prompt", "primary_image", "primary_mask"]}
        compact_graph = {
            "1": {"class_type": "HenjiccSuperLoader", "inputs": {"media": json.dumps(compact_state)}},
            "2": {"inputs": {"img": ["1", 2], "msk": ["1", 3]}},
        }
        media.prepare_media_prompt({"prompt": compact_graph})
        self.assertEqual(compact_graph["2"]["inputs"]["img"], ["1", 5])
        self.assertEqual(compact_graph["2"]["inputs"]["msk"], ["1", 6])


class LayerInputNodeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_layer_input_schema_and_empty_optional_bypass(self):
        with patch.object(ps_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            schema = ps_nodes.HenjiccLayerInput.GET_SCHEMA()
            info = ps_nodes.HenjiccLayerInput.GET_NODE_INFO_V1()
            json.dumps(info)
            self.assertEqual(schema.node_id, "HenjiccLayerInput")
            self.assertEqual(schema.display_name, "PS Layer Input")
            self.assertEqual(schema.category, "Henjicc/PS")
            self.assertEqual(info["output"], ["IMAGE", "MASK", "BOOLEAN"])
            image_spec = info["input"]["optional"]["image"]
            self.assertEqual(image_spec[0], "COMBO")
            self.assertEqual(image_spec[1]["default"], "")
            self.assertTrue(image_spec[1]["image_upload"])
            self.assertIn("", image_spec[1]["options"])

            self.assertIs(ps_nodes.HenjiccLayerInput.validate_inputs(image="", required=False), True)
            self.assertEqual(ps_nodes.HenjiccLayerInput.fingerprint_inputs(role_name="ref", image="", required=False), "empty")

            out = ps_nodes.HenjiccLayerInput.execute(role_name="ref", image="", required=False).result
            self.assertEqual(out[0].shape, (1, 64, 64, 3))
            self.assertEqual(out[1].shape, (1, 64, 64))
            self.assertTrue(torch.equal(out[0], torch.zeros((1, 64, 64, 3), dtype=torch.float32)))
            self.assertTrue(torch.equal(out[1], torch.zeros((1, 64, 64), dtype=torch.float32)))
            self.assertFalse(out[2])

    def test_layer_input_required_empty_raises_bilingual_error(self):
        with patch.object(ps_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            with self.assertRaisesRegex(ValueError, "subject"):
                ps_nodes.HenjiccLayerInput.execute(role_name="subject", image="", required=True)

    def test_layer_input_loads_valid_image_subfolder_and_blocks_traversal(self):
        sub = self.root / "henjicc" / "ps"
        sub.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (30, 20), (0, 255, 0, 64)).save(sub / "layer.png")
        Image.new("RGB", (12, 10), (255, 255, 0)).save(self.root / "top.png")

        with patch.object(ps_nodes.folder_paths, "get_input_directory", return_value=str(self.root)):
            listed = ps_nodes.list_input_images()
            self.assertEqual(listed, ["", "top.png"])

            self.assertIs(ps_nodes.HenjiccLayerInput.validate_inputs(image="henjicc/ps/layer.png"), True)
            self.assertIs(ps_nodes.HenjiccLayerInput.validate_inputs(image="top.png [input]"), True)

            fp1 = ps_nodes.HenjiccLayerInput.fingerprint_inputs(role_name="fg", image="henjicc/ps/layer.png", required=True)
            self.assertEqual(len(fp1), 64)
            img, msk, has_img = ps_nodes.HenjiccLayerInput.execute(
                role_name="fg", image="henjicc/ps/layer.png", required=True
            ).result
            self.assertTrue(has_img)
            self.assertEqual(img.shape, (1, 20, 30, 3))
            self.assertEqual(msk.shape, (1, 20, 30))
            self.assertAlmostEqual(img[0, 0, 0, 1].item(), 1.0, places=5)
            self.assertAlmostEqual(msk[0, 0, 0].item(), 1.0 - 64 / 255, places=5)

            Image.new("RGBA", (30, 20), (0, 0, 255, 255)).save(sub / "layer.png")
            fp2 = ps_nodes.HenjiccLayerInput.fingerprint_inputs(role_name="fg", image="henjicc/ps/layer.png", required=True)
            self.assertNotEqual(fp1, fp2)

            for bad in ("../escape.png", "C:/abs.png", ".hidden.png", "top.png [output]", "missing.png", "bad.txt"):
                with self.subTest(bad=bad):
                    res = ps_nodes.HenjiccLayerInput.validate_inputs(image=bad)
                    self.assertIsInstance(res, str)
                    self.assertTrue(math.isnan(ps_nodes.HenjiccLayerInput.fingerprint_inputs(image=bad)))
                    with self.assertRaises(ValueError):
                        ps_nodes.HenjiccLayerInput.execute(image=bad)


class OutputNodeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.temp_dir = self.base / "temp"
        self.output_dir = self.base / "output"
        self.temp_dir.mkdir()
        self.output_dir.mkdir()

    def _patch_dirs(self):
        return (
            patch.object(ps_nodes.folder_paths, "get_temp_directory", return_value=str(self.temp_dir)),
            patch.object(ps_nodes.folder_paths, "get_output_directory", return_value=str(self.output_dir)),
        )

    def test_output_schema_dynamic_combo_and_host_validation(self):
        import execution
        import nodes as host_nodes

        schema = ps_nodes.HenjiccOutput.GET_SCHEMA()
        info = ps_nodes.HenjiccOutput.GET_NODE_INFO_V1()
        json.dumps(info)
        self.assertEqual(schema.node_id, "HenjiccOutput")
        self.assertEqual(schema.display_name, "PS Output")
        self.assertEqual(schema.category, "Henjicc/PS")
        self.assertTrue(schema.is_output_node)
        self.assertTrue(info["output_node"])

        mode_spec = info["input"]["required"]["output_mode"]
        self.assertEqual(mode_spec[0], "COMFY_DYNAMICCOMBO_V3")
        option_keys = [opt["key"] for opt in mode_spec[1]["options"]]
        self.assertEqual(tuple(option_keys), protocol.OUTPUT_ROLES)

        option_map = {opt["key"]: opt["inputs"]["required"] for opt in mode_spec[1]["options"]}
        self.assertEqual(set(option_map["edit_result"].keys()), {"post_process", "blend_mode", "opacity", "save_to_disk"})
        self.assertEqual(set(option_map["generated_layer"].keys()), {"blend_mode", "opacity", "save_to_disk"})
        self.assertEqual(set(option_map["rgba_cutout"].keys()), {"blend_mode", "opacity", "save_to_disk"})
        self.assertEqual(set(option_map["ps_mask"].keys()), {"invert_mask", "save_to_disk"})
        self.assertEqual(set(option_map["ps_selection"].keys()), {"invert_mask", "save_to_disk"})
        self.assertEqual(set(option_map["layer_stack"].keys()), {"blend_mode", "opacity", "save_to_disk"})

        # Verify ComfyUI host prompt validation + dynamic input reconstruction
        prompt = {
            "in": {"class_type": "HenjiccLayerInput", "inputs": {"role_name": "bg", "image": "", "required": False}},
            "out": {
                "class_type": "HenjiccOutput",
                "inputs": {
                    "images": ["in", 0],
                    "layer_name": "Edited",
                    "output_mode": "edit_result",
                    "output_mode.post_process": "align_and_blend",
                    "output_mode.blend_mode": "multiply",
                    "output_mode.opacity": 80,
                    "output_mode.save_to_disk": False,
                },
            },
        }
        with patch.dict(
            host_nodes.NODE_CLASS_MAPPINGS,
            {"HenjiccLayerInput": ps_nodes.HenjiccLayerInput, "HenjiccOutput": ps_nodes.HenjiccOutput},
        ):
            valid, errors, _ = asyncio.run(execution.validate_inputs("test-prompt", prompt, "out", {}))
            self.assertTrue(valid, f"Unexpected validation errors: {errors}")

            # Also verify V3 DynamicCombo reconstruction + EXECUTE_NORMALIZED through host executor
            from comfy_execution.graph import DynamicPrompt

            p1, p2 = self._patch_dirs()
            with p1, p2:
                fake_exec_list = types.SimpleNamespace(
                    get_cache=lambda src, dst: types.SimpleNamespace(
                        outputs=[[torch.zeros((1, 16, 16, 3), dtype=torch.float32)]]
                    )
                )
                input_data_all, _, v3_data = execution.get_input_data(
                    prompt["out"]["inputs"],
                    ps_nodes.HenjiccOutput,
                    "out",
                    fake_exec_list,
                    DynamicPrompt(prompt),
                    {"extra_pnginfo": {"workflow": {"id": "wf-1"}}},
                )
                results = asyncio.run(
                    execution._async_map_node_over_list(
                        "test-prompt",
                        "out",
                        ps_nodes.HenjiccOutput,
                        input_data_all,
                        ps_nodes.HenjiccOutput.FUNCTION,
                        v3_data=v3_data,
                    )
                )
                self.assertEqual(len(results), 1)
                entry = results[0].ui["henjicc_outputs"][0]
                self.assertEqual(entry["role"], "edit_result")
                self.assertEqual(entry["postProcess"], "align_and_blend")
                self.assertEqual(entry["blendMode"], "multiply")
                self.assertEqual(entry["opacity"], 80)
                self.assertEqual(entry["layerName"], "Edited")
                self.assertEqual(entry["type"], "temp")
                saved_file = self.temp_dir / entry["filename"]
                with Image.open(saved_file) as saved_img:
                    self.assertIn("prompt", saved_img.info)
                    self.assertIn("workflow", saved_img.info)

    def test_edit_result_temp_and_output_writes_and_ui_payload(self):
        img = torch.zeros((1, 20, 32, 3), dtype=torch.float32)
        img[:, :, :, 0] = 1.0  # pure red
        p1, p2 = self._patch_dirs()
        with p1, p2:
            res_temp = ps_nodes.HenjiccOutput.execute(
                output_mode={
                    "output_mode": "edit_result",
                    "post_process": "pixel_exact",
                    "blend_mode": "overlay",
                    "opacity": 75,
                    "save_to_disk": False,
                },
                images=img,
                layer_name="Retouch",
            )
            self.assertIn("images", res_temp.ui)
            self.assertIn("henjicc_outputs", res_temp.ui)
            self.assertEqual(len(res_temp.ui["images"]), 1)
            ui_img = res_temp.ui["images"][0]
            self.assertEqual(ui_img["type"], "temp")
            self.assertTrue(ui_img["filename"].startswith("henjicc_ps_out_"))
            saved_path = self.temp_dir / ui_img["subfolder"] / ui_img["filename"]
            self.assertTrue(saved_path.is_file())
            with Image.open(saved_path) as loaded:
                self.assertEqual(loaded.mode, "RGB")
                self.assertEqual(loaded.size, (32, 20))
                self.assertEqual(loaded.getpixel((0, 0)), (255, 0, 0))

            entry = res_temp.ui["henjicc_outputs"][0]
            self.assertEqual(
                entry,
                {
                    "filename": ui_img["filename"],
                    "subfolder": ui_img["subfolder"],
                    "type": "temp",
                    "role": "edit_result",
                    "layerName": "Retouch",
                    "blendMode": "overlay",
                    "opacity": 75,
                    "postProcess": "pixel_exact",
                    "width": 32,
                    "height": 20,
                    "index": 0,
                },
            )

            # save_to_disk=True writes to output directory
            res_out = ps_nodes.HenjiccOutput.execute(
                output_mode={
                    "output_mode": "generated_layer",
                    "blend_mode": "normal",
                    "opacity": 100,
                    "save_to_disk": True,
                },
                images=img,
                layer_name="Gen",
            )
            out_entry = res_out.ui["henjicc_outputs"][0]
            self.assertEqual(out_entry["type"], "output")
            self.assertIsNone(out_entry["postProcess"])
            self.assertTrue((self.output_dir / out_entry["subfolder"] / out_entry["filename"]).is_file())

    def test_rgba_cutout_composites_mask_as_alpha_white_opaque(self):
        rgb = torch.full((1, 16, 24, 3), 0.5, dtype=torch.float32)
        mask = torch.zeros((1, 8, 12), dtype=torch.float32)
        mask[:, :, :6] = 1.0  # left half opaque (white), right half transparent (black)

        p1, p2 = self._patch_dirs()
        with p1, p2:
            res = ps_nodes.HenjiccOutput.execute(
                output_mode={
                    "output_mode": "rgba_cutout",
                    "blend_mode": "normal",
                    "opacity": 100,
                    "save_to_disk": False,
                },
                images=rgb,
                mask=mask,
                layer_name="Cutout",
            )
            entry = res.ui["henjicc_outputs"][0]
            self.assertEqual(entry["role"], "rgba_cutout")
            self.assertIsNone(entry["postProcess"])
            saved = self.temp_dir / entry["subfolder"] / entry["filename"]
            with Image.open(saved) as loaded:
                self.assertEqual(loaded.mode, "RGBA")
                self.assertEqual(loaded.size, (24, 16))
                self.assertGreaterEqual(loaded.getpixel((2, 8))[3], 250)
                self.assertLessEqual(loaded.getpixel((22, 8))[3], 5)

            # 4-channel RGBA input without external mask preserves existing alpha
            rgba = torch.cat((rgb, torch.full((1, 16, 24, 1), 0.25, dtype=torch.float32)), dim=-1)
            res4 = ps_nodes.HenjiccOutput.execute(
                output_mode={"output_mode": "rgba_cutout", "save_to_disk": False},
                images=rgba,
            )
            saved4 = self.temp_dir / res4.ui["henjicc_outputs"][0]["filename"]
            with Image.open(saved4) as loaded4:
                self.assertEqual(loaded4.mode, "RGBA")
                self.assertIn(loaded4.getpixel((0, 0))[3], (63, 64))

    def test_ps_mask_and_ps_selection_support_mask_invert_and_luminance_fallback(self):
        msk = torch.zeros((1, 12, 16), dtype=torch.float32)
        msk[:, :6, :] = 1.0

        p1, p2 = self._patch_dirs()
        with p1, p2:
            res_mask = ps_nodes.HenjiccOutput.execute(
                output_mode={"output_mode": "ps_mask", "invert_mask": True, "save_to_disk": False},
                mask=msk,
                layer_name="AlphaMask",
            )
            e = res_mask.ui["henjicc_outputs"][0]
            self.assertEqual(e["role"], "ps_mask")
            self.assertIsNone(e["blendMode"])
            self.assertIsNone(e["opacity"])
            self.assertIsNone(e["postProcess"])
            with Image.open(self.temp_dir / e["filename"]) as loaded:
                self.assertEqual(loaded.mode, "L")
                self.assertEqual(loaded.getpixel((0, 0)), 0)
                self.assertEqual(loaded.getpixel((0, 11)), 255)

            # ps_selection with image luminance fallback
            rgb = torch.ones((1, 10, 10, 3), dtype=torch.float32)
            res_sel = ps_nodes.HenjiccOutput.execute(
                output_mode={"output_mode": "ps_selection", "invert_mask": False, "save_to_disk": True},
                images=rgb,
            )
            e2 = res_sel.ui["henjicc_outputs"][0]
            self.assertEqual(e2["role"], "ps_selection")
            self.assertEqual(e2["type"], "output")
            with Image.open(self.output_dir / e2["filename"]) as loaded2:
                self.assertEqual(loaded2.mode, "L")
                self.assertEqual(loaded2.getpixel((0, 0)), 255)

    def test_layer_stack_writes_multiple_unique_files_without_overwriting(self):
        batch = torch.stack([
            torch.full((14, 18, 3), 0.1),
            torch.full((14, 18, 3), 0.5),
            torch.full((14, 18, 3), 0.9),
        ])
        p1, p2 = self._patch_dirs()
        with p1, p2:
            res1 = ps_nodes.HenjiccOutput.execute(
                output_mode={
                    "output_mode": "layer_stack",
                    "blend_mode": "screen",
                    "opacity": 90,
                    "save_to_disk": False,
                },
                images=batch,
                layer_name="Stack",
            )
            res2 = ps_nodes.HenjiccOutput.execute(
                output_mode={
                    "output_mode": "layer_stack",
                    "blend_mode": "screen",
                    "opacity": 90,
                    "save_to_disk": False,
                },
                images=batch,
                layer_name="Stack",
            )
            entries1 = res1.ui["henjicc_outputs"]
            entries2 = res2.ui["henjicc_outputs"]
            self.assertEqual(len(entries1), 3)
            self.assertEqual(len(res1.ui["images"]), 3)
            self.assertEqual([e["index"] for e in entries1], [0, 1, 2])
            all_files = {e["filename"] for e in entries1 + entries2}
            self.assertEqual(len(all_files), 6)
            for name in all_files:
                self.assertTrue((self.temp_dir / name).is_file())

    def test_output_validation_errors(self):
        img = torch.zeros((1, 8, 8, 3), dtype=torch.float32)
        p1, p2 = self._patch_dirs()
        with p1, p2:
            with self.assertRaises(ValueError):
                ps_nodes.HenjiccOutput.execute(output_mode={"output_mode": "edit_result"}, images=None)
            with self.assertRaises(ValueError):
                ps_nodes.HenjiccOutput.execute(output_mode={"output_mode": "ps_mask"}, images=None, mask=None)
            with self.assertRaises(ValueError):
                ps_nodes.HenjiccOutput.execute(output_mode={"output_mode": "unknown_role"}, images=img)
            with self.assertRaises(ValueError):
                ps_nodes.HenjiccOutput.execute(
                    output_mode={"output_mode": "edit_result", "opacity": 101}, images=img
                )
            with self.assertRaises(ValueError):
                ps_nodes.HenjiccOutput.execute(
                    output_mode={"output_mode": "edit_result", "blend_mode": "bogus"}, images=img
                )

    def test_locales_are_valid_json_and_contain_ps_entries(self):
        for lang in ("zh", "en"):
            node_defs = json.loads((ROOT_DIR / "locales" / lang / "nodeDefs.json").read_text(encoding="utf-8"))
            main_locale = json.loads((ROOT_DIR / "locales" / lang / "main.json").read_text(encoding="utf-8"))
            self.assertIn("5", node_defs["HenjiccSuperLoader"]["outputs"])
            self.assertIn("6", node_defs["HenjiccSuperLoader"]["outputs"])
            self.assertIn("7", node_defs["HenjiccSuperLoader"]["outputs"])
            self.assertIn("HenjiccLayerInput", node_defs)
            self.assertIn("HenjiccOutput", node_defs)
            self.assertIn("HenjiccPixelSnapback", node_defs)
            self.assertIn("HenjiccMinMegapixelResize", node_defs)
            self.assertIn("HenjiccMaskOverlay", node_defs)
            self.assertIn("PS", main_locale["nodeCategories"])


class WorkflowHelperNodesTests(unittest.TestCase):
    def test_pixel_snapback_auto_diff_and_mask_only(self):
        img_nodes = importlib.import_module(f"{PACKAGE_NAME}.image.image_nodes")
        ref = torch.full((1, 32, 32, 3), 0.2, dtype=torch.float32)
        edited = ref.clone()
        # Minor VAE drift everywhere (+0.02) below threshold=0.08, major edit on right half (+0.7)
        edited += 0.02
        edited[:, :, 16:, :] = 0.9

        out_img, diff_mask = img_nodes.HenjiccPixelSnapback.execute(
            edited=edited, reference=ref, threshold=0.08, feather_px=0, mode="auto_diff", enabled=True,
        ).result
        # Left half snaps back exactly to ref (0.2); right half keeps edit (0.9)
        self.assertAlmostEqual(out_img[0, 16, 4, 0].item(), 0.2, places=4)
        self.assertAlmostEqual(out_img[0, 16, 24, 0].item(), 0.9, places=4)
        self.assertAlmostEqual(diff_mask[0, 16, 4].item(), 0.0, places=4)
        self.assertAlmostEqual(diff_mask[0, 16, 24].item(), 1.0, places=4)

        # Disabled bypass returns edited unchanged
        bypass_img, _ = img_nodes.HenjiccPixelSnapback.execute(
            edited=edited, reference=ref, enabled=False,
        ).result
        torch.testing.assert_close(bypass_img, edited)

        # Mask-only mode strictly respects mask
        mask = torch.zeros((1, 32, 32), dtype=torch.float32)
        mask[:, :16, :] = 1.0
        masked_img, _ = img_nodes.HenjiccPixelSnapback.execute(
            edited=edited, reference=ref, mask=mask, feather_px=0, mode="mask_only", enabled=True,
        ).result
        self.assertAlmostEqual(masked_img[0, 4, 4, 0].item(), 0.22, places=4)
        self.assertAlmostEqual(masked_img[0, 24, 24, 0].item(), 0.2, places=4)

    def test_min_megapixel_resize_floor_ceiling_and_noop(self):
        img_nodes = importlib.import_module(f"{PACKAGE_NAME}.image.image_nodes")
        # 512x512 (~0.26 MP) upscaled to >= 1.0 MP aligned to 32
        small = torch.zeros((1, 512, 512, 3), dtype=torch.float32)
        up_img, w, h, resized = img_nodes.HenjiccMinMegapixelResize.execute(
            image=small, min_megapixels=1.0, max_megapixels=2.2, alignment="32",
        ).result
        self.assertTrue(resized)
        self.assertEqual((w, h), (1024, 1024))
        self.assertEqual(up_img.shape, (1, 1024, 1024, 3))

        # 1024x1024 already in [1.0, 2.2] and aligned to 32 -> no-op
        mid = torch.zeros((1, 1024, 1024, 3), dtype=torch.float32)
        same_img, w2, h2, resized2 = img_nodes.HenjiccMinMegapixelResize.execute(
            image=mid, min_megapixels=1.0, max_megapixels=2.2, alignment="32",
        ).result
        self.assertFalse(resized2)
        self.assertEqual((w2, h2), (1024, 1024))
        self.assertIs(same_img, mid)

        with self.assertRaises(ValueError):
            img_nodes.HenjiccMinMegapixelResize.execute(image=mid, min_megapixels=3.0, max_megapixels=1.0)

    def test_mask_overlay_green_tint_and_validation(self):
        img_nodes = importlib.import_module(f"{PACKAGE_NAME}.image.image_nodes")
        base = torch.zeros((1, 16, 16, 3), dtype=torch.float32)
        mask = torch.zeros((1, 16, 16), dtype=torch.float32)
        mask[:, :, 8:] = 1.0
        out = img_nodes.HenjiccMaskOverlay.execute(
            image=base, mask=mask, color="#00FF00", opacity=0.4, invert_mask=False, enabled=True,
        ).result[0]
        self.assertAlmostEqual(out[0, 8, 2, 1].item(), 0.0, places=4)
        self.assertAlmostEqual(out[0, 8, 12, 1].item(), 0.4, places=4)
        self.assertAlmostEqual(out[0, 8, 12, 0].item(), 0.0, places=4)

        with self.assertRaises(ValueError):
            img_nodes.HenjiccMaskOverlay.execute(image=base, mask=mask, color="green")


if __name__ == "__main__":
    unittest.main()
