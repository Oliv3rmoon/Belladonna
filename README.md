<p align="center">
  <img src="assets/branding/belladonna-2-engine-stack.jpg" width="100%" alt="Belladonna 2.0 — Project Quicksilver PS5 Vulkan/RADV Graphics and Pacing Engine for Nightshade 2">
</p>

<h1 align="center">Belladonna 2.0</h1>

<p align="center">
  <strong>Nightshade 2's PS5 Vulkan 1.4 / RADV graphics and frame-pacing engine — open-source AMD RADV on PlayStation 5, rebuilt around closed-loop console telemetry, <code>60 ↔ 120 Hz</code> HEN pacing, and GPU stall recovery.</strong>
</p>

<p align="center">
  <a href="https://github.com/Oliv3rmoon/Nightshade/releases"><img src="https://img.shields.io/badge/DRIVER-BELLADONNA%202.0-e82252?style=for-the-badge&labelColor=12131b" alt="Driver: Belladonna 2.0"></a>
  <a href="https://discord.gg/pSqgRU3YP9"><img src="https://img.shields.io/badge/NIGHTLY-DISCORD-924eff?style=for-the-badge&logo=discord&logoColor=white&labelColor=12131b" alt="Discord: join nightly"></a>
  <a href="https://nightly-insider.nightly-ps5.workers.dev"><img src="https://img.shields.io/badge/NIGHTLY-INSIDER-e82252?style=for-the-badge&labelColor=12131b" alt="nightly insider"></a>
  <a href="docs/license.rst"><img src="https://img.shields.io/badge/LICENSE-MIT-6b7280?style=for-the-badge&labelColor=12131b" alt="License: MIT"></a>
  <a href="https://buymeacoffee.com/oliv3rmoon"><img src="https://img.shields.io/badge/SUPPORT-BUY%20A%20COFFEE-e82252?style=for-the-badge&logo=buymeacoffee&logoColor=white&labelColor=12131b" alt="Buy me a coffee"></a>
</p>

> [!IMPORTANT]
> **Project Quicksilver Public Rollout — Belladonna 2.0 is launching publicly with Nightshade 2.** Belladonna is linked directly into **[Nightshade](https://github.com/Oliv3rmoon/Nightshade)** rather than distributed as a standalone PS5 app. Complete matching source archives ship alongside every public Nightshade release on GitHub Releases (Belladonna 1.0's source archive, `Belladonna-1.0-871f66e-source.tar.zst`, is live on [Nightshade v1.500.000](https://github.com/Oliv3rmoon/Nightshade/releases/tag/v1.500.000), and Belladonna 2.0's matching source will publish with Nightshade 2). Belladonna 2.0 is currently in active development and **pending verification on physical PS5 hardware**; no FPS gain or game-specific fix is claimed before console testing.

<p align="center">
  <sub>If Belladonna helps PS5 homebrew graphics move forward, a ⭐ on GitHub helps others find it.</sub>
</p>

---

Belladonna, named after *Atropa belladonna* (deadly nightshade), is the PS5 Vulkan/RADV driver stack behind **[Nightshade](https://github.com/Oliv3rmoon/Nightshade)**: an open-source AMD RADV driver built on Mihawk's PS5 Mesa/Vulkan port, extended with Nightshade's own stability, pacing, shader-cache, and diagnostics work.

## What's new in Belladonna 2.0 *(in development · PS5 verification pending)*

| Capability | Design |
| --- | --- |
| **True HEN `60 ↔ 120 Hz` & Hardware Pacing** | Coordinates `EDEN_VIDEOOUT_120HZ` and `PS5_VIDEOOUT_PARAM_JSON` across Nightshade 2 runtimes with VRR-safe `attribute3` (`0x440040`) for `119.88 Hz` HEN output, pairs with `sceVideoOutSetFlipRate` for locked **40 FPS @ 120 Hz**, **60 FPS @ 120 Hz**, or **30 FPS @ 60 Hz** pacing, and restores `60 Hz` cleanly on exit *(host-verified; physical PS5 verification pending)*. |
| **Clarity, Frame Gen & Preset Codes** | Supports `0–100%` Black Frame Insertion (BFI), **Hybrid Clean-HUD** frame generation (`PS5_MihawkGen` compute path preserving menus and HUDs), **Character Guard** anti-ghosting, subtle & curved CRT shaders, and live frame-time telemetry — paired in Nightshade 2 with offline shareable **`NS2-B2-...` Preset Codes**. |
| **Belladonna X-Ray ↔ NightMount 2.0** | Nightshade 2's optional non-blocking loopback link (`127.0.0.1:10101`) with **NightMount 2.0** feeds real-time SoC temperature, FreeBSD `vm.stats` memory pressure, active storage I/O state, and bounded proactive `/dev/icc_fan` cooling (`60–85 °C`, auto-restored on exit) into Belladonna's adaptive tuner C ABI *(host-verified; PS5 verification pending)*. |
| **Persistent Shader Cache & Stall Recovery** | Bounded exit shader-cache flush (`4000 ms` deadline to prevent exit hangs and cache corruption), safer command-stream allocation and shader memory-failure recovery, GPU stall watchdog with soft recovery, and detailed stall diagnostics. |

## Core driver foundations (from Belladonna 1.0)

- **Clean app lifecycle.** VideoOut tracks Nightshade's app lifetime so the emulator can close and reopen cleanly with host-visible memory intact.
- **Geometry-shader compute safety.** Dropped draws no longer pass null pointers into the compute emulation path.
- **Surviving shader cache.** Disk shader caches stay active even when effective user IDs change after sandbox elevation.
- **Safer Vulkan command streams.** Long command streams split cleanly where required, including before transfers and barriers.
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

## Source & building

This public default branch (`nightshade`) is the documentation and overview landing page for Belladonna. Complete matching source archives for every published Belladonna driver build ship directly alongside the corresponding **[Nightshade release on GitHub Releases](https://github.com/Oliv3rmoon/Nightshade/releases)** (for example, `Belladonna-1.0-871f66e-source.tar.zst` on `v1.500.000`). Nightshade compiles Belladonna via the [PS5_Vulkan](https://github.com/mihawk-99/PS5_Vulkan) recipe using the pinned source archive and build instructions included with each release.

## Docs

- **[PS5_PORT.md](PS5_PORT.md):** the upstream PS5 port's own description, unchanged.
- **[README.rst](README.rst):** upstream Mesa README and [documentation index](docs/index.rst).
- **[docs/license.rst](docs/license.rst):** Mesa and third-party license details.

## The Nightshade family

<p align="center">
  <img src="assets/branding/quicksilver-family-rollout.jpg" width="100%" alt="Project Quicksilver — The Nightshade Family Rollout: all seven sculpted obsidian-glass PS5 homebrew apps">
</p>

All eight public repositories and **NightMount 2.0** by **[Oliv3rmoon](https://github.com/Oliv3rmoon)** are upgrading together under **Project Quicksilver** — one obsidian visual language, one Discord ([nightly](https://discord.gg/pSqgRU3YP9)):

| App | What it is | Title ID / Role |
| --- | --- | --- |
| [**Nightshade 2**](https://github.com/Oliv3rmoon/Nightshade) | Multi-system PS5 emulator hub (**Switch runs on PS5 today**; 31 systems in development, 2 planned). | `PPSA99008` |
| [**Dulcamara**](https://github.com/Oliv3rmoon/Dulcamara) | RPG Maker 2000/2003 & Ren'Py visual novel player — **Dulcamara 3.0: Nocturne** upcoming. | `PPSA75483` |
| [**Physalis**](https://github.com/Oliv3rmoon/Physalis) | Live TV, IPTV playlists, Xtream, MPEG-2, and Plex — **Physalis 2.0: Lantern** upcoming. | `PPSA99003` |
| [**Datura**](https://github.com/Oliv3rmoon/Datura) | Moonlight PC-to-PS5 game streaming up to 4K 120 FPS — **Datura 2.0: Moonbeam** upcoming. | `PPSA99002` |
| [**Mandrake**](https://github.com/Oliv3rmoon/Mandrake) | PlayStation 1 emulation with SwanStation & Beetle PSX — **Mandrake 2.0: Sovereign** upcoming. | `PPSA98510` |
| [**Solanum**](https://github.com/Oliv3rmoon/Solanum) ([catalog](https://oliv3rmoon.github.io/Solanum-Catalog/)) | Open-source PS5 homebrew store backed by 154 SHA-256-pinned apps — **Solanum 1.0: Herbarium** upcoming. | `PPSA76526` |
| [**Petunia**](https://github.com/Oliv3rmoon/Petunia) | Native PS5 internet radio client powered by Radio Browser — **Petunia 1.0: Resonance** upcoming. | `PPSA99017` |
| **Belladonna 2.0** *(this repo)* | Nightshade 2's PS5 Vulkan/RADV graphics and frame-pacing stack. | driver library |
| **NightMount 2.0** *(coming with Nightshade 2)* | Drop-in GPL-3.0 Nightshade Edition upgrade of ShadowMountPlus 1.7 with X-Ray telemetry, bounded fan cooling, and home-screen forwarders *(PS5 verification pending)*. | PS5 ELF daemon |

## Built on

[PS5_Mesa](https://github.com/mihawk-99/PS5_Mesa) and [PS5_Vulkan](https://github.com/mihawk-99/PS5_Vulkan) by **Mihawk**, a PS5 port of [Mesa](https://www.mesa3d.org)'s RADV. RADV and its ACO shader compiler do almost all of the work, and the port connects them to the PS5's GPU and its VideoOut display output. Belladonna's commits sit on top of Mihawk's `1ba9874` (Mesa 26.2.0).

## Credits and license

- **Mesa and RADV:** the Mesa project (MIT; see [docs/license.rst](docs/license.rst)).
- **PS5 port** (`src/amd/vulkan/winsys/ps5`, `src/vulkan/wsi/wsi_common_videoout.c`): Mihawk (MIT).
- **Nightshade's changes:** Oliv3rmoon (MIT, like the files they change).

## Help it grow

Like Belladonna? **[Star it](https://github.com/Oliv3rmoon/Belladonna)** and **[join nightly on Discord](https://discord.gg/pSqgRU3YP9)**.
