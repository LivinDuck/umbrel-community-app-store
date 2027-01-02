# Murmur Web

Murmur Web **0.26.2-patch.1** uses the upstream 0.26.2 runtime with a
patched web interface and the Umbrel login proxy. No bundled Hermes container is installed.

**Before upgrading**, check that the external Hermes dashboard runs **1.0.0
or newer**. Older releases, including calendar versions, cannot connect. Update
Hermes separately if necessary, then choose **Check again** in Murmur.

## Typing in the live browser

Choose **Take over**, then tap the field on the remote page. In desktop mode,
tap the keyboard icon beside **Hand back** in the top bar. On smaller screens
the icon stays at the bottom. Tap it again to hide the keyboard. This works
without switching out of desktop mode when you unfold your phone.

## Fresh installation

1. Install and configure **Hermes Agent** with a compatible external dashboard from Umbrel's official store.
2. Install **Murmur Web** from the LivinDuck community store.
3. Open Murmur Web, choose your Hermes server, and enter its credentials if requested.

The launch port is **39406**. Umbrel supplies the shared Docker network and login
proxy. The local Hermes Agent is suggested at `http://hermes-agent_web_1:18789`.
The package does not fix `HERMES_URL` or supply Hermes credentials. Murmur's
onboarding lets you select the server and use its supported password sign-in.
Hermes OIDC single sign-on is also supported upstream; see its standalone guide
for setup and the manual callback step on remote devices. Arbitrary proxy login
pages are not a substitute for Hermes authentication.

Manage server addresses and credentials in **Settings → Server**. Saved servers
now appear together in the agent list; each chat uses its agent’s server. Voice input
needs HTTPS; ordinary chat can use Umbrel's local HTTP address.

Background notifications also require HTTPS and must be enabled in Settings.
On iPhone and iPad, open Murmur from the Home Screen to enable them. Notification
subscriptions and keys persist in `data/murmur/notifications.json` alongside
connection settings. No additional volume or bundled Hermes service is needed.

### Updating from 0.5.1 or 0.5.1-patch.1

Update Murmur Web in Umbrel; no uninstall or data reset is needed. The fixed
connection disappears and server selection returns if no saved connections exist.
Previously saved connections remain available in Settings → Server. Newer features
may require a newer Hermes Agent version; update that separate app as needed.

## Features that depend on Hermes

Email requires the `murmur-mail` plugin in your separate Hermes Agent. Murmur
now offers to install that plugin through its email setup when it is missing;
that is a user action in Murmur, not part of this package update. Apps connected
through Nous Research require consent in Murmur before connecting.

Voice calls require HTTPS and compatible voice support configured in Hermes.
Live browser and virtual machine views likewise depend on the connected agent's
capabilities. This package does not add GPU access or bundle a voice service.
Routines and messaging need Hermes's gateway running; Murmur can ask Hermes to
start it, or show instructions when the connected container cannot do so.

## Data and updates

Murmur 0.26.2 requires Hermes Agent 1.0.0 or newer. Projects require
1.0.8 or newer and proactive reminder suggestions require 1.1 or newer.
If you use OpenAI voices, update Hermes separately for the January 6, 2027
voice changes. No manual Murmur data migration is required. For updates,
choose **Murmur Web** in the LivinDuck store. The upstream in-app update
check tracks the official **Murmur** package, which bundles Hermes.

The official integration for the Hermes Webapp on port 9120 uses an app key.
Murmur also supports password sign-in to a Webapp configured for it.
This custom package does not inject that key or migrate
saved servers to that endpoint. Keep using a compatible external dashboard with
password/token authentication (the local suggestion remains port 18789).
Updating Murmur alone does not configure or update Hermes Agent.

- Murmur settings persist in `data/murmur`, mounted at `/data`.
- Saved browser previews use `browser-frames/` (capped at 100 MB); deferred
  questions use `ask-again.json` inside that same persisted directory.
- The `made/` directory caches each server's generated-file index with private
  permissions. Actual generated files remain on the Hermes host.
- Optional device-linking settings use `anywhere.json` in the existing persisted
  directory. The old `stores.json` availability cache is no longer used; it does
  not need to be deleted during an update.
- Agents, conversations, model configuration and API keys stay in **Hermes Agent**.
- Removing Murmur Web does not remove the separate Hermes Agent app's data.
- Removing the official Murmur app deletes its own bundled Hermes data; it does
  not transfer that data into Hermes Agent or this package.
- This package has its own ID, so official Murmur updates cannot add a bundled
  Hermes service to it. Image updates must be published to this community package.
- Back up settings before updates; image downgrades do not guarantee data rollback.

## Validation

The package linter checks Compose wiring, public image availability, and AMD64 /
ARM64 support. The Murmur-specific CI test runs the pinned image on both
architectures with a disposable Hermes API fixture. It checks the web UI,
absence of built-in Hermes, server selection, token and password authentication,
removal of the old fixed connection on update, saved-connection upgrades from 0.5.1, 0.7.0, 0.7.1, 0.8.0, 0.9.0, 0.11.0, 0.11.1 and the previously shipped 0.11.1-patch.1, 0.13.0-patch.1, 0.15.0-patch.1, 0.15.2-patch.1, 0.15.3-patch.1, 0.15.4-patch.1, 0.16.1-patch.1, 0.17.0-patch.1, 0.20.0-patch.1, 0.21.0-patch.1, 0.22.0, 0.22.1, 0.23.0, 0.24.0 and 0.26.2 images,
the native device-linking library with remote access left off,
cross-origin rejection, writable settings and persistence across restart and
container recreation. The fixture is not a full Hermes Agent installation.

Real Umbrel installation, its login proxy, live agent chat and browser interaction
are not covered by that disposable test. No NAS installation is performed when
publishing this package.

Upstream documentation: https://github.com/getumbrel/murmur/blob/v0.26.2/docs/STANDALONE.md

## Custom icon

The Umbrel catalog/launcher uses the user-provided `murmur-samsung-dark.svg`,
committed as `icon.svg`. Keep this artwork across upstream updates; see
[maintenance instructions](AGENTS.md). The upstream container's browser/PWA
icons are separate. The upstream MIT notice is retained in `UPSTREAM-LICENSE`
for the underlying artwork.

## Android HTTPS decoder fix

Upstream now runs its H.264 probe asynchronously. If the capability query
hangs or fails, the viewer can still connect using other encodings. A stalled
test frame times out after two seconds. Successful probes enable H.264.

[Decoder regression tests](../sources/murmur/README.md) exercise the image's
sign-in page and a real noVNC connection to a disposable framebuffer server in
Chromium with a mobile profile. Physical Android devices are outside this test.
