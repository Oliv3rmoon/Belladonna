# Belladonna 2.0 — Release Pace & Roadmap

[← Back to README](../README.md) · [Nightshade Roadmap](https://github.com/Oliv3rmoon/Nightshade/blob/main/docs/ROADMAP.md) · [Solanum Family Pace](https://github.com/Oliv3rmoon/Solanum/blob/main/docs/ROADMAP.md)

<p align="center">
  <img src="../assets/branding/quicksilver-release-pace.jpg" width="100%" alt="The Nightshade Family — Official PS5 Release Pace and Release Roadmap">
</p>

## Official Release Pace

Belladonna is linked statically into **[Nightshade 2](https://github.com/Oliv3rmoon/Nightshade)** (`PPSA99008`) and ships on Nightshade 2's schedule:

- **Wave 4: Flagship Finale (Initial Rollout):** **Belladonna 2.0.0** (Mesa `26.2.0`) is **LIVE on [Nightly Insider Early Access](https://nightly-insider.nightly-ps5.workers.dev)** inside Nightshade `v2.000.000` and launches publicly **1-click inside Solanum ~Dec 10** (complete matching `Belladonna-2.0.0-source.tar.zst` bundled inside Nightshade `v2.000.000`'s Insider Corresponding Source archive at `/downloads/nightshade` and published at `https://nightly-store.nightly-ps5.workers.dev/v1/source/nightshade/v2.000.000/` when Wave 4 opens publicly).
- **Ongoing Steady-State Cadence (Bi-weekly Flagship — Weeks 1 & 3):**
  - **Week 1:** Major Nightshade 2 + Belladonna + NightMount milestone.
  - **Week 3:** Minor Nightshade 2 + Belladonna polish & regression fixes.
  - **24–48h Emergency Hotfixes:** Out-of-band anytime for GPU hangs, VideoOut regressions, Rest Mode failures, or firmware/`kstuff` shifts.
  - **3–5 Day Nightly Insider Early Access:** Real-console driver verification before every public Solanum push.

---

## Belladonna 2.0 Validation Status

- **Host & SDK Verified (`26/26` ASan/UBSan/TSan host tests + PS5 Payload SDK `v0.42` / `clang-18`):**
  - Bridge ABI v2 seqlock telemetry snapshot & runtime-updatable hints.
  - True HEN `60 ↔ 120 Hz` VideoOut switching (`wsi_videoout_set_refresh_hz`, `wsi_videoout_set_flip_rate`, VRR-safe `attribute3`, 3-attempt flip/vblank retry, clean `60 Hz` exit restore).
  - `32 MiB` descriptor slab cache with OOM trim callback & soft-recovery gating.
  - Bounded `4000 ms` exit shader-cache flush & corrupt pipeline record rejection.
  - `16 MiB` submission-ring fallback, configurable `RADV_PS5_STALL_TIMEOUT_MS`, and detailed `stderr.log` GPU stall reports.
- **Physical PS5 Verification (In Progress via Nightly Insiders):**
  - Live `60 ↔ 120 Hz` & VRR output across 60 Hz / 120 Hz TVs and monitors.
  - Descriptor slab OOM behavior and `TextureCache` pressure on memory-heavy Switch titles.
  - Real-console frame-time percentiles, BFI / Hybrid Clean-HUD pacing, and Rest Mode swapchain teardown/resume.

## Upcoming (`2.0.x` Driver Focus)

- **VRAM Pressure & Allocation Telemetry:** Tighten `belladonna_trim_caches()` feedback hooks with Nightshade `2.0.1`'s `TextureCache` GC eviction thresholds to reduce `VK_ERROR_OUT_OF_DEVICE_MEMORY` failures on heavy textures.
- **Per-Game Stall & VideoOut Diagnostics:** Refine `stderr.log` stall reports and `wsi/videoout:` logs based on real-console `nightshade-diag-…` bundles from Insider testers.
- **Upstream Mesa / PS5_Mesa Tracking:** Keep clean rebases and transparent attribution on top of Mihawk's [PS5_Mesa](https://github.com/mihawk-99/PS5_Mesa) and [PS5_Vulkan](https://github.com/mihawk-99/PS5_Vulkan).
