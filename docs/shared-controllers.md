# Shared flight controllers

Compiling PX4, the flight controller, takes about 10 minutes on Windows and 3 on
Linux. Uaviary therefore keeps a copy of each controller it builds in a folder of your
user account, the store. When another checkout needs the same one, it copies it from
there instead. That takes 20 to 45 seconds, most of it spent checking that nothing is
different.

There is nothing to set up, and both `moon run uaviary:sample` and the
`runtime` builds use it.

## What keeps checkouts apart

A checkout only takes a controller from the store if all of this is the same:

- every file of PX4, including edits and new files that you have not committed
- PX4's commit and those of the projects inside it
- the compiler and the other build tools
- the settings of the build, and whether it is for `development` or `shipping`

The copy is checked before and after copying. It then belongs to that checkout, in
its `out` folder, and its flights use nothing else. If you change PX4 or a setting
in one checkout, that checkout builds another controller. The others keep theirs.
Undo the change, and the earlier controller is found again.

Changes to Uaviary's own files, the simulator or your pilots do not need another
controller, except in the few files that build it.

## Settings

Set these in your environment before you start moon:

| Setting | Effect |
| --- | --- |
| `UAVIARY_CONTROLLER_STORE` | The full path of another folder for the store, or `off` to neither read nor write one |
| `UAVIARY_REBUILD_CONTROLLER=1` | Compile everything again, for this checkout only. The store is neither read nor changed. Remove the setting afterwards, or every build does it again. |
| `UAVIARY_CONTROLLER_SYMBOLS` | `strip`, the default, or `keep` to keep PX4's debugging information. The two are separate controllers. |

Without `UAVIARY_CONTROLLER_STORE` the store is in:

| System | Folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\uaviary\controllers` |
| Linux | `$XDG_CACHE_HOME/uaviary/controllers`, or `~/.cache/uaviary/controllers` if that is not set |

For example, to compile the controller again in PowerShell:

```powershell
$env:UAVIARY_REBUILD_CONTROLLER = 1
moon run uaviary:sample
Remove-Item Env:UAVIARY_REBUILD_CONTROLLER
```

The same on Linux:

```sh
UAVIARY_REBUILD_CONTROLLER=1 moon run uaviary:sample
```

Windows and WSL each need a store of their own, on their own drive. They cannot
use each other's controllers. Choose only a folder that nobody else can write
to, because your flights run the programs in it.

### PX4's own build settings

PX4's build also gets `CFLAGS`, `CXXFLAGS`, `LDFLAGS` and similar variables, and all
whose names begin with `PX4_` or `CMAKE_`. Each combination has its own controller.
Set them in your environment, or in moon for all of Uaviary's tasks. In an `envFile`
of a `px4` task alone they do not reach the next step, which then stops and says so.

If one of them names a file or folder, Uaviary cannot tell whether what is in there
has changed. It then compiles PX4 every time and shares nothing.

## Where a controller came from

Each build prints one line about it:

| Line | Meaning |
| --- | --- |
| `Flight controller: built from source, 1524 files compiled (...)` | This checkout built it. The brackets say why, and whether it was added to the store. The number is smaller, or 0, if files that this checkout compiled earlier could be used again. |
| `Flight controller: copied from the store in ..., nothing compiled` | It was built before, usually by another checkout. |
| `Flight controller: reused from this checkout, nothing compiled` | This checkout already had it. |

The receipt that ends each build, such as `out/sample/receipt.json`, says the same
under `controller`:

| Field | Meaning |
| --- | --- |
| `origin` | `built`, `shared` or `local`, as in the three lines above |
| `reason` | Why, in words |
| `compile_count` | How many files were compiled. Always 0 for `shared` and `local`. |
| `key` | A fingerprint of everything the controller was made from. Checkouts with the same key can share. |
| `manifest_sha256` | A fingerprint of the finished files |

## When something is wrong

- **A damaged copy**, in the store or in a checkout, is noticed and replaced. If no
  good one is left, the controller is compiled again.
- **The store cannot be used**, because its drive is missing or full or you may not
  write there: the checkout compiles its own controller and says why. Nothing else
  changes.
- **The store takes too much space:** it gets one folder for each different
  controller, about 38 MB on Windows and 6 MB on Linux, or more with debugging
  information. Uaviary never deletes old ones. You can delete the whole store whenever
  no build is running. Checkouts keep their own copies, and the next controller that has
  to be compiled starts a new store.
- **You doubt a controller:** compile it again with `UAVIARY_REBUILD_CONTROLLER=1`.
