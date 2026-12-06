import os
import gradio as gr
from gradio_client import Client, handle_file

TARGET_SPACE = os.getenv("TARGET_SPACE", "Lightricks/LTX-2-3")

def generate(image, prompt, duration, seed, request: gr.Request):
    # Forward only the genuine header supplied by Hugging Face's edge.
    # Never synthesize, persist, log, or accept this value from user input.
    ip_token = request.headers.get("x-ip-token")
    if not ip_token:
        raise gr.Error("Missing X-IP-Token. Open this app through its Hugging Face Space URL. No anonymous quota can be created here.")
    client = Client(TARGET_SPACE, headers={"x-ip-token": ip_token}, verbose=False)
    result = client.predict(
        handle_file(image) if image else None,
        prompt, float(duration), False, int(seed), False, 768, 512,
        api_name="/generate_video",
    )
    video_path = result[0] if isinstance(result, (tuple, list)) else result
    if not video_path or not os.path.isfile(str(video_path)):
        raise gr.Error("The upstream Space returned no video file.")
    return str(video_path)

with gr.Blocks(title="Legitimate ZeroGPU identity proxy") as demo:
    gr.Markdown("# ZeroGPU identity-forwarding proxy\nForwards the visitor's genuine X-IP-Token to Lightricks/LTX-2-3. It does not bypass or increase quota.")
    image = gr.Image(type="filepath", label="Starting frame (optional)")
    prompt = gr.Textbox(lines=4, label="Motion prompt")
    duration = gr.Slider(1, 5, value=3, step=0.5, label="Duration (seconds)")
    seed = gr.Number(value=20261206, precision=0, label="Seed")
    button = gr.Button("Generate")
    output = gr.Video(label="Generated video")
    button.click(generate, [image, prompt, duration, seed], output)

demo.queue(default_concurrency_limit=1).launch()
