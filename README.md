<p align="center">
  <img src="assets/branding/belladonna-2-engine-stack.jpg" width="100%" alt="Belladonna 2.0 — Project Quicksilver PS5 Vulkan/RADV Graphics and Pacing Engine for Nightshade 2">
</p>

<h1 align="center">Belladonna 2.0</h1>

<p align="center">
  <strong>Nightshade 2's PS5 Vulkan 1.4 / RADV graphics and frame-pacing engine — open-source AMD RADV on PlayStation 5 (Mesa 26.2.0), rebuilt around closed-loop console telemetry, <code>60 ↔ 120 Hz</code> HEN pacing, descriptor slab caching, and GPU stall recovery.</strong>
</p>

<p align="center">
  <a href="https://nightly-insider.nightly-ps5.workers.dev"><img src="https://img.shields.io/badge/WAVE%204-INSIDER%20LIVE%20(2.0.0)-e82252?style=for-the-badge&labelColor=12131b" alt="Wave 4: Belladonna 2.0.0 Live on Nightly Insider"></a>
  <a href="https://github.com/Oliv3rmoon/Solanum/releases/tag/1.0.0"><img src="https://img.shields.io/badge/PUBLIC%20VIA-SOLANUM%20(~DEC%2010)-924eff?style=for-the-badge&labelColor=12131b" alt="Public via Solanum ~Dec 10"></a>
  <a href="https://discord.gg/pSqgRU3YP9"><img src="https://img.shields.io/badge/NIGHTLY-DISCORD-924eff?style=for-the-badge&logo=discord&logoColor=white&labelColor=12131b" alt="Discord: join nightly"></a>
  <a href="docs/license.rst"><img src="https://img.shields.io/badge/LICENSE-MIT-6b7280?style=for-the-badge&labelColor=12131b" alt="License: MIT"></a>
  <a href="https://buymeacoffee.com/oliv3rmoon"><img src="https://img.shields.io/badge/SUPPORT-BUY%20A%20COFFEE-e82252?style=for-the-badge&logo=buymeacoffee&logoColor=white&labelColor=12131b" alt="Buy me a coffee"></a>
</p>

> [!IMPORTANT]
> **Project Quicksilver Wave 4: Belladonna `2.0.0` (Mesa `26.2.0`) is LIVE on [Nightly Insider Early Access](https://nightly-insider.nightly-ps5.workers.dev) inside [Nightshade `v2.000.000`](https://github.com/Oliv3rmoon/Nightshade) — launching publicly 1-click inside [Solanum](https://github.com/Oliv3rmoon/Solanum) ~Dec 10!**
> Belladonna is linked statically into Nightshade 2 rather than distributed as a standalone PS5 app. All driver winsys, WSI, Bridge ABI v2, descriptor slab, and bounded shader-cache flush invariants passed host ASan/UBSan/TSan regression tests (`26/26` checks) and PS5 Payload SDK (`v0.42`, `clang-18`) compilation; **physical PS5 GPU, `60 ↔ 120 Hz` VideoOut, and in-game visual/FPS verification are actively underway via Nightly Insiders.** No unmeasured console FPS gain or PS5 Pro FSR4 support is claimed. Complete matching Belladonna `2.0.0` Corresponding Source (`Belladonna-2.0.0-source.tar.zst`) ships bundled inside Nightshade `v2.000.000`'s Corresponding Source archive on Nightly Insider (`/downloads/nightshade`) and publicly via `https://nightly-store.nightly-ps5.workers.dev/v1/source/nightshade/v2.000.000/` when Wave 4 opens in Solanum (~Dec 10); Belladonna 1.0's source (`Belladonna-1.0-871f66e-source.tar.zst`) remains live on [Nightshade v1.500.000](https://github.com/Oliv3rmoon/Nightshade/releases/tag/v1.500.000).

<p align="center">
  <sub>If Belladonna helps PS5 homebrew graphics move forward, a ⭐ on GitHub helps others find it.</sub>
</p>

---

Belladonna, named after *Atropa belladonna* (deadly nightshade), is the PS5 Vulkan/RADV driver stack behind **[Nightshade 2](https://github.com/Oliv3rmoon/Nightshade)**: an open-source AMD RADV driver built on Mihawk's PS5 Mesa/Vulkan port (`Mesa 26.2.0`), extended with Nightshade's own closed-loop telemetry, refresh pacing, descriptor slab caching, bounded shader-cache teardown, and fault-recovery diagnostics.

## What's new in Belladonna 2.0.0 *(host/SDK-verified · physical PS5 verification underway)*

| Capability | Design |
| --- | --- |
| **Bridge ABI v2 Telemetry & Runtime Hints** | Lock-free seqlock/atomic `belladonna_telemetry_snapshot` exposing frame-time percentiles (`p50`/`p95`/`p99`/`worst`), `vblank_period_ns`, `flip_late_count`, `active_refresh_mhz`, shader compile counters, GPU queue depth, `large_cs_spill_count`, `ring_fallback_count`, descriptor slab metrics, upload pressure, and watchdog state — plus runtime-updatable `belladonna_runtime_hints` without recreating `VkDevice`. |
| **True HEN `60 ↔ 120 Hz` & Hardware Pacing** | Coordinates `wsi_videoout_set_refresh_hz()` (`59.94 Hz` / `119.88 Hz`), `wsi_videoout_set_flip_rate()`, `EDEN_VIDEOOUT_120HZ`, and `PS5_VIDEOOUT_PARAM_JSON` with VRR-safe `attribute3` (`0x440040`), restores `60 Hz` cleanly on exit, and adds `3`-attempt retry handling on transient VideoOut flip/vblank refusals (`wsi/videoout:` diagnostics in `stderr.log`). |
| **`32 MiB` Descriptor Slab Cache & Soft Recovery** | Pools and recycles Vulkan descriptor slabs with OOM backoff (`belladonna_trim_caches()`) and `belladonna_can_soft_recover()`, allowing transient allocation/descriptor/surface faults to recover cleanly while sticky GPU hangs fail closed safely. |
| **Bounded Exit Shader-Cache Flush & Safe Preset** | `belladonna_flush_shader_cache(max_wait_ms)` drains pending shader-cache writes within a bounded `4000 ms` exit deadline while preserving compiled pipelines across HEN UID shifts and rejecting corrupt cache records; Nightshade 2's **`Safe`** preset disables fast-GPU shortcuts and async shaders for exact graphics accuracy. |
| **Clarity, Frame Gen & NightMount 2.0 Link** | Coordinates with Nightshade 2's `0–100%` Black Frame Insertion (BFI), **Hybrid Clean-HUD** frame generation (`PS5_MihawkGen`), **Character Guard** anti-ghosting, subtle/curved CRT shaders, offline **`NS2-B2-...` Preset Codes**, and optional **NightMount 2.0** loopback thermal/memory telemetry (`127.0.0.1:10101`). |

## Core driver foundations (from Belladonna 1.0)

- **Clean app lifecycle.** VideoOut tracks Nightshade's app lifetime so the emulator can close and reopen cleanly with host-visible memory intact.
- **Geometry-shader compute safety.** Dropped draws no longer pass null pointers into the compute emulation path.
- **Surviving shader cache.** Disk shader caches stay active even when effective user IDs change after sandbox elevation.
- **Safer Vulkan command streams.** `16 MiB` submission-ring fallback for `> 8 MiB` command streams, `3`-attempt GPU clock packet retry, and configurable `RADV_PS5_STALL_TIMEOUT_MS` (`2000–120000 ms`).
- **Actionable GPU stall reports.** When the GPU stops making progress, `stderr.log` identifies the first unreached wait, the preceding draws/dispatches (including indirect draw arguments), and the pipeline each shader belongs to.

<details>
<summary><strong>Archive: Belladonna 1.0 overview artwork</strong></summary>

<br>

<p align="center">
  <img src="assets/branding/belladonna-1-banner.jpg" width="100%" alt="Belladonna 1.0, the PS5 Vulkan driver: the power underneath">
</p>
<p align="center">
  <img src="assets/branding/belladonna-1-features.jpg" width="100%" alt="Belladonna 1.0 at a glance: clean restarts, surviving shader cache, stall reports, safer Vulkan submissions, adaptive recovery, cache checks, command-buffer diagnostics, and open source">
</p>
<p align="center"><sub>Concept art. Belladonna is a driver library linked into Nightshade, not a standalone app, built on mihawk-99's PS5 Mesa/Vulkan port.</sub></p>

</details>

## Release Pace & Roadmap

<p align="center">
  <img src="assets/branding/quicksilver-release-pace.jpg" width="100%" alt="The Nightshade Family — Official PS5 Release Pace and Release Roadmap">
</p>

Belladonna ships alongside **[Nightshade 2](https://github.com/Oliv3rmoon/Nightshade)** in **Wave 4: Flagship Finale** and follows Nightshade 2's **Bi-weekly Flagship** cadence (**Weeks 1 & 3** of the 4-week rotating drop calendar, plus 24–48h emergency hotfixes and 3–5 day Nightly Insider Early Access — see **[docs/ROADMAP.md](docs/ROADMAP.md)**):

| Wave / Cycle | Shipping | Status / Lane |
| :--- | :--- | :--- |
| **Wave 1: Foundation** | **Solanum 1.0: Herbarium** + **NightMount 2.0** | **LIVE Public + Insiders** ([GitHub 1.0.0](https://github.com/Oliv3rmoon/Solanum/releases/tag/1.0.0)) |
| **Wave 2: Media & Stream** | **Datura 2.0**, **Physalis 2.0**, **Petunia 1.0** | **LIVE on Nightly Insiders** → Public in Solanum **~Dec 8** |
| **Wave 3: VNs & Classics** | **Dulcamara 3.0: Nocturne**, **Mandrake 2.0: Sovereign** | **LIVE on Nightly Insiders** → Public in Solanum **~Dec 8** |
| **Wave 4: Flagship Finale** | **Nightshade 2.0.0 × Belladonna 2.0** *(this repo)* | **LIVE on Nightly Insiders** → Public in Solanum **~Dec 10** |
| **Ongoing — Weeks 1 & 3** | **Nightshade 2 × Belladonna** | **Bi-weekly Flagship** (driver fixes, telemetry, & hardware validation) |

## Source & building

This public default branch (`nightshade`) is the documentation and overview landing page for Belladonna. Complete matching source archives for every published Belladonna driver build ship alongside Nightshade 2 on **[nightly insider](https://nightly-insider.nightly-ps5.workers.dev)** and publicly at `https://nightly-store.nightly-ps5.workers.dev/v1/source/nightshade/<tag>/` (with legacy `Belladonna-1.0-871f66e-source.tar.zst` archived on [Nightshade v1.500.000](https://github.com/Oliv3rmoon/Nightshade/releases/tag/v1.500.000)). Nightshade compiles Belladonna via the [PS5_Vulkan](https://github.com/mihawk-99/PS5_Vulkan) recipe using the pinned source archive and build instructions included with each release.

## Docs

- **[Release Pace & Roadmap](docs/ROADMAP.md):** Belladonna 2.0 milestones, physical PS5 verification checklist, and the Project Quicksilver release pace.
- **[PS5_PORT.md](PS5_PORT.md):** the upstream PS5 port's own description, unchanged.
- **[README.rst](README.rst):** upstream Mesa README and [documentation index](docs/index.rst).
- **[docs/license.rst](docs/license.rst):** Mesa and third-party license details.

## The Nightshade family

<p align="center">
  <img src="assets/branding/quicksilver-family-rollout.jpg" width="100%" alt="Project Quicksilver — The Nightshade Family Rollout: all seven sculpted obsidian-glass PS5 homebrew apps">
</p>

All eight public repositories and **NightMount 2.0** by **[Oliv3rmoon](https://github.com/Oliv3rmoon)** ship under **Project Quicksilver** — one obsidian visual language, one Discord ([nightly](https://discord.gg/pSqgRU3YP9)):

| App | What it is | Wave / Status | Title ID / Role |
| --- | --- | --- | --- |
| [**Nightshade 2**](https://github.com/Oliv3rmoon/Nightshade) | Multi-system PS5 emulator hub (**Switch verified on PS5 today**; 32 systems in development, 1 planned) | **Wave 4** · LIVE Insiders (Public ~Dec 10) | `PPSA99008` |
| [**Dulcamara**](https://github.com/Oliv3rmoon/Dulcamara) | 17-engine RPG, visual novel, IF & Infinity Engine hub (**3.0: Nocturne**) | **Wave 3** · LIVE Insiders (Public ~Dec 8) | `PPSA75483` |
| [**Physalis**](https://github.com/Oliv3rmoon/Physalis) | Live TV, IPTV playlists, Xtream, MPEG-2 & Plex (**2.0: Lantern**) | **Wave 2** · LIVE Insiders (Public ~Dec 8) | `PPSA99003` |
| [**Datura**](https://github.com/Oliv3rmoon/Datura) | Moonlight PC-to-PS5 game streaming up to 4K 120 FPS (**2.0: Moonbeam**) | **Wave 2** · LIVE Insiders (Public ~Dec 8) | `PPSA99002` |
| [**Mandrake**](https://github.com/Oliv3rmoon/Mandrake) | PlayStation 1 emulation with SwanStation & Beetle PSX (**2.0: Sovereign**) | **Wave 3** · LIVE Insiders (Public ~Dec 8) | `PPSA98510` |
| [**Solanum**](https://github.com/Oliv3rmoon/Solanum) ([catalog](https://oliv3rmoon.github.io/Solanum-Catalog/)) | Open-source PS5 homebrew store backed by 155 SHA-256-pinned apps (**1.0: Herbarium**) | **Wave 1** · **LIVE Public + Insiders** | `PPSA76526` |
| [**Petunia**](https://github.com/Oliv3rmoon/Petunia) | Native PS5 internet radio client powered by Radio Browser (**1.0: Resonance**) | **Wave 2** · LIVE Insiders (Public ~Dec 8) | `PPSA99017` |
| **Belladonna 2.0** *(this repo)* | Nightshade 2's PS5 Vulkan/RADV graphics & `60 ↔ 120 Hz` pacing stack | **Wave 4** · LIVE Insiders (Public ~Dec 10) | driver library |
| **NightMount 2.0** *(bundled in Wave 1)* | Drop-in GPL-3.0 upgrade of ShadowMountPlus 1.7 with X-Ray telemetry, bounded fan cooling & auto-rescans | **Wave 1** · **LIVE Public + Insiders** | PS5 ELF daemon |

## Built on

[PS5_Mesa](https://github.com/mihawk-99/PS5_Mesa) and [PS5_Vulkan](https://github.com/mihawk-99/PS5_Vulkan) by **Mihawk**, a PS5 port of [Mesa](https://www.mesa3d.org)'s RADV. RADV and its ACO shader compiler do almost all of the work, and the port connects them to the PS5's GPU and its VideoOut display output. Belladonna's commits sit on top of Mihawk's `1ba9874` (Mesa 26.2.0).

## Credits and license

- **Mesa and RADV:** the Mesa project (MIT; see [docs/license.rst](docs/license.rst)).
- **PS5 port** (`src/amd/vulkan/winsys/ps5`, `src/vulkan/wsi/wsi_common_videoout.c`): Mihawk (MIT).
- **Nightshade's changes:** Oliv3rmoon (MIT, like the files they change; shipped with complete Corresponding Source alongside Nightshade GPL-3.0-or-later releases).

## Help it grow

Like Belladonna? **[Star it](https://github.com/Oliv3rmoon/Belladonna)** and **[join nightly on Discord](https://discord.gg/pSqgRU3YP9)**.
