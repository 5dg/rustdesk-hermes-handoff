---
name: rustdesk-hermes-handoff
description: Use when controlling a device through RustDesk or handing an active Hermes Agent conversation to another device. Drives only an already-authorized RustDesk session and creates verified, local handoff bundles for Hermes session state.
version: 1.0.0
author: Hermes Agent community
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [rustdesk, remote-desktop, remote-control, session-handoff, continuity]
    related_skills: [computer-use]
---

# RustDesk Remote Control and Hermes Session Handoff

## Overview

Use this skill to operate a device through an **already-authorized RustDesk connection**, or to move a Hermes conversation to another device under the user's control.

There are two supported continuity modes:

1. **Remote takeover (preferred):** connect with RustDesk to the device currently running Hermes. The exact desktop session and conversation stay where they are. Nothing is copied.
2. **Relocation:** create a verified bundle containing only the requested Hermes session, its messages, and session-level usage records. Move it using RustDesk file transfer, import it into the destination's existing Hermes session store, then resume it using `hermes --resume <session-id>`.

A RustDesk connection does not itself grant permission to take control. The user must explicitly identify the remote device and authorize the connection. Never collect, type, store, or disclose RustDesk passwords, permanent passwords, 2FA codes, API keys, or session tokens.

## When to Use

- The user asks to operate their own or an explicitly authorized device via RustDesk.
- The user asks to continue the exact Hermes conversation on another device.
- The user needs a clean handoff bundle for RustDesk file transfer.

Do not use this skill to access devices without the owner's explicit authorization, bypass RustDesk consent/password prompts, evade endpoint controls, or move another person's Hermes data.

## Prerequisites

On both devices:

- RustDesk is installed and configured by the device owner.
- Hermes Agent is installed and can run `hermes --help`.
- The same OS user can read and write the Hermes home directory (normally `~/.hermes`).
- For GUI control, Hermes Computer Use is enabled and healthy: `hermes computer-use status`; if needed, run `hermes computer-use doctor`.

The destination must have the required Hermes provider credentials separately. A handoff bundle deliberately contains **only the selected conversation**; it does not copy `auth.json`, API keys, `config.yaml`, unrelated sessions, cron jobs, or plugins.

## Safety and Confirmation Rules

Before opening a RustDesk connection, ask for or verify all of the following:

- The RustDesk ID/alias and that the device belongs to or is explicitly authorized by the user.
- Whether the request is **remote takeover** or **relocation**.
- Whether the user wants file transfer enabled for this handoff.

Never click through a RustDesk permission prompt, OS password dialog, biometric prompt, 2FA prompt, payment UI, or security warning. Stop and let the user complete it.

Before importing a selected session, explicitly tell the user that it will be added to the destination's local history. The helper makes a timestamped backup and refuses to overwrite a destination session with the same ID. Do not proceed without the user's confirmation.

## Remote Takeover Workflow

Use this when the user wants the same conversation with zero migration risk.

1. Confirm the target device is authorized and RustDesk is already available.
2. Open RustDesk locally. Use Computer Use only after a fresh capture, and interact by accessibility element index where available.
3. Enter the RustDesk ID/alias supplied by the user. Do not enter a password or approve a consent prompt.
4. When the owner completes RustDesk authentication/consent, verify the remote desktop is visible.
5. Operate Hermes on that remote desktop. The session is the same session because Hermes is still running on the original device.
6. End or leave the RustDesk connection when requested. Do not configure unattended access unless the user explicitly asks.

## Relocation Workflow

This mode copies session history. It is for moving the conversation, not for simultaneous multi-device editing.

### 1. Identify the session

On the source device, list recent sessions:

```bash
hermes sessions list --limit 20
```

Record the intended session ID. If the agent has the current conversation's ID available, use that exact ID rather than guessing from recency.

### 2. Prepare a portable bundle

From this repository on the source device:

```bash
python3 scripts/hermes_handoff.py prepare --session-id <SESSION_ID>
```

The command uses SQLite's online backup API only as a consistent read source, then serializes **only** the requested session, its messages, and its session-model usage records into `session.json`. It writes `handoff.json` and a checksum manifest. It never reads or copies Hermes credentials, configuration, or unrelated sessions.

Verify it before transfer:

```bash
python3 scripts/hermes_handoff.py verify /path/to/hermes-handoff-<timestamp>.zip
```

### 3. Transfer with RustDesk

Use RustDesk's file-transfer feature to move the generated `.zip` from source to destination. Select only that bundle. Do not transfer the entire `~/.hermes` folder, which may contain credentials, tokens, plugins, and unrelated data.

At the destination, verify the received file again before importing:

```bash
python3 scripts/hermes_handoff.py verify ~/Downloads/hermes-handoff-<timestamp>.zip
```

### 4. Import and resume

First ask the user to confirm import of the selected session into the destination history. Then run:

```bash
python3 scripts/hermes_handoff.py install ~/Downloads/hermes-handoff-<timestamp>.zip --yes-import
hermes --resume <SESSION_ID>
```

`install` creates a timestamped backup of the destination `~/.hermes/state.db` before inserting the selected session. It does not replace the database or alter unrelated sessions. It refuses to overwrite a session ID that already exists at the destination. To keep a strictly single-conversation transfer isolated, it clears branch ancestry (`parent_session_id`) on import. The resumed conversation retains the transferred messages and tool history stored in that selected session. The checksum detects accidental corruption, not a maliciously modified bundle.

### 5. Verify

- `hermes sessions list --limit 20` shows the requested session ID.
- `hermes --resume <SESSION_ID>` opens the expected conversation.
- The destination can make a harmless test reply.

After successful verification, tell the user whether the source remains available. Do not delete either copy unless the user explicitly requests it.

## Multiple Devices and Conflict Avoidance

A session store is SQLite. A handoff bundle is a point-in-time copy of one conversation, so do not continue the same conversation independently on both devices after transfer. Treat relocation as a handoff: pause work on the source, create the bundle, transfer it, then continue on the destination.

For access from multiple devices without migration, use **Remote Takeover**. It is the only mode that reliably preserves the exact live desktop conversation without conflicts.

## Common Pitfalls

1. **Assuming RustDesk changes where Hermes runs.** RustDesk only displays and controls the source device. Remote takeover needs no session export.
2. **Copying all of `~/.hermes`.** This can transfer secrets and unrelated configuration. Transfer only the generated handoff ZIP.
3. **Using session export as a resume mechanism.** `hermes sessions export` creates a readable export; it is not an importable live-session format. Use this helper's one-session bundle for relocation.
4. **Expecting continuous sync after transfer.** The bundle is a point-in-time copy. Continue the conversation from one device, or use RustDesk remote takeover instead.
5. **No provider credentials on the destination.** Conversation state moves, but authentication does not. Configure provider access independently on the destination.

## Verification Checklist

- [ ] The RustDesk target is explicitly authorized by the user.
- [ ] Correct mode selected: remote takeover or relocation.
- [ ] `hermes --help` works on relevant devices.
- [ ] For relocation, the requested session ID was recorded exactly.
- [ ] The ZIP passed `verify` before and after RustDesk transfer.
- [ ] The user confirmed import of the selected session.
- [ ] `hermes --resume <SESSION_ID>` opened the expected conversation.
- [ ] No credentials/config files were included in the transfer.
