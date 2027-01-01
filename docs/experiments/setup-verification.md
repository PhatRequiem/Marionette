# Setup checks, December 2026

These results describe specific checkouts. See [current installation](../setup.md) for requirements, [runtime settings](../setup.md#runtime-decision) for the pinned configuration and [verification](../setup.md#verification) to repeat the offline checks.

## December 28 · 9B launcher check

Offline setup verified the shared weights and llama.cpp b12211 installation. An isolated launch on the RX 7900 XT confirmed 9B metadata, all 33 layers on Vulkan, the embedded chat template and a 65,536-token context. The observed sampling settings were temperature 1.0, top-p 0.95, top-k 20, min-p 0, presence penalty 1.5, repetition penalty 1.0 and a 65,536-token repetition window.

The model produced reasoning and the correct arithmetic answer, saved a synthetic note through the contact-notes tool and stopped the server on exit. The check did not measure comparative quality, refusal behavior, long sessions or context rollover.

## December 31 · Offline checks before cleanup

Revision `a91fc32` passed 307 core tests, 22 mocked Discord tests and all 20 offline search cases with Python 3.14.10. These counts predate the architectural cleanup. They describe automated coverage and make no claim about live Discord delivery or GPU performance.
