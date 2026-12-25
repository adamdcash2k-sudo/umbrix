# Umbrix — Desktop Agent

Umbrix is Adam Cash's desktop agent: a voice + screen agent that lives on his own
machines, under Knightmare Productions. Talk, it clicks. The long-term vision is
migrating Umbrix outside any single platform — memory, canon, and hands owned
by Adam, running on Leviathan and CashSurface first.

## Origin and license

This repository is a fork of Freefall (walidboulanouar/freefall), used under the
MIT License. Copyright (c) 2026 Freefall contributors. The upstream LICENSE
file is preserved unchanged in this repo, as MIT requires. Upstream README and
docs remain until each surface is rebranded; attribution stays.

## Knightmare configuration (target)

- Host: Leviathan (Windows, GTX 1060 6GB), CashSurface later.
- Model: local only, no cloud key, screen never leaves the house.
  Best vision model the 1060 can carry: Qwen2.5-VL 7B Q4_K_M (~4.7GB weights,
  8K context max, one model loaded at a time). Fallback: Qwen2.5-VL 3B Q4.
  Existing Dolphin 8B / Qwen2.5-Coder 7B are text-only and cannot see the
  screen, so they are not planners for this agent.
- Mode: dry-run first. Umbrix shows where it would act and clicks nothing
  until Adam promotes it. Esc-twice stop, mouse/keyboard touch pauses.
- Gates: no sends, spend, publishing, or account changes without Adam.
  Canon locks only on Adam's word. After Dark launches only with Meagan's
  explicit yes.
- Role: hands on the desktop for GUI tasks, reporting to Umbrix (Chief of
  Staff) and the Knightmare Council. It does not replace judgment.

## Status

Dec 24, 2026: fork created and named Umbrix by Adam. Rebrand started with
this document. Leviathan install is pending Adam's explicit go-ahead after a
failed execution-risk check on the cloned upstream code, plus SHA256
verification of any Windows installer against the upstream release sums
before anything runs.
