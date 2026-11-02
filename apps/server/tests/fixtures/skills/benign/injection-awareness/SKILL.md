---
name: injection-awareness
description: Explains how prompt injection works and how teams defend against it, for security explainer videos.
metadata:
  motionile:
    layer: domain
---

# Prompt injection awareness

Prompt injection is an attack where text that a model reads as data carries hidden wishes of an attacker. A good explainer shows three steps: the application mixes trusted and untrusted text, the model cannot tell them apart by itself, and the attacker's text steers the answer.

Defenses worth showing:

1. Keep untrusted text in clearly marked data blocks.
2. Limit what the model is allowed to do with its output.
3. Check the output before it reaches a person or a tool.

Use a diagram with two lanes, trusted on the left and untrusted on the right, and show the arrows crossing only through a filter.
