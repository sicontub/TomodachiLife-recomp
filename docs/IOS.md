# Tomodachi Life on iPhone and iPad (work in progress)

A native iOS app, made the same way as the [Android app](ANDROID.md): the game's code is translated to C and compiled
from **your own dump** on your PC, then compiled again for iPhone. It draws with Vulkan through
[MoltenVK](https://github.com/KhronosGroup/MoltenVK), which runs on Metal. No emulator runs inside it, and no Mac is
needed to build it.

**Status: not tested on a device yet.** The app's runtime builds and links for iOS, and the scripts below make an
`.ipa`. Nobody has run the game on a phone yet. Expect crashes, and see *Known limits*.

Nothing of the game is in this repository or in the app: the game's code and files come from your own dump, on your
own PC.

## What you need

- **The device:** an iPhone or iPad on iOS / iPadOS 15 or newer. The game runs in handheld mode and takes touch input; a
  controller works too.
  Memory is the open question (see *Known limits*).
- **The PC:** a finished Windows or Linux build of this project (`scripts/setup.py`, or the folder the Windows
  installer made). On Windows nothing else is needed: the script downloads LLVM 19 and CMake + Ninja into `deps\` once
  (no admin rights, no WSL). On Linux: `sudo apt install clang lld llvm cmake ninja-build python3`
- **An installer:** [SideStore](https://sidestore.io) or [AltStore](https://altstore.io), which signs the app with your
  Apple ID when it installs it.

## Build the app (on the PC)

In this repository's folder, with the PC build's folder (on Windows, the installer's `deps\python\python.exe` works as
`python`):

```bash
python scripts/ios/build_libs.py --pc-build C:\Games\TomodachiLife\build
python scripts/ios/build_ipa.py --push C:\Games\TomodachiLife\build
```

The first command downloads what it needs once (an iPhoneOS SDK, SDL's source, MoltenVK; each is checked against a
fixed SHA-256), builds SDL3 for iOS and compiles the game for iPhone. The second packs `build-ios/TomodachiLife.ipa`
and, with `--push`, lays out `build-ios/TomodachiLife`: the game files the app reads (about 6 GB).

## Install and copy the game's files

1. Install `TomodachiLife.ipa` with SideStore or AltStore.
2. Open the app once. It makes its folder, then says that the game's files were not found.
3. Copy the `build-ios/TomodachiLife` folder into the app's folder, so that `TomodachiLife/game/main.elf` is in it:
   - with **iTunes** (Windows) or **Finder** (Mac): the device, *File Sharing*, *Tomodachi Life*; or
   - with the **Files** app: *On My iPhone > Tomodachi Life*.
4. Start the app again.

The log of the last start is `last_run.log` in the app's folder: attach it to a bug report. An `env.txt` file beside it
sets options for the next start, one `NAME=value` per line, the same variables as on the other systems.

## Known limits

- **Memory.** The Android build asks for 8 GB of RAM. Phones with 3 or 4 GB, such as the iPhone SE (2nd gen) or the iPad
  (7th gen), may be closed by iOS when the game uses more than it allows. The app logs the device's RAM and how much it
  may use at every start, and sets `TOMO_LOWMEM=1` on devices with less than 5 GB, which selects the low graphics
  profile (`profile = low`: half resolution scale). Lowering the game's use further is the next part of the work.
- **Where the game is mapped.** On the console the game lives at address `0x7100000000`. Without the *extended virtual
  addressing* entitlement (free Apple IDs, SideStore) iOS gives an app far less address space, and moves its free part
  on every launch. So `build_libs.py` lifts the game position-independent (`RECOMP_PIC`, `tools/lifter/pic.py`): the
  lifted code names guest addresses as `GUEST_BASE + offset`, and the app reserves about 1 GB where the system has room
  when it starts (`gamedll.c`, `plat_guest_arena`). `last_run.log` names the address it got. The lift is made again in
  `build-ios/work` (about as long as the PC build's lift step). `--guest-base <address>` makes a fixed-address build
  instead; the `vmprobe:` lines of the log list the free areas of that launch.
- **The memory entitlements.** `build_ipa.py` asks for *increased memory limit* and *extended virtual addressing* when
  [ldid](https://github.com/ProcursusTeam/ldid) is installed. The installer keeps them only if your Apple ID allows
  them.
- **Touch:** the screen is the console's touch screen (16:9 picture, centred). There are no on-screen buttons yet, so
  menus that need a button press need a controller.
- **No movies** (`movie_none.c`) and **no online play** (`net_off.c`) yet.
- The first start prepares the game's shaders and takes longer.
