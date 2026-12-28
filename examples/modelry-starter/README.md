# Try one Modelry request and check its cost

Start with a read-only catalog check. The separate chat example can spend credit.
These examples are maintained by Modelry, the operator of [tokenaimodels.com](https://tokenaimodels.com/). They can be used without sending a real prompt. Review [terms and eligibility](https://tokenaimodels.com/legal/terms) before signing up.

- **No account needed** — open [Cost-planner.html](Cost-planner.html) in a modern browser. It runs offline, accepts numbers only and compares three public IDs. You can select English or 简体中文.
- **No Postman needed** — open the [public catalog](https://api.tokenaimodels.com/v1/models). Check the available IDs, model limits and current prices.
- **Already have a client?** The OpenAI-compatible chat base URL is `https://api.tokenaimodels.com/v1`. Use a Modelry key on a trusted server. Only use documented routes. See [quickstart](https://tokenaimodels.com/docs/quickstart?utm_source=modelry_starter&utm_medium=example&utm_campaign=first_call) and [OpenAPI](https://tokenaimodels.com/openapi.json).
- **Languages** — read [the short guide](Quickstart.md) in English, Japanese, German, French, Brazilian Portuguese or simplified Chinese.

## First run in the Postman desktop app

1. Import only [01-Catalog.postman_collection.json](01-Catalog.postman_collection.json). Open request **01** and select **Send**. This public GET has no key and runs no inference. The response has a `data` list. Look for `deepseek-chat-lite`. A catalog listing does not guarantee capacity or available funds.
2. If you choose to continue, [create an account](https://tokenaimodels.com/signup?utm_source=modelry_starter&utm_medium=example&utm_campaign=first_call) and verify your email. Open [API keys](https://tokenaimodels.com/dashboard/keys), select the intended model and set an appropriate spending limit. Save your new key when it is displayed. Do not include a key in a collection, shared variable, chat, screenshot or source file.
3. In Postman, open **Vault** and create a **local** secret called `modelry-key` with that value. Restrict its allowed domains to `api.tokenaimodels.com`. Check [Postman Local Vault](https://learning.postman.com/docs/use/postman-vault/manage-vault-secrets) and [direct references](https://learning.postman.com/docs/use/postman-vault/use-vault-secrets) if you need help. Leave the request's `{{vault:modelry-key}}` reference intact. Stop if the reference is unresolved.
4. Send request **02** in the first collection. This GET adds a bearer header to check the catalog for your key. If Chat Lite is absent, check model scope or opt-ins before continuing. The two GETs do not run inference.
5. **Optional, uses account credit.** Check [current prices](https://tokenaimodels.com/pricing?utm_source=modelry_starter&utm_medium=example&utm_campaign=first_call) first. Import [02-Optional-Uses-Credit.postman_collection.json](02-Optional-Uses-Credit.postman_collection.json) only if you agree to the charge. Select request **03** and click **Send once**. This always uses `deepseek-chat-lite`, even if you picked another model in the offline calculator. It sends only a synthetic prompt, with `stream: false` and `max_tokens: 32`. The limit applies to output and can include reasoning. Do not use a collection runner, scheduled monitor or automatic retries.
6. Look at `choices[0].message.content`, `finish_reason` and `usage`, then [check actual usage](https://tokenaimodels.com/dashboard/usage). A short cap can truncate an answer. A reservation can be higher than the final charge. A timeout or interrupted response can still be billed. Check your account before trying again.

## Plan the next batch

The calculator uses the public 27 Dec 2026 rate snapshot. It never reads your account. It assumes identical token counts across requests and models. Your actual output may differ. Enter the total prompt count, the portion already cached, and billed output including any reasoning tokens. Avoid double counting cache hits. Choose how many calls fall in the two weekday peak windows, 01:00–04:00 and 06:00–10:00 UTC, with each end time excluded.

For example, 1,000 calls to `deepseek-chat` with 1,000 input tokens, 800 of them cached, and 200 billed output tokens each cost an estimated **$0.345000** at the snapshot's off-peak rates. Each request costs 344.8 millionths of a dollar before rounding. Round up once per request to 345, then multiply by 1,000. [Check this example at current rates](https://tokenaimodels.com/deepseek-api-cost-calculator?utm_source=modelry_starter&utm_medium=example&utm_campaign=first_call#calc-model=deepseek-chat&input=1000&cached=800&output=200&calls=1000&peakCalls=0). See [sample-costs.json](sample-costs.json) for 12 synthetic examples. No comparison of answer quality is implied.

When existing credit is sufficient, no top-up is needed. If you decide to add credit, review [top-up options, reservations and applicable taxes](https://tokenaimodels.com/deepseek-api-top-up?utm_source=modelry_starter&utm_medium=example&utm_campaign=first_call) first. Do not share your key or send funds to anyone offering to verify it.

## If the result is unexpected

| Signal | Next step |
| --- | --- |
| 400 or 413 | Check the JSON, documented limits, body size and selected model. |
| 401 | Verify that the local secret resolves and the key is active. Do not post the header. |
| 402 | Check available balance, reservations and key limit separately. Adding funds does not increase the key limit. |
| 403 or 451 | Check account, model and region eligibility. Stop if service is unavailable. |
| 429 | Reduce parallel calls and check the response for retry guidance. |
| 5xx, timeout, interrupted output | Check usage and service status before resending. Duplicate requests may incur duplicate charges. |

This kit has no embedded credentials, Postman automation scripts or environment files. It has no background network activity. Selecting an external link opens a site. A few links include a fixed source label for the starter kit. The price comparison URL uses a fragment for the model ID and counts. Do not share sensitive workload sizes. Never paste private messages into a test.
