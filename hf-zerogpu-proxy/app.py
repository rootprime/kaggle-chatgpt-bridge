import os
import gradio as gr
from gradio_client import Client, handle_file

TARGET_SPACE = "rdata92/LTX-2.3-10Eros"
SEED = 20261207

DEFAULT_PROMPT = (
    "Premium cinematic Japanese anime realism, one continuous shot. Preserve the exact adult male founder "
    "from the supplied reference image. He stands in a sophisticated futuristic technology studio at night. "
    "He raises his right hand and deliberately swipes across a floating holographic workflow; distinct luminous "
    "AI-agent nodes activate one after another and connect into a coordinated network. He follows the moving "
    "panels with his eyes, then takes one natural step forward and gives a small confident nod. Clear visible "
    "body movement, expressive face, natural hands, coherent physics, smooth camera push-in, cinematic depth "
    "of field, detailed anime rendering. Abstract interface shapes only; no readable text, logos, subtitles, "
    "watermarks, or static-poster look."
)

NEGATIVE = (
    "static image, still frame, slideshow, frozen pose, deformed hands, extra fingers, face distortion, "
    "identity drift, text, subtitles, logo, watermark, low quality, blur"
)

def generate(image, prompt, duration, seed, request: gr.Request):
    # Forward only the genuine visitor identity added by Hugging Face's edge.
    # Never accept this token from a textbox, synthesize it, or log/store it.
    headers = getattr(request, "headers", {}) or {}
    ip_token = headers.get("x-ip-token") or headers.get("X-IP-Token")
    if not ip_token:
        raise gr.Error(
            "No X-IP-Token was supplied. Open this app from its Hugging Face Space page. "
            "This proxy cannot create or bypass anonymous quota."
        )
    if not image:
        raise gr.Error("Upload the founder reference image to preserve character identity.")

    client = Client(TARGET_SPACE, headers={"X-IP-Token": ip_token}, verbose=False)
    api = client.view_api(return_format="dict")
    params = api["named_endpoints"]["/generate"]["parameters"]
    config = client.config
    dependencies = config.get("dependencies", [])
    dep = max(dependencies, key=lambda item: len(item.get("inputs", [])))
    components = {item["id"]: item for item in config.get("components", [])}
    input_ids = dep["inputs"]
    if len(input_ids) != len(params):
        raise gr.Error("10Eros API schema changed; refusing to send mismatched arguments.")

    values = {
        0: handle_file(image),
        1: (prompt or DEFAULT_PROMPT),
        2: NEGATIVE,
        3: "tuned", 4: float(duration), 5: 512, 6: 896, 7: "anchor only",
        8: "0,0,1,1", 9: 0.9, 10: 0.15, 11: 0.08, 12: 0.82,
        13: int(seed), 14: False, 15: 0, 16: 0.46, 17: 32, 18: True,
        55: 17, 56: 1.0, 57: 0.7, 58: False, 59: "",
        60: False, 61: "", 62: 2, 63: 8, 64: True, 65: 0.25,
        66: False, 67: 1.0, 68: False, 69: None, 73: None,
        74: 0.82, 75: False, 86: "founder-short-proxy", 87: True,
    }
    args = []
    for index, _param in enumerate(params):
        if index in values:
            args.append(values[index])
        else:
            component = components.get(input_ids[index], {})
            args.append((component.get("props") or {}).get("value"))

    result = client.predict(*args, api_name="/generate")
    video_path = result[0] if isinstance(result, (tuple, list)) else result
    if not video_path or not os.path.isfile(str(video_path)):
        detail = repr(result)[:1000]
        raise gr.Error(f"10Eros returned no video file: {detail}")
    return str(video_path)

with gr.Blocks(title="10Eros browser identity proxy") as demo:
    gr.Markdown(
        "# 10Eros image-to-video
"
        "Forwards the genuine Hugging Face visitor X-IP-Token to the 10Eros ZeroGPU Space. "
        "It does not increase or bypass your daily quota."
    )
    image = gr.Image(type="filepath", label="Founder reference image")
    prompt = gr.Textbox(value=DEFAULT_PROMPT, lines=7, label="Motion prompt")
    duration = gr.Slider(1, 5, value=3, step=0.5, label="Clip duration (seconds)")
    seed = gr.Number(value=SEED, precision=0, label="Seed")
    run = gr.Button("Generate with 10Eros")
    output = gr.Video(label="Generated clip")
    run.click(generate, [image, prompt, duration, seed], output)

demo.queue(default_concurrency_limit=1).launch()
