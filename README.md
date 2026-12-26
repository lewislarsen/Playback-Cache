# Playback Cache

unRAID plugin that keeps media on a cache pool while it plays, so the array disks can spin down.

## What it does

- Watches what your media server (**Jellyfin**, **Emby**, **Plex** or **Silo Server**) is playing through its API.
- Copies the playing file or folder from the array onto your cache pool with option to skip previous episodes.
- Switches the media server's open file handles to the cache copy while playback continues, so the array disks can finally spin down.
- Keeps cached folders on the mover exclusion list, so the mover does not undo the work. Requires CA Mover Tuning. 
- A scheduled cleaner releases folders that have been idle long enough: files with an identical copy on the array are removed from the cache, everything else stays for the mover.

Everything runs on your own schedule (copy every N minutes, clean daily/weekly), can be started by hand from the webui, and is logged to a quiet plugin log with a live status strip and cancel button.

## Install
Paste the following on the Install Plugin URL:
```
https://raw.githubusercontent.com/lewislarsen/Playback-Cache/feat/silo-server-support/playback-cache.plg
```

Then find **Playback Cache** under Settings / Utilities, fill in your media server (type, address, port, API key) and the folders to cache, and press **APPLY ALL**.

## Silo Server (native API)

Select **Silo Server**, enter the native HTTP(S) address and port (default
`8090`, not the Jellyfin compatibility port), and use a dedicated API key owned
by a Silo administrator with both `admin:monitor:read` and
`admin:catalog:paths`. Press **TEST** before saving. Enter e.g. `http://192.168.1.71` in Address and `8090` in Port to explicitly choose HTTP and bypass TLS discovery. An explicit `https://` requires a trusted certificate and never falls back to HTTP. A bare hostname retains HTTPS-first detection. Connections go directly to the configured host; use plain HTTP only on a trusted local network.

The integration uses:

- `GET /api/v2/admin/catalog/capabilities` to confirm that the key may read file paths.

- `GET /api/v2/admin/sessions?limit=200` with the returned opaque cursor until
  all live sessions have been read.
- `GET /api/v2/admin/catalog/items?limit=200&include_file_paths=true&content_ids=…`
  to resolve the session's `media_item_id` and exact **`media_file_id`** to
  `versions[].file_path`. It never chooses another edition or guesses a path.
  Missing, ambiguous or non-local file paths are skipped. Paused sessions
  remain eligible, like the other providers.
- `Authorization: Bearer <API key>` on every authenticated request.

The TEST button checks both routes, including path permissions, even when
nothing is playing. Use the existing path mappings to translate Silo's
container paths to the Unraid host (e.g. `/media:/mnt/user/Media`). Files must
be accessible to Unraid; remote node-only files and live TV without a catalog
file are not cacheable. Multi-episode files not listed under the playing
episode are skipped rather than guessed.

**Experimental Silo mode:** copying and cache retention use the existing
plugin workflow, but live GDB handle replacement is intentionally disabled
for Silo. The Go server's runtime/file-descriptor behavior has not been
validated for the plugin's libc-based handle replacement. Subsequent reads
that reopen the file through a cache-aware user share can use the copy; an
already open stream may keep the array disk awake until it closes. No live
Unraid or Silo deployment was tested.

API contract checked against [Silo's admin API](https://github.com/Silo-Server/silo-server/blob/189807ced97a126e013d518b29c7524f2a819609/docs/admin-api.md),
[catalog API](https://github.com/Silo-Server/silo-server/blob/189807ced97a126e013d518b29c7524f2a819609/docs/admin-catalog-api.md),
and [key scopes](https://github.com/Silo-Server/silo-server/blob/189807ced97a126e013d518b29c7524f2a819609/docs/api-keys-api.md).
Run the local HTTP contract tests with `python3 -m unittest discover -s tests -v`.

## AI assistance

I'm not a developer. This plugin was developed with the help of AI, used for
code review, debugging and writing parts of the scripts and webui. Every change was tested
by me on my own unRAID server before release. Bug reports are welcome in the
[issues](https://github.com/adolfotregosa/Playback-Cache/issues).

## Credits

Based on [Cache Mover](https://github.com/alturismo/unraid-cache-mover) by [alturismo](https://github.com/alturismo) — thanks for the original plugin and the handle switching idea.
