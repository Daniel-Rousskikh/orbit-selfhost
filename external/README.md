# Pinned upstream checkouts

From the repository root, run `node scripts/fetch-upstreams.mjs` with the name of the component you want to build. It accepts `moonlight-qt`, `moonlight-android`, `moonlight-ios` and `Sunshine`. This fetches a specific Git commit over HTTPS and leaves local changes in an existing checkout intact. The component build instructions cover its submodules. Fetched source trees and build artifacts are ignored by Orbit's Git repository.
