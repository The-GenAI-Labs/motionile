---
name: tutorial-how-to
description: Procedural how-to video where the viewer performs a task alongside it - prerequisites first, then numbered steps in the exact order to do them, each with its action and the visible result, finishing with verification. Use for setup guides, recipes, configuration walkthroughs, repairs and any request phrased as "how do I", "steps to" or "guide to".
metadata:
  layer: format
  format:
    duration_presets: [30, 45, 60, 90, 120]
    default_aspects: ["16:9"]
    fields_kind: none
    promotional: false
    numbered_steps: true
    max_media_requests: 4
---

# Tutorial and how-to

## When to use

The viewer wants to do something, not just understand it: install, configure, cook, fix, build. Success is a viewer who finished the task. Concept explanations appear only as much as a step needs.

## Structure

1. Opening (optional, one scene): the goal and what the viewer needs before starting.
2. Steps: one scene per step, in the order the viewer performs them.
3. Closing (optional, one scene): how to check it worked, and the one thing to do if it did not.

At most one opening and one closing scene. Every scene in between is a step.

## Numbered steps

- The first on-screen text item of every step scene starts with the step number: "1. Install the tool", "2. Create the config". Numbers run 1, 2, 3 without gaps or repeats, in scene order.
- The opening and closing scenes carry no step number.
- One action per step. "Open settings and enable sync" is two steps when both need attention.
- Keep step titles imperative and short; details go into the narration and the visual.

## Pacing

- Each step shows the action and its visible result before moving on.
- Pause slightly longer on steps where people usually make mistakes; mention the mistake.
- Code, commands and settings are rendered as code on screen, exactly as the viewer types them, in a mono font.

## Hook

State the result the viewer will have at the end in the opening scene ("By the end, your site is live."). No suspense.

## Call to action

None. The closing scene verifies the result; do not ask viewers to subscribe or buy.

## Durations and aspects

Presets: 30, 45, 60, 90 and 120 seconds. Default aspect 16:9 for screen-based tasks; 9:16 works for hands-on tasks with one step per screen.

## Honesty

- Commands, menu names, versions and quantities come from the user's input, the domain skill or the provided sources. Record figures and version numbers from sources in the claim list.
- When a step depends on a platform or version, say which.
- Never invent a command, flag, setting or ingredient quantity. If the input is unclear, show the general step and say to check the documentation.
- Safety warnings stay in: power off before wiring, gloves for chemicals.

## Media

Up to four media requests, illustrative only: a photo of a generic tool, ingredient or setting. Screens, terminals, menus and diagrams are drawn as code. No real people, faces, logos or images containing text.

## Worked example

Request: "How do I set up SSH keys for GitHub?"

- Scene `goal`: on screen "Goal: push without a password"; narration names what the viewer needs: a terminal and a GitHub account.
- Scene `generate`: on screen "1. Generate a key", then the ssh-keygen command; narration explains the passphrase prompt.
- Scene `agent`: on screen "2. Add it to the agent"; the ssh-add command.
- Scene `copy`: on screen "3. Copy the public key"; narration warns never to share the private key.
- Scene `upload`: on screen "4. Add it on GitHub"; a drawn settings panel with the key field.
- Scene `check`: on screen "Test the connection"; the ssh -T command and the expected greeting.

## Don't

- Skip a step because it seems obvious, or merge steps the viewer must do separately.
- Number scenes that are not steps, or restart numbering.
- Add promotional content or a call to action.
- Show commands as images; they are always text the viewer could copy.
