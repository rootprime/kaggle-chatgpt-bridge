---
title: Legitimate ZeroGPU Identity Proxy
emoji: 🔁
colorFrom: blue
colorTo: purple
sdk: gradio
sdk_version: 5.49.1
app_file: app.py
python_version: "3.10"
---

# Legitimate ZeroGPU identity-forwarding proxy

Deploy this folder as a Hugging Face Gradio Space. It reads the incoming X-IP-Token header and forwards the exact value to the upstream Lightricks/LTX-2-3 Space.

- No HF access token is embedded or required by this code.
- The header is never logged, stored, fabricated, or accepted from user input.
- If Hugging Face does not supply the header, generation is rejected safely.
- This does not bypass quota or increase an anonymous user's allowance.
- Requests are serialized to avoid concurrent upstream calls.

Set the Space variable TARGET_SPACE only if changing the upstream Space.
