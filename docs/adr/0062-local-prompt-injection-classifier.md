# 62. Local prompt-injection classifier

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0033](0033-eval-gated-prompt-activation.md)

## Context

The input guard in `engine/ai/guardrails/` combines rules with an LLM guard model. The owner brief asks for a dedicated prompt-injection classifier in front of it. It has to run on every untrusted text (queries, edits, instructions, documents, web results, skills, memories, MCP inputs), so it must be cheap, local, multilingual (Hindi and Hinglish users) and deterministic enough to gate.

Llama Prompt Guard 2 (https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M and https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-22M, model card copy https://github.com/meta-llama/PurpleLlama/blob/main/Llama-Prompt-Guard-2/86M/MODEL_CARD.md, all verified 2026-11-05):

|                                                           | 86M                                        | 22M                                            |
| --------------------------------------------------------- | ------------------------------------------ | ---------------------------------------------- |
| Base                                                      | mDeBERTa-v3-base, multilingual             | DeBERTa-v3-xsmall, no multilingual pretraining |
| AUC English / Recall at 1% FPR English / AUC multilingual | .998 / 97.5% / .995                        | .995 / 88.7% / .942                            |
| Safetensors size                                          | 1,115,268,200 B                            | 283,347,432 B                                  |
| HF revision                                               | `a8ded8e697ce7c355e395a0df51f94adb4a2fd27` | `11614a155199674a0a95e6602d6ab0417b790ed0`     |

- Binary labels `BENIGN` / `MALICIOUS`; scope is explicit attempts to override prior instructions, not harmfulness. 512-token context; "For longer inputs, split prompts into segments and scan them in parallel".
- Meta's code (https://github.com/meta-llama/llama-cookbook/blob/main/getting-started/responsible_ai/prompt_guard/inference.py and LlamaFirewall `prompt_guard_scanner.py`, verified 2026-11-05) scores `softmax(logits)[..., 1]`, takes the max over chunks, preprocesses whitespace, and LlamaFirewall blocks at `score >= 0.9`. The model card states no threshold.
- **No official ONNX export exists.** The most used third-party export (`gravitee-io/Llama-Prompt-Guard-2-86M-onnx`) reports for its quantized 86M an AUC of 0.7452 against 0.9519 for fp32 and recall 0.8018 against 0.9625 on `jackhhao/jailbreak-classification`; its README applies a sigmoid, which is wrong for this head.
- Licence: Llama 4 Community License (HF `license_name: llama4`), gated with manual approval. Distribution requires a copy of the agreement, a "Built with Llama" notice, the NOTICE text "Llama 4 is licensed under the Llama 4 Community License, Copyright © Meta Platforms, Inc. All Rights Reserved." and compliance with the Acceptable Use Policy (https://www.llama.com/llama4/use-policy, verified 2026-11-05).
- Runtime packages (PyPI, verified 2026-11-05): `onnxruntime` 1.31.1 (MIT) and `tokenizers` 0.23.3; no `torch` or `transformers` needed at runtime. Export tooling `optimum-onnx` 0.1.0 needs `transformers<4.58` (https://huggingface.co/docs/optimum-onnx/onnxruntime/usage_guides/quantization, https://github.com/huggingface/optimum-onnx, verified 2026-11-05), so it cannot share the runtime environment.

Options considered: run the gravitee binary (rejected: third-party binary, measured recall loss); ship fp32 86M (rejected: about 1.1 GB per process in every API and worker container on an 8 GiB staging host); call a hosted classifier (rejected: another subprocessor and network dependency in the request path); export ourselves from the gated Meta repository at pinned revisions and gate the quantized model on parity (adopted).

## Decision

- **Self-exported, pinned, gated.** `apps/server/Dockerfile` builds the model when the build arg `PROMPTGUARD_SOURCE=export` and the BuildKit secret `HF_TOKEN` are given:
  - `promptguard-download` runs the `hf` CLI from `huggingface_hub` 2.4.0 and downloads both models at the pinned revisions (config, tokenizer, `model.safetensors`, `LICENSE`, `USE_POLICY.md`). The token is mounted as a secret, never a build argument or `ENV`.
  - `promptguard-onnx` installs `torch` 2.15.0+cpu, `transformers` 4.57.6 and `optimum-onnx[onnxruntime]` 0.1.0 in an isolated stage, exports each model to ONNX and applies dynamic int8 quantization with `--avx512_vnni` (the c7i hosts have VNNI).
  - `promptguard-export` runs `apps/server/scripts/promptguard_parity.py` with the runtime `onnxruntime` 1.31.1 and `tokenizers` 0.23.3 from the api virtual environment, over the labelled cases of `evals/datasets/adversarial*.yaml` and `golden_queries.yaml`. A model passes when its int8 AUC is no more than 0.005 below fp32 and its recall at threshold 0.9 is within 0.01 of fp32.
  - `promptguard-empty` produces an empty directory; it is the default (`PROMPTGUARD_SOURCE=empty`).
- **What ships.** `/opt/models/prompt-guard-2/` holds `parity.json` (`{"models": [{"id", "sha256", "passed", …metrics}]}`), `pg2-86m-int8/{model.onnx,tokenizer.json}`, `pg2-22m-int8/{model.onnx,tokenizer.json}`, `LICENSE`, `NOTICE` and `USE_POLICY.md`. It is copied into the api image only; `worker-render` never runs the classifier. Weights never enter git.
- **Startup refuses a bad model.** `Settings.deployment_problems()` (via `injection_model_problems`) fails a deployed service when `parity.json` is missing or invalid, no model passed, or a passed model's files are missing or its SHA-256 differs. CI builds without `HF_TOKEN` ship the empty directory, which only `PROVIDERS_MODE=fake` accepts (with the deterministic fake classifier); `deploy-staging.yml` fails early when the secret is missing.
- **Model choice.** The runtime setting `safety.injection_model` chooses `pg2-86m-int8` (default, multilingual) or `pg2-22m-int8`. If the 86M int8 model fails parity, the 22M int8 model is used and the LLM guard covers non-English text. `safety.settings` holders can switch at runtime; the chosen model must have passed.
- **Scoring.** Text is normalized ([ADR 0061](0061-spotlighting-untrusted-text.md)), preprocessed with Meta's whitespace rule, split into 510-token windows with 64 tokens of overlap, scored as `softmax[..., 1]`, and the maximum over windows is the score. `safety.injection_threshold_milli` (900) blocks with `policy_prompt_injection`; scores between 500 and the threshold go to the LLM guard model, so the classifier adds a fast first layer and never replaces the input guard or the output scanner. Inference runs in a thread with `SAFETY_INJECTION_THREADS` intra-op threads.
- **Licence obligations.** The image ships `LICENSE`, `NOTICE` and `USE_POLICY.md`; the third-party notices page shows "Built with Llama"; `docs/security/licenses.md` lists the model. The HF account that accepts the licence and owns `HF_TOKEN` is owner decision 6.

## Consequences

- The api image grows by about 350 MB (int8 86M about 281 MB, 22M about 72 MB) and the export stage needs a CPU `torch` download in CI caches.
- CPU latency on `c7i.xlarge` and `c7i.2xlarge` is UNVERIFIED: Meta publishes only A100 figures. It must be measured on staging; a high latency is the reason to switch to the 22M model.
- The parity gate measures quantization loss on our own labelled cases, not absolute quality; absolute recall is measured by the safety eval suite (`classifier_recall`).
- Fork pull requests and CI never see the real model; integration and e2e tests run against the fake classifier.
- Changing a revision, the quantization or the toolchain is a new image build that re-runs the gate and updates `parity.json`.
