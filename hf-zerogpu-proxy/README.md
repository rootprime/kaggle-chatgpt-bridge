---
title: 10Eros Browser Identity Proxy
emoji: 🔁
colorFrom: blue
colorTo: purple
sdk: gradio
sdk_version: 5.49.1
app_file: app.py
python_version: "3.10"
---

# 10Eros browser identity proxy

This Gradio app forwards the genuine `X-IP-Token` supplied by Hugging Face's edge to the public ZeroGPU Space `rdata92/LTX-2.3-10Eros`, then calls its `/generate` endpoint.

## Deployment

Deploy the contents of this folder as a **Gradio Space** with ZeroGPU hardware (`zero-a10g`) once the Hugging Face account is eligible. Add `requirements.txt` alongside `app.py`.

## Security and quota

- No Hugging Face access token is embedded or required.
- The visitor token is read only from the incoming request header.
- The token is forwarded to the upstream Space; it is never logged, stored, fabricated, or accepted from a UI field.
- Missing visitor identity is rejected.
- This is identity forwarding, not quota bypass. It does not increase the visitor's daily ZeroGPU allowance.
- Requests are serialized to avoid concurrent upstream calls.

The upstream API schema is read at runtime; if the endpoint input count changes, the app fails closed rather than sending mismatched inputs.
