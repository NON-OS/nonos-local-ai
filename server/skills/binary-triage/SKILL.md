---
name: binary-triage
description: Static look inside a compiled program or package (Mach-O, ELF, PE, .app, .dylib, .pkg, .jar, WASM, a minified JS bundle) with the tools on this Mac. Use when asked what a binary does, whether it is safe, or how it works.
---

# Binary triage, static and local

Look, never run. Everything here reads the file; nothing executes it.

## 1. What is it
`run` these and keep the output:
- `file <path>`; for a bundle, `find X.app -type f -perm +111` to list the executables.
- Mach-O: `lipo -info`, `otool -hv` (type and flags), `otool -L` (linked libraries), `codesign -dvv` and
  `codesign -d --entitlements :- <path>` (who signed it, which rights it asks for), `spctl -a -vv` (Gatekeeper verdict).
- `shasum -a 256 <path>` so the report names exactly which file you looked at.
- .pkg: `pkgutil --expand <pkg> out/` then read the `Scripts` (preinstall, postinstall); they run as root.
- .jar/.apk/.zip: `unzip -l`, then unzip into the work folder and treat what is inside as third-party code.
- JS bundles: pretty-print with `python3 -m json.tool` for JSON, or read in chunks; look for the URLs and keys.

## 2. What can it do
- Imports: `nm -u <path>` (undefined symbols = what it calls), `otool -Iv`. Note networking (socket, connect,
  CFNetwork, NSURLSession), process launch (posix_spawn, NSTask, system), file and keychain access
  (SecItemCopyMatching), dynamic loading (dlopen), anti-debugging (ptrace, sysctl checks).
- Strings: `strings -n 6 <path> | head -2000` and `search`-style filtering for URLs, IPs, domains, paths,
  `LaunchAgents`, `osascript`, base64 blobs, crypto wallet names, format strings with %s in shell commands.
- Persistence and rights: entitlements, `Info.plist` (`plutil -p`), any LaunchAgent or LaunchDaemon plist
  it carries, login items.

## 3. Deeper, only if the task needs it
Disassemble one function: `otool -tvV <path> | less`-style chunks, or `objdump -d --no-show-raw-insn`.
Follow the strings that matter back to the code that uses them. Say how sure you are; static reading can miss
code that is downloaded or decrypted at run time.

## 4. Report
Identity (type, architectures, sha256, signer, notarisation), what it can do with the evidence for each
claim (the import or string and where), anything risky, and a verdict: looks like what it claims, suspicious
(why), or clearly harmful (why). Never upload the file anywhere.
