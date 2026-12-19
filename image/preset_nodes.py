"""V3 presets, sizing, and their bounded same-origin live preview."""

from comfy_api.latest import io

from .generation_presets import PRESETS, resolution
from .vram_budget import estimate_prompt_vram_budget

GenerationPreset = io.Custom("HENJICC_PRESET")


def _apply_vram_auto(settings, *, prompt=None, model_refs=None, hints=None):
    budget = estimate_prompt_vram_budget(
        prompt=prompt,
        model_refs=model_refs,
        hints=hints,
        hard_max_mp=settings.get("megapixels"),
    )
    updated = dict(settings)
    base_mp = updated.get("megapixels", 4.2)
    if isinstance(base_mp, (int, float)) and not isinstance(base_mp, bool):
        updated["megapixels"] = min(float(base_mp), float(budget["safeMegapixels"]))
    else:
        updated["megapixels"] = float(budget["safeMegapixels"])
    updated["max_side_override"] = int(budget["maxSide"])
    return updated, budget


class HenjiccResolutionBoard(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="HenjiccResolutionBoard", display_name="Resolution Board", category="Henjicc/Image",
                         hidden=[io.Hidden.prompt],
                         inputs=[io.Combo.Input("mode", options=["preset", "custom", "reference"], default="preset"),
                                 io.Combo.Input("profile", options=["qwen21", "general"], default="qwen21"),
                                 io.Int.Input("width", default=2048, min=8, max=8192, step=8),
                                 io.Int.Input("height", default=2048, min=8, max=8192, step=8),
                                 io.Float.Input("megapixels", default=4.2, min=.001, max=64, step=.1),
                                 io.Boolean.Input("fit", default=True),
                                 GenerationPreset.Input("preset", optional=True, display_name="Preset size"), io.Image.Input("image", optional=True),
                                 io.Combo.Input("alignment", options=["auto", "2", "8", "16", "32"], default="auto", optional=True),
                                 io.Boolean.Input("vram_auto", default=False, optional=True),
                                 io.Float.Input("min_megapixels", default=0.0, min=0.0, max=16.0, step=0.1, optional=True)],
                         outputs=[io.Int.Output("width"), io.Int.Output("height")])

    @classmethod
    def execute(cls, image=None, vram_auto=False, min_megapixels=0.0, **settings):
        if image is not None:
            if len(image.shape) != 4 or min(image.shape[:3]) < 1 or image.shape[-1] not in (3, 4):
                raise ValueError("参考图片尺寸无效 / Invalid reference image shape")
            settings["image_size"] = [int(image.shape[2]), int(image.shape[1])]
        if isinstance(min_megapixels, (int, float)) and not isinstance(min_megapixels, bool) and min_megapixels > 0:
            settings["min_megapixels"] = float(min_megapixels)
        budget = None
        if vram_auto:
            settings, budget = _apply_vram_auto(
                settings,
                prompt=getattr(cls.hidden, "prompt", None),
            )
        result = resolution(**settings)
        if budget is not None:
            result["vram_budget"] = budget
        return io.NodeOutput(result["width"], result["height"], ui={"resolution": [result]})


def register_preset_routes():
    from aiohttp import web
    from server import PromptServer
    from ..library.image_library import check_request

    @PromptServer.instance.routes.get("/henjicc/presets")
    async def presets(request):
        check_request(request)
        return web.json_response(PRESETS)

    @PromptServer.instance.routes.post("/henjicc/resolution/preview")
    async def preview(request):
        check_request(request)
        try:
            data = await request.clone(client_max_size=32768).json()
            if not isinstance(data, dict):
                raise ValueError("请求必须是对象 / Request must be an object")
            vram_auto = bool(data.pop("vram_auto", False))
            model_refs = data.pop("model_refs", None)
            vram_hints = data.pop("vram_hints", None)
            budget = None
            if vram_auto:
                data, budget = _apply_vram_auto(
                    data,
                    model_refs=model_refs if isinstance(model_refs, list) else None,
                    hints=vram_hints if isinstance(vram_hints, dict) else None,
                )
            result = resolution(**data)
            if budget is not None:
                result["vram_budget"] = budget
            return web.json_response(result)
        except (ValueError, TypeError) as error:
            return web.json_response({"error": str(error)}, status=400)
