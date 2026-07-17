# RustDesk + Hermes Agent Handoff

A reusable Hermes Agent skill package for working across multiple personally owned devices with RustDesk.

It has two jobs:

1. **Remote Takeover**: use RustDesk to operate the device where Hermes is already running. The exact live conversation stays on that device.
2. **Selective Session Handoff**: export one requested Hermes conversation, transfer it with RustDesk File Transfer, import it on another device, and resume it there.

The handoff is deliberately scoped to one conversation. It does **not** copy your whole Hermes home directory, provider credentials, configuration, plugins, cron jobs, or unrelated chats.

> [!IMPORTANT]
> This project is a skill package and local helper toolkit. A skill gives Hermes the workflow and safety rules, but it does not magically add a RustDesk API. Fully unattended operation requires RustDesk unattended access and Hermes Computer Use to be configured on the devices you own.

## Why this exists

Hermes sessions normally live in the local Hermes SQLite session store. `hermes --resume <session-id>` can resume a session only when that session already exists on the current device.

This package adds a controlled transfer format for one conversation at a time:

```text
Desktop Hermes session
        │
        ├─ export only selected conversation
        ├─ transfer ZIP with RustDesk File Transfer
        ▼
Laptop Hermes session store
        │
        └─ import and resume the same session
```

It also supports repeated handoffs:

```text
desktop → laptop → desktop → laptop
```

When the conversation returns to a device that already has an earlier copy, the importer checks that local history is an exact prefix of the incoming history and appends only new messages. It does not duplicate the entire chat each time.

## What is transferred

A handoff ZIP contains exactly three files:

| File | Purpose |
|---|---|
| `session.json` | One session record, that session's messages/tool history, and session-model usage rows |
| `handoff.json` | Session ID, record counts, scope, and bundle metadata |
| `SHA256SUMS` | Checksums for accidental-corruption detection |

The ZIP excludes:

- Other Hermes conversations
- `~/.hermes/state.db`
- `auth.json`
- Provider API keys or OAuth tokens
- `config.yaml`
- Skills, plugins, projects, cron jobs, and device registry data

The ZIP is created with owner-only file permissions where supported.

## Important choice: takeover vs handoff

### Use Remote Takeover when you want live access

If Hermes is actively running on your desktop and you want to continue from a laptop, the simplest choice is to use RustDesk to open that desktop:

```text
Laptop → RustDesk → Desktop → existing Hermes Desktop conversation
```

Nothing moves. There is no import, no merge, and no possibility of a split conversation history.

### Use Selective Session Handoff when you want the session to move

Use a handoff when you want the conversation to become available locally on another device, including when the original device will not remain reachable.

A handoff is a point-in-time transfer. Treat the conversation like a baton: pass it to one device, continue work there, then pass it back. Do not continue the same conversation independently on both devices after a handoff.

## Requirements

### For manual handoff

On both source and destination devices:

- Python 3.11 or later
- Hermes Agent installed and started at least once
- This repository available locally
- Separately configured Hermes model/provider credentials
- RustDesk installed if it will carry the ZIP

### For unattended RustDesk operation

In addition to the above:

- RustDesk unattended access configured **personally** between devices you own
- Hermes Computer Use installed and healthy:

  ```bash
  hermes computer-use install
  hermes computer-use doctor
  ```

- A private trusted-device registry based on `templates/devices.example.json`

Do not put a RustDesk password, 2FA code, provider token, or API key in this repository, the device registry, prompts, or a handoff bundle.

## Install as a Hermes skill

Clone your repository:

```bash
git clone https://github.com/YOUR-ACCOUNT/rustdesk-hermes-handoff.git
cd rustdesk-hermes-handoff
```

Link it into Hermes' local skills directory:

```bash
mkdir -p ~/.hermes/skills
ln -s "$(pwd)" ~/.hermes/skills/rustdesk-hermes-handoff
```

Start a **new** Hermes session after installation. Hermes caches available skills at session startup.

## Manual selective handoff

### 1. Identify the conversation on the source device

```bash
hermes sessions list --limit 20
```

Copy the exact session ID you want to move.

### 2. Create and verify the handoff bundle

```bash
python3 scripts/hermes_handoff.py prepare \
  --session-id <SESSION_ID> \
  --output-dir ~/Downloads

python3 scripts/hermes_handoff.py verify \
  ~/Downloads/hermes-handoff-<timestamp>.zip
```

The `prepare` command reads a consistent local SQLite snapshot, but serializes only the requested session. It does not copy the source database as a file.

### 3. Transfer the ZIP with RustDesk

Use RustDesk File Transfer to move only the generated ZIP to the destination device, for example into `~/Downloads`.

Do not transfer the entire `~/.hermes` folder. That folder may contain credentials and unrelated private data.

### 4. Import on the destination

Fully quit Hermes Desktop on the destination first. Do not import underneath an active Hermes process.

```bash
python3 scripts/hermes_handoff.py verify \
  ~/Downloads/hermes-handoff-<timestamp>.zip

python3 scripts/hermes_handoff.py install \
  ~/Downloads/hermes-handoff-<timestamp>.zip \
  --yes-import
```

The import creates a private backup similar to:

```text
~/.hermes/state.db.before-session-import-<timestamp>.bak
```

It then starts a SQLite transaction, imports or updates the selected session, and rolls back if an error occurs.

### 5. Resume the imported conversation

```bash
hermes --resume <SESSION_ID>
```

After restarting Hermes Desktop, the session should also appear in its history. If the UI has not refreshed, the CLI resume command is the reliable path.

## Round-trip handoff behavior

Example:

1. You work on `session-abc` on your desktop.
2. You hand it off to the laptop.
3. You add five messages on the laptop.
4. You hand it back to the desktop.

The desktop already has the original history. The incoming history contains the original history plus the five laptop messages. The importer recognizes that the desktop history is a prefix and appends only the five new messages.

### What happens if both devices were used at once?

The importer refuses to guess.

If the destination's existing history is not an exact prefix of the incoming handoff history, import stops with a conflict. No conversation data is merged automatically. Use RustDesk Remote Takeover or resolve the divergence manually rather than risking a corrupted or misleading transcript.

## Trusted device registry

For repeated RustDesk use, create a private registry from the template:

```bash
mkdir -p ~/.config/hermes-rustdesk
cp templates/devices.example.json ~/.config/hermes-rustdesk/devices.json
chmod 600 ~/.config/hermes-rustdesk/devices.json
```

Example:

```json
{
  "version": 1,
  "devices": [
    {
      "alias": "office-desktop",
      "rustdesk_id": "123456789",
      "os": "linux",
      "handoff_repo": "~/Downloads/bots/rustdesk-hermes-handoff",
      "enabled": true
    }
  ]
}
```

Validate the registry:

```bash
python3 scripts/devices.py ~/.config/hermes-rustdesk/devices.json
```

The registry intentionally contains no passwords. It only provides a stable, approved mapping from a human name such as `office-desktop` to the RustDesk ID and expected local repository path.

## Intended unattended workflow

After the one-time RustDesk and Computer Use setup, the skill defines this agent workflow for a request such as:

> Move this chat to office-desktop.

1. Identify the active Hermes session ID.
2. Resolve `office-desktop` from the private trusted-device registry.
3. Create and verify a one-session handoff ZIP.
4. Use Hermes Computer Use to open RustDesk and connect only to that approved device.
5. Use RustDesk File Transfer to send the ZIP.
6. On the remote desktop, close Hermes, verify/import the ZIP, then start/resume Hermes with the transferred session ID.
7. Verify the conversation is available and report the result.

This repository defines the workflow and implements the handoff data layer. It does not contain a vendor-supported RustDesk command-line file-transfer API. GUI automation is dependent on the host's configured Computer Use capability and the RustDesk UI state.

See [`references/automatic-handoff.md`](references/automatic-handoff.md) for the complete control contract.

## Security model and boundaries

This package is intended only for the user's own devices or devices for which they have explicit authorization.

It will not:

- Bypass RustDesk consent, password, 2FA, OS login, or security dialogs
- Store or type RustDesk passwords, API keys, provider tokens, or card data
- Enable unattended access on your behalf
- Transfer all Hermes credentials or configuration
- Silently merge divergent session histories
- Import unknown/duplicate/oversized ZIP members

### Checksum limitation

`SHA256SUMS` detects accidental corruption during transfer. It does **not** authenticate the sender. Only import bundles you created or received over a trusted, personally controlled connection.

## Recovery

If a destination import fails, the helper uses a transaction and should roll back its database changes. It also creates a backup before the import.

To restore a backup manually, first quit Hermes completely, then replace the current database with the backup using your normal operating-system file tools. Keep the original current database until you have verified the restoration.

If you are unsure, do not delete either database. Copy both files somewhere safe and inspect the session history before taking further action.

## Development and tests

Run the focused tests from the repository root:

```bash
python3 tests/test_devices.py
python3 tests/test_handoff.py
python3 -m py_compile scripts/devices.py scripts/hermes_handoff.py
```

The tests cover:

- Trusted-device registry validation
- Rejection of a password field in the registry
- Selected-session-only transfer
- Preservation of unrelated destination sessions
- Duplicate ZIP-member rejection
- Desktop → laptop → desktop round-trip continuation

## Repository layout

```text
SKILL.md                         Hermes workflow and safety policy
scripts/hermes_handoff.py        One-session export, verify, import, and append logic
scripts/devices.py               Trusted non-secret device registry validator
templates/devices.example.json   Registry example
references/automatic-handoff.md  Computer Use and unattended workflow contract
tests/test_handoff.py            Session transfer and round-trip tests
tests/test_devices.py            Device registry tests
LICENSE                          MIT License
```

## Limitations

- RustDesk and Hermes Computer Use must be installed and configured before live device automation can run.
- The destination needs its own Hermes provider credentials.
- A transfer does not bring over source-device files, installed applications, or environment-specific tool access.
- The handoff helper is designed for compatible Hermes state schemas. It fails closed rather than silently dropping unknown source fields.
- This is not a synchronization service. Use Remote Takeover for a live, single running session.

## License

MIT. See [LICENSE](LICENSE).
