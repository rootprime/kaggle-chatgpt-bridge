---
title: 10Eros Direct Browser
emoji: 🎬
colorFrom: blue
colorTo: purple
sdk: static
---

# 10Eros Direct Browser

This Static Space is a lightweight launcher for the public Hugging Face Space `rdata92/LTX-2.3-10Eros`.

It embeds the upstream Space so the browser talks directly to Hugging Face. It does not run a server-side proxy, mint or forward identity tokens, store credentials, or bypass ZeroGPU quotas.

## Deploy

Copy `README.md` and `index.html` from this folder into the root of the existing Static Space repository.

## Important

- The upstream Space must be public and embeddable.
- If the embedded app is blocked by browser framing policy, use the **Open 10Eros directly** link.
- The user's normal Hugging Face visitor identity and anonymous quota rules still apply.
- This is a browser-side access route, not additional GPU capacity.
