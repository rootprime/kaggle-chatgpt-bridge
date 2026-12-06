# Kaggle Secrets required by the Wan 2.2 pipeline

The six-shot engine uses Kaggle Secrets for private checkpoint Dataset versioning and optional push alerts. Add secrets directly in Kaggle; never paste their values into chat, source files, GitHub issues, or commits.

## Required for durable shot checkpoints

In the Kaggle notebook editor:

1. Open **Add-ons → Secrets**.
2. Add a secret named `KAGGLE_USERNAME` containing your Kaggle username.
3. Add a secret named `KAGGLE_KEY` containing the API key from your Kaggle account settings.
4. Enable notebook access for both secrets.
5. Save the notebook settings.

The runtime reads these values through Kaggle's `UserSecretsClient`, writes a permission-restricted local Kaggle CLI config, and uses it to create/update the private Dataset `hrootwe/wan22-six-shot-checkpoints`.

If either required secret is missing, the pipeline records a failure and does not start video generation. It never falls back to unverified local-only checkpointing.

## Optional push notifications

Add a secret named `WATCHDOG_WEBHOOK_URL` containing a webhook endpoint you control. The watchdog sends JSON POST events for phase-budget alerts, suspected generation stalls, and resumed activity.

Without this secret, events are written to the Kaggle log only. That is not a phone push notification, and the pipeline must not claim otherwise.

## Security

- Never commit `kaggle.json` or API keys.
- Do not expose webhook URLs in public logs or issues.
- Keep both Datasets private. The model cache is private by default; the checkpoint Dataset is created without Kaggle's `--public` option.
- Rotate an API key in Kaggle account settings if it is exposed.
