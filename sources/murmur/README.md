# Murmur image maintenance

From 0.22.0 the official image handles the Android decoder hang in the
production Vite build. It runs the capability check asynchronously, defaults
to other encodings while waiting, and bounds the test-frame flush. The raw
noVNC dependency lacks this transform. Test the distributed bundle.

For each stable release, review the standalone guide, migrations, official
Umbrel package and image. Verify anonymous AMD64 and ARM64 pulls. Record the
source commit, upstream image and package version in `upstream.json`.

Run the decoder job in [Validate Murmur Web](../../.github/workflows/murmur-validation.yml)
against the candidate image. Its commands also work locally with a temporary
directory for `RUNNER_TEMP`. The test exposes the bundled RFB constructor in
a disposable Chromium page. It checks startup, stalled configuration and
flush, rejection, successful H.264 negotiation, decoder cleanup and raw
framebuffer pixels. If the bundle layout changes, adapt the test hook.
A mobile profile does not test a physical Android phone or live Hermes.

If upstream regresses, adapt the last [maintained patch](https://github.com/LivinDuck/umbrel-community-app-store/blob/594b8c4190bf0d7c7928610eaf61b593fe8369d1/sources/murmur/android-decoder.patch)
to the latest stable release, including the build-time tests. Restore it as
`android-decoder.patch` here and set a new patch version. The image workflow
builds when either viewer fix exists. It runs `prepare.py`, tests the frontend
and layers it over the pinned runtime. Verify anonymous pulls of both
architectures before pinning the commit-tagged custom image and index digest.

Run store lint with image checks and both architecture smoke tests. Preserve
external authentication, data, port and icon. Publish only the store.

## Keyboard on unfolded devices

Starting with 0.25.1-patch.1, wide-keyboard.patch shares the phone keyboard
toggle with the desktop viewer header. A wide browser with a fine pointer
can still need an on-screen keyboard.

For each release, apply keyboard-test.patch alone to clean pinned source.
Run npm ci, install Playwright Chromium and run
`npx vitest run src/features/screen/live-view.test.ts`. Confirm the desktop
header case actually runs. It emulates a wide touch device reporting a fine
pointer and checks that a tap focuses the keyboard, text reaches the RFB
fixture and the toggle dismisses it. If upstream passes without the fix,
retire wide-keyboard.patch and retain the test. Otherwise rebase the fix
and run the same suite with it applied.

Set packageVersion to the store patch version while either fix is needed.
Build on a maintenance branch with murmur-images.yml, verify the published
image and pin it in Compose. Keep the upstream base in upstream.json.
Return to the official image only when both regressions pass upstream.
